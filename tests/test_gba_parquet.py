"""Exercise real GeoParquet pages and the Explorer with a local HTTP range double."""

import errno
from io import BytesIO
import json
from pathlib import Path
from urllib.error import HTTPError, URLError

import pyarrow as pa
from pyarrow import parquet as pq
import pytest
from shapely.geometry import MultiPolygon, Polygon, box

from backend.scene import explorer, gba_parquet as source
from backend.scene.gba_source import GbaSourceError
from backend.scene.geodesy import wgs84_to_web_mercator
from backend.scene.scene_catalog import load_scene_metadata
from backend.scene.xml_catalog import load_scene_manifest

AREA = dict(bbox=[0.01, 0.01, 0.03, 0.03], access="on_demand")
TILE = "e000_n05_e005_n00"


def parquet(*, statistics=True, crs=False, invalid=False):
    # Include a straddler, an exact duplicate, different buildings with the
    # same id, an unrelated row inside a matching group, and an unrelated group.
    outside = box(1, 1, 1.001, 1.001)
    edge = box(0.0099, 0.02, 0.0101, 0.0202)
    rows = []
    for shape, height in [
        (outside, 25), (outside, 30), (edge, 18), (outside, 20),
        (box(0.022, 0.022, 0.0222, 0.0222), -999), (edge, 18),
    ]:
        rows.append(dict(
            source="3dglobfp", id="0", region="TST", height=float(height), var=2.5,
            geometry=b"bad" if invalid else shape.wkb, bbox=dict(zip(source.BBOX, shape.bounds)),
        ))
    column = {"encoding": "WKB", "geometry_types": ["Polygon"]}
    if crs:
        column["crs"] = {"id": {"authority": "EPSG", "code": 3857}}
    geo = {"version": "1.1.0", "primary_column": "geometry", "columns": {"geometry": column}}
    table = pa.Table.from_pylist(rows).replace_schema_metadata({b"geo": json.dumps(geo).encode()})
    data = BytesIO()
    pq.write_table(table, data, row_group_size=2, write_statistics=statistics)
    return data.getvalue()


class Remote:
    def __init__(self, data):
        self.data = data
        self.calls = []
        self.etag = '"version-1"'
        self.failure = None

    def __call__(self, request, timeout):
        assert request.full_url.startswith(source.DATA_ROOT + "/")
        assert request.get_header("Accept-encoding") == "identity"
        span = request.get_header("Range").removeprefix("bytes=")
        if span != "-8":
            assert request.get_header("If-match") == '"version-1"'
        size = len(self.data)
        if span.startswith("-"):
            start, end = size + int(span), size - 1
        else:
            start, end = map(int, span.split("-"))
        self.calls.append((request.full_url, start, end))
        if isinstance(self.failure, int):
            raise HTTPError(request.full_url, self.failure, "source error", {}, BytesIO())
        if self.failure == "offline":
            raise URLError("unreachable")
        response = BytesIO(self.data[start:end + (0 if self.failure == "short" else 1)])
        response.status = 206
        response.headers = {"ETag": self.etag, "Content-Range": f"bytes {start}-{end}/{size}"}
        if self.failure == "whole":
            response.status = 200
            response.read = lambda *_: pytest.fail("consumed a full response")
        if self.failure == "range":
            response.headers["Content-Range"] = f"bytes 0-{end}/{size}"
        if self.failure == "timeout":
            raise TimeoutError
        return response


@pytest.fixture
def client(tmp_path, monkeypatch):
    remote = Remote(parquet())
    monkeypatch.setattr(source.urllib.request, "urlopen", remote)
    monkeypatch.setattr(explorer, "load_tile_index", lambda *_: pytest.fail("unexpected official download"))
    library = explorer.SceneExplorer(tmp_path / "generated", tmp_path / "home")
    yield library, remote
    library.close()


def finish(library, review):
    library.prepare(review["token"])
    library.worker.join(10)
    assert not library.worker.is_alive()
    return library.job


