"""Partition the requested WGS84 rectangle independently of building density."""

from bisect import bisect_left, bisect_right
import math

import numpy as np

from backend.scene.gba_source import GbaSelection
from backend.scene.geodesy import LocalFrame, wgs84_to_web_mercator


def _divisions(span: float, target: float) -> int:
    # A geodetic box around a 1 km half-width can be a few cm wider than
    # 2 km. Absorb sub-percent projection differences in the cell spacing.
    return max(1, math.ceil(span / (target * 1.001)))


class SelectionGrid:
    def __init__(self, bounds, frame: LocalFrame, tile_size, cell_size, max_cells):
        area = GbaSelection.from_bbox(*bounds)
        if area.east - area.west >= 180:
            raise ValueError("Choose a local area for a flat scene")
        self.frame = frame
        lon, lat = area.center
        width = math.dist(frame.project(area.west, lat), frame.project(area.east, lat))
        height = math.dist(frame.project(lon, area.south), frame.project(lon, area.north))
        if min(width, height) < 0.01:
            raise ValueError("Selection is too narrow for a ground grid")
        self.cols = _divisions(width, tile_size)
        self.rows = _divisions(height, tile_size)
        self.nx = _divisions(width / self.cols, cell_size) if cell_size else 1
        self.ny = _divisions(height / self.rows, cell_size) if cell_size else 1
        if self.cols * self.rows > 4096 or self.cols * self.rows * self.nx * self.ny > max_cells:
            raise ValueError("Ground grid too large. Increase the cell or tile size or reduce the selection")

        self.lons = np.linspace(area.west, area.east, self.cols + 1).tolist()
        self.lats = np.linspace(area.south, area.north, self.rows + 1).tolist()
        self.xs = [wgs84_to_web_mercator(x, lat)[0] for x in self.lons]
        self.ys = [wgs84_to_web_mercator(lon, y)[1] for y in self.lats]
        # A compact grid for the basemap UVs keeps high-latitude tiles aligned.
        self.map_nx = min(self.nx, math.ceil(width / self.cols / 250))
        self.map_ny = min(self.ny, math.ceil(height / self.rows / 250))

    def cells(self, rings):
        """Test in source coordinates. Tile ownership never cuts the solid."""
        xs, ys = zip(*rings[0])
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        left = max(0, bisect_right(self.xs, x0) - 1)
        right = min(self.cols, bisect_left(self.xs, x1))
        bottom = max(0, bisect_right(self.ys, y0) - 1)
        top = min(self.rows, bisect_left(self.ys, y1))
        if left >= right or bottom >= top:
            return ()
        if (left + 1 == right and bottom + 1 == top
                and self.xs[left] <= x0 and x1 <= self.xs[right]
                and self.ys[bottom] <= y0 and y1 <= self.ys[top]):
            return ((left, bottom),)
        from shapely.geometry import Polygon, box

        footprint = Polygon(rings[0], rings[1:])
        return tuple(
            (i, j) for i in range(left, right) for j in range(bottom, top)
            if footprint.relate_pattern(box(self.xs[i], self.ys[j], self.xs[i+1], self.ys[j+1]), "T********")
        )

    def _project(self, i, j, nx, ny):
        # Adjacent tiles use the same endpoints and sample counts, including
        # the boundary of completely empty tiles.
        lons = np.linspace(self.lons[i], self.lons[i+1], nx + 1)
        lats = np.linspace(self.lats[j], self.lats[j+1], ny + 1)
        return np.fromiter(
            (self.frame.project(x, y) for y in lats for x in lons),
            dtype=(np.float32, 2), count=(nx + 1) * (ny + 1),
        ).reshape(ny + 1, nx + 1, 2)

    def tile(self, i, j):
        w, e = self.lons[i:i+2]
        s, n = self.lats[j:j+2]
        xy = self._project(i, j, self.nx, self.ny)
        points = xy.reshape(-1, 2)
        return xy, {
            "wgs84_corners": [[w, n], [e, n], [e, s], [w, s]],
            "local_bounds": [*points.min(axis=0).tolist(), *points.max(axis=0).tolist()],
            "local_grid": self._project(i, j, self.map_nx, self.map_ny).tolist(),
        }
