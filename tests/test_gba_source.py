from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from backend.scene.gba_source import (
    GBA_LICENSE,
    GBA_LOD1_DATASET_URL,
    GBA_ODBL_DATASET_URL,
    GBA_ODBL_LICENSE,
    GbaSelection,
    GbaSourceError,
    GbaTile,
    GbaTileUnavailable,
    download_file,
    fetch_gba_tile_files,
    gba_metadata,
    gba_tile_bounds,
    gba_tile_id,
    gba_tiles_for_selection,
    iter_geojson_features,
    load_tile_index,
    merge_gba_tile,
    read_selected_heights,
    resolve_tiles,
    _validate_download,
)


def _official_index(*tiles: tuple[str, str]) -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"tile": f"{continent}/{tile_id}"},
                "geometry": {"type": "Polygon", "coordinates": []},
            }
            for continent, tile_id in tiles
        ],
    }


def _feature(source: str, feature_id: str, region: str, x: float, y: float, size: float = 10.0) -> dict:
    return {
        "type": "Feature",
        "properties": {"source": source, "id": feature_id, "region": region},
        "geometry": {
            "type": "Polygon",
            "coordinates": [
                [
                    [x, y],
                    [x + size, y],
                    [x + size, y + size],
                    [x, y + size],
                    [x, y],
                ]
            ],
        },
    }


class GbaTileNamingTests(unittest.TestCase):
    def test_official_tile_example(self) -> None:
        self.assertEqual(gba_tile_id(110.1, 49.9), "e110_n50_e115_n45")
        self.assertEqual(gba_tile_id(110.1, 45.1), "e110_n50_e115_n45")

    def test_negative_and_zero_coordinates_follow_the_official_letters(self) -> None:
        self.assertEqual(gba_tile_id(-109.9, 64.9), "w110_n65_w105_n60")
        self.assertEqual(gba_tile_id(-4.9, -4.9), "w005_n00_e000_s05")
        self.assertEqual(gba_tile_id(0.1, 0.1), "e000_n05_e005_n00")
        self.assertEqual(gba_tile_id(179.9, 0.1), "e175_n05_e180_n00")

    def test_tile_id_round_trips_to_bounds(self) -> None:
        for tile_id in ("e050_n40_e055_n35", "w110_n65_w105_n60", "e000_n05_e005_n00"):
            bounds = gba_tile_bounds(tile_id)
            self.assertEqual(gba_tile_id(bounds.west + 1e-6, bounds.south + 1e-6), tile_id)
            self.assertAlmostEqual(bounds.east - bounds.west, 5.0)
            self.assertAlmostEqual(bounds.north - bounds.south, 5.0)

    def test_invalid_tile_id_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            gba_tile_bounds("e050_n40_e056_n35")


class GbaSelectionTests(unittest.TestCase):
    def test_center_radius_selection_contains_center(self) -> None:
        selection = GbaSelection.from_center_radius_m(51.389, 35.6892, 2500.0)
        self.assertLess(selection.west, 51.389)
        self.assertGreater(selection.east, 51.389)
        self.assertLess(selection.south, 35.6892)
        self.assertGreater(selection.north, 35.6892)
        self.assertEqual(len(gba_tiles_for_selection(selection)), 1)

    def test_boundary_crossing_selection_uses_four_tiles(self) -> None:
        selection = GbaSelection.from_bbox(4.5, 44.5, 5.5, 45.5)
        self.assertEqual(
            list(gba_tiles_for_selection(selection)),
            [
                "e000_n45_e005_n40",
                "e005_n45_e010_n40",
                "e000_n50_e005_n45",
                "e005_n50_e010_n45",
            ],
        )

    def test_unpublished_tile_is_reported(self) -> None:
        selection = GbaSelection.from_bbox(50.0, 35.0, 50.1, 35.1)
        with self.assertRaises(GbaTileUnavailable):
            resolve_tiles(selection, {})