def test_review_reads_only_indexes_then_prepares_selected_rows_and_reuses_scene(client):
    library, remote = client
    review = library.estimate(AREA)
    assert review["access"] == "on_demand" and review["groups"] == 2
    assert len(remote.calls) == 2
    assert review["index_bytes"] == sum(end - start + 1 for _, start, end in remote.calls)
    assert review["unknown"] == 0 and review["tiles"] == [TILE]
    assert not library.library.exists()
    result = finish(library, review)
    assert result["status"] == "ready", result
    # Adjacent groups use a single request, leaving group 0 untouched.
    assert len(remote.calls) == 3
    _, start, end = remote.calls[-1]
    metadata = pq.read_metadata(BytesIO(remote.data))
    assert start == metadata.row_group(1).column(0).dictionary_page_offset
    assert review["bytes"] == end - start + 1
    scene = library.library / review["key"]
    assert load_scene_manifest(scene).meshes
    meta = load_scene_metadata(scene)
    assert meta["building_count"] == 2 and meta["origin_wgs84"] == [0.02, 0.02]
    assert review["refine"] and meta["lod1_quality"]["refined"]
    assert meta["lod1_quality"]["fallback"] == 1
    gba = meta["gba"]
    assert gba["source_counts"] == {"3dglobfp": 2} and gba["height_count"] == 1
    assert gba["access"] == "on_demand" and gba["odbl_polygons_included"]
    assert gba["parquet"][TILE]["row_groups"] == [1, 2]
    assert gba["download_bytes"] == review["bytes"] and gba["hosted_url"] == source.HOSTED_DATASET
    features = json.loads(Path(meta["source_geojson"]).read_bytes())["features"]
    assert [f["properties"]["height"] for f in features] == [18, None]
    assert min(x for x, _ in features[0]["geometry"]["coordinates"][0]) == pytest.approx(
        wgs84_to_web_mercator(0.0099, 0.02)[0]
    )
    assert library.estimate(AREA)["ready"] and len(remote.calls) == 3
    assert library.describe()["scenes"][1]["access"] == "on_demand"
    # A joined selection protects its merged file but does not pin an official tile.
    full = library.cache / "tiles" / TILE / "lod1.json"
    full.parent.mkdir(parents=True)
    full.write_text("{}")
    assert library.storage()["unused_files"] == 1
    token = library.remove(review["key"], meta["generation_id"], "delete", "home")
    assert library.storage()["unused_files"] == 1
    assert library.restore(token) == review["key"]


def test_cross_tile_review_and_deduplication(client):
    library, remote = client
    review = library.estimate(dict(AREA, bbox=[-0.01, 0.01, 0.03, 0.03]))
    assert review["tiles"] == ["w005_n05_e000_n00", TILE]
    assert len(remote.calls) == 4
    assert finish(library, review)["status"] == "ready"
    assert load_scene_metadata(library.library / review["key"])["building_count"] == 2
    assert review["bytes"] == sum(end - start + 1 for _, start, end in remote.calls[4:])


@pytest.mark.parametrize(("failure", "message"), [
    ("whole", "ranges are unavailable"),
    ("range", "Unexpected data range"),
    ("short", "Download interrupted"),
    ("timeout", "timed out"),
    ("offline", "Check your connection"),
    ("etag", "Building data changed"),
    (412, "Building data changed"),
    (416, "Building data changed"),
    (429, "Too many requests"),
    (503, "Try again later"),
    (404, "No on-demand tile"),
])
def test_stale_or_unsupported_ranges_stop_without_fallback_or_publication(client, failure, message):
    library, remote = client
    review = library.estimate(AREA)
    remote.failure = failure
    if failure == "etag":
        remote.etag = '"replaced"'
    result = finish(library, review)
    assert result["status"] == "failed" and message in result["message"]
    assert ("Full download" in result["message"]) == (failure in ("whole", 404))
    assert len(remote.calls) == 3 and not (library.library / review["key"]).exists()
    assert not list(library.cache.rglob("*.geojson"))


@pytest.mark.parametrize("case", ["statistics", "crs", "size", "range", "budget", "empty"])
def test_invalid_review_never_starts_data_requests(client, case, monkeypatch):
    library, remote = client
    data = AREA
    if case == "statistics":
        remote.data = parquet(statistics=False)
    if case == "crs":
        remote.data = parquet(crs=True)
    if case == "size":
        remote.data = b"\xff" * 4 + b"PAR1"
    if case == "range":
        remote.failure = "whole"
    if case == "budget":
        monkeypatch.setattr(source, "MAX_DOWNLOAD", 1)
    if case == "empty":
        data = dict(AREA, bbox=[2, 2, 2.01, 2.01])
    with pytest.raises(ValueError):
        library.estimate(data)
    assert len(remote.calls) <= 2 and not library.plans and not library.library.exists()


@pytest.mark.parametrize("changes", [{"include_odbl": False}, {"access": "http://example.org"}])
def test_access_is_server_controlled(client, changes):
    library, remote = client
    with pytest.raises(ValueError):
        library.estimate(dict(AREA, **changes))
    assert not remote.calls


def test_invalid_wkb_and_feature_limit_fail_before_merge(client, tmp_path):
    library, remote = client
    review = library.estimate(AREA)
    with pytest.raises(GbaSourceError, match="smaller area"):
        source.merge_parquet(explorer.area(AREA), library.plans[review["token"]].parquet,
                             tmp_path / "capped.geojson", 1, lambda *_: None)
    remote.data = parquet(invalid=True)
    result = finish(library, library.estimate(AREA))
    assert result["status"] == "failed" and "Invalid on-demand building data" in result["message"]
    assert not list(tmp_path.rglob("*.geojson"))


def test_multipart_and_interior_rings_are_preserved_for_the_importer():
    polygon = Polygon([(1, 1), (2, 1), (2, 2), (1, 2)], holes=[box(1.2, 1.2, 1.4, 1.4).exterior.coords])
    result = source._geometry(MultiPolygon([polygon, box(3, 3, 4, 4)]).wkb)
    assert result["type"] == "MultiPolygon"
    assert [len(part) for part in result["coordinates"]] == [2, 1]


