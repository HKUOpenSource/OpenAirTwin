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


def build(root, geometries, *, selection=None, **kwargs):
    src = root.parent / "source.geojson"
    src.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"height": 10}, "geometry": shape} for shape in geometries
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
