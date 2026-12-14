"""Ownership, use leases and reversible removal of local Explorer scenes."""

from __future__ import annotations

from contextlib import contextmanager, nullcontext
import hashlib
import logging
import math
import os
from pathlib import Path
import re
import shutil
import threading
import time
from uuid import uuid4

from backend.scene.scene_catalog import IMPORT_MARKER, load_scene_metadata
from backend.scene.scene_publish import check_destination, exclusive_writer

UNDO_SECONDS = 30
_MANAGED = re.compile(r"gba-[0-9a-f]{24}")
_GENERATION = re.compile(r"[0-9a-f]{32}")
_TRASH = re.compile(r"\.deleted-(\d{13})-(gba-[0-9a-f]{24})-([0-9a-f]{32})-([0-9a-f]{32})")
_HIDDEN = re.compile(r"\.hidden-(local-[0-9a-f]{24})-([0-9a-f]{32})-([0-9a-f]{32})")
_LOG = logging.getLogger(__name__)


class SceneConflict(RuntimeError):
    """The selected entry has changed, is protected, or is still in use."""


def _now_ms():
    return time.time_ns() // 1_000_000


def _action(key, generation):
    if isinstance(generation, str) and _GENERATION.fullmatch(generation):
        if _MANAGED.fullmatch(key):
            return "delete"
        if key.startswith("local-"):
            return "hide"
    return None


def scene_size(root: Path):
    """Logical bytes in this scene only. Never follow links into other data."""
    def fail(exc):
        raise exc

    try:
        return sum((Path(base) / name).lstat().st_size
                   for base, _, names in os.walk(root, onerror=fail) for name in names)
    except OSError:
        return None


def _coordinates(value, length):
    if (isinstance(value, list) and len(value) == length
            and all(type(v) in (int, float) and abs(v) <= (90 if i % 2 else 180)
                    for i, v in enumerate(value))):
        return value
    return None


def _lod1_quality(meta):
    """Expose only the supported summary, never per-feature reports in list responses."""
    report = meta.get("lod1_quality")
    if not isinstance(report, dict) or report.get("version") not in (1, 2, 3) or type(report.get("refined")) is not bool:
        return None
    counts = ("solids", "adjusted", "squared", "duplicates", "merged", "overlaps", "contained",
              "shared_walls", "low", "fallback", "clamped", "thin_roofs", "courtyards", "vertices_removed")
    limits = ("max_shift_m", "max_area_fraction")
    if report["version"] >= 2:
        counts += ("resolved_overlaps", "covered_solids", "aligned_pairs", "snapped_corners")
        limits += ("overlap_area_m2",)
    extra = ()
    if report["version"] == 3:
        counts += ("layered_groups", "layered_buildings", "checked_meshes")
        limits += ("hidden_roof_m2",)
        reasons = report.get("retained_reasons")
        if (not isinstance(reasons, dict) or len(reasons) > 24
                or any(len(k) > 32 or type(n) is not int or n <= 0 for k, n in reasons.items())
                or sum(reasons.values()) != report.get("overlaps")):
            return None
        extra = ("retained_reasons",)
    if any(type(report.get(k)) is not int or report[k] < 0 for k in counts):
        return None
    if any(type(report.get(k)) not in (int, float) or not 0 <= report[k] < math.inf for k in limits):
        return None
    return {key: report[key] for key in ("version", "refined", *counts, *limits, *extra)}


def _metadata(root: Path, *, strict=False):
    marker = root / IMPORT_MARKER
    if root.is_symlink() or not marker.is_file():
        return None
    try:
        if marker.is_symlink() or (root / "scene_metadata.json").is_symlink():
            raise ValueError("Unexpected symbolic link")
        meta = load_scene_metadata(root)
    except (OSError, ValueError) as exc:
        if strict:
            raise SceneConflict("Cannot verify scene references. Check the scene files.") from exc
        return None
    return meta if meta.get("provider") == "globalbuildingatlas" else None


def _lease(root: Path, *, exclusive=False):
    """A shared handle protects each live scene, even in a second server process."""
    marker = root / IMPORT_MARKER
    if not marker.is_file():
        raise SceneConflict("Scene changed. Refresh My scenes.")
    # Windows prevents a directory rename while files within it are open.
    sidecar = os.name == "nt" and root.parent.name == "world-scenes"
    path = root.with_name("." + root.name + ".use") if sidecar else marker
    if path.is_symlink():
        raise SceneConflict("Unsafe scene lock.")
    try:
        handle = path.open("a+b" if sidecar else "rb")
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK if exclusive else msvcrt.LK_NBRLCK, 1)
            else:
                import fcntl
                mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
                fcntl.flock(handle, mode | fcntl.LOCK_NB)
            if not marker.is_file():
                raise SceneConflict("Scene changed. Refresh My scenes.")
            return handle
        except BaseException:
            handle.close()
            raise
    except OSError as exc:
        raise SceneConflict("Scene in use or unavailable. Try again later.") from exc


