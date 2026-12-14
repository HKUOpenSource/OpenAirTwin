"""Local-only Explorer regressions. No public datasets or basemap required."""
import json
import os
from threading import Event, Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from backend import config
from backend.rt.runtime import SceneNotReady
from backend.scene import explorer, scene_library
from backend.scene.gba_cache import clear_unused, inventory, use_cache
from backend.scene.scene_catalog import load_scene_metadata
from backend.scene.scene_library import SceneConflict
from backend.server import AppState, RequestHandler, ThreadingHTTPServer


AREA = dict(lon=0.025, lat=0.025, radius_m=2000, label="Test site")
TILE = "e000_n05_e005_n00"


@pytest.fixture()
def library(tmp_path, monkeypatch):
    service = explorer.SceneExplorer(tmp_path / "generated", tmp_path / "scene")
    sources = service.cache / "tiles" / TILE
    sources.mkdir(parents=True)
    (service.cache / "representative_lod1.geojson").write_text(json.dumps({
        "features": [{"properties": {"tile": f"africa/{TILE}"}}],
    }))
    for name, x in (("polygon", 1200), ("odbl", 4100)):
        ring = [[x, 2700], [x+20, 2700], [x+20, 2720], [x, 2720], [x, 2700]]
        (sources / f"{name}.geojson").write_text(json.dumps({
            "type": "FeatureCollection", "features": [{
                "type": "Feature", "properties": {"id": name},
                "geometry": {"type": "Polygon", "coordinates": [ring]},
            }],
        }))
    (sources / "lod1.json").write_text('{"polygon":{"height":18},"odbl":{"height":10}}')
    monkeypatch.setattr(explorer, "_size", lambda _: pytest.fail("unexpected remote request"))
    yield service
    service.close()


@pytest.mark.parametrize("payload", [
    dict(bbox=[179, -1, -179, 1]), dict(bbox=[-179, 0, 179, 0.1]),
    dict(bbox=[1, 1, 1.5, 1.1]), dict(bbox=[1, 1, 1.01, 1.01], radius_m=50),
    dict(AREA, radius_m=10001), dict(AREA, lon=179.999), dict(AREA, lat=88),
    dict(AREA, lat=False), dict(AREA, lat=float("nan")), dict(AREA, include_odbl="true"), dict(AREA, refine=1),
])
def test_reject_unsupported_area_before_index(library, payload, monkeypatch):
    monkeypatch.setattr(explorer, "load_tile_index", lambda _: pytest.fail("unexpected index request"))
    with pytest.raises(ValueError):
        library.estimate(payload)


def prepared(service):
    estimate = service.estimate(AREA)
    assert estimate["cached"] == estimate["files"] == 3
    assert estimate["bytes"] == 0
    assert not (service.library / estimate['key']).exists()
    job = service.prepare(estimate["token"])
    service.worker.join(10)
    assert service.describe()["job"]["status"] == "ready"
    return job["key"]


def test_default_selection_and_persistent_reuse(library):
    key = prepared(library)
    root = library.library / key
    meta = load_scene_metadata(root)
    assert meta["origin_wgs84"] == [0.025, 0.025]
    assert meta["building_count"] == 2
    # The full 4 km square includes two building-free measurement tiles.
    assert len(meta["default_tile_ids"]) == meta["tile_count"] == 4
    assert meta["gba"]["height_count"] == 2
    reopened = explorer.SceneExplorer(library.generated, library.home)
    assert reopened.estimate(dict(AREA, label="Other"))["ready"]
    assert reopened.estimate(dict(AREA, include_odbl=False))["key"] != key
    assert reopened.describe()["job"] is None
    assert not library.home.exists()


