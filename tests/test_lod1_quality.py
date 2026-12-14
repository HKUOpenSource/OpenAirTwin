"""Offline GBA LoD1 refinement, topology and publication invariants."""

import json
import math

import numpy as np
import pytest
import shapely
import trimesh

from backend.scene.geojson_buildings import (
    GeoJsonBuildOptions, _extrude_polygon, _triangle_score, import_geojson_buildings, triangulate_polygon,
)
from backend.scene.lod1_quality import _checked_change, _prune, _rectangle, check_solid


def rect(x, y=0, w=20, h=10):
    return [(x, y), (x+w, y), (x+w, y+h), (x, y+h)]


def generate(root, footprints, refine=True):
    src = root.parent / "blocks.geojson"
    features = [
        dict(type="Feature", properties=dict(height=height, id=f"id-{i}"), geometry=dict(
            type="Polygon", coordinates=[ring + [ring[0]] for ring in rings]))
        for i, (height, *rings) in enumerate(footprints, 1)
    ]
    src.write_text(json.dumps(dict(type="FeatureCollection", features=features)))
    result = import_geojson_buildings(GeoJsonBuildOptions(
        src, root, center_lon=0, center_lat=0, tile_size_m=1000, include_ground=False,
        gba={"selection_wgs84": [-0.003, -0.003, 0.003, 0.003]}, refine=refine,
    ))
    report = json.loads((root / "lod1_quality.json").read_text())
    meta = json.loads((root / "scene_metadata.json").read_text())
    assert meta["lod1_quality"] == report["summary"]
    assert report["generation_id"] == meta["generation_id"]
    q = report["summary"]
    assert result.building_count == q["solids"] + q["layered_buildings"] - q["layered_groups"]
    assert q["checked_meshes"] == len(list(root.rglob("*_buildings.ply")))
    return report


def test_jittered_rectangle_and_index_share_the_same_vertices(tmp_path):
    shape = [(0, 0), (0.14, 0.002), (20, 0), (20.04, 10), (0, 10)]
    root = tmp_path / "after"
    report = generate(root, [(12, shape, rect(3, 3, 3, 3))])
    q = report["summary"]
    assert q["adjusted"] == q["squared"] == q["vertices_removed"] == q["courtyards"] == 1
    assert 0 < q["max_shift_m"] <= 0.15 and 0 < q["max_area_fraction"] <= 0.005
    assert report["changes"][0]["source"] == [1, 1]
    mesh = trimesh.load(next(root.rglob("*_buildings.ply")), process=False)
    assert mesh.is_volume and mesh.euler_number == 0
    with np.load(next(root.rglob("*.npz"))) as data:
        assert data["offsets"].tolist() == [0, 4, 8]
        np.testing.assert_array_equal(data["points"], mesh.vertices[:8, :2])
    before = tmp_path / "before"
    assert generate(before, [(12, shape, rect(3, 3, 3, 3))], refine=False)["changes"] == []
    with np.load(next(before.rglob("*.npz"))) as original, np.load(next(root.rglob("*.npz"))) as refined:
        np.testing.assert_array_equal(original["points"][-4:], refined["points"][-4:])


def test_curves_returns_diagonals_and_error_limits():
    arc = [(10*math.cos(t), 10*math.sin(t)) for t in np.linspace(0, 2*math.pi, 512, endpoint=False)]
    assert _prune(arc) == arc
    notch = [(0, 0), (0.03, 0), (0.03, 0.03), (20, 0.03), (20, 10), (0, 10)]
    assert _prune(notch) == notch
    slanted = [(0, 0), (20, 0), (21, 10), (1, 10)]
    assert _rectangle(slanted) == slanted
    # The two bounds apply independently, even when net area is unchanged.
    assert _checked_change(shapely.box(0, 0, 500, 500), shapely.box(0.2, 0, 500.2, 500)) is None
    assert _checked_change(shapely.box(0, 0, 1, 1), shapely.box(0, 0, 1.01, 1)) is None


