from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import re
import shlex
import sys
import tempfile

from backend import config
from backend.scene.scene_publish import check_destination
from backend.scene.gba_source import (
    DEFAULT_TILE_INDEX_CACHE,
    GBA_DATASET_CITATION,
    GBA_LICENSE,
    GbaSourceError,
    GBA_LOD1_DATASET_URL,
    GBA_ODBL_DATASET_URL,
    GBA_ODBL_LICENSE,
    GbaSelection,
    fetch_gba_tile_files,
    gba_metadata,
    load_tile_index,
    merge_gba_tile,
    resolve_tiles,
)
from backend.scene.geojson_buildings import (
    DEFAULT_GROUND_CELL_SIZE_M,
    GeoJsonBuildOptions,
    import_geojson_buildings,
)


def _parse_bbox(value: str) -> tuple[float, float, float, float]:
    parts = [part.strip() for part in str(value).split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("bbox must be west,south,east,north")
    try:
        return float(parts[0]), float(parts[1]), float(parts[2]), float(parts[3])
    except ValueError as exc:
        raise argparse.ArgumentTypeError("bbox values must be numbers") from exc


def _slug(value: str, *, limit: int = 48) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", str(value).lower()).strip("_")
    if not slug:
        raise ValueError("Could not derive a scene id from the supplied values")
    return slug[:limit].rstrip("_")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Download official GlobalBuildingAtlas (GBA) building data for a "
            "geographic area and build a dedicated OpenAirTwin scene. The "
            "generated scene is written to a separate root so the bundled "
            "Hong Kong LoD3 scene is preserved. GBA data is CC BY-NC 4.0 "
            "(non-commercial) and is never committed to the repository."
        )
    )
    location = parser.add_argument_group("location")
    location.add_argument("--lat", type=float, help="Latitude of the scene center (WGS84)")
    location.add_argument("--lon", type=float, help="Longitude of the scene center (WGS84)")
    location.add_argument("--radius-m", type=float, default=2500.0, help="Half-width of the local search square in metres (default: %(default)s)")
    location.add_argument(
        "--bbox",
        type=_parse_bbox,
        default=None,
        help="Alternative selection: west,south,east,north in WGS84 degrees",
    )

    source = parser.add_argument_group("official GBA source")
    source.add_argument(
        "--tile-index",
        type=Path,
        default=None,
        help=(
            "Optional local copy of the official representative/lod1.geojson "
            "tile index (for air-gapped use); otherwise it is downloaded from "
            "the official Hugging Face dataset"
        ),
    )
    source.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_TILE_INDEX_CACHE,
        help="Download cache; defaults to a git-ignored generated directory (default: %(default)s)",
    )
    source.add_argument(
        "--include-odbl",
        dest="include_odbl",
        action="store_true",
        help="Merge ODbL-licensed GBA.ODbLPolygon footprints (default)",
    )
    source.add_argument(
        "--no-odbl",
        dest="include_odbl",
        action="store_false",
        help="Use only GBA.Polygon Part II footprints (lighter; can be empty in OSM-covered areas)",
    )
    parser.set_defaults(include_odbl=True)
    source.add_argument("--refresh", action="store_true", help="Re-download cached GBA files")
    source.add_argument(
        "--max-buildings",
        type=int,
        default=None,
        help="Import at most this many buildings from the selection (smoke tests)",
    )

    output = parser.add_argument_group("scene output")
    output.add_argument(
        "--scene-root",
        type=Path,
        default=config.GENERATED_ROOT / "gba-scene",
        help=(
            "Dedicated scene output root (default: %(default)s). Never point "
            "this at the bundled Hong Kong scene."
        ),
    )
    output.add_argument("--scene-id", default=None, help="Scene id (default: derived from the GBA tile)")
    output.add_argument("--label", default=None, help="Human-readable scene label")
    output.add_argument("--place-label", default=None, help="Short place name used by entry-map search hints")
    output.add_argument(
        "--country-codes",
        default=None,
        help="Optional comma-separated ISO 3166-1 alpha-2 codes for entry-map place search",
    )
    output.add_argument("--tile-size-m", type=float, default=1000.0, help="Scene tile size in metres (default: %(default)s)")
    output.add_argument(
        "--ground-cell-size-m",
        type=float,
        default=DEFAULT_GROUND_CELL_SIZE_M,
        help="Ground mesh cell size in metres (default: %(default)s)",
    )
    output.add_argument("--no-ground", action="store_true", help="Do not write ground meshes")
    output.add_argument("--replace", action="store_true", help="Replace an existing importer-generated scene")
    return parser.parse_args()


def _selection(args: argparse.Namespace) -> GbaSelection:
    if args.bbox is not None:
        if args.lat is not None or args.lon is not None:
            raise ValueError("Use either --bbox or --lat/--lon, not both")
        return GbaSelection.from_bbox(*args.bbox)
    if args.lat is None or args.lon is None:
        raise ValueError("Provide --lat and --lon, or --bbox west,south,east,north")
    return GbaSelection.from_center_radius_m(args.lon, args.lat, args.radius_m)


