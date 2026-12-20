from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
import tempfile
from threading import Event
import time
import unittest
import xml.etree.ElementTree as ET

from backend.rt.runtime import RTRuntime, SceneNotReady
from backend.scene.tile_scene_xml import TileSceneXmlBuilder, ensure_scene_layout
from backend.scene.xml_catalog import load_scene_manifest


def write_per_tile_xml(scene_root: Path) -> None:
    common_dir = scene_root / "common"
    tile_dir = scene_root / "tiles"
    common_dir.mkdir(parents=True, exist_ok=True)
    tile_dir.mkdir(parents=True, exist_ok=True)
    (common_dir / "scene_common.xml").write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<scene version="3.0.0">
  <integrator type="path" />
  <emitter type="constant">
    <rgb name="radiance" value="0.7 0.7 0.7" />
  </emitter>
  <bsdf type="itu-radio-material" id="itu_concrete">
    <string name="type" value="concrete" />
  </bsdf>
  <bsdf type="itu-radio-material" id="itu_medium_dry_ground">
    <string name="type" value="medium_dry_ground" />
  </bsdf>
</scene>
""",
        encoding="utf-8",
    )
    (tile_dir / "TILE_A.xml").write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<scene version="3.0.0">
  <shape type="ply" id="a_building_1">
    <string name="filename" value="meshes/TILE_A/BUILDING/a_building_1.ply" />
    <boolean name="face_normals" value="true" />
    <ref name="bsdf" id="itu_concrete" />
  </shape>
  <shape type="ply" id="a_terrain_1">
    <string name="filename" value="meshes/TILE_A/TERRAIN_TB/a_terrain_1.ply" />
    <boolean name="face_normals" value="true" />
    <ref name="bsdf" id="itu_medium_dry_ground" />
  </shape>
</scene>
""",
        encoding="utf-8",
    )
    (tile_dir / "TILE_B.xml").write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<scene version="3.0.0">
  <shape type="ply" id="b_building_1">
    <string name="filename" value="meshes/TILE_B/BUILDING/b_building_1.ply" />
    <boolean name="face_normals" value="true" />
    <ref name="bsdf" id="itu_concrete" />
  </shape>
