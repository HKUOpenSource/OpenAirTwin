"""Inventory and explicit cleanup of the local GlobalBuildingAtlas download cache."""

from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import stat

from backend.scene.gba_source import gba_tile_bounds, gba_tile_id
from backend.scene.scene_publish import exclusive_writer

_DOWNLOADS = ("lod1.json", "polygon.geojson", "odbl.geojson")
_MERGED = re.compile(r"(gba-[0-9a-f]{24})-[0-9a-f]{64}\.geojson")


@contextmanager
def use_cache(cache: Path, *, cleaning=False):
    """Readers include the entire import, up to publication of its provenance."""
    cache.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        import msvcrt
        lock = cache / ".cache-use"
        if lock.is_symlink():
            raise OSError("Unsafe cache lock")
        with lock.open("a+b") as handle:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK if cleaning else msvcrt.LK_NBRLCK, 1)
            yield
    else:
        import fcntl
        fd = os.open(cache, os.O_RDONLY | os.O_DIRECTORY)
        try:
            mode = fcntl.LOCK_EX if cleaning else fcntl.LOCK_SH
            fcntl.flock(fd, mode | fcntl.LOCK_NB)
            yield
        finally:
            os.close(fd)


def _tile(name):
    try:
        return name == gba_tile_id(*gba_tile_bounds(name).center)
    except ValueError:
        return False


def _download(name):
    for filename in _DOWNLOADS:
        if name in (filename, filename + ".part", filename + ".part.etag"):
            return filename
    return None


def _identity(path):
    info = path.lstat()
    if stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns
    return None


@dataclass
class Inventory:
    total: int
    candidates: dict[Path, tuple]
    revision: str
    blocked: bool

    @property
    def partial_bytes(self):
        return sum(identity[2] for path, identity in self.candidates.items() if path.suffix == ".part")

    @property
    def reclaimable(self):
        return sum(identity[2] for identity in self.candidates.values())


def inventory(cache: Path, metadata: list[dict]) -> Inventory:
    """Do not open multi-GB files or trust paths supplied by clients or scene metadata."""
    tiles = set()
    scenes = set()
    blocked = cache.is_symlink()
    for meta in metadata:
        if meta.get("provider") != "globalbuildingatlas":
            continue
        gba = meta.get("gba")
        ids = gba.get("tile_ids") if isinstance(gba, dict) else None
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and _tile(i) for i in ids):
            blocked = True
            continue
        # On-demand scenes only use their merged selection, never the full tile cache.
        if gba.get("access") != "on_demand":
            tiles.update(ids)
        scenes.add(str(meta.get("scene_id")))

    total = 0
    candidates = {}
    if cache.is_dir() and not cache.is_symlink():
        def fail(error):
            raise error

        for directory, _, names in os.walk(cache, onerror=fail):
            root = Path(directory)
            parts = root.relative_to(cache).parts
            unused_tile = (len(parts) == 2 and parts[0] == "tiles"
                           and parts[1] not in tiles and _tile(parts[1]))
            for name in names:
                path = root / name
                info = path.lstat()
                if not stat.S_ISREG(info.st_mode):
                    continue
                total += info.st_size
                if blocked or info.st_nlink != 1:
                    continue
                source = _download(name) if unused_tile else None
                merged = _MERGED.fullmatch(name) if parts == ("merged",) else None
                if (source or merged) and os.path.lexists(root / ((source or name) + ".lock")):
                    continue
                if source or (merged and merged[1] not in scenes):
                    identity = _identity(path)
                    if identity:
                        candidates[path] = identity
    digest = hashlib.sha256()
    for path, version in sorted(candidates.items()):
        digest.update(repr((str(path.relative_to(cache)), version)).encode())
    return Inventory(total, candidates, digest.hexdigest(), blocked)


def clear_unused(cache: Path, files: Inventory):
    """Run only under an exclusive cache lock, after comparing the reviewed revision."""
    # Take the individual downloader locks before removing the first file.
    # A partial download and its validator share the completed file's lock.
    locks = {p.with_name((_download(p.name) or p.name) + ".lock") for p in files.candidates}
    with ExitStack() as stack:
        for lock in sorted(locks):
            if any(parent.is_symlink() for parent in (cache, lock.parent, lock.parent.parent)):
                raise OSError("Cache path changed")
            stack.enter_context(exclusive_writer(lock))
        if any(_identity(path) != version for path, version in files.candidates.items()):
            raise OSError("Cached file changed")
        for path in files.candidates:
            path.unlink()