def test_neighbours_heights_and_source_references(tmp_path):
    first = rect(-225)
    footprints = [
        (10, first), (10, first[::-1]),                   # exact duplicate
        (10, rect(-170)), (10, rect(-150.04)),           # narrow overlap
        (10, rect(-110)), (10, rect(-90)),               # party wall
        (10, rect(-55)), (90, rect(-50, 2, 4, 4)),       # tower within podium
        (10, rect(0)), (10, rect(12)),                   # large overlap
        (15, rect(60)), (10, rect(79.96)),               # different heights
        (10, rect(120)), (10, rect(122, 2, 0.8, 0.8)),   # small containment
        (10, rect(180)), (10, rect(199.96)), (10, rect(220.1)),  # third neighbour
    ]
    report = generate(tmp_path / "scene", footprints)
    q = report["summary"]
    assert q["duplicates"] == q["merged"] == q["covered_solids"] == q["aligned_pairs"] == 1
    assert q["shared_walls"] == 2 and q["resolved_overlaps"] == 4
    assert q["overlaps"] == 2 and q["contained"] == 0 and q["solids"] == len(footprints)-4
    assert report["changes"][0] == dict(action="duplicate", source=[2, 1], kept=[1, 1])
    assert [c["action"] for c in report["changes"][1:]] == ["covered", "union", "align", "layer"]
    assert len(report["overlap_examples"]) == 2
    assert report["changes"][-1]["heights_m"] == [10, 90]
    original = generate(tmp_path / "original", footprints, refine=False)
    assert not original["changes"] and original["summary"]["overlaps"] == 7


def test_sub_metre_overlap_must_also_be_small_relative_to_both_polygons(tmp_path):
    report = generate(tmp_path / "scene", [(8, rect(0, w=1, h=1)), (8, rect(0.3, w=1, h=1))])
    assert report["summary"]["overlaps"] == 1 and not report["summary"]["merged"]


def test_unreliable_heights_cannot_cause_merges(tmp_path):
    report = generate(tmp_path / "scene", [
        (-999, rect(-90)), (None, rect(-90)), (900, rect(0)), (600, rect(0)), (0.5, rect(50)),
    ])
    q = report["summary"]
    assert q["low"] == 1 and q["fallback"] == q["clamped"] == q["overlaps"] == 2
    assert not q["duplicates"] and not q["merged"] and len(report["height_examples"]) == 5
    assert not q["covered_solids"] and not q["aligned_pairs"]


def test_nearby_footprints_are_not_straightened(tmp_path):
    shape = [(0, 0), (20, 0), (20.04, 10), (0, 10)]
    assert generate(tmp_path / "alone", [(10, shape)])["summary"]["adjusted"] == 1
    assert not generate(tmp_path / "pair", [(10, shape), (7, rect(20.1))])["changes"]


def test_prefer_better_roof_and_reject_open_or_inverted_surfaces():
    outline = [(0, 0), (100, 0), (101, 1), (100, 10), (0, 10)]
    fan = triangulate_polygon(outline)
    cdt = triangulate_polygon(outline, refine=True)
    assert _triangle_score(outline, cdt) > _triangle_score(outline, fan)
    vertices, faces = _extrude_polygon([rect(0)], 10)
    assert check_solid(vertices, faces, 200, 0) == 0
    flipped = faces.copy()
    flipped[0] = flipped[0, ::-1]
    for bad in (faces[:-1], flipped, faces[:, ::-1]):
        with pytest.raises(ValueError):
            check_solid(vertices, bad, 200, 0)
    with pytest.raises(ValueError, match="volume"):
        check_solid(vertices, faces, 210, 0)


def indexed(root):
    with np.load(next(root.rglob("*.npz"))) as data:
        pts, offsets = data["points"], data["offsets"]
        return [shapely.Polygon(pts[start:end]) for start, end in zip(offsets, offsets[1:])]