def test_runtime_space_check_is_not_a_parquet_decoding_failure(client, monkeypatch):
    library, remote = client
    review = library.estimate(AREA)
    usage = explorer.shutil.disk_usage(library.generated)
    checks = iter([usage, usage._replace(free=0)])
    monkeypatch.setattr(explorer.shutil, "disk_usage", lambda _: next(checks))
    job = finish(library, review)
    assert job["status"] == "failed" and "disk space" in job["message"]
    assert "Full download" not in job["message"] and len(remote.calls) == 2
    assert not (library.library / review["key"]).exists()


def test_full_disk_while_writing_output_preserves_the_cause(client, monkeypatch):
    library, _ = client
    review = library.estimate(AREA)

    def disk_full(*args):
        raise OSError(errno.ENOSPC, "disk full")

    monkeypatch.setattr(source, "write_gba_features", disk_full)
    job = finish(library, review)
    assert job["status"] == "failed" and job["message"] == explorer.LOW_SPACE
    assert not list(library.cache.rglob("*.geojson"))


def test_progress_callback_errors_escape_unchanged(client, tmp_path):
    library, _ = client
    review = library.estimate(AREA)

    def stop(fraction, message):
        if fraction:
            raise ValueError("Local progress check stopped")

    with pytest.raises(ValueError, match="Local progress check stopped"):
        source.merge_parquet(explorer.area(AREA), library.plans[review["token"]].parquet,
                             tmp_path / "stop.geojson", 10, stop)


def test_offline_review_does_not_suggest_larger_download(client):
    library, remote = client
    remote.failure = "offline"
    with pytest.raises(ValueError, match="Check your connection") as error:
        library.estimate(AREA)
    assert "Full download" not in str(error.value) and not library.plans


def test_switching_refinement_uses_verified_local_selection(client):
    library, remote = client
    original = library.estimate(dict(AREA, refine=False))
    assert finish(library, original)["status"] == "ready"
    meta = load_scene_metadata(library.library / original["key"])
    source_path = Path(meta["source_geojson"])
    remote.calls.clear()
    next_review = library.estimate(AREA)
    assert next_review["cached"] == next_review["files"] == 1
    assert next_review["bytes"] == next_review["index_bytes"] == 0
    assert finish(library, next_review)["status"] == "ready"
    rebuilt = load_scene_metadata(library.library / next_review["key"])
    assert rebuilt["lod1_quality"]["refined"] and not meta["lod1_quality"]["refined"]
    assert not remote.calls and rebuilt["gba"] == meta["gba"]
    new_path = Path(rebuilt["source_geojson"])
    assert new_path != source_path and new_path.read_bytes() == source_path.read_bytes()
    assert library.storage()["unused_files"] == 0


def test_cache_change_after_review_cannot_silently_redownload_or_publish(client):
    library, remote = client
    review = library.estimate(AREA)
    assert finish(library, review)["status"] == "ready"
    source_path = Path(load_scene_metadata(library.library / review["key"])["source_geojson"])
    remote.calls.clear()
    other = library.estimate(dict(AREA, refine=False))
    source_path.write_bytes(source_path.read_bytes() + b" ")
    result = finish(library, other)
    assert result["status"] == "failed" and "verification" in result["message"]
    assert not remote.calls and not (library.library / other["key"]).exists()


@pytest.mark.parametrize("version", [1, 2])
def test_refine_upgrade_uses_cached_input_and_preserves_old_report(client, version):
    from dataclasses import replace
    import hashlib

    library, remote = client
    review = library.estimate(AREA)
    identity = [review["bounds"], 0.02, 0.02, True, "on_demand-v1", f"refine-v{version}"]
    old = "gba-" + hashlib.sha256(json.dumps(identity).encode()).hexdigest()[:24]
    token = review["token"]
    library.plans[token] = replace(library.plans[token], key=old)
    assert finish(library, review)["status"] == "ready"
    path = library.library / old / "scene_metadata.json"
    metadata = json.loads(path.read_text())
    q = metadata["lod1_quality"]
    q["version"] = version
    for key in ("layered_groups", "layered_buildings", "checked_meshes", "retained_reasons", "hidden_roof_m2"):
        del q[key]
    if version == 1:
        for key in ("covered_solids", "aligned_pairs", "snapped_corners", "resolved_overlaps", "overlap_area_m2"):
            del q[key]
    path.write_text(json.dumps(metadata))
    saved = path.read_bytes()
    remote.calls.clear()
    upgrade = library.estimate(AREA)
    assert upgrade["key"] != old and not upgrade["ready"] and upgrade["bytes"] == 0
    assert finish(library, upgrade)["status"] == "ready" and not remote.calls
    assert path.read_bytes() == saved
    reports = {s["key"]: s["lod1_quality"] for s in library.describe()["scenes"]}
    assert reports[old]["version"] == version and "checked_meshes" not in reports[old]
    assert ("overlap_area_m2" in reports[old]) == (version == 2)
    assert reports[upgrade["key"]]["version"] == 3 and reports[upgrade["key"]]["checked_meshes"] > 0
