"""Scene-local footprint grouping and exact outdoor receiver selection."""

import math
from pathlib import Path

import numpy as np


def _clip(points, axis, limit, sign):
    """Half-plane clipping for membership only. Never cut the exported solid."""
    result = []
    if not points:
        return result
    prev = points[-1]
    for current in points:
        a = (prev[axis] - limit) * sign
        b = (current[axis] - limit) * sign
        if (a < 0) != (b < 0):
            t = a / (a - b)
            result.append(tuple(x + t * (y - x) for x, y in zip(prev, current)))
        if b >= 0:
            result.append(current)
        prev = current
    return result


def intersecting_cells(ring, size):
    xs, ys = zip(*ring)
    cols = range(math.floor(min(xs) / size + 0.5), math.ceil(max(xs) / size + 0.5))
    rows = range(math.floor(min(ys) / size + 0.5), math.ceil(max(ys) / size + 0.5))
    if len(cols) * len(rows) > 4096:
        raise ValueError("One footprint spans too many tiles. Verify the source coordinates")
    if len(cols) == len(rows) == 1:
        return ((cols[0], rows[0]),)
    cells = []
    for col in cols:
        strip = _clip(ring, 0, (col - 0.5) * size, 1)
        strip = _clip(strip, 0, (col + 0.5) * size, -1)
        for row in rows:
            piece = _clip(strip, 1, (row - 0.5) * size, 1)
            piece = _clip(piece, 1, (row + 0.5) * size, -1)
            if len(piece) >= 3 and abs(sum(a[0]*b[1] - a[1]*b[0] for a, b in zip(piece, piece[1:] + piece[:1]))) > 1e-9:
                cells.append((col, row))
    return tuple(cells)


def write_footprints(path: Path, prisms):
    # Each prism stores its base first, in exterior ring order.
    rings = [v[:len(v)//2, :2] for v in prisms]
    offsets = np.cumsum([0] + [len(ring) for ring in rings])
    points = np.concatenate(rings)
    boxes = np.column_stack((np.minimum.reduceat(points, offsets[:-1], axis=0),
                             np.maximum.reduceat(points, offsets[:-1], axis=0)))
    np.savez(path.with_suffix(".npz"), points=points, offsets=offsets, boxes=boxes)


def _inside(points, ring):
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
    return inside | boundary


def filter_footprints(paths, points, roi_min, roi_max):
    keep = np.ones(len(points), dtype=bool)
    count = 0
    order = np.argsort(points[:, 0])
    xs = points[order, 0]
    for path in paths:
        with np.load(path.with_suffix(".npz"), allow_pickle=False) as data:
            boxes, offsets, rings = data["boxes"], data["offsets"], data["points"]
        overlap = ((boxes[:, :2] <= roi_max) & (boxes[:, 2:] >= roi_min)).all(axis=1)
        for i in np.flatnonzero(overlap):
            count += 1
            west, south, east, north = boxes[i]
            candidates = order[xs.searchsorted(west):xs.searchsorted(east, side="right")]
            y = points[candidates, 1]
            ids = candidates[(y >= south) & (y <= north)]
            if ids.size:
                keep[ids] &= ~_inside(points[ids], rings[offsets[i]:offsets[i+1]].astype(np.float64))
    return keep, count
