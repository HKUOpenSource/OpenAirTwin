from __future__ import annotations

from dataclasses import dataclass
import copy
import hashlib
from itertools import groupby
import os
from pathlib import Path, PurePosixPath
import xml.etree.ElementTree as ET
from uuid import uuid4
from defusedxml.ElementTree import parse as _safe_parse

from backend.scene.scene_catalog import load_scene_metadata


COMMON_SCENE_RELATIVE_PATH = Path("common") / "scene_common.xml"
TILE_SCENE_RELATIVE_DIR = Path("tiles")
DEFAULT_SCENE_VERSION = "3.0.0"
MERGE_BATCH_SIZE = 32
DEFAULT_MATERIAL_TYPES = {
    "itu_concrete": "concrete",
    "itu_medium_dry_ground": "medium_dry_ground",
    "itu_wood": "wood",
    "itu_wet_ground": "wet_ground",
}


@dataclass(frozen=True)
class TileSceneXmlResult:
    path: Path
    tile_ids: tuple[str, ...]
    shape_count: int


@dataclass(frozen=True)
class TileSceneXmlSource:
    scene_tag: str
    scene_attrib: dict[str, str]
    common_children: list[ET.Element]
    shape_by_tile: dict[str, list[ET.Element]]
    source_mode: str

    @property
    def available_tile_ids(self) -> frozenset[str]:
        return frozenset(self.shape_by_tile)


def _plain_ply_material(shape: ET.Element) -> str | None:
    if shape.get("type") != "ply" or set(shape.attrib) != {"type", "id"} or len(shape) != 3:
        return None
    filename, normals, material = shape
    if (
        filename.tag != "string" or filename.get("name") != "filename"
        or normals.tag != "boolean" or normals.attrib != {"name": "face_normals", "value": "true"}
        or material.tag != "ref" or material.get("name") != "bsdf"
    ):
        return None
    return material.get("id")


def _append_shapes(root: ET.Element, shapes: list[ET.Element]) -> None:
    # Sionna wraps the selection in a Mitsuba merge. Merging thousands of
    # meshes one by one repeatedly copies the growing vertex/index buffers.
    # Keep XML order and the outer merge, batching only simple, like inputs.
    for material, run in groupby(shapes, key=_plain_ply_material):
        group = list(run)
        if not material or len(group) < 2 * MERGE_BATCH_SIZE:
            root.extend(group)
            continue
        for start in range(0, len(group), MERGE_BATCH_SIZE):
            batch = group[start:start + MERGE_BATCH_SIZE]
            if len(batch) == 1:
                root.extend(batch)
            else:
                ET.SubElement(root, "shape", type="merge").extend(batch)