def _sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _run(args: argparse.Namespace) -> None:
    try:
        selection = _selection(args)
        root = check_destination(args.scene_root, args.replace)
        cache = args.cache_dir.resolve()
        if root.is_relative_to(cache) or cache.is_relative_to(root):
            raise ValueError("Scene and download cache must be separate directories")
        if args.scene_id is not None and not re.fullmatch(r"[a-zA-Z0-9_-]{1,96}", args.scene_id):
            raise ValueError("--scene-id must use 1-96 ASCII letters, digits, underscores or hyphens")
        center_lon, center_lat = selection.center
        build_options = dict(
            scene_root=args.scene_root, tile_size_m=args.tile_size_m,
            center_lon=center_lon, center_lat=center_lat, replace=args.replace,
            include_ground=not args.no_ground, ground_cell_size_m=args.ground_cell_size_m,
            max_features=args.max_buildings, tile_prefix="gba", country_codes=args.country_codes,
        )
        # Validate grid settings and bounds before acquiring multi-GB tiles.
        GeoJsonBuildOptions(input_path=cache, **build_options).validated()
    except ValueError as exc:
        raise SystemExit(f"error: {exc}") from exc

    print(f"Selection : {selection.west:.5f}, {selection.south:.5f} .. {selection.east:.5f}, {selection.north:.5f}")

    def progress(fraction: float, message: str) -> None:
        print(f"{fraction * 100:6.2f}%  {message}", flush=True)

    index = load_tile_index(
        args.cache_dir,
        index_path=args.tile_index,
        refresh=args.refresh,
        progress_cb=progress,
    )
    tiles = resolve_tiles(selection, index)
    print("GBA tiles : " + ", ".join(tile.tile_id for tile in tiles))
    print("Dataset   : " + ("GBA.LoD1 + GBA.Polygon + GBA.ODbLPolygon" if args.include_odbl else "GBA.LoD1 + GBA.Polygon (Part II only)"))

    files_by_tile: dict[str, dict[str, Path]] = {}
    for tile in tiles:
        files_by_tile[tile.tile_id] = fetch_gba_tile_files(
            tile,
            args.cache_dir,
            include_odbl=args.include_odbl,
            refresh=args.refresh,
            progress_cb=progress,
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
    scene_id = args.scene_id or _slug(f"gba_{tiles[0].tile_id}")
    label = args.label or f"GlobalBuildingAtlas {', '.join(tile.tile_id for tile in tiles)}"
    merged_dir = cache / "merged"
    merged_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=merged_dir) as temp:
        merge = merge_gba_tile(
            selection=selection,
            tiles=tiles,
            files_by_tile=files_by_tile,
            output_path=Path(temp) / "scene.geojson",
            include_odbl=args.include_odbl,
            max_features=args.max_buildings,
            progress_cb=progress,
        )
        digest = _sha256(merge.geojson_path)
        merged_path = merged_dir / f"{scene_id}-{digest}.geojson"
        merge.geojson_path.replace(merged_path)
    provenance = gba_metadata(tiles=tiles, include_odbl=args.include_odbl)
    provenance.update(
        merged_sha256=digest, max_buildings=args.max_buildings,
        input_sha256={
            tile: {kind: _sha256(path) for kind, path in files.items()}
            for tile, files in files_by_tile.items()
        },
        selection_wgs84=[selection.west, selection.south, selection.east, selection.north],
        height_count=merge.height_count, source_counts=merge.source_counts,
    )
    if input_versions() != versions:
        raise GbaSourceError("Source files changed during import. Retry after the cache refresh completes")
    print(
        f"Merged    : {merge.feature_count:,} buildings "
        f"({merge.height_count:,} with heights) from {', '.join(merge.tiles)}"
    )
    if merge.height_count == 0:
        print(
            "Warning: the official LoD1 index contains no usable heights for this "
            "selection; buildings will use the importer's default height."
        )

    result = import_geojson_buildings(
        GeoJsonBuildOptions(
            **build_options,
            input_path=merged_path,
            gba=provenance,
            scene_id=scene_id,
            scene_label=label,
            place_label=args.place_label or label,
        ),
        progress_cb=progress,
    )

    print()
    print(f"Scene root      : {result.scene_root}")
    print(f"Scene id        : {result.scene_id}")
    print(f"Tiles           : {result.tile_count:,}")
    print(f"Buildings       : {result.building_count:,}")
    print(f"Vertices        : {result.vertex_count:,}")
    print(f"Triangles       : {result.triangle_count:,}")
    print(f"Skipped features: {result.skipped_count:,}")
    print(f"Default tiles   : {', '.join(result.default_tile_ids)}")
    print()
    print("The bundled Hong Kong LoD3 scene was not modified.")
    print("Start OpenAirTwin against the generated scene with:")
    print(f"  OAT_SCENE_ROOT={shlex.quote(str(result.scene_root))} {shlex.quote(sys.executable)} tools/run_production_server.py")
    print()
    print(f"GlobalBuildingAtlas license: {GBA_LICENSE} (non-commercial); data are not redistributed by OpenAirTwin.")
    if args.include_odbl:
        print(f"GBA.ODbLPolygon license: {GBA_ODBL_LICENSE}; review both notices before redistribution.")
    print(f"Dataset: {GBA_LOD1_DATASET_URL}")
    print(f"Citation: {GBA_DATASET_CITATION}")
    if args.include_odbl:
        print(f"ODbL dataset: {GBA_ODBL_DATASET_URL}")


def main() -> None:
    args = parse_args()
    try:
        _run(args)
    except (GbaSourceError, FileExistsError, FileNotFoundError, OSError, ValueError) as exc:
        raise SystemExit(f"error: {exc}") from exc


if __name__ == "__main__":
    main()
