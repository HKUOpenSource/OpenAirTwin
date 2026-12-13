"""Selection, terrain, mesh and receiver consistency for generated scenes."""

import json

import numpy as np
import pytest
import trimesh

from backend.rt.terrain_patch import _interpolate_points_on_terrain
from backend.scene.gba_source import GbaSelection
from backend.scene.geodesy import LocalFrame, wgs84_to_web_mercator
from backend.scene.geojson_buildings import GeoJsonBuildOptions, import_geojson_buildings
from backend.scene.scene_catalog import load_scene_coverage, load_scene_metadata
from backend.scene.selection_grid import SelectionGrid
from backend.scene.xml_catalog import load_scene_manifest


def build(root, geometries, *, selection=None, heights=None, **kwargs):
    src = root.parent / "source.geojson"
    src.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"height": heights[i] if heights else 10}, "geometry": shape}
        for i, shape in enumerate(geometries)
    ]}))
    gba = None
    if selection:
        gba = dict(selection_wgs84=[selection.west, selection.south, selection.east, selection.north])
    lon, lat = selection.center if selection else (0, 0)
    return import_geojson_buildings(GeoJsonBuildOptions(
        src, root, center_lon=lon, center_lat=lat, tile_size_m=1000,
        gba=gba, select_all_tiles=True, **kwargs,
    ))


def rectangle(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]


def polygon(*rings):
    return {"type": "Polygon", "coordinates": rings}


def terrain(root):
    return np.concatenate([trimesh.load(p, process=False).triangles
                           for p in root.rglob("*_ground.ply")])


def test_selection_owns_ground_and_sampling_not_overhanging_buildings(tmp_path):
    root = tmp_path / "scene"
    area = GbaSelection.from_center_radius_m(0, 0, 1000)
    result = build(root, [polygon(rectangle(995, -100, 1120, -80))], selection=area)
    assert result.tile_count == 4
    tiles = load_scene_coverage(root)["tiles"]
    assert sorted(t["building_count"] for t in tiles) == [0, 0, 0, 1]
    assert load_scene_metadata(root)["bounds_wgs84"] == dict(
        west=area.west, south=area.south, east=area.east, north=area.north)
    mesh = trimesh.load(next(root.rglob("*_buildings.ply")), process=False)
    assert mesh.bounds[1, 0] > 1119 and mesh.is_watertight
    triangles = terrain(root)
    probes = np.asarray([(-950, -950), (0, 0), (0, 950), (950, 950)], dtype=np.float32)
    z, normals = _interpolate_points_on_terrain(probes, triangles)
    assert np.all(z == 0) and np.all(normals[:, 2] == 1)
    with pytest.raises(ValueError, match="outside"):
        _interpolate_points_on_terrain(np.asarray([[1050, -90]]), triangles)


def test_selected_grid_edges_and_complete_shared_mesh_at_high_latitude(tmp_path):
    root = tmp_path / "scene"
    area = GbaSelection.from_bbox(14.98, 69.997, 15.02, 70.003)
    x, y = wgs84_to_web_mercator(15, 70)
    build(root, [polygon(rectangle(x-20, y-20, x+20, y+20))], selection=area)
    left, right = load_scene_coverage(root)["tiles"]
    assert left["wgs84_corners"][1] == right["wgs84_corners"][0]
    assert np.array_equal(np.array(left["local_grid"])[:, -1], np.array(right["local_grid"])[:, 0])
    frame = LocalFrame(15, 70)
    assert left["local_grid"][0][0] == pytest.approx(frame.project(area.west, area.south), abs=0.0001)
    manifest = load_scene_manifest(root)
    buildings = [m for m in manifest.meshes if m.category == "BUILDING"]
    assert len(buildings) == 1 and set(buildings[0].tile_ids) == {left["id"], right["id"]}


def test_selection_budget_checked_before_allocating_unoccupied_tiles():
    with pytest.raises(ValueError, match="grid"):
        SelectionGrid([-0.2, -0.2, 0.2, 0.2], LocalFrame(0, 0), 1000, 2, 4_000_000)


def receivers(root, ids, points):
    from backend.rt.deepmimo_export_worker import _outdoor_receivers

    xy = np.asarray(points, dtype=np.float32)
    keep, _ = _outdoor_receivers(root, ids, xy, xy.min(axis=0), xy.max(axis=0))
    return keep.tolist()


