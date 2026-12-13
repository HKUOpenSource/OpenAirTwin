"""Cross-module regressions for generated scenes, using metre-scale fixtures."""
import io
import json
import xml.etree.ElementTree as ET

import numpy as np
import pytest
import trimesh

from backend.scene import gba_source as gba
from backend.scene.geojson_buildings import GeoJsonBuildOptions, import_geojson_buildings
from backend.scene.tile_scene_xml import TileSceneXmlBuilder
from backend.scene.xml_catalog import load_scene_manifest


def rectangle(x, y, w, h):
    return [[x, y], [x+w, y], [x+w, y+h], [x, y+h], [x, y]]


def generate(root, rings, **kwargs):
    src = root.parent / "buildings.geojson"
    src.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"height": 12},
         "geometry": {"type": "Polygon", "coordinates": [ring]}}
        for ring in rings
    ]}))
    return import_geojson_buildings(GeoJsonBuildOptions(
        src, root, tile_size_m=1000, tile_prefix="gba", **kwargs,
    ))


def test_replace_preserves_unowned_and_invalid_input(tmp_path):
    root = tmp_path / "scene"
    sentinel = root / "meshes" / "keep.ply"
    sentinel.parent.mkdir(parents=True)
    sentinel.write_bytes(b"keep")
    with pytest.raises(ValueError):
        generate(root, [rectangle(0, 0, 5, 5)], replace=True)
    assert sentinel.read_bytes() == b"keep"


def test_failed_rebuild_preserves_last_scene(tmp_path):
    root = tmp_path / "scene"
    generate(root, [rectangle(0, 0, 5, 5)])
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    with pytest.raises(ValueError):
        generate(root, [], replace=True)
    assert all(p.read_bytes() == data for p, data in before.items())
    generate(root, [rectangle(10, 10, 6, 8)], replace=True)
    assert load_scene_manifest(root).tiles


def test_cross_tile_selection(tmp_path):
    root = tmp_path / "scene"
    generate(root, [rectangle(490, -5, 40, 10)])
    builder = TileSceneXmlBuilder(root, tmp_path / "xml")
    west, east = sorted(builder.available_tile_ids)
    for ids in [[west], [east], [west, east]]:
        xml = builder.write_selection(ids)
        assert xml.shape_count == builder.shape_count_for_tiles(ids) == len(ids) + 1
        shapes = ET.parse(xml.path).findall("shape")
        assert sum(s.find("ref").get("id") == "itu_concrete" for s in shapes) == 1
    manifest = load_scene_manifest(root).to_api_dict()
    buildings = [b for b in manifest["bundles"] if b["category"] == "BUILDING"]
    assert len(buildings) == 1
    assert sorted(buildings[0]["tile_ids"]) == [west, east]


def test_outdoor_receivers_between_buildings(tmp_path):
    from backend.rt.deepmimo_export_worker import _outdoor_receivers

    root = tmp_path / "scene"
    result = generate(root, [rectangle(-50, -50, 10, 10), rectangle(40, 40, 10, 10)])
    points = [[x, y] for x in range(-10, 11, 2) for y in range(-10, 11, 2)]
    pts = np.asarray(points + [[-45, -45], [45, 45]], dtype=np.float32)
    keep, count = _outdoor_receivers(root, result.default_tile_ids, pts, (-50, -50), (50, 50))
    assert count == 2
    assert keep.tolist() == [True] * 121 + [False, False]


def test_no_ground_uses_real_tile(tmp_path):
    root = tmp_path / "scene"
    result = generate(root, [rectangle(610, 0, 15, 10)], include_ground=False)
    manifest = load_scene_manifest(root)
    assert set(result.default_tile_ids) == set(manifest.tiles)
    assert len(manifest.tiles) == result.tile_count == 1


