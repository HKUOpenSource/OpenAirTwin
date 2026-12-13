"""Explicit, server-local GBA preparation. Browsing never changes the active scene."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import threading
import time
import urllib.request
from uuid import uuid4

from backend.scene.gba_import import build_gba_scene
from backend.scene.gba_source import (
    GbaSelection, GbaSourceError, GbaTile, USER_AGENT,
    cached_json_is_usable, load_tile_index, resolve_tiles, tile_sources,
)
from backend.scene.geodesy import LocalFrame
from backend.scene.geojson_buildings import GeoJsonBuildOptions
from backend.scene.scene_catalog import IMPORT_MARKER, load_scene_metadata


MAX_SPAN_M = 20000
SPACE_RESERVE = 512 * 1024**2
ACTIVE = ("preparing", "cancelling")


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


class SceneExplorer:
    def __init__(self, generated: Path, home: Path):
        self.generated = generated.resolve()
        self.home = home.resolve()
        self.cache = self.generated / "gba-cache"
        self.library = self.generated / "world-scenes"
        self.lock = threading.Lock()
        self.plans: dict[str, Plan] = {}
        self.job: dict | None = None
        self.cancelled = threading.Event()
        self.worker: threading.Thread | None = None
        self.last_space_check = 0.0
        self.estimating = threading.Lock()

    def scenes(self):
        """Discover importer-owned directories only. Keys are never interpreted as paths."""
        yield "home", self.home, load_scene_metadata(self.home)
        for parent in (self.library, self.generated):
            if not parent.is_dir() or parent.is_symlink():
                continue
            for root in sorted(parent.iterdir()):
                marker = root / IMPORT_MARKER
                if (root.name.startswith(".") or root.is_symlink() or not marker.is_file()
                        or marker.is_symlink() or (root / "scene_metadata.json").is_symlink()
                        or root == self.home):
                    continue
                try:
                    meta = load_scene_metadata(root)
                except (OSError, ValueError):
                    continue
                if meta.get("provider") != "globalbuildingatlas":
                    continue
                key = root.name if parent == self.library else "local-" + hashlib.sha256(root.name.encode()).hexdigest()[:24]
                if parent == self.library and (not key.startswith("gba-") or meta.get("scene_id") != key):
                    continue
                yield key, root, meta

    def describe(self):
        scenes = [
            dict(key=key, label=meta.get("label") or "Hong Kong · Open3D HK",
                 provider=meta.get("provider", "open3dhk"), buildings=meta.get("building_count"),
                 tiles=meta.get("tile_count"), center=meta.get("origin_wgs84"))
            for key, _, meta in self.scenes()
        ]
        with self.lock:
            return {"scenes": scenes, "job": self.job.copy() if self.job else None}

    def estimate(self, payload: dict):
        selection = area(payload)
        odbl = payload.get("include_odbl", True)
        label = payload.get("label", "")
        if not isinstance(odbl, bool) or not isinstance(label, str) or len(label) > 80:
            raise ValueError("Use a short scene name and a valid ODbL choice.")
        lon, lat = selection.center
        bounds = [selection.west, selection.south, selection.east, selection.north]
        identity = json.dumps([bounds, lon, lat, odbl, 1]).encode()
        key = "gba-" + hashlib.sha256(identity).hexdigest()[:24]
        if any(k == key for k, _, _ in self.scenes()):
            return {"key": key, "ready": True, "bounds": bounds}
        if not self.estimating.acquire(blocking=False):
            raise ValueError("Another estimate is running. Try again shortly.")
        try:
            tiles = resolve_tiles(selection, load_tile_index(self.cache))
            files = [source for tile in tiles for source in tile_sources(tile, self.cache, odbl).values()]
            cached = tuple(path for _, path in files if cached_json_is_usable(path))
            with ThreadPoolExecutor(max_workers=4) as pool:
                sizes = list(pool.map(_size, [url for url, path in files if path not in cached]))
        except (OSError, GbaSourceError) as exc:
            raise ValueError(f"Cannot resolve the official GBA index. {exc}") from exc
        finally:
            self.estimating.release()
        required = sum(size or 0 for size in sizes)
        free = shutil.disk_usage(self.generated).free
        plan = Plan(key, " ".join(label.split()) or f"{lat:.5f}, {lon:.5f}", selection, odbl,
                    tiles, cached, required, time.monotonic() + 900)
        token = uuid4().hex
        with self.lock:
            if len(self.plans) >= 16:
                self.plans.pop(next(iter(self.plans)))
            self.plans[token] = plan
        return dict(key=key, ready=False, bounds=bounds, token=token, tiles=[t.tile_id for t in tiles],
                    cached=len(cached), files=len(files), bytes=required, unknown=sizes.count(None),
                    free=free, enough=free >= required + SPACE_RESERVE)

    def prepare(self, token: str):
        with self.lock:
            plan = self.plans.get(str(token))
            if not plan or plan.expires < time.monotonic():
                raise ValueError("Review this area again before preparing it.")
            if self.job and self.job["status"] in ACTIVE:
                if self.job["key"] == plan.key:
                    return self.job.copy()
                raise ValueError("Another scene is being prepared. Wait or cancel it first.")
            if self.library.is_symlink() or (self.library / plan.key).exists():
                raise ValueError("Check My scenes or review this area again.")
            if any(not cached_json_is_usable(path) for path in plan.cached):
                raise ValueError("Local cache changed. Review this area again.")
            if shutil.disk_usage(self.generated).free < plan.required + SPACE_RESERVE:
                raise ValueError("Insufficient disk space for this import.")
            self.library.mkdir(exist_ok=True)
            self.cancelled.clear()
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
        self.cancelled.set()
        if self.worker:
            self.worker.join(timeout=5)

    def _progress(self, fraction, message):
        if time.monotonic() - self.last_space_check > 0.5:
            if shutil.disk_usage(self.generated).free < SPACE_RESERVE:
                raise ValueError("Preparation stopped. Free disk space and retry.")
            self.last_space_check = time.monotonic()
        with self.lock:
            if self.cancelled.is_set():
                raise Cancelled
            self.job.update(progress=max(self.job["progress"], min(0.99, fraction)), message=message)

    def _run(self, plan: Plan):
        try:
            with tempfile.TemporaryDirectory(dir=self.library, prefix=".building-") as tmp:
                root = Path(tmp) / "scene"
                lon, lat = plan.selection.center
                build_gba_scene(
                    selection=plan.selection, tiles=plan.tiles, cache=self.cache, include_odbl=plan.odbl,
                    progress_cb=self._progress, feature_limit=100000,
                    options=GeoJsonBuildOptions(
                        input_path=self.cache, scene_root=root, center_lon=lon, center_lat=lat,
                        scene_id=plan.key, scene_label=plan.label, place_label=plan.label,
                        tile_size_m=2000, tile_prefix="gba", select_all_tiles=True,
                    ),
                )
                with self.lock:
                    if self.cancelled.is_set():
                        raise Cancelled
                    root.rename(self.library / plan.key)
                    self.job.update(status="ready", progress=1, message="Ready to open")
        except Cancelled:
            with self.lock:
                self.job.update(status="cancelled", message="Preparation cancelled")
        except Exception as exc:
            with self.lock:
                self.job.update(status="failed", message=str(exc) or "Preparation failed")
