"""Common GBA import pipeline for the CLI and scene explorer."""

from dataclasses import replace
import hashlib
from pathlib import Path
import tempfile

from backend.scene.gba_parquet import ParquetTile, merge_parquet, parquet_metadata
from backend.scene.gba_source import (
    GbaMergeResult, GbaSelection, GbaSourceError, GbaTile, ProgressCallback,
    fetch_gba_tile_files, gba_metadata, merge_gba_tile,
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
    return import_geojson_buildings(
        replace(options, input_path=merged_path, gba=provenance),
        progress_cb=lambda fraction, message: progress_cb(0.75 + 0.25 * fraction, message),
    )