class TileSceneXmlBuilder:
    def __init__(self, scene_root: Path, output_root: Path) -> None:
        self.scene_root = Path(scene_root).resolve()
        self.output_root = Path(output_root).resolve()
        self._source = load_tile_scene_xml_source(self.scene_root)
        self._common_children = self._source.common_children
        self._shape_by_tile = self._source.shape_by_tile
        self.source_mode = self._source.source_mode
        self.available_tile_ids = self._source.available_tile_ids

    def normalize_tile_ids(self, value: object) -> tuple[str, ...]:
        if not isinstance(value, (list, tuple, set)):
            raise ValueError("tile_ids must be a list")
        tile_ids: list[str] = []
        for item in value:
            if not isinstance(item, str):
                raise ValueError("tile_ids entries must be strings")
            tile_id = item.strip()
            if not tile_id:
                raise ValueError("tile_ids entries must not be empty")
            if tile_id not in self.available_tile_ids:
                raise ValueError(f"Unknown tile id: {tile_id}")
            if tile_id not in tile_ids:
                tile_ids.append(tile_id)
        return tuple(sorted(tile_ids))

    def _selection(self, tile_ids):
        # Adjacent cells reference the same Element for each shared building group.
        return dict.fromkeys(shape for tile in tile_ids for shape in self._shape_by_tile[tile])

    def shape_count_for_tiles(self, tile_ids: tuple[str, ...] | list[str]) -> int:
        return len(self._selection(tile_ids))

    def mesh_signature(self, tile_ids: tuple[str, ...], max_bytes: int) -> tuple | None:
        """The builder owns the XML snapshot. Check mutable PLY files separately."""
        if max_bytes <= 0:
            return None
        stamps = []
        for shape in self._selection(tile_ids):
            if not _plain_ply_material(shape):
                return None
            path = shape[0].get("value", "").strip().replace("\\", "/")
            try:
                stat = os.stat(os.path.join(self.scene_root, path))
            except OSError:
                return None
            max_bytes -= stat.st_size
            if max_bytes < 0:
                return None
            stamps.append((stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
        return tuple(stamps)

    def write_selection(self, tile_ids: tuple[str, ...] | list[str]) -> TileSceneXmlResult:
        normalized_tile_ids = self.normalize_tile_ids(list(tile_ids))
        if not normalized_tile_ids:
            raise ValueError("tile_ids must contain at least one tile")

        selected_shapes = [copy.deepcopy(shape) for shape in self._selection(normalized_tile_ids)]
        if not selected_shapes:
            raise ValueError("Selected tiles contain no Sionna RT shapes")

        root = ET.Element(self._source.scene_tag, dict(self._source.scene_attrib))
        for child in self._common_children:
            root.append(copy.deepcopy(child))
        for shape in selected_shapes:
            self._rewrite_shape_filename(shape)
        _append_shapes(root, selected_shapes)

        key = hashlib.sha1(ET.tostring(root, encoding="utf-8")).hexdigest()[:16]
        output_path = self.output_root / f"selection_{key}.xml"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        tree = ET.ElementTree(root)
        ET.indent(tree, space="  ")
        temp_path = output_path.with_name(f"{output_path.name}.{uuid4().hex}.tmp")
        tree.write(temp_path, encoding="utf-8", xml_declaration=True)
        temp_path.replace(output_path)

        return TileSceneXmlResult(
            path=output_path,
            tile_ids=normalized_tile_ids,
            shape_count=len(selected_shapes),
        )

    def _rewrite_shape_filename(self, shape: ET.Element) -> None:
        filename_node = shape.find('string[@name="filename"]')
        if filename_node is None:
            return
        filename = filename_node.attrib.get("value", "")
        filename_node.set("value", str(resolve_scene_filename(self.scene_root, filename)))


def ensure_scene_layout(scene_root: Path) -> None:
    resolved_scene_root = Path(scene_root).resolve()
    common_xml = resolved_scene_root / COMMON_SCENE_RELATIVE_PATH
    tile_xml_dir = resolved_scene_root / TILE_SCENE_RELATIVE_DIR

    common_xml.parent.mkdir(parents=True, exist_ok=True)
    tile_xml_dir.mkdir(parents=True, exist_ok=True)
    (resolved_scene_root / "meshes").mkdir(parents=True, exist_ok=True)
    (resolved_scene_root / "cache").mkdir(parents=True, exist_ok=True)
    if not common_xml.exists():
        _write_xml(ET.ElementTree(default_common_scene_root()), common_xml)


def default_common_scene_root() -> ET.Element:
    root = ET.Element("scene", {"version": DEFAULT_SCENE_VERSION})
    ET.SubElement(root, "integrator", {"type": "path"})
    emitter = ET.SubElement(root, "emitter", {"type": "constant"})
    ET.SubElement(emitter, "rgb", {"name": "radiance", "value": "0.7 0.7 0.7"})
    for material_id, material_type in DEFAULT_MATERIAL_TYPES.items():
        bsdf = ET.SubElement(root, "bsdf", {"type": "itu-radio-material", "id": material_id})
        ET.SubElement(bsdf, "string", {"name": "type", "value": material_type})
    return root


def load_tile_scene_xml_source(scene_root: Path) -> TileSceneXmlSource:
    resolved_scene_root = Path(scene_root).resolve()
    ensure_scene_layout(resolved_scene_root)
    common_xml = resolved_scene_root / COMMON_SCENE_RELATIVE_PATH
    tile_xml_dir = resolved_scene_root / TILE_SCENE_RELATIVE_DIR
    tile_xml_paths = sorted(tile_xml_dir.glob("*.xml")) if tile_xml_dir.is_dir() else []

    return _load_per_tile_scene_source(resolved_scene_root, common_xml, tile_xml_paths)


def per_tile_scene_xml_available(scene_root: Path) -> bool:
    resolved_scene_root = Path(scene_root).resolve()
    common_xml = resolved_scene_root / COMMON_SCENE_RELATIVE_PATH
    tile_xml_dir = resolved_scene_root / TILE_SCENE_RELATIVE_DIR
    return common_xml.exists() and tile_xml_dir.is_dir()


def scene_relative_mesh_path(scene_root: Path, filename: str) -> str:
    normalized_filename = filename.strip().replace("\\", "/")
    if not normalized_filename:
        return ""

    path = Path(normalized_filename)
    if path.is_absolute():
        try:
            return path.resolve().relative_to(Path(scene_root).resolve()).as_posix()
        except ValueError:
            return PurePosixPath(normalized_filename).as_posix()
    return PurePosixPath(normalized_filename).as_posix()


def resolve_scene_filename(scene_root: Path, filename: str) -> Path:
    normalized_filename = filename.strip().replace("\\", "/")
    path = Path(normalized_filename)
    if path.is_absolute():
        return path.resolve()
    return (Path(scene_root).resolve() / normalized_filename).resolve()


def tile_id_for_mesh_path(scene_root: Path, filename: str) -> str | None:
    try:
        relative_path = resolve_scene_filename(scene_root, filename).relative_to(Path(scene_root).resolve()).as_posix()
    except ValueError:
        return None
    parts = PurePosixPath(relative_path).parts
    if len(parts) < 4 or parts[0] != "meshes":
        return None
    return parts[1]


def _load_per_tile_scene_source(
    scene_root: Path,
    common_xml: Path,
    tile_xml_paths: list[Path],
) -> TileSceneXmlSource:
    common_root = _safe_parse(common_xml).getroot()
    common_children = [
        copy.deepcopy(child)
        for child in list(common_root)
        if child.tag != "shape"
    ]
    shape_by_tile: dict[str, list[ET.Element]] = {}

    for tile_xml_path in tile_xml_paths:
        tile_id = tile_xml_path.stem
        tile_root = _safe_parse(tile_xml_path).getroot()
        shapes: list[ET.Element] = []
        for shape in tile_root.findall("shape"):
            filename_node = shape.find('string[@name="filename"]')
            if filename_node is None:
                continue
            shape_tile_id = tile_id_for_mesh_path(scene_root, filename_node.attrib.get("value", ""))
            if shape_tile_id is None:
                raise ValueError(f"Tile XML {tile_xml_path} contains a mesh filename outside the scene mesh tree")
            if shape_tile_id != tile_id:
                raise ValueError(
                    f"Tile XML {tile_xml_path} contains shape for tile {shape_tile_id}; expected {tile_id}"
                )
            shapes.append(copy.deepcopy(shape))
        if shapes:
            shape_by_tile[tile_id] = shapes

    shared = load_scene_metadata(scene_root).get("shared_buildings", {})
    if shared:
        known_tiles = {path.stem for path in tile_xml_paths}
        owners = {shape.get("id"): (tile, shape)
                  for tile, shapes in shape_by_tile.items() for shape in shapes}
        for shape_id, members in shared.items():
            if (shape_id not in owners or not members or members[0] != owners[shape_id][0]
                    or not set(members) <= known_tiles or len(set(members)) != len(members)):
                raise ValueError(f"Invalid shared mesh membership: {shape_id}")
            for tile_id in members[1:]:
                shape_by_tile.setdefault(tile_id, []).append(owners[shape_id][1])

    return TileSceneXmlSource(
        scene_tag=common_root.tag,
        scene_attrib=dict(common_root.attrib),
        common_children=common_children,
        shape_by_tile=shape_by_tile,
        source_mode="per_tile",
    )


def _write_xml(tree: ET.ElementTree, path: Path) -> None:
    ET.indent(tree, space="  ")
    temp_path = path.with_name(f"{path.name}.{uuid4().hex}.tmp")
    tree.write(temp_path, encoding="utf-8", xml_declaration=True)
    temp_path.replace(path)