def test_two_courtyards_shared_by_tiles_and_nested_separate_building(tmp_path):
    from shapely.geometry import Point, Polygon

    root = tmp_path / "scene"
    outer = rectangle(460, -30, 540, 30)[::-1]
    holes = [rectangle(470, -10, 490, 10)[::-1], rectangle(495, -10, 520, 10)]
    build(root, [{"type": "MultiPolygon", "coordinates": [
        [outer, *holes], [rectangle(501, -2, 505, 2)],
    ]}])
    manifest = load_scene_manifest(root)
    west, east = sorted(manifest.tiles)
    shared = next(m for m in manifest.meshes if m.category == "BUILDING" and len(m.tile_ids) == 2)
    mesh = trimesh.load(root / shared.relative_path, process=False)
    assert mesh.is_volume and mesh.euler_number == -2
    roof = mesh.triangles[mesh.face_normals[:, 2] > 0.9]
    for courtyard in (Point(480, 0), Point(500, 0)):
        assert not any(Polygon(face[:, :2]).covers(courtyard) for face in roof)
    probes = [(480, 0), (500, 0), (470, 0), (460, 0), (530, 0), (550, 0)]
    # Interior and exterior walls are not outdoor receiver positions.
    for ids in ([west], [east], [west, east]):
        assert receivers(root, ids, probes) == [True, True, False, False, False, True]
    assert receivers(root, [west, east], [(503, 0)]) == [False]


def test_single_point_contact_preserves_courtyard_as_open_space(tmp_path):
    root = tmp_path / "scene"
    shell = rectangle(0, 0, 40, 40)
    hole = [(0, 20), (10, 12), (20, 20), (10, 28), (0, 20)]
    result = build(root, [polygon(shell, hole)])
    assert load_scene_metadata(root)["repaired_feature_count"] == 1
    mesh = trimesh.load(next(root.rglob("*_buildings.ply")), process=False)
    assert mesh.is_volume and mesh.euler_number == 0
    assert receivers(root, result.default_tile_ids, [(10, 20), (25, 20)]) == [True, False]


def connected_vertices(mesh, start):
    """Walk mesh edges without the optional SciPy dependency of trimesh.body_count."""
    neighbours = mesh.vertex_neighbors
    reached, pending = set(), [start]
    while pending:
        vertex = pending.pop()
        if vertex not in reached:
            reached.add(vertex)
            pending.extend(neighbours[vertex])
    return reached


def test_projection_precision_split_preserves_both_sides_and_rejects_bad_source(tmp_path):
    root = tmp_path / "scene"
    # Valid input with a sub-float32 neck. Both wings must survive its collapse.
    y0, y1 = 1000 - 1e-6, 1000 + 1e-6
    connected = [(-10, 990), (-2, 990), (-2, y0), (2, y0), (2, 990), (10, 990),
                 (10, 1010), (2, 1010), (2, y1), (-2, y1), (-2, 1010), (-10, 1010), (-10, 990)]
    bowtie = [(0, 0), (20, 20), (20, 0), (0, 15), (0, 0)]
    outside_hole = polygon(rectangle(30, 0, 50, 20), rectangle(60, 0, 70, 10))
    result = build(root, [polygon(connected), polygon(bowtie), outside_hole])
    assert (result.building_count, result.skipped_count) == (1, 2)
    assert load_scene_metadata(root)["repaired_feature_count"] == 1
    mesh = trimesh.load(next(root.rglob("*_buildings.ply")), process=False)
    assert mesh.is_volume
    # Each wing must be connected, with no edge bridging the collapsed neck.
    x = mesh.vertices[:, 0]
    assert np.all(x != 0)
    assert connected_vertices(mesh, x.argmin()) == set(np.flatnonzero(x < 0))
    assert connected_vertices(mesh, x.argmax()) == set(np.flatnonzero(x > 0))
    assert mesh.volume == pytest.approx(3200 * 0.99330562, rel=0.001)
    assert receivers(root, result.default_tile_ids, [(-5, 993), (0, 993), (5, 993)]) == [False, True, False]


def test_previous_single_ring_index_remains_readable(tmp_path):
    root = tmp_path / "scene"
    result = build(root, [polygon(rectangle(0, 0, 10, 10))])
    index = next(root.rglob("*.npz"))
    with np.load(index) as data:
        arrays = {name: data[name] for name in ("points", "boxes", "offsets")}
    np.savez(index, **arrays)
    meta = load_scene_metadata(root)
    meta["building_index"] = "footprint_npz_v1"
    (root / "scene_metadata.json").write_text(json.dumps(meta))
    assert receivers(root, result.default_tile_ids, [(5, 5), (20, 20)]) == [False, True]


def test_selection_inside_a_courtyard_does_not_load_a_surrounding_shell(tmp_path):
    root = tmp_path / "scene"
    selection = GbaSelection.from_center_radius_m(0, 0, 50)
    result = build(root, [
        polygon(rectangle(-200, -200, 200, 200), rectangle(-100, -100, 100, 100)),
        polygon(rectangle(10, 10, 20, 20)),
    ], selection=selection)
    assert result.building_count == 1 and result.tile_count == 1
    assert receivers(root, result.default_tile_ids, [(0, 0), (15, 15)]) == [True, False]