def test_refined_scene_and_original_can_coexist(library):
    import hashlib

    key = prepared(library)
    refined = library.estimate(AREA)
    original = library.estimate(dict(AREA, refine=False))
    legacy = json.dumps([original["bounds"], AREA["lon"], AREA["lat"], True, 1]).encode()
    assert original["key"] == "gba-" + hashlib.sha256(legacy).hexdigest()[:24]
    assert original["key"] != key and not original["ready"] and not original["refine"]
    assert refined["ready"] and refined["refine"]
    library.prepare(original["token"])
    library.worker.join(10)
    assert library.estimate(dict(AREA, refine=False))["ready"]
    scenes = {scene["key"]: scene for scene in library.describe()["scenes"]}
    assert scenes["home"]["lod1_quality"] is None
    for scene_id, expected in [(key, True), (original["key"], False)]:
        quality = scenes[scene_id]["lod1_quality"]
        assert quality["refined"] is expected and quality["solids"] == 2
        assert "changes" not in quality


def test_legacy_full_and_on_demand_have_distinct_identities(library, monkeypatch):
    key = prepared(library)
    assert library.estimate(dict(AREA, access="full"))["key"] == key
    # The same bounds have an official scene, but still require a separate review.
    def unavailable(selection):
        raise explorer.GbaSourceError("No hosted data")

    monkeypatch.setattr(explorer, "review_tiles", unavailable)
    with pytest.raises(ValueError, match="No hosted data"):
        library.estimate(dict(AREA, access="on_demand"))


def test_estimate_missing_files_and_changed_cache(library, monkeypatch):
    path = library.cache / "tiles" / TILE
    (path / "polygon.geojson").unlink()
    monkeypatch.setattr(explorer, "_size", lambda _: 1234)
    result = library.estimate({"bbox": [0.01, 0.01, 0.03, 0.03]})
    assert (result["bytes"], result["cached"], result["unknown"]) == (1234, 2, 0)
    (path / "lod1.json").unlink()
    with pytest.raises(ValueError, match="cache changed"):
        library.prepare(result["token"])
    with pytest.raises(ValueError):
        library.prepare("../../scene")
    monkeypatch.setattr(explorer, "_size", lambda _: None)
    assert library.estimate(AREA)["unknown"] == 2


def test_cancel_is_atomic_and_retryable(library, monkeypatch):
    entered = Event()
    resume = Event()
    def pause(**kwargs):
        entered.set()
        resume.wait(5)
        kwargs["progress_cb"](0.3, "test")
    with monkeypatch.context() as patch:
        patch.setattr(explorer, "build_gba_scene", pause)
        plan = library.estimate(AREA)
        job = library.prepare(plan["token"])
        assert entered.wait(5)
        with pytest.raises(SceneConflict, match="Wait"):
            library.clean_cache("ignored")
        assert library.prepare(plan["token"])["id"] == job["id"]
        with pytest.raises(ValueError, match="Another"):
            library.prepare(library.estimate(dict(AREA, radius_m=100))["token"])
        assert library.cancel(job["id"])["status"] == "cancelling"
        resume.set()
        library.worker.join(5)
        assert library.describe()["job"]["status"] == "cancelled"
        assert not list(library.library.iterdir())
    assert prepared(library) == plan["key"]


def test_failed_import_never_publishes(library):
    plan = library.estimate(dict(AREA, radius_m=10))
    library.prepare(plan["token"])
    library.worker.join(5)
    assert library.describe()["job"]["status"] == "failed"
    assert len(library.describe()["scenes"]) == 1


