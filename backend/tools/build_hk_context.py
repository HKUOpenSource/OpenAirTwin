"""Build an optional, display-only Hong Kong backdrop from OpenFreeMap and Terrain Tiles."""

from __future__ import annotations

import base64
import json
from io import BytesIO
from pathlib import Path
from urllib.request import Request, urlopen
from uuid import uuid4

import mapbox_vector_tile
import numpy as np
from PIL import Image, ImageDraw
from pyproj import Transformer
from scipy.ndimage import gaussian_filter, map_coordinates

from backend import config
from backend.scene.incremental_tiles import _tile_bounds
from backend.scene.tile_bundles import _read_source_mesh, _read_source_ply_header
from backend.scene.xml_catalog import load_scene_manifest

# A 10 km backdrop. All positions in the output are local metres.
RADIUS = 5000
GRID = 400
PIXELS = 3072
WORLD = 20037508.342789244
TO_WEB = Transformer.from_crs(2326, 3857, always_xy=True)
TO_HK = Transformer.from_crs(3857, 2326, always_xy=True)


def _read(url, path):
    if not path.is_file():
        request = Request(url, headers={"User-Agent": "OpenAirTwin/1.2 HK context builder"})
        with urlopen(request, timeout=45) as response:
            data = response.read()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
    return path.read_bytes()


def _tiles(origin, zoom):
    size = 2 * WORLD / (2 ** zoom)
    x, y = TO_WEB.transform(*origin)
    col, row = int((x + WORLD) / size), int((WORLD - y) / size)
    radius = 1 if zoom == 12 else 3
    for i in range(col - radius, col + radius + 1):
        for j in range(row - radius, row + radius + 1):
            yield i, j, size


def relief(origin, cache):
    axis = np.linspace(-RADIUS, RADIUS, GRID + 1)
    x, y = np.meshgrid(axis, -axis)
    mx, my = TO_WEB.transform(x + origin[0], y + origin[1])
    height = np.zeros_like(mx)
    for col, row, size in _tiles(origin, 12):
        u = (mx + WORLD) / size - col
        v = (WORLD - my) / size - row
        mask = (u >= 0) & (u < 1) & (v >= 0) & (v < 1)
        if not mask.any():
            continue
        url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/12/{col}/{row}.png"
        data = _read(url, cache / f"dem-{col}-{row}.png")
        rgb = np.asarray(Image.open(BytesIO(data)), dtype=float)
        dem = rgb[:, :, 0] * 256 + rgb[:, :, 1] + rgb[:, :, 2] / 256 - 32768
        height[mask] = map_coordinates(dem, [v[mask]*256 - 0.5, u[mask]*256 - 0.5], order=1, mode="nearest")
    return gaussian_filter(height, sigma=1.25)


def vectors(origin, cache):
    meta = json.loads(_read("https://tiles.openfreemap.org/planet", cache / "planet.json"))
    template = meta["tiles"][0]
    if not template.startswith("https://tiles.openfreemap.org/planet/"):
        raise ValueError("Unexpected OpenFreeMap tile host")
    total = 0
    for col, row, size in _tiles(origin, 14):
        url = template.format(z=14, x=col, y=row)
        data = _read(url, cache / f"map-{col}-{row}.pbf")
        total += len(data)
        if total > 50_000_000:
            raise ValueError("Offline area is too large")
        layers = mapbox_vector_tile.decode(data, default_options={"y_coord_down": True})
        for name in ("landcover", "landuse", "water", "transportation", "building"):
            if name not in layers:
                continue
            layer = layers[name]
            extent = layer["extent"]
            for feature in layer["features"]:
                props, geom = feature["properties"], feature["geometry"]
                kind = geom["type"].removeprefix("Multi")
                if kind not in ("Polygon", "LineString"):
                    continue
                parts = geom["coordinates"]
                for part in (parts if geom["type"].startswith("Multi") else [parts]):
                    points = np.asarray(part[0] if kind == "Polygon" else part)
                    if len(points) < 2:
                        continue
                    if name == "building" and not np.all((points.mean(0) >= 0) & (points.mean(0) < extent)):
                        continue
                    x, y = TO_HK.transform((col + points[:, 0]/extent)*size - WORLD,
                                           WORLD - (row + points[:, 1]/extent)*size)
                    xy = np.column_stack((x, y)) - origin
                    if (xy.max(0) < -RADIUS).any() or (xy.min(0) > RADIUS).any():
                        continue
                    yield name, kind, props, xy


