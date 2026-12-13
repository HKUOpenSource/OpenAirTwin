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
    dict(AREA, lat=False), dict(AREA, lat=float("nan")), dict(AREA, include_odbl="true"),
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
    # Two occupied tiles plus the centre ground tile for the default devices.
    assert len(meta["default_tile_ids"]) == meta["tile_count"] == 3
    assert meta["gba"]["height_count"] == 2
    reopened = explorer.SceneExplorer(library.generated, library.home)
    assert reopened.estimate(dict(AREA, label="Other"))["ready"]
    assert reopened.estimate(dict(AREA, include_odbl=False))["key"] != key
    assert reopened.describe()["job"] is None
    assert not library.home.exists()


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
    finally:
        server.shutdown()
        server.server_close()
        state.close()