def test_courtyard_overhead_los_and_wall_occlusion_cpu(tmp_path):
    import os
    import time

    if os.environ.get("OAT_RUN_REAL_RUNTIME_TESTS") != "1":
        pytest.skip("requires full runtime and LLVM")
    import sionna.rt  # Initialize Dr.Jit before the scene loader thread.
    from backend.rt.runtime import RTRuntime
    from backend.rt.solve_link import solve_link
    from backend.scene.tile_scene_xml import TileSceneXmlBuilder

    root = tmp_path / "scene"
    result = build(root, [polygon(rectangle(-20, -20, 20, 20), rectangle(-8, -8, 8, 8))],
                   selection=GbaSelection.from_center_radius_m(0, 0, 50))
    runtime = RTRuntime(3.5e9, TileSceneXmlBuilder(root, tmp_path / "xml"))
    runtime.request_scene_selection(list(result.default_tile_ids))
    deadline = time.monotonic() + 30
    while runtime.status_dict()["status"] == "loading" and time.monotonic() < deadline:
        time.sleep(0.02)
    assert runtime.status_dict()["status"] == "ready"
    solver = dict(max_depth=1, samples_per_src=64, max_num_paths_per_src=8,
                  specular_reflection=False, refraction=False)
    for rx, expected in [([1, 1, 16], 1), ([30, 0, 2], 0)]:
        response = solve_link(runtime, {"tx": {"position": [0, 0, 2]},
                                        "rx": {"position": rx}, "solver": solver})
        assert response["summary"]["los_paths"] == expected


def test_missing_ring_groups_never_turn_a_courtyard_into_a_solid(tmp_path):
    root = tmp_path / "scene"
    result = build(root, [polygon(rectangle(-20, -20, 20, 20), rectangle(-10, -10, 10, 10))])
    index = next(root.rglob("*.npz"))
    with np.load(index) as data:
        arrays = {name: data[name] for name in ("points", "boxes", "offsets")}
    np.savez(index, **arrays)
    with pytest.raises(ValueError, match="footprint index"):
        receivers(root, result.default_tile_ids, [(0, 0)])


def test_refinement_cannot_change_tile_membership_at_high_latitude(tmp_path):
    x, y = wgs84_to_web_mercator(15, 70)
    # The short tip crosses the centre tile line. Removing it would move the
    # whole solid to the eastern tile even though the displacement is tiny.
    outline = [(x+0.03, y-20), (x+40, y-20), (x+40, y+20), (x+0.03, y+20),
               (x-0.03, y), (x+0.03, y-20)]
    root = tmp_path / "across"
    build(root, [polygon(outline)], selection=GbaSelection.from_bbox(14.98, 69.997, 15.02, 70.003))
    assert load_scene_metadata(root)["lod1_quality"]["adjusted"] == 0
    assert [t["building_count"] for t in load_scene_coverage(root)["tiles"]] == [1, 1]
    single = tmp_path / "single"
    build(single, [polygon(outline)], selection=GbaSelection.from_bbox(14.99, 69.997, 15.01, 70.003))
    assert load_scene_metadata(single)["lod1_quality"]["adjusted"] == 1


def test_overlaps_cannot_remove_or_reassign_a_cross_tile_prism(tmp_path):
    root = tmp_path / "tiles"
    result = build(root, [
        polygon(rectangle(-20, 20, 20, 40)), polygon(rectangle(4, 22, 8, 28)),
        polygon(rectangle(-20, 50, 0.04, 60)), polygon(rectangle(0, 50, 20, 60)),
    ], selection=GbaSelection.from_center_radius_m(0, 0, 1000), heights=[20, 10, 8, 15])
    q = load_scene_metadata(root)["lod1_quality"]
    assert result.building_count == 4 and q["overlaps"] == 2 and not q["resolved_overlaps"]
    assert q["retained_reasons"]["tile_membership"] == 1 and not q["layered_groups"]
    assert sorted(t["building_count"] for t in load_scene_coverage(root)["tiles"]) == [0, 0, 2, 4]


