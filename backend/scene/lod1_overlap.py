"""Topology tests for pairs of LoD1 prisms, in local metres at PLY precision."""

import math

import numpy as np
import shapely

SNAP_M = 0.05
MAX_CORNER_SPAN_M = 0.20
AREA_EPSILON = 1e-6


def compatible(a, b):
    """Each affected tile must load the pair together, with reliable heights."""
    return (a.cells == b.cells and a.height_kind == b.height_kind == "source"
            and not a.repaired and not b.repaired
            and a.shape.geom_type == b.shape.geom_type == "Polygon"
            and a.source.is_valid and b.source.is_valid)


def covers(outer, inner):
    # Both prisms start at zero. Test full polygons (including holes) twice:
    # ENU rounding can either conceal a protrusion or create a new one.
    return (outer.height >= inner.height and not inner.shape.interiors
            and outer.shape.covers(inner.shape)
            and outer.source.covers(inner.source))


def _rounded(shape):
    coords = np.asarray(shape.exterior.coords, dtype=np.float32)
    return shapely.remove_repeated_points(shapely.Polygon(coords))


def _edges(shape):
    ring = list(shape.exterior.coords)
    return {tuple(sorted(edge)) for edge in zip(ring, ring[1:])}


def shared_wall(low, high):
    """Return a length only for one seam with exactly matched mesh segments."""
    contact = low.intersection(high)
    if contact.geom_type not in ("LineString", "MultiLineString"):
        return 0
    if shapely.line_merge(contact).geom_type != "LineString":
        return 0
    edges = _edges(low) & _edges(high)
    if not edges or any(math.dist(*edge) < SNAP_M for edge in edges):
        return 0
    length = math.fsum(math.dist(*edge) for edge in edges)
    return length if math.isclose(length, contact.length, abs_tol=1e-9) else 0


def wall_candidates(low, high):
    """Cut back the lower solid and insert matching junctions on the higher one."""
    cut = low.difference(high)
    if cut.geom_type != "Polygon" or cut.is_empty or cut.interiors:
        return
    # Prefer existing corners. If a 5 cm snap changes too much, try only
    # inserting the exact cut endpoints into the opposite edge.
    for tolerance in (SNAP_M, 1e-8):
        trimmed = shapely.snap(cut, high, tolerance)
        if trimmed.geom_type != "Polygon" or trimmed.is_empty or trimmed.interiors:
            continue
        # Insert the shared vertices before casting both rings to float32.
        noded = shapely.snap(high, trimmed, 1e-8)
        if noded.geom_type != "Polygon" or noded.is_empty or noded.interiors:
            continue
        yield _rounded(trimmed), _rounded(noded)


def union_area(intersections):
    """Count the region shared by three or more buildings only once."""
    batch = []
    parts = []
    for shape in intersections:
        batch.append(shape)
        if len(batch) == 512:
            parts.append(shapely.union_all(batch))
            batch.clear()
    return float(shapely.union_all([*parts, *batch]).area)


def corner_candidates(low, high):
    """Collapse a tiny intrusion to a common vertex instead of cutting a notch."""
    intersection = low.intersection(high)
    if intersection.geom_type != "Polygon":
        return
    x0, y0, x1, y1 = intersection.bounds
    if math.hypot(x1 - x0, y1 - y0) > MAX_CORNER_SPAN_M:
        return
    for tip, wall in ((low, high), (high, low)):
        ring = list(tip.exterior.coords)[:-1]
        inside = [i for i, xy in enumerate(ring) if wall.contains(shapely.Point(xy))]
        if len(inside) != 1:
            continue
        index = inside[0]
        vertex = ring[index]
        nearest = min(wall.exterior.coords, key=lambda p: math.dist(p, vertex))
        if math.dist(nearest, vertex) <= SNAP_M:
            target = nearest
            opposite = wall
        else:
            line = shapely.shortest_line(shapely.Point(vertex), wall.exterior)
            if line.length > SNAP_M:
                continue
            target = line.coords[-1]
            opposite = shapely.snap(wall, shapely.Point(target), 1e-8)
        ring[index] = target
        changed = _rounded(shapely.Polygon(ring))
        other = _rounded(opposite)
        yield (changed, other) if tip is low else (other, changed)


def shared_corner(left, right):
    contact = left.intersection(right)
    return (contact.geom_type == "Point" and not contact.is_empty
            and contact.coords[0] in left.exterior.coords
            and contact.coords[0] in right.exterior.coords)