def test_bad_ring_and_closed_winding(tmp_path):
    root = tmp_path / "scene"
    bad = [[0, 0], [10, 10], [0, 10], [5, 0], [0, 0]]
    result = generate(root, [bad, rectangle(30, 10, 10, 10)[::-1]])
    assert result.skipped_count == 1
    mesh = trimesh.load(next(root.glob("meshes/*/BUILDING/*.ply")), process=False)
    assert mesh.is_watertight and mesh.is_winding_consistent and mesh.volume > 0


def test_grid_budget_checked_before_allocation(tmp_path):
    with pytest.raises(ValueError, match="grid"):
        GeoJsonBuildOptions(tmp_path / "a", tmp_path / "b", tile_size_m=50000,
                            ground_cell_size_m=2).validated()


def test_preserve_center_and_reject_dateline():
    for lon, lat in [(51.389, 35.6892), (15, 70), (151, -33.9)]:
        selection = gba.GbaSelection.from_center_radius_m(lon, lat, 4000)
        assert selection.center == pytest.approx((lon, lat), abs=1e-12, rel=0)
    with pytest.raises(ValueError):
        gba.GbaSelection.from_center_radius_m(179.99, 0, 4000)


def test_short_http_200(tmp_path):
    response = io.BytesIO(b'{"a":{"height":1,"var":0}')
    response.status = 200
    response.headers = {"Content-Length": "1000"}
    target = tmp_path / "lod1.json"
    with pytest.raises(gba.GbaSourceError):
        gba.download_file("https://example.invalid/data", target, opener=lambda _: response)
    assert not target.exists()


def test_json_formats(tmp_path):
    data = tmp_path / "lod1.json"
    data.write_text('{"a":{"var":1,"height":25}}')
    assert gba.read_selected_heights(data, {"a"}, chunk_bytes=3) == {"a": (25, 1)}
    feature = {"type": "Feature", "geometry": None, "properties": {}}
    for indent in [None, 2]:
        data.write_text(json.dumps({"type": "FeatureCollection", "features": [feature]}, indent=indent))
        assert list(gba.iter_geojson_features(data)) == [feature]


@pytest.mark.parametrize("lon,lat", [(114.17, 22.3), (51.389, 35.6892), (103.8, 1.35),
                                     (-0.1, 51.5), (-74, 40.7), (151, -33.9), (15, 70)])
def test_local_frame_against_ecef_rotation(lon, lat):
    from backend.scene.geodesy import LocalFrame

    def ecef(lng, phi):
        l, p = np.radians([lng, phi])
        eccentricity2 = 0.0066943799901413165
        radius = 6378137 / np.sqrt(1 - eccentricity2 * np.sin(p)**2)
        return radius * np.array([np.cos(p)*np.cos(l), np.cos(p)*np.sin(l),
                                  (1-eccentricity2)*np.sin(p)])

    frame = LocalFrame(lon, lat)
    l, p = np.radians([lon, lat])
    rotation = np.array([[-np.sin(l), np.cos(l), 0],
                         [-np.sin(p)*np.cos(l), -np.sin(p)*np.sin(l), np.cos(p)]])
    for xy in [(0, 0), (5000, 0), (-3000, 4000), (0, -5000)]:
        point = frame.unproject(*xy)
        expected = rotation @ (ecef(*point) - ecef(lon, lat))
        np.testing.assert_allclose(expected, xy, atol=1e-5, rtol=0)
        np.testing.assert_allclose(frame.project(*point), expected, atol=1e-5, rtol=0)


def test_concave_building_and_shared_non_owner_filter(tmp_path):
    from backend.rt.deepmimo_export_worker import _outdoor_receivers

    root = tmp_path / "scene"
    generate(root, [[[490, 0], [510, 0], [510, 5], [495, 5], [495, 20], [490, 20], [490, 0]]])
    ids = sorted(load_scene_manifest(root).tiles)
    points = np.array([[492, 8], [505, 3], [505, 8], [492, 40]], dtype=np.float32)
    for selection in [ids[:1], ids[1:], ids]:
        keep, n = _outdoor_receivers(root, selection, points, (489, -1), (512, 42))
        assert n == 1
        assert keep.tolist() == [False, False, True, True]