</scene>
""",
        encoding="utf-8",
    )


class TileSceneXmlBuilderTests(unittest.TestCase):
    def test_batches_keep_ply_order_and_leave_custom_shapes_untouched(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            write_per_tile_xml(root)
            tile = root / "tiles" / "TILE_A.xml"
            source = ET.parse(tile).getroot()
            template, terrain = list(source)
            source.clear()
            for index in range(66):
                shape = ET.fromstring(ET.tostring(template))
                shape.set("id", f"part_{index}")
                source.append(shape)
            ET.SubElement(source[-1], "transform", name="to_world")
            source.append(terrain)
            ET.ElementTree(source).write(tile)

            result = TileSceneXmlBuilder(root, root / "generated").write_selection(["TILE_A"])
            generated = ET.parse(result.path)
            self.assertEqual(result.shape_count, 67)
            self.assertEqual(len(generated.findall("./shape[@type='merge']")), 2)
            self.assertEqual([s.get("id") for s in generated.findall(".//shape[@type='ply']")],
                             [s.get("id") for s in source])
            self.assertIsNotNone(generated.find("./shape[@id='part_65']/transform"))

    def test_single_tile_selection_contains_only_that_tile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            scene_root = Path(tmp_dir)
            write_per_tile_xml(scene_root)
            builder = TileSceneXmlBuilder(scene_root, scene_root / "generated")

            result = builder.write_selection(["TILE_A"])

            self.assertEqual(result.tile_ids, ("TILE_A",))
            self.assertEqual(result.shape_count, 2)
            root = ET.parse(result.path).getroot()
            shape_ids = [shape.attrib["id"] for shape in root.findall("shape")]
            self.assertEqual(shape_ids, ["a_building_1", "a_terrain_1"])
            filenames = [
                shape.find('string[@name="filename"]').attrib["value"]
                for shape in root.findall("shape")
            ]
            self.assertTrue(all(Path(filename).is_absolute() for filename in filenames))
            self.assertTrue(all("TILE_A" in filename for filename in filenames))
            self.assertEqual(len(root.findall("bsdf")), 2)

    def test_multi_tile_selection_keeps_common_nodes_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            scene_root = Path(tmp_dir)
            write_per_tile_xml(scene_root)
            builder = TileSceneXmlBuilder(scene_root, scene_root / "generated")

            result = builder.write_selection(["TILE_B", "TILE_A"])

            root = ET.parse(result.path).getroot()
            self.assertEqual(result.tile_ids, ("TILE_A", "TILE_B"))
            self.assertEqual(result.shape_count, 3)
            self.assertEqual(len(root.findall("integrator")), 1)
            self.assertEqual(len(root.findall("emitter")), 1)
            self.assertEqual(len(root.findall("bsdf")), 2)
            self.assertEqual(len(root.findall("shape")), 3)

    def test_selection_filename_changes_when_common_xml_changes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            scene_root = Path(tmp_dir)
            write_per_tile_xml(scene_root)
            output_root = scene_root / "generated"

            first = TileSceneXmlBuilder(scene_root, output_root).write_selection(["TILE_A"])
            common_xml = scene_root / "common" / "scene_common.xml"
            common_xml.write_text(
                common_xml.read_text(encoding="utf-8").replace(
                    'value="0.7 0.7 0.7"',
                    'value="0.2 0.2 0.2"',
                ),
                encoding="utf-8",
            )
            second = TileSceneXmlBuilder(scene_root, output_root).write_selection(["TILE_A"])

            self.assertNotEqual(first.path.name, second.path.name)
            self.assertTrue(first.path.exists())
            self.assertTrue(second.path.exists())

    def test_selection_xml_uses_unique_temp_paths(self) -> None:
        source = (Path(__file__).resolve().parents[1] / "backend" / "scene" / "tile_scene_xml.py").read_text(
            encoding="utf-8"
        )

        self.assertIn("uuid4().hex", source)
        self.assertNotIn('with_suffix(".xml.tmp")', source)
        self.assertNotIn('with_suffix(f"{path.suffix}.tmp")', source)

    def test_empty_and_unknown_tile_selection_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            scene_root = Path(tmp_dir)
            write_per_tile_xml(scene_root)
            builder = TileSceneXmlBuilder(scene_root, scene_root / "generated")

            self.assertEqual(builder.normalize_tile_ids([]), ())
            with self.assertRaisesRegex(ValueError, "at least one tile"):
                builder.write_selection([])
            with self.assertRaisesRegex(ValueError, "Unknown tile id"):
                builder.normalize_tile_ids(["TILE_Z"])

    def test_absolute_tile_filename_is_rewritten_and_manifest_relative(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            scene_root = Path(tmp_dir)
            write_per_tile_xml(scene_root)
            tile_a_xml = scene_root / "tiles" / "TILE_A.xml"
            absolute_mesh = (scene_root / "meshes/TILE_A/BUILDING/a_building_1.ply").resolve()
            tile_a_xml.write_text(
                tile_a_xml.read_text(encoding="utf-8").replace(
                    "meshes/TILE_A/BUILDING/a_building_1.ply",
                    str(absolute_mesh),
                ),
                encoding="utf-8",
            )

            builder = TileSceneXmlBuilder(scene_root, scene_root / "generated")
            result = builder.write_selection(["TILE_A"])
            manifest = load_scene_manifest(scene_root)

            filename = ET.parse(result.path).getroot().find('shape/string[@name="filename"]').attrib["value"]
            self.assertEqual(Path(filename), absolute_mesh)
            self.assertIn("meshes/TILE_A/BUILDING/a_building_1.ply", [mesh.relative_path for mesh in manifest.meshes])


class SceneManifestSourceTests(unittest.TestCase):
    def test_manifest_loads_per_tile_xml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            scene_root = Path(tmp_dir)
            write_per_tile_xml(scene_root)

            manifest = load_scene_manifest(scene_root)

            self.assertEqual(set(manifest.tiles), {"TILE_A", "TILE_B"})
            self.assertEqual(manifest.tiles["TILE_A"]["BUILDING"], 1)
            self.assertEqual(manifest.tiles["TILE_A"]["TERRAIN_TB"], 1)
            self.assertEqual(manifest.tiles["TILE_B"]["BUILDING"], 1)

    def test_empty_scene_layout_loads_as_empty_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            scene_root = Path(tmp_dir)

            ensure_scene_layout(scene_root)
            manifest = load_scene_manifest(scene_root)

            self.assertEqual(manifest.meshes, [])
            self.assertEqual(manifest.tiles, {})
            self.assertEqual(manifest.bundles, [])


class LazyRTRuntimeTests(unittest.TestCase):
    def cache_runtime(self, **options):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        write_per_tile_xml(root)
        for tile in (root / "tiles").glob("*.xml"):
            for filename in ET.parse(tile).findall(".//string[@name='filename']"):
                path = root / filename.get("value")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"mesh")
        builder = TileSceneXmlBuilder(root, root / "generated")
        return RTRuntime(3.5e9, builder, scene_loader=lambda *_: SimpleNamespace(), **options)

    def select(self, runtime, *tiles):
        runtime.request_scene_selection(tiles)
        return self.wait_for_ready(runtime)

    def test_return_reuses_last_scene_with_a_new_generation_and_clear_purges_it(self):
        runtime = self.cache_runtime()
        first = self.select(runtime, "TILE_A", "TILE_B")
        scene = runtime.scene
        self.select(runtime, "TILE_B")
        back = self.select(runtime, "TILE_B", "TILE_A", "TILE_A")
        self.assertTrue(back["cache_hit"])
        self.assertIs(runtime.scene, scene)
        self.assertEqual(back["generation"], first["generation"] + 2)
        self.assertEqual(back["shape_count"], 3)
        runtime.request_scene_selection([])
        self.assertFalse(self.select(runtime, "TILE_B")["cache_hit"])
        self.assertFalse(self.select(runtime, "TILE_A", "TILE_B")["cache_hit"])

    def test_standby_is_bounded_and_checks_sources(self):
        runtime = self.cache_runtime()
        self.select(runtime, "TILE_A")
        self.select(runtime, "TILE_B")
        self.select(runtime, "TILE_A", "TILE_B")
        self.assertFalse(self.select(runtime, "TILE_A")["cache_hit"])
        self.select(runtime, "TILE_B")
        root = runtime.scene_builder.scene_root
        (root / "meshes/TILE_A/BUILDING/a_building_1.ply").write_bytes(b"changed")
        self.assertFalse(self.select(runtime, "TILE_A")["cache_hit"])
        runtime.scene_builder = TileSceneXmlBuilder(root, root / "generated")
        self.assertFalse(self.select(runtime, "TILE_B")["cache_hit"])

    def test_rejects_oversized_edited_or_dirty_scenes(self):
        for case in ("budget", "geometry", "transmitter"):
            with self.subTest(case=case):
                runtime = self.cache_runtime(standby_mesh_bytes=5 if case == "budget" else 100)
                self.select(runtime, "TILE_A")
                if case == "geometry":
                    runtime.scene.mi_scene = object()
                elif case == "transmitter":
                    runtime.scene.transmitters = {"tx": object()}
                self.select(runtime, "TILE_B")
                self.assertFalse(self.select(runtime, "TILE_A")["cache_hit"])

    def wait_for_ready(self, runtime: RTRuntime, timeout: float = 2.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            status = runtime.status_dict()
            if status["status"] == "ready":
                return status
            if status["status"] == "failed":
                self.fail(status["message"])
            time.sleep(0.01)
        self.fail("Timed out waiting for runtime to become ready")

    def test_startup_does_not_load_scene(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            scene_root = Path(tmp_dir)
            write_per_tile_xml(scene_root)
            builder = TileSceneXmlBuilder(scene_root, scene_root / "generated")

            def loader(_path: Path, _frequency: float):
                raise AssertionError("loader should not run during startup")

            runtime = RTRuntime(3.5e9, builder, scene_loader=loader)

            self.assertEqual(runtime.status_dict()["status"], "empty")
            with self.assertRaises(SceneNotReady):
                runtime.require_ready()

    def test_selection_loading_sets_active_tiles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            scene_root = Path(tmp_dir)
            write_per_tile_xml(scene_root)
            builder = TileSceneXmlBuilder(scene_root, scene_root / "generated")

            def loader(path: Path, frequency: float):
                return SimpleNamespace(path=path, frequency=frequency)

            runtime = RTRuntime(3.5e9, builder, scene_loader=loader)
            created = runtime.request_scene_selection(["TILE_A"])
            self.assertEqual(created["status"], "loading")

            ready = self.wait_for_ready(runtime)

            self.assertEqual(ready["active_tile_ids"], ["TILE_A"])
            self.assertEqual(ready["shape_count"], 2)
            self.assertIs(runtime.require_ready(), runtime.scene)

    def test_latest_generation_wins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            scene_root = Path(tmp_dir)
            write_per_tile_xml(scene_root)
            builder = TileSceneXmlBuilder(scene_root, scene_root / "generated")

            def loader(path: Path, frequency: float):
                time.sleep(0.03)
                return SimpleNamespace(path=path, frequency=frequency)

            runtime = RTRuntime(3.5e9, builder, scene_loader=loader)

            runtime.request_scene_selection(["TILE_A"])
            runtime.request_scene_selection(["TILE_B"])
            ready = self.wait_for_ready(runtime)

            self.assertEqual(ready["active_tile_ids"], ["TILE_B"])
            self.assertEqual(ready["shape_count"], 1)

    def test_loading_runtime_rejects_solver_access(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            scene_root = Path(tmp_dir)
            write_per_tile_xml(scene_root)
            builder = TileSceneXmlBuilder(scene_root, scene_root / "generated")
            started = Event()
            release = Event()

            def loader(path: Path, frequency: float):
                started.set()
                release.wait(timeout=2)
                return SimpleNamespace(path=path, frequency=frequency)

            runtime = RTRuntime(3.5e9, builder, scene_loader=loader)
            runtime.request_scene_selection(["TILE_A"])
            self.assertTrue(started.wait(timeout=1))

            with self.assertRaisesRegex(SceneNotReady, "still loading"):
                runtime.require_ready()

            release.set()
            self.wait_for_ready(runtime)


if __name__ == "__main__":
    unittest.main()
