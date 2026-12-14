"""Build a Sionna RT / OpenAirTwin scene from building footprints in GeoJSON.

The importer reads an EPSG:3857 (Web Mercator) building GeoJSON, extrudes every
footprint into a closed prism in a local, metre-based coordinate frame,
and writes the same per-tile scene layout used by the rest of the application.

It is the shared conversion step for GlobalBuildingAtlas (GBA) data and for
other pre-projected building GeoJSON. Generated scenes must use a dedicated
scene root (for example ``generated/gba-scene``) so the bundled Hong Kong LoD3
scene is never replaced::

    scene/
    |-- common/scene_common.xml
    |-- tiles/<tile_id>.xml
    |-- meshes/<tile_id>/BUILDING/<tile_id>_buildings.ply
    |-- meshes/<tile_id>/TERRAIN_TB/<tile_id>_ground.ply
    |-- coverage.json
    `-- scene_metadata.json

Grounded scenes select the tile at the requested origin. Without ground the
nearest nonempty tile is selected.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import json
import math
from pathlib import Path
from typing import Callable, Iterable
from uuid import uuid4
import xml.etree.ElementTree as ET

import numpy as np

from backend.scene.building_index import intersecting_cells, verify_building_files, write_footprints
from backend.scene.gba_json import records
from backend.scene.geodesy import LocalFrame, web_mercator_to_wgs84, wgs84_to_web_mercator
from backend.scene.scene_publish import stage_scene
from backend.scene.selection_grid import SelectionGrid
from backend.scene.tile_scene_xml import (
    COMMON_SCENE_RELATIVE_PATH,
    TILE_SCENE_RELATIVE_DIR,
    ensure_scene_layout,
)


MAX_GROUND_CELLS = 4_000_000
DEFAULT_CENTER_LON = 0.0
DEFAULT_CENTER_LAT = 0.0
DEFAULT_TILE_SIZE_M = 1500.0
DEFAULT_GROUND_CELL_SIZE_M = 20.0
DEFAULT_SCENE_ID = "geojson_buildings"
DEFAULT_SCENE_LABEL = "GeoJSON Buildings"
DEFAULT_MIN_HEIGHT_M = 0.2
DEFAULT_MAX_HEIGHT_M = 500.0
BUILDING_CATEGORY = "BUILDING"
GROUND_CATEGORY = "TERRAIN_TB"
BUILDING_MATERIAL = "itu_concrete"
GROUND_MATERIAL = "itu_medium_dry_ground"
COVERAGE_SCHEMA_VERSION = 1
METADATA_SCHEMA_VERSION = 1

ProgressCallback = Callable[[float, str], None]


@dataclass(frozen=True)
class GeoJsonBuildOptions:
    input_path: Path
    scene_root: Path
    tile_size_m: float = DEFAULT_TILE_SIZE_M
    center_lon: float = DEFAULT_CENTER_LON
    center_lat: float = DEFAULT_CENTER_LAT
    scene_id: str = DEFAULT_SCENE_ID
    scene_label: str = DEFAULT_SCENE_LABEL
    replace: bool = False
    include_ground: bool = True
    ground_cell_size_m: float = DEFAULT_GROUND_CELL_SIZE_M
    max_features: int | None = None
    tile_prefix: str | None = None
    country_codes: str | None = None
    place_label: str | None = None
    gba: dict | None = None
    select_all_tiles: bool = False
    refine: bool = True

    @property
    def resolved_tile_prefix(self) -> str:
        """Return a filesystem- and DOM-safe prefix for generated tile ids."""

        if self.tile_prefix is not None:
            prefix = str(self.tile_prefix).strip().lower()
        else:
            prefix = str(self.scene_id).strip().lower()
        prefix = "".join(character if character.isalnum() else "_" for character in prefix)
        prefix = "_".join(part for part in prefix.split("_") if part)
        if not prefix:
            raise ValueError("tile_prefix or scene_id must contain at least one letter or digit")
        if len(prefix) > 48:
            prefix = prefix[:48].rstrip("_")
        return prefix

    def validated(self) -> "GeoJsonBuildOptions":
        if not isinstance(self.refine, bool):
            raise ValueError("refine must be a boolean")
        tile_size = float(self.tile_size_m)
        if not math.isfinite(tile_size) or tile_size < 100.0 or tile_size > 50000.0:
            raise ValueError("tile_size_m must be between 100 and 50000 metres")
        if not math.isfinite(float(self.center_lon)) or not -180.0 <= float(self.center_lon) <= 180.0:
            raise ValueError("center_lon must be a valid longitude")
        if not math.isfinite(float(self.center_lat)) or not -85.0 <= float(self.center_lat) <= 85.0:
            raise ValueError("center_lat must be a valid latitude")
        if self.max_features is not None and int(self.max_features) <= 0:
            raise ValueError("max_features must be positive when provided")
        ground_cell_size = float(self.ground_cell_size_m)
        if self.include_ground and not math.isfinite(ground_cell_size):
            raise ValueError("ground_cell_size_m must be finite")
        if self.include_ground and ground_cell_size > 0.0 and ground_cell_size < 2.0:
            raise ValueError("ground_cell_size_m must be at least 2 metres or 0 to disable tessellation")
        if self.include_ground and ground_cell_size < 0:
            raise ValueError("ground_cell_size_m cannot be negative")
        if not self.selection_grid():
            self.check_grid_budget(1)
        self.resolved_tile_prefix  # validate eagerly
        if self.country_codes is not None:
            codes = [code.strip().lower() for code in str(self.country_codes).split(",") if code.strip()]
            if any(not code.isalpha() or len(code) != 2 for code in codes):
                raise ValueError("country_codes must be comma-separated ISO 3166-1 alpha-2 codes")
        return self

    def selection_grid(self) -> SelectionGrid | None:
        bounds = (self.gba or {}).get("selection_wgs84")
        if not bounds:
            return None
        return SelectionGrid(
            bounds, LocalFrame(self.center_lon, self.center_lat), self.tile_size_m,
            self.ground_cell_size_m if self.include_ground else 0, MAX_GROUND_CELLS,
        )

    def check_grid_budget(self, tile_count: int) -> None:
        if self.include_ground and self.ground_cell_size_m > 0:
            side = math.ceil(self.tile_size_m / self.ground_cell_size_m)
            if side * side * tile_count > MAX_GROUND_CELLS:
                raise ValueError("Ground grid too large. Increase the cell size or reduce the selection")


@dataclass(frozen=True)
class GeoJsonBuildResult:
    scene_root: Path
    scene_id: str
    tile_count: int
    building_count: int
    default_tile_ids: tuple[str, ...]
    vertex_count: int
    triangle_count: int
    skipped_count: int


@dataclass
class _TileAccumulator:
    col: int
    row: int
    building_count: int = 0
    groups: list[_BuildingGroup] = field(default_factory=list)


@dataclass
class _BuildingGroup:
    cells: tuple[tuple[int, int], ...]
    vertices: list[np.ndarray] = field(default_factory=list)
    faces: list[np.ndarray] = field(default_factory=list)
    vertex_count: int = 0
    ring_lengths: list[list[int]] = field(default_factory=list)


def _report(progress_cb: ProgressCallback | None, progress: float, message: str) -> None:
    if progress_cb:
        progress_cb(max(0.0, min(1.0, float(progress))), message)


def _clean_ring(raw_points: Iterable[Iterable[object]]) -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = []
    for raw_point in raw_points:
        if not isinstance(raw_point, (list, tuple)):
            return []
        try:
            x = float(raw_point[0])
            y = float(raw_point[1])
        except (TypeError, ValueError, IndexError):
            return []
        if not math.isfinite(x) or not math.isfinite(y):
            return []
        if points and abs(points[-1][0] - x) <= 1e-9 and abs(points[-1][1] - y) <= 1e-9:
            continue
        points.append((x, y))
    if len(points) >= 2 and abs(points[0][0] - points[-1][0]) <= 1e-9 and abs(points[0][1] - points[-1][1]) <= 1e-9:
        points.pop()
    return _remove_collinear(points)


def _remove_collinear(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if len(points) < 3:
        return points
    cleaned: list[tuple[float, float]] = []
    count = len(points)
    for index in range(count):
        previous = points[(index - 1) % count]
        current = points[index]
        following = points[(index + 1) % count]
        cross = (
            (current[0] - previous[0]) * (following[1] - current[1])
            - (current[1] - previous[1]) * (following[0] - current[0])
        )
        if abs(cross) <= 1e-9:
            continue
        cleaned.append(current)
    return cleaned if len(cleaned) >= 3 else []


def signed_area(points: list[tuple[float, float]]) -> float:
    total = 0.0
    count = len(points)
    for index in range(count):
        x1, y1 = points[index]
        x2, y2 = points[(index + 1) % count]
        total += x1 * y2 - x2 * y1
    return total * 0.5


def _cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _is_convex(points: list[tuple[float, float]]) -> bool:
    count = len(points)
    if count < 3:
        return False
    sign = 0
    for index in range(count):
        a = points[index]
        b = points[(index + 1) % count]
        c = points[(index + 2) % count]
        cross = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
        if abs(cross) <= 1e-12:
            continue
        current_sign = 1 if cross > 0 else -1
        if sign == 0:
            sign = current_sign
        elif sign != current_sign:
            return False
    return sign != 0


def _triangle_score(points, triangles):
    # Maximise the minimum angle only after reducing the number below 5°.
    scores = []
    for i, j, k in triangles:
        a, b, c = points[i], points[j], points[k]
        _, second, longest = sorted((math.dist(a, b), math.dist(b, c), math.dist(c, a)))
        scores.append(abs(_cross(a, b, c)) / (second * longest) if second else 0)
    return -sum(s < math.sin(math.radians(5)) for s in scores), min(scores, default=0)


def triangulate_polygon(points, holes=(), *, refine=False):
    """Return CCW roof faces indexing the concatenated exterior and interior rings."""
    if len(points) < 3:
        return []
    fan = None
    if not holes and _is_convex(points):
        ccw = signed_area(points) > 0
        fan = [(0, i, i + 1) if ccw else (0, i + 1, i) for i in range(1, len(points) - 1)]
        if not refine or len(points) == 3:
            return fan
        score = _triangle_score(points, fan)
        if score[0] == 0:
            return fan

    import shapely

    # Constrained edges preserve concavities and prevent bridges over courtyards.
    shape = shapely.Polygon(points, holes)
    vertices = [tuple(p) for ring in (points, *holes) for p in ring]
    index = {p: i for i, p in enumerate(vertices)}
    if len(index) != len(vertices):
        return []  # Touching rings cannot form a manifold extrusion.
    faces = []
    try:
        triangles = shapely.constrained_delaunay_triangles(shape)
    except shapely.errors.GEOSException:
        if fan:
            return fan
        raise
    for triangle in shapely.get_coordinates(triangles).reshape(-1, 4, 2):
        a, b, c = (index.get(tuple(p)) for p in triangle[:3])
        if None in (a, b, c):
            return fan or []
        if _cross(vertices[a], vertices[b], vertices[c]) < 0:
            b, c = c, b
        faces.append((a, b, c))
    if fan and (len(faces) != len(fan) or _triangle_score(points, faces) <= score):
        return fan
    return faces


def _repair_projection(shape, source):
    """Accept only bounded, topology-checked corrections to valid source data."""
    import shapely

    if not shapely.Polygon(source[0], source[1:]).is_valid:
        return []
    if not shape.is_valid:
        # GEOS minimum_clearance ignores coincident vertices. A narrow
        # connector can collapse to repeated coordinates at float32 precision.
        coords = [xy for r in (shape.exterior, *shape.interiors) for xy in list(r.coords)[:-1]]
        if len(set(coords)) == len(coords) and shape.minimum_clearance > 0.01:
            return []
        # A near-touch can become a crossing in ENU. Split it and discard
        # only numerical slivers, never a normal-sized part or courtyard.
        fixed = shapely.make_valid(shape, method="structure", keep_collapsed=False)
        fixed = shapely.set_precision(fixed, 0.001)
        parts = [p for p in shapely.get_parts(fixed) if p.area >= 0.01]
        fixed = shapely.MultiPolygon(parts)
    else:
        # OGC allows rings to meet at a single point, but extruding that
        # point creates a non-manifold edge. Trim just the touching corners
        # of the voids, leaving the exterior and other vertices untouched.
        outline = shape.exterior
        holes = []
        for ring in shape.interiors:
            hole = shapely.Polygon(ring)
            contact = outline.intersection(ring)
            if not contact.is_empty:
                hole = hole.difference(contact.buffer(0.002, quad_segs=1))
            if hole.geom_type != "Polygon" or hole.is_empty or hole.interiors:
                return []
            holes.append(hole.exterior)
            outline = shapely.union(outline, ring)
        fixed = shapely.Polygon(shape.exterior, holes)

    fixed = shapely.transform(fixed, lambda xy: xy.astype(np.float32).astype(np.float64))
    parts = list(shapely.get_parts(fixed))
    if (not fixed.is_valid or fixed.is_empty
            or any(p.geom_type != "Polygon" or p.area < 0.25 for p in parts)
            or sum(len(p.interiors) for p in parts) != len(source) - 1
            or not math.isclose(fixed.area, shape.area, rel_tol=0.001)):
        return []
    return [[_clean_ring(r.coords) for r in (p.exterior, *p.interiors)] for p in parts]


def _project_parts(source, frame):
    """Prepare all rings in exactly the coordinates used by the mesh and index."""
    import shapely

    rings = []
    for ring in source:
        local = [frame.project(*web_mercator_to_wgs84(x, y)) for x, y in ring]
        cleaned = _clean_ring(np.asarray(local, dtype=np.float32).tolist())
        if len(cleaned) < 3:
            return [], False
        rings.append(cleaned)
    shape = shapely.Polygon(rings[0], rings[1:])
    if shape.area < 0.25:
        return [], False
    if shape.is_valid and (not shape.interiors or shape.boundary.is_simple):
        return [rings], False
    return _repair_projection(shape, source), True


def _extrude_polygon(rings, height, *, refine=False):
    # With the solid always on the left, the same wall winding points out
    # from an exterior and into the open space of each courtyard.
    area = 0.0
    walls = []
    points = []
    for i, ring in enumerate(rings):
        signed = signed_area(ring)
        if len(ring) < 3 or not signed:
            return None
        if (i == 0 and signed < 0) or (i > 0 and signed > 0):
            ring.reverse()
        area += abs(signed) if i == 0 else -abs(signed)
        start = len(points)
        points.extend(ring)
        walls.extend((j, j + 1 if j + 1 < len(points) else start) for j in range(start, len(points)))

    triangles = triangulate_polygon(rings[0], rings[1:], refine=refine)
    areas = [_cross(points[a], points[b], points[c]) / 2 for a, b, c in triangles]
    count = len(points)
    if (len(triangles) != count + 2 * (len(rings) - 1) - 2 or min(areas) <= 0
            or not math.isclose(math.fsum(areas), area, rel_tol=1e-6, abs_tol=1e-6)):
        return None

    vertices = np.empty((2 * count, 3), dtype=np.float32)
    vertices[:count, :2] = vertices[count:, :2] = points
    vertices[:count, 2] = 0
    vertices[count:, 2] = height
    faces = []
    for a, b in walls:
        faces.extend(((a, b, count + b), (a, count + b, count + a)))
    for a, b, c in triangles:
        faces.extend(((c, b, a), (count + a, count + b, count + c)))
    return vertices, np.asarray(faces, dtype=np.uint32)


def _polygon_rings(geometry: dict | None) -> list[list[list[object]]]:
    if not isinstance(geometry, dict):
        return []
    geometry_type = geometry.get("type")
    coordinates = geometry.get("coordinates")
    if geometry_type == "Polygon" and isinstance(coordinates, list):
        return [coordinates]
    if geometry_type == "MultiPolygon" and isinstance(coordinates, list):
        return [polygon for polygon in coordinates if isinstance(polygon, list)]
    return []


def _feature_height(properties: dict) -> float:
    value = properties.get("height")
    try:
        height = float(value)
    except (TypeError, ValueError):
        height = 3.0
    # GBA uses negative sentinels such as -999 for missing heights, and some
    # footprints carry zero or negative values. Treat all of them as missing
    # instead of clamping them to the minimum extrusion.
    if not math.isfinite(height) or height <= 0.0:
        height = 3.0
    return min(DEFAULT_MAX_HEIGHT_M, max(DEFAULT_MIN_HEIGHT_M, height))


def _tile_id(col: int, row: int, prefix: str) -> tuple[str, str]:
    tile_id = f"{prefix}_{int(col):03d}_{int(row):03d}"
    return tile_id, tile_id.replace("_", "-")


def _tile_corners(
    col: int,
    row: int,
    tile_size_m: float,
    frame: LocalFrame,
) -> list[list[float]]:
    west = (col - 0.5) * tile_size_m
    east = (col + 0.5) * tile_size_m
    south = (row - 0.5) * tile_size_m
    north = (row + 0.5) * tile_size_m

    def to_lon_lat(local_x: float, local_y: float) -> list[float]:
        lon, lat = frame.unproject(local_x, local_y)
        return [round(lon, 9), round(lat, 9)]

    return [
        to_lon_lat(west, north),
        to_lon_lat(east, north),
        to_lon_lat(east, south),
        to_lon_lat(west, south),
    ]


def _write_ply(path: Path, vertices: np.ndarray, faces: np.ndarray) -> None:
    vertex_count = int(len(vertices))
    face_count = int(len(faces))
    if vertex_count <= 0 or face_count <= 0:
        raise ValueError(f"Cannot write an empty PLY mesh: {path}")
    header = (
        "ply\n"
        "format binary_little_endian 1.0\n"
        f"element vertex {vertex_count}\n"
        "property float x\n"
        "property float y\n"
        "property float z\n"
        f"element face {face_count}\n"
        "property list uchar int vertex_indices\n"
        "end_header\n"
    ).encode("ascii")
    face_block = np.empty(face_count, dtype=np.dtype([("count", "u1"), ("indices", "<i4", (3,))]))
    face_block["count"] = 3
    face_block["indices"] = np.asarray(faces, dtype=np.int64)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f"{path.name}.{uuid4().hex}.tmp")
    try:
        with open(temp_path, "wb") as handle:
            handle.write(header)
            handle.write(np.asarray(vertices, dtype="<f4").reshape(-1).tobytes(order="C"))
            handle.write(face_block.tobytes(order="C"))
        temp_path.replace(path)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def _ground_vertices(
    col: int,
    row: int,
    tile_size_m: float,
    cell_size_m: float = DEFAULT_GROUND_CELL_SIZE_M,
    z: float = 0.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Build a tessellated flat ground mesh for a tile.

    A fine grid is required by the radio-map terrain-patch builder, which selects
    source triangles inside the requested radio-map sample box and subdivides them.
    A single tile-sized quad would otherwise make the ``Auto`` radio-map cell
    size as large as the whole tile.
    """

    west = (col - 0.5) * tile_size_m
    east = (col + 0.5) * tile_size_m
    south = (row - 0.5) * tile_size_m
    north = (row + 0.5) * tile_size_m
    cell_size = float(cell_size_m)
    count = max(1, math.ceil(tile_size_m / cell_size)) if cell_size > 0 else 1
    xs = np.linspace(west, east, count + 1, dtype=np.float32)
    ys = np.linspace(south, north, count + 1, dtype=np.float32)
    return _ground_mesh(np.stack(np.meshgrid(xs, ys), axis=-1), z)