class GbaTileIndexTests(unittest.TestCase):
    def test_local_official_index_maps_tile_to_continent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            index_path = Path(tmp_dir) / "lod1.geojson"
            index_path.write_text(
                json.dumps(
                    _official_index(
                        ("africa", "e050_n40_e055_n35"),
                        ("europe", "e000_n50_e005_n45"),
                    )
                ),
                encoding="utf-8",
            )
            index = load_tile_index(Path(tmp_dir), index_path=index_path)
            self.assertEqual(index["e050_n40_e055_n35"], "africa")
            self.assertEqual(index["e000_n50_e005_n45"], "europe")

    def test_local_index_rejects_non_official_documents(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            index_path = Path(tmp_dir) / "lod1.geojson"
            index_path.write_text(json.dumps({"type": "FeatureCollection", "features": []}), encoding="utf-8")
            with self.assertRaises(GbaSourceError):
                load_tile_index(Path(tmp_dir), index_path=index_path)


class GbaHeightStreamTests(unittest.TestCase):
    def test_streamed_height_index_keeps_only_requested_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "lod1.json"
            payload = {
                "osmA": {"height": 12.5, "var": 0.5},
                "oursB": {"height": -999.0, "var": -999.0},
                "msC": {"height": 4.25, "var": 1.0},
            }
            path.write_text(json.dumps(payload), encoding="utf-8")
            heights = read_selected_heights(path, {"osmA", "msC"}, chunk_bytes=7)
            self.assertEqual(heights["osmA"], (12.5, 0.5))
            self.assertEqual(heights["msC"], (4.25, 1.0))
            self.assertNotIn("oursB", heights)


class GbaMergeTests(unittest.TestCase):
    def _write_tile_fixtures(self, root: Path) -> dict[str, Path]:
        polygon = root / "polygon.geojson"
        polygon.write_text(
            "\n".join(
                [
                    '{"type": "FeatureCollection", "name": "fixture",',
                    ' "features": [',
                    json.dumps(_feature("osm", "1", "IRN", 0.0, 0.0)),
                    ",",
                    json.dumps(_feature("ours2", "2", "IRN", 5000.0, 5000.0)),
                    ",",
                    json.dumps(
                        {
                            "type": "Feature",
                            "properties": {"source": "ms", "id": "3", "region": "IRN"},
                            "geometry": {"type": "MultiPolygon", "coordinates": [[[[0.0, 20.0], [20.0, 20.0], [20.0, 40.0], [0.0, 40.0], [0.0, 20.0]]]]},
                        }
                    ),
                    "]}",
                ]
            ),
            encoding="utf-8",
        )
        odbl = root / "odbl.geojson"
        odbl.write_text(
            "\n".join(
                [
                    '{"type": "FeatureCollection", "features": [',
                    json.dumps(_feature("osm", "4", "IRN", 10.0, 10.0)),
                    "]}",
                ]
            ),
            encoding="utf-8",
        )
        lod1 = root / "lod1.json"
        lod1.write_text(
            json.dumps(
                {
                    "osm1IRN": {"height": 10.0, "var": 1.0},
                    "ours22IRN": {"height": 20.0, "var": 2.0},
                    "ms3IRN": {"height": -999.0, "var": -999.0},
                    "osm4IRN": {"height": 30.0, "var": 3.0},
                }
            ),
            encoding="utf-8",
        )
        return {"polygon": polygon, "odbl": odbl, "lod1": lod1}

    def test_merge_filters_bbox_joins_heights_and_optionally_includes_odbl(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            files = self._write_tile_fixtures(root)
            tile = GbaTile(tile_id="e000_n00_e005_n05", continent="africa")
            result = merge_gba_tile(
                selection=GbaSelection.from_bbox(-0.001, -0.001, 0.001, 0.001),
                tiles=[tile],
                files_by_tile={tile.tile_id: files},
                output_path=root / "merged.geojson",
                include_odbl=False,
            )
            self.assertEqual(result.feature_count, 2)
            self.assertEqual(result.height_count, 1)
            payload = json.loads(result.geojson_path.read_text(encoding="utf-8"))
            self.assertEqual(len(payload["features"]), 2)
            by_id = {feature["properties"]["id"]: feature for feature in payload["features"]}
            self.assertEqual(by_id["1"]["properties"]["height"], 10.0)
            self.assertIsNone(by_id["3"]["properties"]["height"])

            with_odbl = merge_gba_tile(
                selection=GbaSelection.from_bbox(-0.001, -0.001, 0.001, 0.001),
                tiles=[tile],
                files_by_tile={tile.tile_id: files},
                output_path=root / "merged-odbl.geojson",
                include_odbl=True,
            )
            self.assertEqual(with_odbl.feature_count, 3)
            self.assertEqual(with_odbl.source_counts["osm"], 2)

    def test_merge_max_features_is_bounded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            files = self._write_tile_fixtures(root)
            tile = GbaTile(tile_id="e000_n00_e005_n05", continent="africa")
            result = merge_gba_tile(
                selection=GbaSelection.from_bbox(-0.001, -0.001, 0.001, 0.001),
                tiles=[tile],
                files_by_tile={tile.tile_id: files},
                output_path=root / "merged.geojson",
                max_features=1,
            )
            self.assertEqual(result.feature_count, 1)

    def test_merge_reports_empty_selection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            files = self._write_tile_fixtures(root)
            tile = GbaTile(tile_id="e000_n00_e005_n05", continent="africa")
            with self.assertRaises(GbaSourceError):
                merge_gba_tile(
                    selection=GbaSelection.from_bbox(10.0, 10.0, 10.1, 10.1),
                    tiles=[tile],
                    files_by_tile={tile.tile_id: files},
                    output_path=root / "merged.geojson",
                )


class GbaDownloadTests(unittest.TestCase):
    def test_download_is_validated_and_cached(self) -> None:
        payload = b'{"osmA": {"height": 1.0, "var": 0.0}}'
        requests = []

        class Response:
            status = 200
            headers = {"Content-Length": str(len(payload))}

            def __init__(self) -> None:
                self.offset = 0

            def read(self, size: int) -> bytes:
                chunk = payload[self.offset : self.offset + size]
                self.offset += len(chunk)
                return chunk

            def __enter__(self):
                return self

            def __exit__(self, *args) -> None:
                return None

        def opener(request):
            requests.append(request)
            return Response()

        with tempfile.TemporaryDirectory() as tmp_dir:
            target = Path(tmp_dir) / "lod1.json"
            fetch_gba_tile_files(
                GbaTile(tile_id="e000_n00_e005_n05", continent="africa"),
                Path(tmp_dir),
                include_odbl=False,
                opener=opener,
            )
            self.assertTrue((Path(tmp_dir) / "tiles" / "e000_n00_e005_n05" / "lod1.json").is_file())
            # Two official files are fetched for a Part II merge.
            self.assertEqual(len(requests), 2)

    def test_html_error_page_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "data.json.part"
            path.write_text("<!doctype html><html></html>", encoding="utf-8")
            with self.assertRaises(GbaSourceError):
                _validate_download(destination=path, suffix=".json", url="https://example.invalid/data.json")

    def test_partial_download_resumes_with_a_range_request(self) -> None:
        payload = b'{"osmA": {"height": 1.0, "var": 0.0}}'
        split = 12
        requests = []

        class Response:
            status = 206
            headers = {"Content-Length": str(len(payload) - split), "ETag": '"v1"',
                       "Content-Range": f"bytes {split}-{len(payload)-1}/{len(payload)}"}

            def __init__(self) -> None:
                self.offset = split

            def read(self, size: int) -> bytes:
                chunk = payload[self.offset : self.offset + size]
                self.offset += len(chunk)
                return chunk

            def __enter__(self):
                return self

            def __exit__(self, *args) -> None:
                return None

        def opener(request):
            requests.append(request)
            return Response()

        with tempfile.TemporaryDirectory() as tmp_dir:
            target = Path(tmp_dir) / "lod1.json"
            partial = target.with_name("lod1.json.part")
            partial.write_bytes(payload[:split])
            partial.with_suffix(".part.etag").write_text('"v1"')
            download_file("https://example.invalid/lod1.json", target, opener=opener)
            self.assertFalse(partial.exists())
            self.assertEqual(target.read_bytes(), payload)
            self.assertEqual(requests[0].get_header("Range"), f"bytes={split}-")


class GbaOfficialUrlTests(unittest.TestCase):
    def test_official_dataset_urls(self) -> None:
        tile = GbaTile(tile_id="e050_n40_e055_n35", continent="africa")
        self.assertEqual(
            tile.lod1_url(),
            "https://huggingface.co/datasets/zhu-xlab/GBA.LoD1/resolve/main/LoD1/africa/e050_n40_e055_n35.json",
        )
        self.assertEqual(
            tile.polygon_url(),
            "https://huggingface.co/datasets/zhu-xlab/GBA.LoD1/resolve/main/Polygon/africa/e050_n40_e055_n35.geojson",
        )
        self.assertEqual(
            tile.odbl_polygon_url(),
            "https://huggingface.co/datasets/zhu-xlab/GBA.ODbLPolygon/resolve/main/africa/e050_n40_e055_n35.geojson",
        )


class GbaCliTests(unittest.TestCase):
    def test_odbl_part_i_is_merged_by_default(self) -> None:
        from backend.tools import import_gba_buildings as gba_cli

        with mock.patch.object(sys, "argv", ["import_gba_buildings", "--lat", "35.6892", "--lon", "51.389"]):
            self.assertTrue(gba_cli.parse_args().include_odbl)

    def test_no_odbl_opts_into_part_ii_only(self) -> None:
        from backend.tools import import_gba_buildings as gba_cli

        with mock.patch.object(
            sys,
            "argv",
            ["import_gba_buildings", "--lat", "35.6892", "--lon", "51.389", "--no-odbl"],
        ):
            self.assertFalse(gba_cli.parse_args().include_odbl)



class GbaMetadataTests(unittest.TestCase):
    def test_metadata_records_both_licenses(self) -> None:
        tile = GbaTile(tile_id="e000_n00_e005_n05", continent="africa")
        metadata = gba_metadata(tiles=[tile], include_odbl=True)
        self.assertEqual(metadata["license"], GBA_LICENSE)
        self.assertEqual(metadata["odbl_license"], GBA_ODBL_LICENSE)
        self.assertEqual(metadata["tile_ids"], ["e000_n00_e005_n05"])

class GbaScopeTests(unittest.TestCase):
    def test_gba_source_uses_the_official_distribution_only(self) -> None:
        self.assertEqual(GBA_LOD1_DATASET_URL, "https://huggingface.co/datasets/zhu-xlab/GBA.LoD1")
        self.assertEqual(GBA_ODBL_DATASET_URL, "https://huggingface.co/datasets/zhu-xlab/GBA.ODbLPolygon")
        source = Path("backend/scene/gba_source.py").read_text(encoding="utf-8").lower()
        self.assertNotIn("github.io", source)
        self.assertNotIn("tile-explorer", source)
        self.assertNotIn("dannyravi", source)

    def test_gba_tooling_does_not_reference_measurement(self) -> None:
        for path in (
            Path("backend/scene/gba_source.py"),
            Path("backend/tools/import_gba_buildings.py"),
            Path("backend/static/js/viewer/basemap.js"),
        ):
            self.assertNotIn("measurement", path.read_text(encoding="utf-8").lower())

class GbaGeoJsonParsingTests(unittest.TestCase):
    def test_official_trailing_commas_are_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "polygon.geojson"
            path.write_text(
                "{\n"
                '"type": "FeatureCollection",\n'
                '"features": [\n'
                + json.dumps(_feature("osm", "1", "IRN", 0.0, 0.0)) + ",\n"
                + json.dumps(_feature("osm", "2", "IRN", 20.0, 20.0)) + "\n"
                "]}\n",
                encoding="utf-8",
            )
            features = list(iter_geojson_features(path))
            self.assertEqual([feature["properties"]["id"] for feature in features], ["1", "2"])



if __name__ == "__main__":
    unittest.main()