@pytest.mark.parametrize("reverse", [True, False])
def test_nested_solids_resolve_to_final_survivor_and_count_area_once(tmp_path, reverse):
    footprints = [(10, rect(0)), (10, rect(2, 1, 10, 8)), (6, rect(4, 2, 3, 4))]
    if reverse:
        footprints.reverse()
    old = tmp_path / "original"
    original = generate(old, footprints, refine=False)
    q = original["summary"]
    assert q["overlaps"] == 3 and q["resolved_overlaps"] == 0
    assert q["overlap_area_m2"] == pytest.approx(indexed(old)[1].area)
    root = tmp_path / "refined"
    report = generate(root, footprints)
    q = report["summary"]
    assert q["covered_solids"] == 2 and q["solids"] == 1
    assert q["resolved_overlaps"] == 3 and not q["overlaps"] and not q["overlap_area_m2"]
    assert all(c["kept_id"] == ("id-3" if reverse else "id-1") for c in report["changes"])
    assert shapely.union_all(indexed(old)).equals(indexed(root)[0])


def test_courtyard_tower_and_partial_protrusion_are_not_suppressed(tmp_path):
    report = generate(tmp_path / "scene", [
        (30, rect(0), rect(5, 2, 10, 6)), (9, rect(6, 3, 2, 2)),  # inside a courtyard
        (5, rect(14, 3, 2, 2)), (11, rect(1, 1, 2, 2)),           # crosses hole, fully covered
        (40, rect(60)), (55, rect(65, 2, 2, 2)),                 # exposed tower
        (25, rect(100)), (5, rect(119, 3, 1.01, 2)),              # protruding
    ])
    q = report["summary"]
    assert q["covered_solids"] == 1 and q["courtyards"] == 1 and q["overlaps"] == 2
    assert q["retained_reasons"] == {"courtyard": 1, "thin_roofs": 1}
    assert report["changes"][-1]["roof_levels_m"] == [55, 40]
    assert max(p.bounds[2] for p in indexed(tmp_path / "scene")) > 120
    assert report["changes"][0]["source_id"] == "id-4" and report["changes"][0]["kept_id"] == "id-1"


def test_float32_rounding_cannot_hide_an_original_protrusion(tmp_path):
    # The source extends a micrometre beyond the wall. ENU rounds both x to 220.
    report = generate(tmp_path / "scene", [(30, rect(200)), (6, rect(215, 2, 5.000001, 3))])
    assert report["summary"]["covered_solids"] == 0
    assert report["summary"]["solids"] == 2


def test_common_wall_has_matching_vertices_and_preserves_two_heights(tmp_path):
    from backend.scene.lod1_overlap import shared_wall

    root = tmp_path / "wall"
    footprints = [(7, rect(19.96, 2, 12, 6)), (30, rect(0))]
    report = generate(root, footprints)
    q = report["summary"]
    assert q["aligned_pairs"] == q["shared_walls"] == q["resolved_overlaps"] == 1
    assert not q["overlaps"] and not q["overlap_area_m2"]
    assert 0 < q["max_shift_m"] <= 0.15 and 0 < q["max_area_fraction"] <= 0.005
    assert q["solids"] == 2 and not q["thin_roofs"]
    low, high = indexed(root)
    assert low.touches(high) and shared_wall(low, high) > 5.9
    mesh = trimesh.load(next(root.rglob("*_buildings.ply")), process=False)
    assert set(mesh.vertices[:, 2]) == {0, 7, 30}
    assert mesh.is_volume
    original = tmp_path / "original"
    generate(original, footprints, refine=False)
    assert shapely.union_all(indexed(original)).equals(low.union(high))


def test_small_intrusion_at_a_corner_snaps_without_notching_roof(tmp_path):
    root = tmp_path / "corner"
    diamond = [(19.98, 5), (26, 1), (32, 5), (26, 9)]
    report = generate(root, [(6, diamond), (12, rect(0))])
    q = report["summary"]
    assert q["snapped_corners"] == q["resolved_overlaps"] == 1
    assert not q["shared_walls"] and not q["thin_roofs"] and q["max_shift_m"] <= 0.05
    a, b = indexed(root)
    point = a.intersection(b)
    assert point.geom_type == "Point" and point.coords[0] in a.exterior.coords
    assert point.coords[0] in b.exterior.coords


