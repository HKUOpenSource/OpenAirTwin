"""Local-only Explorer regressions. No public datasets or basemap required."""
import json
from threading import Event, Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from backend import config
from backend.rt.runtime import SceneNotReady
from backend.scene import explorer
from backend.scene.scene_catalog import load_scene_metadata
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
        assert state.activate("home", state.scene_token)["ok"]
        assert state.manifest.scene_id == first
    finally:
        server.shutdown()
        server.server_close()
        state.close()
