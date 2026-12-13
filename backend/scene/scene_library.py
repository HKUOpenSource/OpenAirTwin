"""Ownership, use leases and reversible removal of local Explorer scenes."""

from __future__ import annotations

from contextlib import contextmanager, nullcontext
import hashlib
import logging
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


def _size(root: Path):
    """Logical bytes in this scene only. Never follow links into other data."""
    def fail(exc):
        raise exc

    try:
        return sum((Path(base) / name).lstat().st_size
                   for base, _, names in os.walk(root, onerror=fail) for name in names)
    except OSError:
        return None


def _metadata(root: Path):
    marker = root / IMPORT_MARKER
    if (root.is_symlink() or marker.is_symlink() or not marker.is_file()
            or (root / "scene_metadata.json").is_symlink()):
        return None
    try:
        meta = load_scene_metadata(root)
    except (OSError, ValueError):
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

    def _catalog(self):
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
                    meta = _metadata(item)
                    if meta and meta.get("generation_id") == generation:
                        removed.append((token, key, item, meta, int(expires)))
        entries = [("home", self.home, load_scene_metadata(self.home))]
        for root in sorted(items):
            if root.name.startswith("gba-") and root != self.home:
                meta = _metadata(root)
                if meta and meta.get("scene_id") == root.name:
                    entries.append((root.name, root, meta))
        if self.generated.is_dir():
            for root in sorted(self.generated.iterdir()):
                if root.name.startswith(".") or root == self.home or root == self.library:
                    continue
                meta = _metadata(root)
                if not meta:
                    continue
                key = "local-" + hashlib.sha256(root.name.encode()).hexdigest()[:24]
                record = hidden.get((key, str(meta.get("generation_id"))))
                if record:
                    marker, token = record
                    removed.append((token, key, marker, meta, None))
                else:
                    entries.append((key, root, meta))
        return entries, removed

    def scenes(self):
        with self.lock:
            return self._catalog()[0]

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
                    self._sizes[identity] = _size(root)
                scenes.append(dict(
                    key=key, label=meta.get("label") or "Hong Kong · Open3D HK",
                    provider=meta.get("provider", "open3dhk"), buildings=meta.get("building_count"),
                    tiles=meta.get("tile_count"), center=meta.get("origin_wgs84"),
                    generation=generation, removal=action, size_bytes=self._sizes[identity],
                ))
            live_keys = {scene["key"] for scene in scenes}
            return dict(scenes=scenes, removed=[
                dict(token=token, key=key, label=meta.get("label") or key,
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
                except (OSError, ValueError, SceneConflict):
                    _LOG.warning("Could not safely purge %s", item.name)
            self._schedule_cleanup(retry=True)
