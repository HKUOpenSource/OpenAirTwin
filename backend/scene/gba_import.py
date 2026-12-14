"""Common GBA import pipeline for the CLI and scene explorer."""

from dataclasses import replace
import hashlib
import re
import shutil
from pathlib import Path
import tempfile

from backend.scene.gba_parquet import ParquetTile, merge_parquet, parquet_metadata
from backend.scene.gba_source import (
    GbaMergeResult, GbaSelection, GbaSourceError, GbaTile, ProgressCallback,
    cached_json_is_usable, fetch_gba_tile_files, gba_metadata, merge_gba_tile,
)
from backend.scene.geojson_buildings import GeoJsonBuildOptions, GeoJsonBuildResult, import_geojson_buildings


def _sha256(path: Path, progress_cb: ProgressCallback) -> str:
    digest = hashlib.sha256()
    progress_cb(0.74, f"Verifying {path.name}")
    with path.open("rb") as handle:
        while block := handle.read(4 * 1024 * 1024):
            if handle.tell() % (128 * 1024 * 1024) == 0:
                progress_cb(0.74, f"Verifying {path.name}: {handle.tell() // 1048576:,} MiB")
            digest.update(block)
    return digest.hexdigest()


def build_gba_scene(
    *, selection: GbaSelection, tiles: tuple[GbaTile, ...], cache: Path,
    options: GeoJsonBuildOptions, include_odbl: bool, progress_cb: ProgressCallback,
    refresh: bool = False, feature_limit: int | None = None,
) -> GeoJsonBuildResult:
    files_by_tile: dict[str, dict[str, Path]] = {}
    for i, tile in enumerate(tiles):
        files_by_tile[tile.tile_id] = fetch_gba_tile_files(
            tile,
            cache,
            include_odbl=include_odbl,
            refresh=refresh,
            progress_cb=lambda fraction, message: progress_cb(0.5 * (i + fraction) / len(tiles), message),
        )

    # A concurrent refresh replaces files atomically. Detect any replacement
    # between reading footprints and hashing their inputs for provenance.
    def input_versions():
        versions = {}
        for files in files_by_tile.values():
            for path in files.values():
                stat = path.stat()
                versions[path] = (stat.st_ino, stat.st_size, stat.st_mtime_ns)
        return versions

    versions = input_versions()
    merged_dir = cache / "merged"
    merged_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=merged_dir) as temp:
        merge = merge_gba_tile(
            selection=selection,
            tiles=tiles,
            files_by_tile=files_by_tile,
            output_path=Path(temp) / "scene.geojson",
            include_odbl=include_odbl,
            max_features=feature_limit + 1 if feature_limit else options.max_features,
            progress_cb=lambda fraction, message: progress_cb(0.5 + 0.23 * fraction, message),
        )
        if feature_limit and merge.feature_count > feature_limit:
            raise ValueError(f"More than {feature_limit:,} buildings. Select a smaller area.")
        provenance = gba_metadata(tiles=tiles, include_odbl=include_odbl)
        provenance["input_sha256"] = {
            tile: {kind: _sha256(path, progress_cb) for kind, path in files.items()}
            for tile, files in files_by_tile.items()
        }
        if input_versions() != versions:
            raise GbaSourceError("Source files changed during import. Retry after the cache refresh completes")
        return _import_merged(merge, merged_dir, selection, options, provenance, progress_cb)


def build_on_demand_scene(
    *, selection: GbaSelection, tiles: tuple[ParquetTile, ...], cache: Path,
    options: GeoJsonBuildOptions, progress_cb: ProgressCallback, feature_limit: int,
) -> GeoJsonBuildResult:
    merged_dir = cache / "merged"
    merged_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=merged_dir) as temp:
        merge = merge_parquet(
            selection, tiles, Path(temp) / "scene.geojson", feature_limit,
            lambda fraction, message: progress_cb(0.73 * fraction, message),
        )
        return _import_merged(merge, merged_dir, selection, options, parquet_metadata(tiles), progress_cb)


def cached_selection(
    cache: Path, key: str, meta: dict, bounds: list, access: str, odbl: bool,
) -> tuple[Path, dict] | None:
    """Match only a complete sibling from Explorer, never a path supplied by metadata."""
    gba = meta.get("gba")
    if not isinstance(gba, dict) or meta.get("scene_id") != key:
        return None
    digest = gba.get("merged_sha256")
    ids = gba.get("tile_ids")
    if (not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest)
            or not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids)
            or gba.get("selection_wgs84") != bounds or gba.get("access", "full") != access
            or gba.get("odbl_polygons_included") is not odbl or gba.get("max_buildings") is not None):
        return None
    path = cache / "merged" / f"{key}-{digest}.geojson"
    if cache.is_symlink() or path.parent.is_symlink() or path.is_symlink() or not path.is_file():
        return None
    return (path, gba) if cached_json_is_usable(path) else None


def rebuild_selection(source: Path, provenance: dict, options: GeoJsonBuildOptions,
                      progress_cb: ProgressCallback) -> GeoJsonBuildResult:
    # Give the second scene independent ownership so deleting the first cannot
    # orphan this scene's input. Verify the staged copy before promoting it.
    if source.is_symlink() or source.parent.is_symlink() or source.parent.parent.is_symlink():
        raise ValueError("Local cache changed. Review this area again.")
    with tempfile.TemporaryDirectory(dir=source.parent) as tmp:
        progress_cb(0.1, "Reusing local building data")
        staged = Path(tmp) / source.name
        shutil.copyfile(source, staged)
        digest = _sha256(staged, progress_cb)
        if digest != provenance["merged_sha256"]:
            raise ValueError("Local building data failed verification. Check the cache.")
        target = source.parent / f"{options.scene_id}-{digest}.geojson"
        staged.replace(target)
    return _build_footprints(target, options, provenance, progress_cb)


def _import_merged(
    merge: GbaMergeResult, merged_dir: Path, selection: GbaSelection,
    options: GeoJsonBuildOptions, provenance: dict, progress_cb: ProgressCallback,
) -> GeoJsonBuildResult:
    digest = _sha256(merge.geojson_path, progress_cb)
    merged_path = merged_dir / f"{options.scene_id}-{digest}.geojson"
    merge.geojson_path.replace(merged_path)
    provenance.update(
        merged_sha256=digest, max_buildings=options.max_features,
        selection_wgs84=[selection.west, selection.south, selection.east, selection.north],
        height_count=merge.height_count, source_counts=merge.source_counts,
    )
    progress_cb(0.75, f"Merged {merge.feature_count:,} buildings ({merge.height_count:,} with heights)")
    if merge.height_count == 0:
        progress_cb(0.75, "Warning: no usable LoD1 heights. Using the importer's default height.")
    return _build_footprints(merged_path, options, provenance, progress_cb)


def _build_footprints(
    merged_path: Path, options: GeoJsonBuildOptions, provenance: dict, progress_cb: ProgressCallback,
) -> GeoJsonBuildResult:
    return import_geojson_buildings(
        replace(options, input_path=merged_path, gba=provenance),
        progress_cb=lambda fraction, message: progress_cb(0.75 + 0.25 * fraction, message),
    )