def test_cross_tile_los_and_outdoor_export_cpu(tmp_path, monkeypatch):
    import os
    import time

    if os.environ.get("OAT_RUN_REAL_RUNTIME_TESTS") != "1":
        pytest.skip("requires full runtime and LLVM")
    import sionna.rt  # Initialize the backend before the first Dr.Jit cache flush.
    from backend import config
    from backend.rt.deepmimo_export_worker import run
    from backend.rt.runtime import RTRuntime
    from backend.rt.solve_link import solve_link

    root = tmp_path / "scene"
    generate(root, [rectangle(490, -5, 40, 10)])
    runtime = RTRuntime(3.5e9, TileSceneXmlBuilder(root, tmp_path / "xml"))
    solver = dict(max_depth=1, samples_per_src=64, max_num_paths_per_src=8,
                  specular_reflection=False, refraction=False)
    west, east = sorted(load_scene_manifest(root).tiles)
    for ids in [[west], [west, east]]:
        runtime.request_scene_selection(ids)
        deadline = time.monotonic() + 30
        while runtime.status_dict()["status"] == "loading" and time.monotonic() < deadline:
            time.sleep(0.02)
        assert runtime.status_dict()["status"] == "ready"
        for x, expected in [(495, 0), (470, 1)]:
            response = solve_link(runtime, {"tx": {"position": [x, -15, 2]},
                                            "rx": {"position": [x, 15, 2]}, "solver": solver})
            assert response["summary"]["los_paths"] == expected

    pair = tmp_path / "pair"
    result = generate(pair, [rectangle(-50, -50, 10, 10), rectangle(40, 40, 10, 10)])
    job = tmp_path / "job"
    job.mkdir()
    (job / "payload.json").write_text(json.dumps({
        "roi": {"min": [-10, -10], "max": [10, 10]},
        "tx": {"position": [-15, 10, 2]},
        "rx_grid": {"spacing": 10, "height": 1, "max_receivers": 100, "chunk_size": 20},
        "scene": {"tile_ids": result.default_tile_ids},
        "solver": solver,
        "export": {"scenario_name": "gba_outdoor"},
    }))
    monkeypatch.setattr(config, "SCENE_ROOT", pair)
    monkeypatch.setattr(config, "DEEPMIMO_CONVERT_SCENE_GEOMETRY", False)
    run(job)
    assert json.loads((job / "result.json").read_text())["receiver_count"] == 9
    assert (job / "dataset.zip").stat().st_size > 0


def test_publish_rolls_back_after_rename_failure(tmp_path, monkeypatch):
    from pathlib import Path

    root = tmp_path / "scene"
    generate(root, [rectangle(0, 0, 5, 5)])
    original = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    rename = Path.rename

    def fail_stage(src, dest):
        if dest == root and ".stage-" in src.parent.name:
            raise OSError("publication failed")
        return rename(src, dest)

    monkeypatch.setattr(Path, "rename", fail_stage)
    with pytest.raises(OSError, match="publication failed"):
        generate(root, [rectangle(50, 40, 20, 10)], replace=True)
    assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == original
    assert not list(tmp_path.glob(".scene.*"))


def test_owned_root_rejects_mixed_files_and_missing_metadata(tmp_path):
    root = tmp_path / "scene"
    generate(root, [rectangle(0, 0, 5, 5)])
    from backend.scene.tile_bundles import build_all_tile_bundles

    build_all_tile_bundles(root, load_scene_manifest(root).bundles)
    generate(root, [rectangle(5, 5, 5, 5)], replace=True)
    unrelated = root / "cache" / "render_bundles" / "survey.glb"
    unrelated.parent.mkdir(parents=True, exist_ok=True)
    unrelated.write_bytes(b"keep")
    with pytest.raises(ValueError, match="unrelated"):
        generate(root, [rectangle(0, 0, 5, 5)], replace=True)
    assert unrelated.read_bytes() == b"keep"
    (root / "scene_metadata.json").unlink()
    with pytest.raises(ValueError, match="metadata"):
        load_scene_manifest(root)