def test_delete_undo_and_rebuild(library):
    plan = library.estimate(AREA)
    key = prepared(library)
    root = library.library / key
    scene = library.describe()["scenes"][1]
    generation = scene["generation"]
    assert scene["size_bytes"] == sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
    assert scene["removal"] == "delete"
    assert library.describe(key)["scenes"][1]["removal"] is None
    for target, version, action, active in (
        ("home", None, "delete", key), (key, generation, "delete", key),
        (key, "f" * 32, "delete", "home"), (key, generation, "hide", "home"),
        ("../gba-cache", generation, "hide", "home"),
    ):
        with pytest.raises(SceneConflict):
            library.remove(target, version, action, active)
    assert root.exists()

    token = library.remove(key, generation, "delete", "home")
    assert not root.exists()
    assert library.describe()["job"] is None
    assert (library.cache / "tiles" / TILE / "polygon.geojson").exists()
    with pytest.raises(ValueError, match="Review"):
        library.prepare(plan["token"])
    with pytest.raises(SceneConflict):
        library.remove(key, generation, "delete", "home")
    with pytest.raises(SceneConflict):
        library.restore("../../scene")
    library.close()

    reopened = explorer.SceneExplorer(library.generated, library.home)
    try:
        item, = reopened.describe()["removed"]
        assert item["token"] == token and 0 < item["remaining_ms"] <= 30000
        assert reopened.restore(token) == key
        assert reopened.estimate(AREA)["ready"]
        token = reopened.remove(key, generation, "delete", "home")
        assert prepared(reopened) == key
        assert reopened.describe()["removed"] == []
        with pytest.raises(SceneConflict, match="recreated"):
            reopened.restore(token)
        with pytest.raises(SceneConflict, match="changed"):
            reopened.remove(key, generation, "delete", "home")
        assert root.exists()
    finally:
        reopened.close()


def test_other_server_protects_startup_and_open_scenes(library):
    key = prepared(library)
    root = library.library / key
    generation = load_scene_metadata(root)["generation_id"]
    for home in (root, library.home):
        other = explorer.SceneExplorer(library.generated, home)
        try:
            if home != root:
                with other.opening(key, root):
                    pass
            with pytest.raises(SceneConflict, match="in use"):
                library.remove(key, generation, "delete", "home")
            assert root.exists()
        finally:
            other.close()
    assert library.remove(key, generation, "delete", "home")