def build_context(origin, cache):
    from shapely.geometry import MultiPoint

    height = relief(origin, cache)
    base = Image.new("RGB", (PIXELS, PIXELS), "#b6b1a9")
    draw = ImageDraw.Draw(base)
    blocks = []
    roads = []
    water = []
    for name, kind, props, xy in vectors(origin, cache):
        cls = props.get("class")
        if name == "building":
            h = int(props.get("render_height", 0))
            if h < 9 or props.get("render_min_height", 0) > 0:
                continue
            rect = MultiPoint(xy).minimum_rotated_rectangle
            if rect.area < 55 or rect.area > 50000:
                continue
            pts = np.asarray(rect.exterior.coords)
            a, b = pts[1] - pts[0], pts[2] - pts[1]
            x, y = (pts[0] + pts[2]) / 2
            w, d = np.linalg.norm(a), np.linalg.norm(b)
            angle = np.degrees(np.arctan2(a[1], a[0]))
            blocks.append([round(x), round(y), round(w), round(d), h, round(angle)])
            continue
        uv = ((xy * [1, -1] + RADIUS) * (PIXELS / (2*RADIUS))).round().astype(int).ravel().tolist()
        if name == "transportation" and kind == "LineString":
            if props.get("brunnel") == "tunnel":
                continue
            if cls in ("motorway", "trunk", "primary", "secondary", "tertiary", "minor"):
                roads.append((uv, 4 if cls in ("motorway", "trunk", "primary") else 2))
        elif kind == "Polygon":
            if name == "water" and cls != "swimming_pool":
                water.append(uv)
            elif cls in ("wood", "forest", "grass", "park", "scrub", "nature_reserve"):
                draw.polygon(uv, "#6c8971")
            elif name == "landuse":
                draw.polygon(uv, "#c4c0b7")
    for uv in water:
        draw.polygon(uv, "#45889c")
    for uv, width in roads:
        draw.line(uv, "#858c91", width=width)

    # Suppress the contribution from tall buildings in the surface model.
    colors = np.array(base.resize((GRID + 1, GRID + 1), Image.Resampling.NEAREST), dtype=float)
    sea = colors[:, :, 2] > colors[:, :, 0] + 45
    urban = colors[:, :, 0] > 125
    height = np.where(urban, np.maximum(3, height - 20), height)
    height[sea] = 0
    height = gaussian_filter(height, 0.8).clip(0, 900).round().astype(int)
    stream = BytesIO()
    base.save(stream, "JPEG", quality=87)
    return dict(radius=RADIUS, grid=GRID, heights=height.ravel().tolist(), buildings=blocks,
                surface=base64.b64encode(stream.getvalue()).decode("ascii"),
                source="OpenFreeMap © OpenMapTiles, data © OpenStreetMap contributors (ODbL). Terrain Tiles © Mapzen.")


def align_ground(data, bundles):
    """Feather the background DEM into the local terrain at survey edges."""
    from scipy.spatial import cKDTree

    step = 2 * RADIUS / GRID
    heights = np.asarray(data["heights"], dtype=float).reshape(GRID + 1, GRID + 1)
    heights[heights == 0] = 1.3
    weight = np.zeros_like(heights)
    adjusted = heights.copy()
    for bundle in bundles:
        if bundle.category != "TERRAIN_TB":
            continue
        for relpath in bundle.source_relative_paths:
            path = config.SCENE_ROOT / relpath
            vertices, _ = _read_source_mesh(path, _read_source_ply_header(path))
            xy = vertices[:, :2]
            low, high = xy.min(axis=0), xy.max(axis=0)
            edge = vertices[np.minimum(xy - low, high - xy).min(axis=1) < 0.1]
            if not edge.size:
                continue
            # Use the closest surveyed edge, also for single-tile selections.
            rows, cols = np.indices(heights.shape)
            points = np.stack((cols * step - RADIUS, RADIUS - rows * step), axis=2)
            distance, nearest = cKDTree(edge[:, :2]).query(points)
            blend = (1 - np.maximum(0, distance - 1) / 85).clip(0, 1)**2
            mask = blend > weight
            weight[mask] = blend[mask]
            adjusted[mask] = edge[nearest[mask], 2]
    data["heights"] = (heights * (1-weight) + adjusted * weight).round(2).ravel().tolist()


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=config.GENERATED_ROOT / "hk_context")
    args = parser.parse_args()
    manifest = load_scene_manifest(config.SCENE_ROOT)
    bounds = {tile: _tile_bounds(tile) for tile in manifest.tiles}
    if not bounds or not all(bounds.values()) or manifest.metadata.get("source_format"):
        parser.error("Select a native Open3Dhk scene")
    origin_file = config.INCREMENTAL_TILE_STAGE_ROOT / "origin.json"
    if origin_file.is_file():
        origin = np.asarray(json.loads(origin_file.read_text())["origin_world_z_up"][:2])
    else:
        origin = np.array([(min(r[a] for r in bounds.values()) + max(r[b] for r in bounds.values())) / 2
                           for a, b in (("west", "east"), ("south", "north"))])
    data = build_context(origin, args.cache)
    align_ground(data, manifest.bundles)
    data["bounds"] = {name: [r["west"] - origin[0], r["south"] - origin[1],
                             r["east"] - origin[0], r["north"] - origin[1]] for name, r in bounds.items()}
    output = config.SCENE_ROOT / "cache/open3dhk/context.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(f".{uuid4().hex}.tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf8")
    tmp.replace(output)
    print(f"{len(data['buildings'])} background blocks, {output.stat().st_size} bytes")


if __name__ == "__main__":
    main()
