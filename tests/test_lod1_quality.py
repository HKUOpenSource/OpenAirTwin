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
        dict(type="Feature", properties=dict(height=height), geometry=dict(
            type="Polygon", coordinates=[ring + [ring[0]] for ring in rings]))
        for height, *rings in footprints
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
    assert result.building_count == report["summary"]["solids"]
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
    assert q["duplicates"] == q["merged"] == q["shared_walls"] == 1
    assert q["overlaps"] == 5 and q["contained"] == 2 and q["solids"] == len(footprints)-2
    assert report["changes"][0] == dict(action="duplicate", source=[2, 1], kept=[1, 1])
    assert report["changes"][1]["action"] == "union"
    assert len(report["overlap_examples"]) == 5
    assert report["overlap_examples"][0]["heights_m"] == [10, 90]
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
