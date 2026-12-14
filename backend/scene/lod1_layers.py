"""Construct one exterior shell for a connected set of overlapping LoD1 prisms.

All floors start at local z = 0. The top of the occupied volume is therefore
the highest source roof at each point, including around courtyard openings.
"""

from collections import defaultdict
from dataclasses import dataclass
import math

import numpy as np
import shapely

from backend.scene.lod1_overlap import compatible


MAX_MEMBERS = 32
MAX_VERTICES = 4096
MAX_SHIFT_M = 0.002
MAX_DIFFERENCE = 0.0001
SLIVER = math.sin(math.radians(5))


class KeepOriginal(ValueError):
    """The original component should stay in the scene for review."""


@dataclass
class Shell:
    footprint: shapely.Polygon
    lengths: list[int]
    vertices: np.ndarray
    faces: np.ndarray
    levels: list[float]
    volume: float
    wall_area: float
    hidden_roof_m2: float


def components(pairs):
    """Resolve every positive-area connected component as a unit."""
    edges = defaultdict(list)
    for pair in pairs:
        i, j, _ = pair
        edges[i].append(pair)
        edges[j].append(pair)
    seen = set()
    for start in edges:
        if start in seen:
            continue
        stack, nodes, group = [start], [], []
        while stack:
            index = stack.pop()
            if index in seen:
                continue
            seen.add(index)
            nodes.append(index)
            for pair in edges[index]:
                i, j, _ = pair
                if i == index:
                    group.append(pair)
                stack.append(j if i == index else i)
        yield sorted(nodes), group


def _check_profile(expected, actual):
    def topology(shape):
        return sorted(len(p.interiors) for p in shapely.get_parts(shape))

    if (not actual.is_valid or actual.is_empty or not actual.boundary.is_simple
            or topology(expected) != topology(actual)):
        raise KeepOriginal("topology")
    if (expected.is_empty
            or expected.symmetric_difference(actual).area > expected.area * MAX_DIFFERENCE
            or not expected.boundary.buffer(MAX_SHIFT_M).covers(actual.boundary)
            or not actual.boundary.buffer(MAX_SHIFT_M).covers(expected.boundary)):
        raise KeepOriginal("precision")


def minimum_angle_sine(triangles):
    """Sine of the smallest angle for each triangle (all coordinates in metres)."""
    sides = np.linalg.norm(triangles - np.roll(triangles, 1, axis=1), axis=2)
    sides.sort(axis=1)
    u = triangles[:, 1] - triangles[:, 0]
    v = triangles[:, 2] - triangles[:, 0]
    return abs(u[:, 0]*v[:, 1] - u[:, 1]*v[:, 0]) / (sides[:, 1]*sides[:, 2])


def _balance(patches):
    """Bisect long roof constraints near short edges. Split both sides of a seam."""
    for _ in range(6):
        split = {}
        for patch in patches:
            faces = shapely.get_coordinates(shapely.constrained_delaunay_triangles(patch))
            triangles = faces.reshape(-1, 4, 2)[:, :3]
            thin = minimum_angle_sine(triangles) < SLIVER
            if not thin.any():
                continue
            constraints = set()
            for ring in (patch.exterior, *patch.interiors):
                points = list(ring.coords)
                constraints.update(tuple(sorted(edge)) for edge in zip(points, points[1:]))
            for triangle in triangles[thin]:
                edges = [tuple(sorted((tuple(triangle[i-1]), tuple(triangle[i])))) for i in range(3)]
                longest = max(math.dist(*edge) for edge in edges)
                for edge in edges:
                    if edge in constraints and math.dist(*edge) >= max(0.10, longest * 0.6):
                        split[edge] = tuple(np.mean(edge, axis=0).astype(np.float32))
        if not split or shapely.get_num_coordinates(patches).sum() + 2 * len(split) > MAX_VERTICES:
            break

        def densify(ring):
            points = list(ring.coords)
            result = []
            for a, b in zip(points, points[1:]):
                result.append(a)
                key = tuple(sorted((a, b)))
                if key in split:
                    result.append(split[key])
            return result

        patches = np.array([shapely.Polygon(densify(p.exterior), [densify(r) for r in p.interiors])
                            for p in patches])
        if not shapely.is_valid(patches).all():
            raise KeepOriginal("precision")
    return patches


