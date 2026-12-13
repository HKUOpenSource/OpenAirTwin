"""Scene-local footprint grouping and exact outdoor receiver selection."""

import math
from pathlib import Path

import numpy as np


def intersecting_cells(ring, size, holes=()):
    xs, ys = zip(*ring)
    cols = range(math.floor(min(xs) / size + 0.5), math.ceil(max(xs) / size + 0.5))
    rows = range(math.floor(min(ys) / size + 0.5), math.ceil(max(ys) / size + 0.5))
    if len(cols) * len(rows) > 4096:
        raise ValueError("One footprint spans too many tiles. Verify the source coordinates")
    if len(cols) == len(rows) == 1:
        return ((cols[0], rows[0]),)
    from shapely.geometry import Polygon, box

    footprint = Polygon(ring, holes)
    return tuple(
        (col, row) for col in cols for row in rows
        if footprint.relate_pattern(box((col - 0.5) * size, (row - 0.5) * size,
                                        (col + 0.5) * size, (row + 0.5) * size), "T********")
    )


def write_footprints(path: Path, solids, ring_lengths):
    # v2: offsets delimit individual rings. Each polygon starts with its
    # exterior and owns all following holes up to the next polygon.
    # Layered solids have additional vertices on the floor and upper roofs.
    # Every mesh begins with the exterior and interior ground boundary rings.
    points = np.concatenate([v[:sum(rings), :2] for v, rings in zip(solids, ring_lengths, strict=True)])
    offsets = np.cumsum([0] + [n for lengths in ring_lengths for n in lengths])
    polygons = np.cumsum([0] + [len(lengths) for lengths in ring_lengths])
    starts = offsets[polygons[:-1]]
    boxes = np.column_stack((np.minimum.reduceat(points, starts, axis=0),
                             np.maximum.reduceat(points, starts, axis=0)))
    np.savez(path.with_suffix(".npz"), points=points, offsets=offsets, polygons=polygons, boxes=boxes)


def _inside(points, ring, *, include_boundary=True):
    """Even/odd polygon inclusion, excluding wall positions from outdoor grids."""
    x, y = points.astype(np.float64).T
    inside = np.zeros(len(x), dtype=bool)
    boundary = np.zeros_like(inside)
    x0, y0 = ring[-1]
    for x1, y1 in ring:
        cross = (x - x0) * (y1 - y0) - (y - y0) * (x1 - x0)
        boundary |= ((cross == 0) & (x >= min(x0, x1)) & (x <= max(x0, x1))
                     & (y >= min(y0, y1)) & (y <= max(y0, y1)))
        inside ^= ((y0 > y) != (y1 > y)) & ((cross < 0) == (y1 > y0))
        x0, y0 = x1, y1
    return (inside | boundary) if include_boundary else (inside & ~boundary)


def filter_footprints(paths, points, roi_min, roi_max):
    keep = np.ones(len(points), dtype=bool)
    count = 0
    order = np.argsort(points[:, 0])
    xs = points[order, 0]
    for path in paths:
        with np.load(path.with_suffix(".npz"), allow_pickle=False) as data:
            boxes, offsets, rings = data["boxes"], data["offsets"], data["points"]
            # v1 contains exactly one exterior ring for each box.
            polygons = data["polygons"] if "polygons" in data else np.arange(len(boxes) + 1)
        if (len(polygons) != len(boxes) + 1 or polygons[0] != 0 or polygons[-1] != len(offsets) - 1
                or offsets[0] != 0 or offsets[-1] != len(rings)
                or (np.diff(polygons) < 1).any() or (np.diff(offsets) < 3).any()):
            raise ValueError("Invalid building footprint index. Rebuild the scene.")
        overlap = ((boxes[:, :2] <= roi_max) & (boxes[:, 2:] >= roi_min)).all(axis=1)
        for i in np.flatnonzero(overlap):
            count += 1
            west, south, east, north = boxes[i]
            candidates = order[xs.searchsorted(west):xs.searchsorted(east, side="right")]
            y = points[candidates, 1]
            ids = candidates[(y >= south) & (y <= north)]
            if ids.size:
                start, stop = polygons[i:i+2]
                probes = points[ids]
                solid = _inside(probes, rings[offsets[start]:offsets[start+1]].astype(np.float64))
                for j in range(start + 1, stop):
                    hole = rings[offsets[j]:offsets[j+1]].astype(np.float64)
                    solid &= ~_inside(probes, hole, include_boundary=False)
                keep[ids] &= ~solid
    return keep, count


def verify_building_files(path: Path, vertices, faces, solids, ring_lengths):
    """Read back what the GLB loader and the outdoor receiver filter will use."""
    from backend.scene.tile_bundles import _read_source_mesh, _read_source_ply_header

    disk_vertices, disk_faces = _read_source_mesh(path, _read_source_ply_header(path))
    if not np.array_equal(vertices, disk_vertices) or not np.array_equal(faces, disk_faces):
        raise ValueError("Published building mesh differs from the validated surface")
    del disk_faces
    with np.load(path.with_suffix(".npz"), allow_pickle=False) as index:
        points, offsets = index["points"], index["offsets"]
        polys, boxes = index["polygons"], index["boxes"]
    counts = np.asarray([len(rings) for rings in ring_lengths])
    sizes = np.asarray([n for rings in ring_lengths for n in rings])
    if (not np.array_equal(polys, np.r_[0, counts.cumsum()])
            or not np.array_equal(offsets, np.r_[0, sizes.cumsum()])
            or points.shape != (sizes.sum(), 2)):
        raise ValueError("Invalid building footprint ring offsets")
    starts = offsets[polys[:-1]]
    expected = np.column_stack((np.minimum.reduceat(points, starts, axis=0),
                                np.maximum.reduceat(points, starts, axis=0)))
    if not np.array_equal(boxes, expected):
        raise ValueError("Invalid building footprint bounding boxes")
    base = 0
    for solid, start, end in zip(solids, starts, offsets[polys[1:]], strict=True):
        ground = disk_vertices[base:base + end - start]
        if np.any(ground[:, 2] != 0) or not np.array_equal(ground[:, :2], points[start:end]):
            raise ValueError("Building footprint index differs from the mesh ground rings")
        base += len(solid)