def _ground_mesh(xy, z=0.0):
    rows, cols, _ = xy.shape
    vertices = np.empty((rows * cols, 3), dtype=np.float32)
    vertices[:, :2] = xy.reshape(-1, 2)
    vertices[:, 2] = z
    lower = np.arange(rows * cols, dtype=np.uint32).reshape(rows, cols)[:-1, :-1].ravel()
    faces = np.empty((len(lower), 2, 3), dtype=np.uint32)
    faces[:, 0] = np.column_stack((lower, lower + 1, lower + cols + 1))
    faces[:, 1] = np.column_stack((lower, lower + cols + 1, lower + cols))
    return vertices, faces.reshape(-1, 3)


def _tile_xml_tree(common_root: ET.Element, tile_id: str, mesh_records: list[dict]) -> ET.ElementTree:
    root = ET.Element(common_root.tag, dict(common_root.attrib))
    for shape in mesh_records:
        shape_node = ET.SubElement(root, "shape", {"type": "ply", "id": shape["shape_id"]})
        ET.SubElement(shape_node, "string", {"name": "filename", "value": shape["mesh_relpath"]})
        ET.SubElement(shape_node, "boolean", {"name": "face_normals", "value": "true"})
        ET.SubElement(shape_node, "ref", {"name": "bsdf", "id": shape["material_id"]})
    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ")
    return tree