def _terraces(shapes, heights, balance):
    # Node the linework once. Independent differences can leave T-junctions
    # when a third facade ends in the middle of a shared roof edge.
    network = shapely.union_all(shapely.boundary(shapes))
    if shapely.get_num_coordinates(network) > MAX_VERTICES * 4:
        raise KeepOriginal("complexity")
    cells = shapely.get_parts(shapely.polygonize([network]))
    buckets = defaultdict(list)
    for face in cells:
        above = heights[shapely.contains(shapes, face.representative_point())]
        if len(above):
            buckets[float(above.max())].append(face)

    roofs, levels = [], sorted(buckets, reverse=True)
    if len(levels) < 2:
        raise KeepOriginal("single_level")
    for height in levels:
        patch = shapely.coverage_union_all(buckets[height])
        for part in shapely.get_parts(patch):
            roofs.append((height, part))
    # Quantise the entire coverage together, before any triangles are emitted.
    patches = shapely.coverage_simplify([p for _, p in roofs], 0)
    if balance:
        patches = _balance(patches)
    patches = shapely.transform(patches, lambda xy: xy.astype(np.float32).astype(np.float64))
    if (not shapely.is_valid(patches).all() or not shapely.coverage_is_valid(patches)
            or np.any(shapely.area(patches) < 0.01)):
        raise KeepOriginal("precision")
    z = np.array([h for h, _ in roofs])
    volume = wall_area = 0.0
    for level, below in zip(levels, levels[1:] + [0.0]):
        expected = shapely.union_all(shapes[heights >= level])
        actual = shapely.coverage_union_all(patches[z >= level])
        _check_profile(expected, actual)
        volume += expected.area * (level - below)
        wall_area += expected.length * (level - below)
    if actual.geom_type != "Polygon":
        raise KeepOriginal("topology")
    return list(zip(z, shapely.orient_polygons(patches), strict=True)), actual, levels, volume, wall_area


def _mesh(roofs, footprint):
    indices, triangles = {}, []

    def vertex(point, z):
        key = (*point, z)
        return indices.setdefault(key, len(indices))

    # Write only the footprint rings first. The receiver index must not
    # include interior roof seams or vertices on the upper storeys.
    lengths = []
    for ring in (footprint.exterior, *footprint.interiors):
        lengths.append(len(ring.coords) - 1)
        for point in list(ring.coords)[:-1]:
            vertex(point, 0)
    if sum(lengths) != len(indices):
        raise KeepOriginal("topology")

    walls = {}
    elevations = defaultdict(lambda: {0.0})
    for height, patch in roofs:
        for ring in (patch.exterior, *patch.interiors):
            points = list(ring.coords)
            for a, b in zip(points, points[1:]):
                if a == b or (a, b) in walls:
                    raise KeepOriginal("topology")
                walls[a, b] = height
                elevations[a].add(height)
        for triangle in shapely.get_parts(shapely.constrained_delaunay_triangles(patch)):
            points = list(triangle.exterior.coords)[:-1]
            if not triangle.exterior.is_ccw:
                points.reverse()
            triangles.append([vertex(p, height) for p in points])
            triangles.append([vertex(p, 0) for p in reversed(points)])

    for (a, b), top in walls.items():
        bottom = walls.get((b, a), 0.0)
        if top <= bottom:
            continue
        # Walk both vertical edges upwards. Each incident wall must use
        # exactly the same subdivisions, even at a three-height junction.
        left, right = vertex(a, bottom), vertex(b, bottom)
        steps = [(z, side) for side, p in enumerate((a, b))
                 for z in elevations[p] if bottom < z <= top]
        # Advance b first on ties, just as _extrude_polygon does. Adjacent
        # solids traverse a party wall in opposite directions. Using the
        # same convention keeps GLB deduplication from deleting either side.
        for z, side in sorted(steps, key=lambda step: (step[0], -step[1])):
            upper = vertex(b if side else a, z)
            triangles.append((left, right, upper))
            if side:
                right = upper
            else:
                left = upper
    return np.asarray(list(indices), dtype=np.float32), np.asarray(triangles, dtype=np.uint32), lengths


def build_shell(members, *, balance=False):
    if any(b.cells != members[0].cells for b in members):
        raise KeepOriginal("tile_membership")
    if not all(compatible(members[0], b) for b in members):
        raise KeepOriginal("source")
    shapes = np.array([b.shape for b in members])
    if shapely.get_num_coordinates(shapes).sum() > MAX_VERTICES:
        raise KeepOriginal("complexity")
    for group in (shapes, np.array([b.source for b in members])):
        for shape in group:
            for ring in shape.interiors:
                if np.any(shapely.area(shapely.intersection(group, shapely.Polygon(ring))) > 0):
                    raise KeepOriginal("courtyard")
    heights = np.array([b.height for b in members], dtype=np.float32).astype(np.float64)
    roofs, footprint, levels, volume, wall_area = _terraces(shapes, heights, balance)
    vertices, faces, lengths = _mesh(roofs, footprint)
    hidden = math.fsum(shapely.area(shapes)) - shapely.union_all(shapes).area
    return Shell(footprint, lengths, vertices, faces, levels, volume, wall_area, hidden)