def _validate(root, key, generation):
    meta = _metadata(root)
    if (not meta or meta.get("generation_id") != generation
            or (_MANAGED.fullmatch(key) and meta.get("scene_id") != key)):
        raise SceneConflict("Scene changed. Refresh My scenes.")
    if _MANAGED.fullmatch(key):
        try:
            check_destination(root, replace=True)
        except (OSError, ValueError) as exc:
            raise SceneConflict("Unrecognized files found. No files were removed.") from exc
    return meta


class SceneLibrary:
    def __init__(self, generated: Path, home: Path):
        self.generated = generated.resolve()
        self.home = home.resolve()
        self.library = self.generated / "world-scenes"
        self.lock = threading.RLock()
        self._sizes = {}
        self._sizes_expire = 0.0
        self._timer = None
        self._closed = False
        self._home_use = _lease(self.home) if (self.home / IMPORT_MARKER).is_file() else None
        self._active_use = None
        self._schedule_cleanup()

    @contextmanager
    def opening(self, key, root):
        # Keep the old lease until the new RT scene has passed validation.
        candidate = _lease(root) if key != "home" else None
        try:
            yield
        except BaseException:
            if candidate:
                candidate.close()
            raise
        if self._active_use:
            self._active_use.close()
        self._active_use = candidate

    def close(self):
        with self.lock:
            self._closed = True
            if self._timer:
                self._timer.cancel()
            for lease in (self._active_use, self._home_use):
                if lease:
                    lease.close()

    def _items(self):
        if self.library.is_symlink() or not self.library.is_dir():
            return []
        return [path for path in self.library.iterdir() if not path.is_symlink()]

    def _catalog(self, *, for_storage=False):
        items = self._items()
        hidden = {}
        removed = []
        now = _now_ms()
        for item in items:
            match = _HIDDEN.fullmatch(item.name)
            if match and item.is_file():
                key, generation, token = match.groups()
                hidden[key, generation] = (item, token)
            match = _TRASH.fullmatch(item.name)
            if match and item.is_dir():
                expires, key, generation, token = match.groups()
                if int(expires) > now:
                    meta = _metadata(item, strict=for_storage)
                    if for_storage and (not meta or meta.get("generation_id") != generation):
                        raise SceneConflict("Cannot verify a pending deletion.")
                    if meta and meta.get("generation_id") == generation:
                        removed.append((token, key, item, meta, int(expires)))
        entries = [("home", self.home, load_scene_metadata(self.home))]
        for root in sorted(items):
            if root.name.startswith("gba-") and root != self.home:
                meta = _metadata(root, strict=for_storage)
                if for_storage and _MANAGED.fullmatch(root.name) and (not meta or meta.get("scene_id") != root.name):
                    raise SceneConflict("Cannot verify a local scene.")
                if meta and meta.get("scene_id") == root.name:
                    entries.append((root.name, root, meta))
        if self.generated.is_dir():
            for root in sorted(self.generated.iterdir()):
                if root.name.startswith(".") or root == self.home or root == self.library:
                    continue
                meta = _metadata(root, strict=for_storage)
                if not meta:
                    continue
                key = "local-" + hashlib.sha256(root.name.encode()).hexdigest()[:24]
                record = hidden.get((key, str(meta.get("generation_id"))))
                if record and not for_storage:
                    marker, token = record
                    removed.append((token, key, marker, meta, None))
                else:
                    entries.append((key, root, meta))
        return entries, removed

    def scenes(self):
        with self.lock:
            return self._catalog()[0]

    def _display_name(self, key, meta):
        generation = meta.get("generation_id")
        if _action(key, generation):
            path = self.library / f".name-{key}-{generation}"
            try:
                if not path.is_symlink() and path.is_file() and path.stat().st_size <= 320:
                    label = path.read_text(encoding="utf-8").strip()
                    if label:
                        return label
            except (ValueError, OSError):
                pass
        return meta.get("label") or ("Hong Kong · Open3D HK" if key == "home" else key)

    def rename(self, key, generation, previous, label):
        """Name a specific generation in the library without editing the source or scene ID."""
        if not isinstance(label, str) or not label.strip() or len(label) > 80 or not label.isprintable():
            raise ValueError("Use a scene name of 1–80 printable characters.")
        with self.lock:
            if (not isinstance(key, str) or not _action(key, generation)
                    or self.library.is_symlink() or not any(k == key for k, _, _ in self.scenes())):
                raise SceneConflict("This scene cannot be renamed.")
            self.library.mkdir(exist_ok=True)
            with exclusive_writer(self.library / f".{key}.import-lock"):
                meta = next((m for k, _, m in self.scenes() if k == key), None)
                if (not meta or meta.get("generation_id") != generation
                        or self._display_name(key, meta) != previous):
                    raise SceneConflict("Scene changed. Refresh My scenes.")
                target = self.library / f".name-{key}-{generation}"
                if target.is_symlink():
                    raise SceneConflict("Unsafe name record.")
                temp = self.library / f".name-{uuid4().hex}.tmp"
                try:
                    with temp.open("x", encoding="utf-8") as handle:
                        handle.write(label.strip())
                    temp.replace(target)
                finally:
                    temp.unlink(missing_ok=True)

    def describe(self, active="home"):
        with self.lock:
            entries, removed = self._catalog()
            # The progress endpoint polls this list every 1.5 seconds. Avoid
            # walking the entire Hong Kong tree on each poll.
            now = time.monotonic()
            if now >= self._sizes_expire:
                self._sizes.clear()
                self._sizes_expire = now + 30
            scenes = []
            for key, root, meta in entries:
                generation = meta.get("generation_id")
                action = None if key in ("home", active) else _action(key, generation)
                identity = (key, str(generation))
                if identity not in self._sizes:
                    self._sizes[identity] = scene_size(root)
                gba = meta.get("gba") if isinstance(meta.get("gba"), dict) else {}
                ids = gba.get("tile_ids")
                scenes.append(dict(
                    key=key, label=self._display_name(key, meta),
                    can_rename=bool(_action(key, generation)),
                    bounds=_coordinates(gba.get("selection_wgs84"), 4),
                    source_tiles=ids if isinstance(ids, list) and all(isinstance(i, str) for i in ids) else [],
                    access=gba.get("access", "full") if gba else None,
                    odbl=gba.get("odbl_polygons_included"),
                    lod1_quality=_lod1_quality(meta) if gba else None,
                    provider=meta.get("provider", "open3dhk"), buildings=meta.get("building_count"),
                    repaired=meta.get("repaired_feature_count"), skipped=meta.get("skipped_feature_count"),
                    tiles=meta.get("tile_count"), center=_coordinates(meta.get("origin_wgs84"), 2),
                    generation=generation, removal=action, size_bytes=self._sizes[identity],
                ))
            live_keys = {scene["key"] for scene in scenes}
            return dict(scenes=scenes, removed=[
                dict(token=token, key=key, label=self._display_name(key, meta),
                     remaining_ms=max(0, expires - _now_ms()) if expires else None)
                for token, key, _, meta, expires in removed if key not in live_keys
            ])

    def remove(self, key, generation, action, active):
        with self.lock:
            if key == "home" or key == active:
                raise SceneConflict("Startup and active scenes are protected.")
            if not isinstance(key, str) or not isinstance(generation, str):
                raise ValueError("Invalid scene identity.")
            if not action or action != _action(key, generation):
                raise SceneConflict("This action is unavailable for this scene.")
            managed = action == "delete"
            root = next((path for k, path, _ in self.scenes() if k == key), None)
            if root is None or self.library.is_symlink():
                raise SceneConflict("Scene changed. Refresh My scenes.")
            self.library.mkdir(exist_ok=True)
            token = uuid4().hex
            guard = exclusive_writer(self.library / f".{key}.import-lock") if managed else nullcontext()
            with guard, _lease(root, exclusive=True):
                _validate(root, key, generation)
                if managed:
                    expires = _now_ms() + UNDO_SECONDS * 1000
                    root.rename(self.library / f".deleted-{expires}-{key}-{generation}-{token}")
                else:
                    # Only an Explorer-owned marker changes. The import stays untouched.
                    (self.library / f".hidden-{key}-{generation}-{token}").touch(exist_ok=False)
            if managed:
                self._schedule_cleanup()
            return token

    def restore(self, token):
        with self.lock:
            for handle, key, item, meta, expires in self._catalog()[1]:
                if token != handle:
                    continue
                if expires is None:
                    if item.is_symlink() or item.stat().st_size:
                        raise SceneConflict("The hidden import record has changed.")
                    item.unlink()
                    return key
                root = self.library / key
                with exclusive_writer(self.library / f".{key}.import-lock"):
                    if root.exists() or root.is_symlink():
                        raise SceneConflict("This area was recreated. The new scene was kept.")
                    with _lease(item, exclusive=True):
                        _validate(item, key, meta["generation_id"])
                        item.rename(root)
                return key
            raise SceneConflict("Undo expired or the scene was already restored.")

    def _schedule_cleanup(self, *, retry=False):
        if self._closed:
            return
        deadlines = [int(match[1]) for path in self._items() if (match := _TRASH.fullmatch(path.name))]
        if self._timer:
            self._timer.cancel()
        if deadlines:
            now = _now_ms()
            delay = min(60.0 if retry and end <= now else max(0, (end - now) / 1000) for end in deadlines)
            self._timer = threading.Timer(delay, self._cleanup)
            self._timer.daemon = True
            self._timer.start()

    def _cleanup(self):
        with self.lock:
            if self._closed:
                return
            now = _now_ms()
            for item in self._items():
                match = _TRASH.fullmatch(item.name)
                if not match or int(match[1]) > now or item == self.home:
                    continue
                _, key, generation, _ = match.groups()
                try:
                    with exclusive_writer(self.library / f".{key}.import-lock"), _lease(item, exclusive=True):
                        _validate(item, key, generation)
                        shutil.rmtree(item)
                        (self.library / f".name-{key}-{generation}").unlink(missing_ok=True)
                except (OSError, ValueError, SceneConflict):
                    _LOG.warning("Could not safely purge %s", item.name)
            self._schedule_cleanup(retry=True)