def _write_xml(tree: ET.ElementTree, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f"{path.name}.{uuid4().hex}.tmp")
    try:
        tree.write(temp_path, encoding="utf-8", xml_declaration=True)
        temp_path.replace(path)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f"{path.name}.{uuid4().hex}.tmp")
    try:
        temp_path.write_text(json.dumps(payload, indent=2, sort_keys=False), encoding="utf-8")
        temp_path.replace(path)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def import_geojson_buildings(
    options: GeoJsonBuildOptions,
    *,
    progress_cb: ProgressCallback | None = None,
) -> GeoJsonBuildResult:
    options = options.validated()
    input_path = Path(options.input_path).resolve()
    if not input_path.is_file():
        raise FileNotFoundError(f"GeoJSON input does not exist: {input_path}")
    if input_path.is_relative_to(options.scene_root.resolve()):
        raise ValueError("The input must be outside the scene root")
    with stage_scene(options.scene_root, options.replace) as stage:
        result = _generate(options, input_path, stage, progress_cb)
    return replace(result, scene_root=options.scene_root.resolve())


def _generate(options, input_path, scene_root, progress_cb) -> GeoJsonBuildResult:
    try:
        from shapely.errors import GEOSException
    except ImportError as exc:
        raise ValueError("Install Shapely from requirements.txt before importing buildings.") from exc

    ensure_scene_layout(scene_root)
    common_root = ET.parse(scene_root / COMMON_SCENE_RELATIVE_PATH).getroot()

    origin_x, origin_y = wgs84_to_web_mercator(options.center_lon, options.center_lat)
    frame = LocalFrame(options.center_lon, options.center_lat)
    tile_size = float(options.tile_size_m)

    grid = options.selection_grid()

    _report(progress_cb, 0.03, "Reading building GeoJSON")
    tile_prefix = options.resolved_tile_prefix
    tiles: dict[tuple[int, int], _TileAccumulator] = {}
    groups = {}
    building_count = 0
    skipped_count = 0
    repaired_count = 0

    quality = None
    if options.gba:
        from backend.scene.lod1_quality import AtlasQuality
        quality = AtlasQuality(options.refine)

    def store(cells, solids, lengths, repaired, members=1):
        nonlocal building_count, repaired_count
        if cells not in groups:
            for cell in cells:
                tiles.setdefault(cell, _TileAccumulator(*cell))
            groups[cells] = _BuildingGroup(cells)
            tiles[cells[0]].groups.append(groups[cells])
        group = groups[cells]
        for ring_lengths, (vertices, faces) in zip(lengths, solids, strict=True):
            group.faces.append(faces + np.uint32(group.vertex_count))
            group.vertices.append(vertices)
            group.ring_lengths.append(ring_lengths)
            group.vertex_count += len(vertices)
        for cell in cells:
            tiles[cell].building_count += members
        building_count += members
        repaired_count += int(repaired)

    def accepts(expected, candidate):
        # Never change which tile selections load a building. Round-trip the
        # proposed mesh back to the grid's source CRS before accepting it.
        rings = [list(r.coords)[:-1] for r in (candidate.exterior, *candidate.interiors)]
        if grid:
            source_rings = [[wgs84_to_web_mercator(*frame.unproject(x, y)) for x, y in r] for r in rings]
            cells = grid.cells(source_rings)
        else:
            cells = tuple(sorted(intersecting_cells(rings[0], tile_size, rings[1:])))
        return cells == expected

    def rebuild(item, candidate):
        if not accepts(item.cells, candidate):
            return False
        rings = [list(r.coords)[:-1] for r in (candidate.exterior, *candidate.interiors)]
        solid = _extrude_polygon(rings, item.height, refine=True)
        if solid is None:
            return False
        item.shape = candidate
        item.solids = [solid]
        item.lengths = [[len(r) for r in rings]]
        return True

    features = records(input_path, geojson=True)
    for feature_index, (_, feature) in enumerate(features, start=1):
        # Drain the collection even with a limit to validate its type, CRS and end.
        if options.max_features is not None and feature_index > options.max_features:
            continue
        if feature_index == 1 or feature_index % 1000 == 0:
            _report(progress_cb, 0.03, f"Extruding building {feature_index:,}")
        properties = feature.get("properties") if isinstance(feature.get("properties"), dict) else {}
        height = _feature_height(properties)
        for polygon_index, polygon in enumerate(_polygon_rings(feature.get("geometry")), start=1):
            if not polygon or not all(isinstance(r, list) for r in polygon):
                skipped_count += 1
                continue
            source = [_clean_ring(r) for r in polygon]
            if any(len(r) < 3 for r in source):
                skipped_count += 1
                continue
            try:
                parts, repaired = _project_parts(source, frame)
                if not parts:
                    skipped_count += 1
                    continue
                if grid:
                    cells = grid.cells(source)
                else:
                    cells = tuple(sorted({
                        cell for rings in parts
                        for cell in intersecting_cells(rings[0], tile_size, rings[1:])
                    }))
                if not cells:
                    # A bounding-box hit can fall wholly inside a courtyard.
                    continue
                solids = [_extrude_polygon(rings, height, refine=bool(quality and options.refine))
                          for rings in parts]
            except GEOSException:
                skipped_count += 1
                continue
            if any(solid is None for solid in solids):
                skipped_count += 1
                continue
            if quality:
                quality.add((feature_index, polygon_index), cells, parts, solids, height,
                            properties.get("height"), repaired, source, properties.get("id"))
            else:
                store(cells, solids, [[len(r) for r in rings] for rings in parts], repaired)

    if quality:
        def checking(i, total):
            message = "Checking neighbouring buildings" if i < total else "Validating building solids"
            _report(progress_cb, 0.30 + 0.35 * i / (2 * total), message)

        for item in quality.finish(rebuild, checking, accepts):
            store(item.cells, item.solids, item.lengths, item.repaired, item.members)
        quality.buildings.clear()

    if not tiles:
        raise ValueError("The GeoJSON did not contain any usable building polygons")

    if grid and options.include_ground:
        # Building-free cells are still valid measurement surfaces.
        for row in range(grid.rows):
            for col in range(grid.cols):
                tiles.setdefault((col, row), _TileAccumulator(col, row))
    elif not grid:
        if options.include_ground:
            tiles.setdefault((0, 0), _TileAccumulator(0, 0))
        options.check_grid_budget(len(tiles))
    min_col = min(col for col, _row in tiles)
    min_row = min(row for _col, row in tiles)
    indexed_tiles = sorted(tiles.values(), key=lambda item: (item.row, item.col))
    vertex_count = 0
    triangle_count = 0

    _report(progress_cb, 0.66, f"Writing {len(indexed_tiles):,} scene tiles")
    coverage_tiles: list[dict] = []
    shared_buildings = {}
    for index, tile in enumerate(indexed_tiles, start=1):
        if index == 1 or index % 50 == 0:
            _report(
                progress_cb,
                0.66 + 0.30 * (index / max(1, len(indexed_tiles))),
                f"Writing tile {index:,} of {len(indexed_tiles):,}",
            )
        col_index = tile.col - min_col
        row_index = tile.row - min_row
        tile_id, display_id = _tile_id(col_index, row_index, tile_prefix)
        mesh_records: list[dict] = []
        for i, group in enumerate(sorted(tile.groups, key=lambda group: group.cells)):
            stem = f"{tile_id}_buildings"
            if len(group.cells) > 1:
                stem += f"_shared_{i}"
                shared_buildings[f"obj_{stem}"] = [
                    _tile_id(c - min_col, r - min_row, tile_prefix)[0] for c, r in group.cells
                ]
            path = Path("meshes") / tile_id / BUILDING_CATEGORY / f"{stem}.ply"
            vertices = np.concatenate(group.vertices, axis=0)
            faces = np.concatenate(group.faces, axis=0)
            _write_ply(scene_root / path, vertices, faces)
            write_footprints(scene_root / path, group.vertices, group.ring_lengths)
            if quality:
                verify_building_files(scene_root / path, vertices, faces, group.vertices, group.ring_lengths)
                quality.summary["checked_meshes"] += 1
            vertex_count += len(vertices)
            triangle_count += len(faces)
            mesh_records.append({
                "shape_id": f"obj_{stem}",
                "material_id": BUILDING_MATERIAL,
                "mesh_relpath": path.as_posix(),
            })
        ground_mesh_path = Path("meshes") / tile_id / GROUND_CATEGORY / f"{tile_id}_ground.ply"
        if grid:
            xy, coverage_geometry = grid.tile(tile.col, tile.row)
        else:
            coverage_geometry = {
                "wgs84_corners": _tile_corners(tile.col, tile.row, tile_size, frame),
                "local_bounds": [(tile.col - 0.5) * tile_size, (tile.row - 0.5) * tile_size,
                                 (tile.col + 0.5) * tile_size, (tile.row + 0.5) * tile_size],
            }
        if options.include_ground:
            ground_vertices, ground_faces = _ground_mesh(xy) if grid else _ground_vertices(
                tile.col, tile.row, tile_size, options.ground_cell_size_m
            )
            _write_ply(scene_root / ground_mesh_path, ground_vertices, ground_faces)
            mesh_records.append(
                {
                    "shape_id": f"obj_{tile_id}_ground",
                    "material_id": GROUND_MATERIAL,
                    "mesh_relpath": ground_mesh_path.as_posix(),
                }
            )
        _write_xml(_tile_xml_tree(common_root, tile_id, mesh_records), scene_root / TILE_SCENE_RELATIVE_DIR / f"{tile_id}.xml")
        coverage_tiles.append(
            {
                "id": tile_id,
                "display_id": display_id,
                **coverage_geometry,
                "building_count": tile.building_count,
                "mesh_count": len(mesh_records),
            }
        )
    by_tile = {item["id"]: item for item in coverage_tiles}
    for members in shared_buildings.values():
        for tile_id in members[1:]:
            by_tile[tile_id]["mesh_count"] += 1

    # At an even grid's centre seam choose the north-east tile, which also
    # contains the default devices for normal-sized areas.
    target = (grid.cols // 2, grid.rows // 2) if grid else (0, 0)
    nearest = min(tiles, key=lambda key: (math.dist(key, target), key))
    default_tile_id, _ = _tile_id(nearest[0] - min_col, nearest[1] - min_row, tile_prefix)
    defaults = tuple(by_tile) if options.select_all_tiles else (default_tile_id,)
    generation_id = uuid4().hex
    coverage = {
        "schema_version": COVERAGE_SCHEMA_VERSION,
        "scene_id": options.scene_id,
        "generation_id": generation_id,
        "label": options.scene_label,
        "source_crs": "EPSG:3857",
        "tile_size_m": tile_size,
        "tile_count": len(coverage_tiles),
        "tiles": coverage_tiles,
    }
    _write_json(scene_root / "coverage.json", coverage)

    all_corners = [corner for tile in coverage_tiles for corner in tile["wgs84_corners"]]
    west = min(corner[0] for corner in all_corners)
    east = max(corner[0] for corner in all_corners)
    south = min(corner[1] for corner in all_corners)
    north = max(corner[1] for corner in all_corners)

    metadata = {
        "schema_version": METADATA_SCHEMA_VERSION,
        "scene_id": options.scene_id,
        "generation_id": generation_id,
        "label": options.scene_label,
        "source": str(input_path),
        "source_format": "geojson",
        "source_crs": "EPSG:3857",
        "tile_size_m": tile_size,
        "tile_count": len(coverage_tiles),
        "building_count": building_count,
        "skipped_feature_count": skipped_count,
        "repaired_feature_count": repaired_count,
        "origin_world_mercator": [origin_x, origin_y],
        "origin_wgs84": [float(options.center_lon), float(options.center_lat)],
        "coordinate_system": "WGS84_ENU",
        "building_index": "footprint_npz_v2",
        "shared_buildings": shared_buildings,
        "provider": "globalbuildingatlas" if options.gba else "geojson",
        "capabilities": {"incremental_download": False, "basemap_underlay": True},
        "default_tile_ids": list(defaults),
        "default_tx_position": [72.0, 37.0, 40.0],
        "default_rx_position": [90.0, 52.0, 1.5],
        "bounds_wgs84": {
            "west": west,
            "east": east,
            "south": south,
            "north": north,
        },
        "center_wgs84": [float(options.center_lon), float(options.center_lat)],
        "nominatim_countrycodes": options.country_codes,
        "search_place_label": options.place_label or options.scene_label,
        "fallback_image": None,
        "basemap_underlay": True,
        "coverage_url": "/api/scene/coverage",
    }
    if options.gba:
        source = ("GlobalBuildingAtlas via Taylor Geospatial / Source Cooperative"
                  if options.gba.get("access") == "on_demand" else "GlobalBuildingAtlas official dataset")
        metadata.update(source=source, source_geojson=str(input_path), gba=options.gba,
                        lod1_quality=quality.summary)
        _write_json(scene_root / "lod1_quality.json", dict(
            generation_id=generation_id, summary=quality.summary, changes=quality.changes,
            overlap_examples=quality.examples, height_examples=quality.height_examples,
        ))
    _write_json(scene_root / "scene_metadata.json", metadata)

    _report(progress_cb, 1.0, "Scene generation complete")
    return GeoJsonBuildResult(
        scene_root=scene_root,
        scene_id=options.scene_id,
        tile_count=len(coverage_tiles),
        building_count=building_count,
        default_tile_ids=defaults,
        vertex_count=vertex_count,
        triangle_count=triangle_count,
        skipped_count=skipped_count,
    )