def test_external_scene_hide_is_reversible_and_never_edits_files(library):
    key = prepared(library)
    root = library.generated / "cli-import"
    (library.library / key).rename(root)
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    scene = library.describe()["scenes"][1]
    assert scene["removal"] == "hide"
    with pytest.raises(SceneConflict):
        library.remove(scene["key"], scene["generation"], "delete", "home")
    token = library.remove(scene["key"], scene["generation"], "hide", "home")
    other = explorer.SceneExplorer(library.generated, library.home)
    try:
        assert len(other.scenes()) == 1
        assert other.describe()["removed"][0]["remaining_ms"] is None
        assert other.restore(token) == scene["key"]
        assert library.describe()["scenes"][1] == scene
        assert before == {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    finally:
        other.close()


@pytest.mark.parametrize("extra", [False, True])
def test_cleanup_revalidates_ownership_and_preserves_unrelated_data(library, monkeypatch, extra):
    now = scene_library._now_ms()
    monkeypatch.setattr(scene_library, "_now_ms", lambda: now)
    key = prepared(library)
    root = library.library / key
    generation = load_scene_metadata(root)["generation_id"]
    unrelated = root / "notes.txt"
    unrelated.write_text("keep")
    with pytest.raises(SceneConflict, match="Unrecognized"):
        library.remove(key, generation, "delete", "home")
    assert unrelated.read_text() == "keep"
    unrelated.unlink()
    if os.name != "nt":
        unrelated.symlink_to(library.cache, target_is_directory=True)
        with pytest.raises(SceneConflict, match="Unrecognized"):
            library.remove(key, generation, "delete", "home")
        unrelated.unlink()
    token = library.remove(key, generation, "delete", "home")
    trash, = library.library.glob(".deleted-*")
    if extra:
        (trash / "notes.txt").write_text("keep")
    now += 30001
    with pytest.raises(SceneConflict, match="expired"):
        library.restore(token)
    library._cleanup()
    assert trash.exists() == extra
    assert library.describe()["removed"] == []
    assert library.cache.exists()


def test_cleanup_resumes_after_server_restart(library, monkeypatch):
    key = prepared(library)
    generation = load_scene_metadata(library.library / key)["generation_id"]
    library.remove(key, generation, "delete", "home")
    library.close()
    now = scene_library._now_ms() + 31000
    monkeypatch.setattr(scene_library, "_now_ms", lambda: now)
    other = explorer.SceneExplorer(library.generated, library.home)
    try:
        other._timer.join(timeout=5)
        assert not list(library.library.glob(".deleted-*"))
        assert other.estimate(AREA)["cached"] == 3
    finally:
        other.close()


def test_names_are_library_only_and_persist_across_undo(library):
    key = prepared(library)
    root = library.library / key
    original = (root / "scene_metadata.json").read_bytes()
    item = library.describe()["scenes"][1]
    assert item["can_rename"] and item["source_tiles"] == [TILE]
    assert item["bounds"] == load_scene_metadata(root)["gba"]["selection_wgs84"]
    assert item["odbl"] and not library.describe()["scenes"][0]["can_rename"]
    for label in ("  ", "a"*81, "new\nname", None):
        with pytest.raises(ValueError):
            library.rename(key, item["generation"], item["label"], label)
    for invalid in ("home", "../scene", "local-../scene"):
        with pytest.raises(SceneConflict):
            library.rename(invalid, item["generation"], item["label"], "Test")
    library.rename(key, item["generation"], item["label"], "  深圳南山  ")
    assert (root / "scene_metadata.json").read_bytes() == original
    with pytest.raises(SceneConflict):
        library.rename(key, item["generation"], item["label"], "Old tab")
    with pytest.raises(SceneConflict):
        library.rename(key, "e"*32, "深圳南山", "Stale")
    token = library.remove(key, item["generation"], "delete", "home")
    assert library.describe()["removed"][0]["label"] == "深圳南山"
    library.restore(token)
    other = explorer.SceneExplorer(library.generated, library.home)
    try:
        assert other.describe()["scenes"][1]["label"] == "深圳南山"
    finally:
        other.close()
    library.remove(key, item["generation"], "delete", "home")
    assert prepared(library) == key
    assert library.describe()["scenes"][1]["label"] == item["label"]


def unused_files(library):
    root = library.cache / "tiles" / "w005_n55_e000_n50"
    root.mkdir(parents=True)
    files = [root / name for name in ("lod1.json", "polygon.geojson.part", "polygon.geojson.part.etag")]
    for path in files:
        path.write_bytes(b"1234")
    return files


def test_cache_cleanup_handles_shared_sources_and_pending_deletions(library):
    key = prepared(library)
    scene = library.describe()["scenes"][1]
    shared = library.cache / "tiles" / TILE / "polygon.geojson"
    protected = next((library.cache / "merged").glob(key+"-*.geojson"))
    files = unused_files(library)
    unowned = files[0].parent / "notes.json"
    unowned.write_text("keep")
    extra = library.cache / "merged" / ("gba-"+"1"*24+"-"+"2"*64+".geojson")
    extra.write_bytes(b"obsolete")
    if os.name != "nt":
        link = files[0].parent / "odbl.geojson"
        link.symlink_to(shared)
    token = library.remove(key, scene["generation"], "delete", "home")
    summary = library.storage()
    assert summary["pending_bytes"] == scene["size_bytes"]
    assert summary["partial_bytes"] == 4
    assert summary["unused_files"] == 4 and summary["unused_bytes"] == 20
    assert summary["cache_bytes"] > summary["unused_bytes"]
    assert summary["disk_bytes"] >= summary["free_bytes"] > 0
    assert library.clean_cache(summary["revision"]) == 20
    assert all(not path.exists() for path in files + [extra])
    assert shared.exists() and protected.exists() and unowned.read_text() == "keep"
    if os.name != "nt":
        assert link.is_symlink()
    assert (library.cache / "representative_lod1.geojson").exists()
    assert library.storage()["unused_bytes"] == 0
    assert library.restore(token) == key
    assert library.storage()["scenes_bytes"] == scene["size_bytes"]


def test_cleanup_detects_locks_replacements_and_stale_estimates(library):
    plan = library.estimate(AREA)
    part, *others = unused_files(library)
    lock = part.with_name(part.name + ".lock")
    lock.mkdir()
    snapshot = library.storage()
    lock.rmdir()
    with pytest.raises(SceneConflict, match="changed"):
        library.clean_cache(snapshot["revision"])
    snapshot = library.storage()
    part.write_bytes(b"updated")
    with pytest.raises(SceneConflict, match="changed"):
        library.clean_cache(snapshot["revision"])
    assert part.exists() and all(p.exists() for p in others)
    snapshot = library.storage()
    with use_cache(library.cache):
        with pytest.raises(SceneConflict, match="busy"):
            library.clean_cache(snapshot["revision"])
    with library.estimating:
        with pytest.raises(SceneConflict, match="Wait"):
            library.clean_cache(snapshot["revision"])
    library.clean_cache(snapshot["revision"])
    with pytest.raises(ValueError, match="Review"):
        library.prepare(plan["token"])


def test_hidden_import_protects_downloads_and_keeps_name(library):
    key = prepared(library)
    external = library.generated / "import"
    (library.library / key).rename(external)
    item = library.describe()["scenes"][1]
    original = (external / "scene_metadata.json").read_bytes()
    library.rename(item["key"], item["generation"], item["label"], "Paris")
    token = library.remove(item["key"], item["generation"], "hide", "home")
    assert library.storage()["unused_bytes"] == 0
    assert library.storage()["scenes_bytes"] == item["size_bytes"]
    assert library.describe()["removed"][0]["label"] == "Paris"
    library.restore(token)
    assert library.describe()["scenes"][1]["label"] == "Paris"
    assert (external / "scene_metadata.json").read_bytes() == original


def test_cache_cleanup_requires_known_provenance(library):
    key = prepared(library)
    path = library.library / key / "scene_metadata.json"
    meta = json.loads(path.read_text())
    del meta["gba"]["tile_ids"]
    path.write_text(json.dumps(meta))
    snapshot = library.storage()
    assert snapshot["blocked"] and not snapshot["unused_files"]
    with pytest.raises(SceneConflict):
        library.clean_cache(snapshot["revision"])


def test_new_download_lock_aborts_cleanup_before_removing_any_file(library):
    paths = unused_files(library)
    files = inventory(library.cache, [])
    with use_cache(library.cache, cleaning=True):
        (paths[0].parent / "polygon.geojson.lock").mkdir()
        with pytest.raises(FileExistsError):
            clear_unused(library.cache, files)
    assert all(path.exists() for path in paths)
    assert not (paths[0].parent / "lod1.json.lock").exists()
    assert (library.cache / "tiles" / TILE / "polygon.geojson").is_file()


def test_cache_review_is_invalid_after_publishing_a_scene(library):
    review = library.storage()
    assert review["unused_files"] == 3
    key = prepared(library)
    with pytest.raises(SceneConflict, match="changed"):
        library.clean_cache(review["revision"])
    assert library.storage()["unused_files"] == 0
    assert (library.cache / "tiles" / TILE / "lod1.json").is_file()
    (library.library / key / "scene_metadata.json").write_text("broken")
    with pytest.raises(SceneConflict, match="references"):
        library.clean_cache(review["revision"])


@pytest.mark.skipif(os.name == "nt", reason="Requires unprivileged directory symlinks")
def test_cache_cleanup_skips_unrecognized_and_linked_trees(library, tmp_path):
    external = tmp_path / "unrelated"
    external.mkdir()
    keep = external / "lod1.json"
    keep.write_text("private")
    (library.cache / "tiles" / "w005_n55_e000_n50").symlink_to(external, target_is_directory=True)
    unknown = library.cache / "tiles" / "other"
    unknown.mkdir()
    (unknown / "lod1.json").write_text("private")
    review = library.storage()
    assert review["unused_files"] == 3
    library.clean_cache(review["revision"])
    assert keep.read_text() == (unknown / "lod1.json").read_text() == "private"


def test_server_switch_and_stale_clients(library, monkeypatch, tmp_path):
    first = prepared(library)
    second = library.estimate(dict(AREA, include_odbl=False))
    library.prepare(second["token"])
    library.worker.join(10)
    monkeypatch.setattr(config, "SCENE_ROOT", library.library / first)
    monkeypatch.setattr(config, "GENERATED_ROOT", library.generated)
    monkeypatch.setattr(config, "DEEPMIMO_JOB_ROOT", tmp_path / "exports")
    state = AppState()
    server = ThreadingHTTPServer(("127.0.0.1", 0), RequestHandler)
    server.app_state = state
    Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/api/"
    try:
        original = state.scene_token
        key = second["key"]
        with pytest.raises(ValueError):
            state.activate("../scene", original)
        with monkeypatch.context() as patch:
            patch.setattr(state.job_manager, "has_active_jobs", lambda: True)
            with pytest.raises(SceneNotReady, match="active"):
                state.activate(key, original)
        coverage = library.library / key / "coverage.json"
        saved = coverage.read_bytes()
        coverage.write_text("{}")
        with pytest.raises(ValueError):
            state.activate(key, original)
        assert state.scene_token == original
        coverage.write_bytes(saved)
        data = json.dumps({"key": key, "version": original}).encode()
        with pytest.raises(HTTPError) as error:
            urlopen(Request(url+"explorer/activate", data), timeout=5)
        assert error.value.code == 400
        with urlopen(Request(url+"explorer/activate", data, {
            "Content-Type": "application/json", "X-OAT-Explorer": "1",
        }), timeout=10) as response:
            assert json.load(response)["ok"]
        assert state.rt_runtime.status_dict()["status"] == "empty"
        assert state.deepmimo_job_manager.scene_root == library.library / key
        with urlopen(url+"scene/manifest", timeout=5) as response:
            updated = json.load(response)
            assert updated["scene_token"] != original
            assert updated["scene_id"] == key
            assert updated["scene_key"] == key
        for request in (
            Request(url+"scene/bundle/any?scene="+original),
            Request(url+"rt/scene-selection", b"{}", {"X-OAT-Scene": original}),
        ):
            with pytest.raises(HTTPError) as error:
                urlopen(request, timeout=5)
            assert error.value.code == 409

        def manage(action, **payload):
            request = Request(url+"explorer/"+action, json.dumps(payload).encode(), {
                "Content-Type": "application/json", "X-OAT-Explorer": "1",
            })
            with urlopen(request, timeout=5) as response:
                return json.load(response)

        generation = load_scene_metadata(library.library / key)["generation_id"]
        with pytest.raises(HTTPError) as error:
            manage("delete", version=state.scene_token, key=key, generation=generation)
        assert error.value.code == 409
        assert state.activate("home", state.scene_token)["ok"]
        assert state.manifest.scene_id == first
        with pytest.raises(HTTPError) as error:
            manage("delete", version=original, key=key, generation=generation)
        assert error.value.code == 409
        deleted = manage("delete", version=state.scene_token, key=key, generation=generation)
        assert deleted["active"] == "home" and len(deleted["scenes"]) == 1
        assert library.describe()["job"] is None
        restored = manage("restore", version=state.scene_token, token=deleted["token"])
        assert restored["removed"] == [] and restored["scenes"][1]["key"] == key
        assert state.manifest.scene_id == first
        saved = restored["scenes"][1]
        renamed = manage("rename", version=state.scene_token, key=key, generation=generation,
                         previous=saved["label"], label="Renamed")
        assert renamed["scenes"][1]["label"] == "Renamed"
        unused_files(library)
        with urlopen(url+"explorer/storage", timeout=5) as response:
            storage = json.load(response)
        assert storage["unused_bytes"] == 12
        with pytest.raises(HTTPError) as error:
            manage("clear-cache", version=original, revision=storage["revision"])
        assert error.value.code == 409
        cleared = manage("clear-cache", version=storage["version"], revision=storage["revision"])
        assert cleared["unused_bytes"] == 0 and cleared["cleared_bytes"] == 12
        assert state.manifest.scene_id == first
    finally:
        server.shutdown()
        server.server_close()
        state.close()
