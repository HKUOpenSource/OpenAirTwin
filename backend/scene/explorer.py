"""Explicit, server-local GBA preparation. Browsing never changes the active scene."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
import errno
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import threading
import time
import urllib.request
from uuid import uuid4

from backend.scene.gba_cache import clear_unused, inventory, use_cache
from backend.scene.gba_import import build_gba_scene, build_on_demand_scene, cached_selection, rebuild_selection
from backend.scene.gba_parquet import ParquetTile, review_tiles
from backend.scene.gba_source import (
    GbaSelection, GbaSourceError, GbaTile, USER_AGENT,
    cached_json_is_usable, load_tile_index, resolve_tiles, tile_sources,
)
from backend.scene.geodesy import LocalFrame
from backend.scene.geojson_buildings import GeoJsonBuildOptions
from backend.scene.scene_library import SceneConflict, SceneLibrary, scene_size
from backend.scene.scene_publish import exclusive_writer


MAX_SPAN_M = 20000
SPACE_RESERVE = 512 * 1024**2
ACTIVE = ("preparing", "cancelling")
LOW_SPACE = "Not enough disk space. Free up space and retry."


@contextmanager
def _local_storage():
    """Translate OS-level write failures as well as the preflight space check."""
    try:
        yield
    except OSError as exc:
        if exc.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)):
            raise ValueError(LOW_SPACE) from exc
        if isinstance(exc, PermissionError):
            raise ValueError("Cannot access scene storage. Check folder permissions and retry.") from exc
        raise


class Cancelled(Exception):
    pass


def _number(value) -> float:
    if type(value) not in (int, float) or not -1e7 < value < 1e7:
        raise ValueError("Enter finite WGS84 coordinates and a valid radius.")
    return float(value)


def area(payload: dict) -> GbaSelection:
    if "bbox" in payload:
        bbox = payload["bbox"]
        if not isinstance(bbox, list) or len(bbox) != 4 or "radius_m" in payload:
            raise ValueError("Select two corners of a rectangle.")
        selection = GbaSelection.from_bbox(*map(_number, bbox))
        # A local projection alone cannot distinguish a thin box from a near-global one.
        if selection.east - selection.west > 3 or selection.north - selection.south > 1:
            raise ValueError("Choose a local area, up to 20 km per side.")
        frame = LocalFrame(*selection.center)
        x, y = frame.project(selection.west, selection.south)
        u, v = frame.project(selection.east, selection.north)
        if max(abs(x - u), abs(y - v)) > MAX_SPAN_M:
            raise ValueError("Choose a local area, up to 20 km per side.")
        return selection
    radius = _number(payload.get("radius_m"))
    if not 1 <= radius <= MAX_SPAN_M / 2:
        raise ValueError("Half-width must be between 1 and 10,000 metres.")
    return GbaSelection.from_center_radius_m(_number(payload.get("lon")), _number(payload.get("lat")), radius)


def _size(url: str) -> int | None:
    try:
        request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=6) as response:
            size = int(response.headers.get("Content-Length", 0))
            return size if size > 0 else None
    except (OSError, ValueError):
        return None


@dataclass(frozen=True)
class Plan:
    key: str
    label: str
    selection: GbaSelection
    odbl: bool
    tiles: tuple[GbaTile, ...]
    cached: tuple[Path, ...]
    required: int
    expires: float
    parquet: tuple[ParquetTile, ...] = ()
    refine: bool = True
    provenance: dict | None = None

    @property
    def index_bytes(self) -> int:
        return sum(tile.index_bytes for tile in self.parquet)


class SceneExplorer(SceneLibrary):
    def __init__(self, generated: Path, home: Path):
        super().__init__(generated, home)
        self.cache = self.generated / "gba-cache"
        self.plans: dict[str, Plan] = {}
        self.job: dict | None = None
        self.cancelled = threading.Event()
        self.worker: threading.Thread | None = None
        self.last_space_check = 0.0
        self.estimating = threading.Lock()

    def describe(self, active="home"):
        with self.lock:
            catalog = super().describe(active)
            if self.job and self.job["status"] == "ready" and not any(
                scene["key"] == self.job["key"] for scene in catalog["scenes"]
            ):
                self.job = None  # Removed by another server using this library.
            return dict(catalog, job=self.job.copy() if self.job else None)

    def remove(self, key, generation, action, active):
        with self.lock:
            if self.job and self.job["key"] == key and self.job["status"] in ACTIVE:
                raise SceneConflict("Cancel preparation first.")
            token = super().remove(key, generation, action, active)
            self.plans = {k: plan for k, plan in self.plans.items() if plan.key != key}
            if self.job and self.job["key"] == key:
                self.job = None
            return token

    def restore(self, token):
        with self.lock:
            if self.job and self.job["status"] in ACTIVE:
                pending = self._catalog()[1]
                if any(handle == token and key == self.job["key"] for handle, key, *_ in pending):
                    raise SceneConflict("This area is being prepared.")
            return super().restore(token)

    def _cache_inventory(self):
        entries, removed = self._catalog(for_storage=True)
        metadata = [meta for _, _, meta in entries]
        metadata.extend(meta for _, _, _, meta, _ in removed)
        return inventory(self.cache, metadata), entries, removed

    def storage(self):
        with self.lock:
            files, entries, removed = self._cache_inventory()
            # Include hidden imports in the disk total. Undoable scenes still occupy disk.
            sizes = [scene_size(root) for _, root, _ in entries if root.exists()]
            pending = [scene_size(root) for _, _, root, _, _ in removed]
            usage = shutil.disk_usage(self.generated if self.generated.exists() else self.generated.parent)
            return dict(
                scenes_bytes=None if None in sizes else sum(sizes),
                pending_bytes=None if None in pending else sum(pending),
                cache_bytes=files.total, free_bytes=usage.free, disk_bytes=usage.total,
                unused_bytes=files.reclaimable, unused_files=len(files.candidates), partial_bytes=files.partial_bytes,
                revision=files.revision, blocked=files.blocked or self.library.is_symlink(),
            )

    def clean_cache(self, revision):
        with self.lock:
            if self.estimating.locked() or (self.job and self.job["status"] in ACTIVE):
                raise SceneConflict("Wait for preparation to finish.")
            if self.library.is_symlink() or self.cache.is_symlink() or not self.cache.is_dir():
                raise SceneConflict("Download cache unavailable.")
            try:
                with use_cache(self.cache, cleaning=True):
                    files, _, _ = self._cache_inventory()
                    if files.blocked or not files.candidates or revision != files.revision:
                        raise SceneConflict("Cache changed. Review storage again.")
                    clear_unused(self.cache, files)
                    self.plans = {token: plan for token, plan in self.plans.items()
                                  if not any(path in files.candidates for path in plan.cached)}
                    return files.reclaimable
            except OSError as exc:
                raise SceneConflict("Cache busy or unavailable. Refresh storage and retry.") from exc

    def estimate(self, payload: dict):
        selection = area(payload)
        access = payload.get("access", "full")
        if access not in ("full", "on_demand"):
            raise ValueError("Choose On demand or Full download.")
        refine = payload.get("refine", True)
        if not isinstance(refine, bool):
            raise ValueError("Choose whether to refine footprints.")
        odbl = payload.get("include_odbl", True)
        label = payload.get("label", "")
        if not isinstance(odbl, bool) or not isinstance(label, str) or len(label) > 80:
            raise ValueError("Use a short scene name and a valid ODbL choice.")
        if access == "on_demand" and not odbl:
            raise ValueError("Choose Full download to exclude ODbL footprints.")
        lon, lat = selection.center
        bounds = [selection.west, selection.south, selection.east, selection.north]
        # Unrefined requests still find scenes generated by previous versions.
        settings = [bounds, lon, lat, odbl, 1 if access == "full" else "on_demand-v1"]

        def scene_key(version):
            values = settings + [version] if version else settings
            return "gba-" + hashlib.sha256(json.dumps(values).encode()).hexdigest()[:24]

        # Keep earlier meshes readable. Only reuse their verified source data.
        original, current = scene_key(None), scene_key("refine-v3")
        legacy = (scene_key("refine-v2"), scene_key("refine-v1"))
        key = current if refine else original
        siblings = (*legacy, original) if refine else (current, *legacy)
        scenes = {k: meta for k, _, meta in self.scenes()}
        if key in scenes:
            return {"key": key, "ready": True, "bounds": bounds, "access": access, "refine": refine}
        if not self.estimating.acquire(blocking=False):
            raise ValueError("Another estimate is running. Try again shortly.")
        parquet = ()
        tiles = ()
        cached = ()
        provenance = None
        local = None
        try:
            for sibling in siblings:
                local = cached_selection(self.cache, sibling, scenes.get(sibling, {}), bounds, access, odbl)
                if local:
                    break
            if local:
                path, provenance = local
                cached = (path,)
                tile_ids = provenance["tile_ids"]
                sizes = []
                file_count = 1
            elif access == "on_demand":
                parquet = review_tiles(selection)
                sizes = [t.download_bytes for t in parquet]
                tile_ids = [t.tile_id for t in parquet]
                file_count = len(parquet)
            else:
                tiles = resolve_tiles(selection, load_tile_index(self.cache))
                tile_ids = [t.tile_id for t in tiles]
                files = [source for tile in tiles for source in tile_sources(tile, self.cache, odbl).values()]
                cached = tuple(path for _, path in files if cached_json_is_usable(path))
                file_count = len(files)
                with ThreadPoolExecutor(max_workers=4) as pool:
                    sizes = list(pool.map(_size, [url for url, path in files if path not in cached]))
        except (OSError, GbaSourceError) as exc:
            if access == "on_demand":
                raise ValueError(str(exc)) from exc
            raise ValueError(f"Cannot resolve the official GBA index. {exc}") from exc
        finally:
            self.estimating.release()
        required = sum(size or 0 for size in sizes)
        with _local_storage():
            self.generated.mkdir(parents=True, exist_ok=True)
            free = shutil.disk_usage(self.generated).free
        plan = Plan(key, " ".join(label.split()) or f"{lat:.5f}, {lon:.5f}", selection, odbl,
                    tiles, cached, required, time.monotonic() + 900, parquet, refine=refine,
                    provenance=provenance)
        token = uuid4().hex
        with self.lock:
            self.plans = {k: p for k, p in self.plans.items() if p.expires > time.monotonic()}
            # Completed reviews hold compressed indexes only, never data pages.
            while self.plans and (len(self.plans) >= 16 or
                    sum(p.index_bytes for p in self.plans.values()) + plan.index_bytes > 32 * 1024**2):
                self.plans.pop(next(iter(self.plans)))
            self.plans[token] = plan
        return dict(key=key, ready=False, access=access, refine=refine, bounds=bounds, token=token, tiles=tile_ids,
                    cached=len(cached), files=file_count, bytes=required, unknown=sizes.count(None),
                    index_bytes=plan.index_bytes, groups=sum(len(b.groups) for t in parquet for b in t.blocks),
                    free=free, enough=free >= required + SPACE_RESERVE)

    def prepare(self, token: str):
        with self.lock, _local_storage():
            plan = self.plans.get(str(token))
            if not plan or plan.expires < time.monotonic():
                raise ValueError("Review this area again before preparing it.")
            if self.job and self.job["status"] in ACTIVE:
                if self.job["key"] == plan.key:
                    return self.job.copy()
                raise ValueError("Another scene is being prepared. Wait or cancel it first.")
            if self.library.is_symlink() or (self.library / plan.key).exists():
                raise ValueError("Check My scenes or review this area again.")
            if (plan.provenance and (self.cache.is_symlink() or plan.cached[0].parent.is_symlink()
                                     or plan.cached[0].is_symlink())):
                raise ValueError("Local cache changed. Review this area again.")
            if any(not cached_json_is_usable(path) for path in plan.cached):
                raise ValueError("Local cache changed. Review this area again.")
            if shutil.disk_usage(self.generated).free < plan.required + SPACE_RESERVE:
                raise ValueError(LOW_SPACE)
            self.library.mkdir(exist_ok=True)
            self.cancelled.clear()
            self.last_space_check = 0.0
            self.job = dict(id=uuid4().hex, key=plan.key, label=plan.label, status="preparing",
                            progress=0, message="Preparing source data")
            self.worker = threading.Thread(target=self._run, args=(plan,), daemon=True)
            self.worker.start()
            return self.job.copy()

    def cancel(self, job_id):
        with self.lock:
            if not self.job or self.job["id"] != job_id:
                raise ValueError("Unknown preparation job.")
            if self.job["status"] in ACTIVE:
                self.cancelled.set()
                self.job.update(status="cancelling", message="Stopping at the next checkpoint")
            return self.job.copy()

    def close(self):
        super().close()
        self.cancelled.set()
        if self.worker:
            self.worker.join(timeout=5)

    def _progress(self, fraction, message):
        if time.monotonic() - self.last_space_check > 0.5:
            if shutil.disk_usage(self.generated).free < SPACE_RESERVE:
                raise ValueError(LOW_SPACE)
            self.last_space_check = time.monotonic()
        with self.lock:
            if self.cancelled.is_set():
                raise Cancelled
            self.job.update(progress=max(self.job["progress"], min(0.99, fraction)), message=message)

    def _run(self, plan: Plan):
        try:
            with (_local_storage(), use_cache(self.cache),
                  tempfile.TemporaryDirectory(dir=self.library, prefix=".building-") as tmp):
                root = Path(tmp) / "scene"
                lon, lat = plan.selection.center
                options = GeoJsonBuildOptions(
                    input_path=self.cache, scene_root=root, center_lon=lon, center_lat=lat,
                    scene_id=plan.key, scene_label=plan.label, place_label=plan.label,
                    tile_size_m=2000, tile_prefix="gba", select_all_tiles=True, refine=plan.refine,
                )
                if plan.provenance is not None:
                    rebuild_selection(plan.cached[0], plan.provenance, options, self._progress)
                elif plan.parquet:
                    build_on_demand_scene(
                        selection=plan.selection, tiles=plan.parquet, cache=self.cache, options=options,
                        progress_cb=self._progress, feature_limit=100000,
                    )
                else:
                    build_gba_scene(
                        selection=plan.selection, tiles=plan.tiles, cache=self.cache, options=options,
                        progress_cb=self._progress, feature_limit=100000, include_odbl=plan.odbl,
                    )
                with self.lock:
                    if self.cancelled.is_set():
                        raise Cancelled
                    with exclusive_writer(self.library / f".{plan.key}.import-lock"):
                        destination = self.library / plan.key
                        if destination.exists() or destination.is_symlink():
                            raise SceneConflict("This area already exists. Check My scenes.")
                        root.rename(destination)
                    self.job.update(status="ready", progress=1, message="Ready to open")
        except Cancelled:
            with self.lock:
                self.job.update(status="cancelled", message="Preparation cancelled")
        except Exception as exc:
            with self.lock:
                self.job.update(status="failed", message=str(exc) or "Preparation failed")