def test_no_partial_cut_if_second_mesh_or_error_budget_fails(tmp_path, monkeypatch):
    from backend.scene import geojson_buildings as geo

    footprints = [(8, rect(19.96, 2, 12, 6)), (25, rect(0))]
    original = tmp_path / "original"
    generate(original, footprints, refine=False)
    real = geo._extrude_polygon

    def reject_noded_wall(rings, height, **kwargs):
        if height == 25 and len(rings[0]) > 4:
            return None
        return real(rings, height, **kwargs)

    monkeypatch.setattr(geo, "_extrude_polygon", reject_noded_wall)
    root = tmp_path / "wall"
    report = generate(root, footprints)
    assert not report["changes"] and report["summary"]["overlaps"] == 1
    for before, after in zip(indexed(original), indexed(root), strict=True):
        assert before.equals_exact(after, 0)
    # Still under 1% of the smaller footprint, but beyond its 0.5% movement budget.
    budget = generate(tmp_path / "budget", [(8, rect(19.88, 0, 20, 6)), (25, rect(0, 0, 20, 6))])
    assert budget["summary"]["overlaps"] == 1 and not budget["changes"]


def test_reject_wall_if_junction_creates_sliver_in_opposite_roof(tmp_path):
    # The shorter wall would end just 6 cm from the taller building's corner.
    report = generate(tmp_path / "scene", [(8, rect(19.96, 0.06, 12, 8)), (25, rect(0))])
    q = report["summary"]
    assert not report["changes"] and q["overlaps"] == 1 and q["thin_roofs"] == 0


def test_podium_tower_has_one_floor_and_only_exposed_walls_in_ply_and_glb(tmp_path):
    from backend.scene.tile_bundles import ensure_tile_bundle
    from backend.scene.xml_catalog import load_scene_manifest

    blocks = [(10, rect(0, 0, 40, 40)), (40, rect(10, 10, 20, 20))]
    original, root = tmp_path / "before", tmp_path / "after"
    generate(original, blocks, refine=False)
    base, tower = indexed(original)
    report = generate(root, blocks)
    q = report["summary"]
    assert q["layered_groups"] == q["solids"] == q["resolved_overlaps"] == 1
    assert q["layered_buildings"] == 2 and q["retained_reasons"] == {}
    assert q["hidden_roof_m2"] == pytest.approx(tower.area)
    change, = report["changes"]
    assert change["sources"] == [[1, 1], [2, 1]] and change["source_ids"] == ["id-1", "id-2"]
    assert change["roof_levels_m"] == [40, 10]
    footprint, = indexed(root)
    assert footprint.equals(base)
    mesh = trimesh.load(next(root.rglob("*_buildings.ply")), process=False)
    assert mesh.is_volume and mesh.euler_number == 2
    assert mesh.volume == pytest.approx(base.area*10 + tower.area*30)
    assert mesh.volume == pytest.approx(change["volume_m3"])
    assert mesh.area == pytest.approx(base.area*2 + base.length*10 + tower.length*30)
    for height, area in [(0, base.area), (10, base.area-tower.area), (40, tower.area)]:
        assert mesh.area_faces[(mesh.triangles[:, :, 2] == height).all(axis=1)].sum() == pytest.approx(area)
    bundle, = [b for b in load_scene_manifest(root).bundles if b.category == "BUILDING"]
    result = ensure_tile_bundle(root, bundle, compress=False)
    rendered = trimesh.load(result.bundle_path, force="mesh", process=False)
    np.testing.assert_array_equal(rendered.vertices, mesh.vertices)
    np.testing.assert_array_equal(rendered.faces, mesh.faces)


@pytest.mark.parametrize("order", [(0, 1, 2), (2, 0, 1), (1, 2, 0)])
def test_triple_coverage_at_a_vertical_junction_is_order_independent(tmp_path, order):
    parts = [(5, rect(0, 0, 30, 30)), (15, rect(10, 0, 15, 20)), (25, rect(10, 10, 10, 15))]
    before, root = tmp_path / "before", tmp_path / "after"
    generate(before, parts, refine=False)
    base, middle, high = indexed(before)
    report = generate(root, [parts[i] for i in order])
    q = report["summary"]
    assert q["layered_groups"] == q["solids"] == 1
    assert q["resolved_overlaps"] == q["layered_buildings"] == 3
    assert not q["overlaps"] and not q["overlap_area_m2"]
    assert q["hidden_roof_m2"] == pytest.approx(middle.area + high.area)
    mesh = trimesh.load(next(root.rglob("*_buildings.ply")), process=False)
    assert mesh.is_volume and mesh.euler_number == 2
    assert mesh.volume == pytest.approx(base.area*5 + middle.union(high).area*10 + high.area*10)
    assert indexed(root)[0].equals(base)