@pytest.mark.parametrize("case", ["isolated", "seam", "layer"])
def test_refinement_preserves_outdoor_los_and_facade_reflection_cpu(tmp_path, case):
    import os
    import time

    if os.environ.get("OAT_RUN_REAL_RUNTIME_TESTS") != "1":
        pytest.skip("requires full runtime and LLVM")
    import sionna.rt  # Initialize Dr.Jit before the scene loader thread.
    from backend.rt.runtime import RTRuntime
    from backend.rt.solve_link import solve_link
    from backend.scene.tile_scene_xml import TileSceneXmlBuilder

    outline = [(0, -20), (12, -20), (12.04, 20), (0, 20), (0, -20)]
    lengths = []
    for refine in (False, True):
        root = tmp_path / str(refine)
        shapes, heights = [polygon(outline)], [10]
        if case == "seam":
            shapes = [polygon(rectangle(0, -20, 12, 20)), polygon(rectangle(1, 1, 6, 4)),
                      polygon(rectangle(32, -5, 52, 5)), polygon(rectangle(51.96, -5, 59, 5))]
            heights = [10, 5, 7, 15]
        elif case == "layer":
            shapes = [polygon(rectangle(0, -20, 12, 20)), polygon(rectangle(3, -8, 9, 8))]
            heights = [10, 25]
        result = build(root, shapes, heights=heights, refine=refine,
                       selection=GbaSelection.from_center_radius_m(0, 0, 60))
        q = load_scene_metadata(root)["lod1_quality"]
        if case == "seam":
            assert q["covered_solids"] == q["aligned_pairs"] == int(refine)
            assert receivers(root, result.default_tile_ids, [(3, 2), (51.98, 0), (52, 6)]) == [False, False, True]
        elif case == "layer":
            assert q["layered_groups"] == int(refine)
        else:
            assert q["adjusted"] == int(refine)
        ids = result.default_tile_ids
        assert receivers(root, ids, [(-6, -7), (-6, 7), (4, 0), (20, 0)]) == [True, True, False, True]
        runtime = RTRuntime(3.5e9, TileSceneXmlBuilder(root, tmp_path / f"xml-{refine}"))
        runtime.request_scene_selection(list(ids))
        deadline = time.monotonic() + 30
        while runtime.status_dict()["status"] == "loading" and time.monotonic() < deadline:
            time.sleep(0.02)
        assert runtime.status_dict()["status"] == "ready"
        solver = dict(max_depth=1, samples_per_src=2048, max_num_paths_per_src=16,
                      specular_reflection=True, refraction=False)
        if case == "seam":
            for z, expected in [(4, 0), (18, 1)]:
                response = solve_link(runtime, {"tx": {"position": [51.98, -10, z]},
                                                "rx": {"position": [51.98, 10, z]}, "solver": solver})
                assert response["summary"]["los_paths"] == expected
        elif case == "layer":
            # Through the tower, beside the tower above the podium, over the top.
            for y, z, expected in [(0, 16, 0), (14, 16, 1), (0, 30, 1)]:
                response = solve_link(runtime, {"tx": {"position": [-6, y, z]},
                                                "rx": {"position": [20, y, z]}, "solver": solver})
                assert response["summary"]["los_paths"] == expected
        for rx, los in [([20, 0, 4], 0), ([-6, 7, 4], 1)]:
            response = solve_link(runtime, {"tx": {"position": [-6, -7, 4]},
                                            "rx": {"position": rx}, "solver": solver})
            assert response["summary"]["los_paths"] == los
            if los:
                wall = [p for p in response["paths"] if p["type"] == "SPECULAR"
                        and abs(p["polyline"][1][0]) < 0.15 and p["polyline"][1][2] > 3]
                assert len(wall) == 1
                lengths.append(wall[0]["path_length_m"])
    assert lengths[0] == pytest.approx(np.hypot(12, 14), abs=0.01)
    assert lengths[1] == pytest.approx(lengths[0], abs=0.05)


def test_layered_courtyard_retains_outdoor_receivers_on_either_tile(tmp_path):
    root = tmp_path / "tiles"
    result = build(root, [
        polygon(rectangle(-30, 10, 30, 60), rectangle(-10, 35, 10, 50)),
        polygon(rectangle(-10, 15, 10, 25)),
    ], selection=GbaSelection.from_center_radius_m(0, 0, 1000), heights=[12, 30])
    q = load_scene_metadata(root)["lod1_quality"]
    assert q["layered_groups"] == q["courtyards"] == q["checked_meshes"] == 1
    assert result.building_count == 2
    building, = [m for m in load_scene_manifest(root).meshes if m.category == "BUILDING"]
    mesh = trimesh.load(root / building.relative_path, process=False)
    assert mesh.is_volume and mesh.euler_number == 0 and len(building.tile_ids) == 2
    assert sorted(t["building_count"] for t in load_scene_coverage(root)["tiles"]) == [0, 0, 2, 2]
    for tile in building.tile_ids:
        assert receivers(root, [tile], [(0, 40), (-2, 18), (20, 17), (31, 15)]) == [True, False, False, True]