def test_rejected_rerun_preserves_part_ii_cache(tmp_path, monkeypatch):
    import hashlib
    from pathlib import Path
    import sys
    from backend.tools import import_gba_buildings as cli

    root = tmp_path / "scene"
    cache = tmp_path / "cache"
    raw = cache / "tiles" / "e000_n05_e005_n00"
    raw.mkdir(parents=True)
    for name, key in [("polygon", "A"), ("odbl", "B")]:
        x = 1 if key == "A" else 20
        (raw / f"{name}.geojson").write_text(json.dumps({
            "type": "FeatureCollection", "features": [{
                "type": "Feature", "properties": {"id": key},
                "geometry": {"type": "Polygon", "coordinates": [rectangle(x, 1, 8, 8)]},
            }],
        }))
    (raw / "lod1.json").write_text('{"A":{"height":5},"B":{"height":9}}')
    index = tmp_path / "index.geojson"
    index.write_text('{"features":[{"properties":{"tile":"africa/e000_n05_e005_n00"}}]}')
    args = ["gba", "--bbox", "0,0,0.001,0.001", "--scene-root", str(root),
            "--cache-dir", str(cache), "--scene-id", "part2", "--tile-index", str(index)]
    monkeypatch.setattr(sys, "argv", args + ["--no-odbl", "--no-refine"])
    cli.main()
    meta = root / "scene_metadata.json"
    previous = meta.read_bytes()
    data = json.loads(previous)
    merged = Path(data["source_geojson"])
    assert not data["gba"]["odbl_polygons_included"]
    assert not data["lod1_quality"]["refined"]
    assert data["building_count"] == 1
    monkeypatch.setattr(sys, "argv", args)
    with pytest.raises(SystemExit, match="not empty"):
        cli.main()
    assert previous == meta.read_bytes()
    monkeypatch.setattr(sys, "argv", args + ["--replace"])
    cli.main()
    assert json.loads(meta.read_bytes())["building_count"] == 2
    assert json.loads(meta.read_bytes())["lod1_quality"]["refined"]
    assert hashlib.sha256(merged.read_bytes()).hexdigest() == data["gba"]["merged_sha256"]


def test_invalid_range_and_cache_recovery(tmp_path):
    from urllib.error import HTTPError

    url = "https://example.invalid/lod1.json"
    target = tmp_path / "lod1.json"
    partial = tmp_path / "lod1.json.part"
    validator = tmp_path / "lod1.json.part.etag"
    target.write_bytes(b"{}")
    partial.write_bytes(b'{"A":')
    validator.write_text('"v1"')
    response = io.BytesIO(b"{}")
    response.status = 206
    response.headers = {"Content-Range": "bytes 1-2/3", "ETag": '"v1"'}
    with pytest.raises(gba.GbaSourceError, match="Content-Range"):
        gba.download_file(url, target, opener=lambda _: response)
    assert target.read_bytes() == b"{}"
    validator.write_text('"v1"')
    requests = []

    def opener(request):
        requests.append(request.get_header("Range"))
        if len(requests) == 1:
            raise HTTPError(url, 416, "stale", {}, None)
        result = io.BytesIO(b'{"A":{"height":8}}')
        result.status = 200
        return result

    gba.download_file(url, target, opener=opener)
    assert requests == ["bytes=5-", None]
    assert json.loads(target.read_bytes())["A"]["height"] == 8
    malformed = io.BytesIO(b'{"B":{"height":2}')
    malformed.status = 200
    with pytest.raises(gba.GbaSourceError, match="Invalid dataset"):
        gba.download_file(url, target, opener=lambda _: malformed)
    assert json.loads(target.read_bytes())["A"]["height"] == 8