def test_one_unreliable_height_keeps_the_whole_component(tmp_path):
    report = generate(tmp_path / "scene", [(10, rect(0)), (25, rect(10)), (None, rect(25))])
    q = report["summary"]
    assert not report["changes"] and q["solids"] == 3 and q["fallback"] == 1
    assert q["retained_reasons"] == {"source": 2}
    assert [item["reason"] for item in report["overlap_examples"]] == ["source", "source"]


def test_invalid_shell_retains_all_sources_and_index_corruption_blocks_publication(tmp_path, monkeypatch):
    from backend.scene import geojson_buildings as geo, lod1_quality as quality

    blocks = [(10, rect(0, 0, 40, 40)), (40, rect(10, 10, 20, 20))]
    real_build = quality.build_shell

    def corrupt_volume(*args, **kwargs):
        shell = real_build(*args, **kwargs)
        shell.volume *= 2
        return shell

    with monkeypatch.context() as patch:
        patch.setattr(quality, "build_shell", corrupt_volume)
        q = generate(tmp_path / "fallback", blocks)["summary"]
        assert q["solids"] == 2 and q["retained_reasons"] == {"surface": 1}

    root = tmp_path / "preserved"
    generate(root, blocks)
    saved = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    write = geo.write_footprints

    def corrupt_index(path, solids, lengths):
        write(path, solids, lengths)
        index = path.with_suffix(".npz")
        with np.load(index) as data:
            arrays = dict(data)
        arrays["points"] = np.roll(arrays["points"], 1, axis=0)
        np.savez(index, **arrays)

    monkeypatch.setattr(geo, "write_footprints", corrupt_index)
    with pytest.raises(ValueError, match="ground rings"):
        import_geojson_buildings(GeoJsonBuildOptions(
            tmp_path / "blocks.geojson", root, center_lon=0, center_lat=0, replace=True, include_ground=False,
            gba={"selection_wgs84": [-0.003, -0.003, 0.003, 0.003]},
        ))
    assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == saved


def test_party_wall_between_a_stepped_shell_and_ordinary_prism_survives_glb(tmp_path):
    from backend.scene.tile_bundles import ensure_tile_bundle
    from backend.scene.xml_catalog import load_scene_manifest

    root = tmp_path / "row"
    report = generate(root, [(10, rect(-20, 0, 20, 40)), (10, rect(0, 0, 40, 40)),
                             (40, rect(10, 10, 20, 20))])
    q = report["summary"]
    assert q["layered_groups"] == q["shared_walls"] == 1
    mesh = trimesh.load(next(root.rglob("*_buildings.ply")), process=False)
    bundle, = [b for b in load_scene_manifest(root).bundles if b.category == "BUILDING"]
    built = ensure_tile_bundle(root, bundle, compress=False)
    assert built.face_count == len(mesh.faces)
    assert trimesh.load(built.bundle_path, force="mesh", process=False).is_volume


def test_layering_rejects_courtyard_touching_the_exterior_at_one_point(tmp_path):
    # The upper wing crosses the left arm of the U and touches the right
    # arm at its tip. Joining them would put four walls on one vertical edge.
    base = [(0, 0), (40, 0), (40, 40), (30, 40), (30, 10), (10, 10), (10, 40), (0, 40)]
    wing = [(5, 20), (25, 20), (30, 25), (25, 30), (5, 30)]
    report = generate(tmp_path / "point", [(10, base), (20, wing)])
    q = report["summary"]
    assert q["retained_reasons"] == {"topology": 1}
    assert not report["changes"] and q["solids"] == 2
