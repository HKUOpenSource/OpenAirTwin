"""Opt-in one-process benchmark for the four Open3Dhk sample tiles."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
import time

import numpy as np

from backend.rt.runtime import RTRuntime
from backend.rt.solve_link import solve_link
from backend.scene.tile_scene_xml import TileSceneXmlBuilder


TILES = [f"11_SW_7{suffix}" for suffix in "ABCD"]
LINKS = [
    ([-450, 320, 185], [-260, 350, 160]),
    ([20, 500, 70], [220, 490, 50]),
    ([-255, 130, 80], [-130, 180, 60]),
]
SOLVER = dict(max_depth=2, samples_per_src=100_000, max_num_paths_per_src=10_000,
              frequency_hz=3.5e9, seed=42, refraction=True)
CHANNEL = dict(compute_taps=True, l_min=-2, l_max=16, fft_size=1024, subcarrier_spacing_hz=30_000)


def select(runtime, ids):
    start = time.perf_counter()
    status = runtime.request_scene_selection(ids)
    while status["status"] == "loading" and time.perf_counter() - start < 180:
        time.sleep(0.001)
        status = runtime.status_dict()
    seconds = time.perf_counter() - start
    if status["status"] != "ready" or status["active_tile_ids"] != ids:
        raise RuntimeError(status)
    return {"seconds": seconds, "cache_hit": status.get("cache_hit", False), "shapes": status["shape_count"]}


def simulate(runtime):
    # Mitsuba generates fresh object IDs. Compare the actual ordered buffers per material.
    shapes = []
    for shape in runtime.scene.mi_scene.shapes():
        shapes.append({
            "material": shape.bsdf().id(),
            "vertices": shape.vertex_count(),
            "faces": shape.face_count(),
            "vertex_normals": shape.has_vertex_normals(),
            "positions_sha256": hashlib.sha256(np.asarray(shape.vertex_positions_buffer())).hexdigest(),
            "indices_sha256": hashlib.sha256(np.asarray(shape.faces_buffer())).hexdigest(),
        })
    links = [solve_link(runtime, {
        "tx": {"position": tx}, "rx": {"position": rx}, "solver": SOLVER, "channel": CHANNEL,
    }) for tx, rx in LINKS]
    return {"geometry": sorted(shapes, key=lambda shape: shape["material"]), "links": links}


def main():
    with tempfile.TemporaryDirectory() as tmp:
        runtime = RTRuntime(3.5e9, TileSceneXmlBuilder(Path("scene"), Path(tmp)))
        first = select(runtime, TILES)
        same = select(runtime, TILES)
        initial = simulate(runtime)
        subset = select(runtime, [TILES[2]])
        back = select(runtime, TILES)
        repeated = simulate(runtime)
        import mitsuba as mi

        print("HK_RT", json.dumps({
            "variant": mi.variant(), "tiles": TILES, "positions": LINKS, "solver": SOLVER, "channel": CHANNEL,
            "first": first, "same": same, "subset": subset, "back": back,
            "initial": initial, "repeated": repeated,
        }, allow_nan=False))
        runtime.request_scene_selection([])


if __name__ == "__main__":
    main()
