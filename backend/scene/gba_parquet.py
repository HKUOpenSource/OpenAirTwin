"""Bounded HTTP range reads for Taylor Geospatial's GlobalBuildingAtlas LoD1 conversion."""

from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
from http.client import HTTPException
import io
import json
import math
from pathlib import Path
import re
from urllib.error import HTTPError, URLError
import urllib.request

from backend.scene.gba_source import (
    GbaMergeResult, GbaSelection, GbaSourceError, ProgressCallback, USER_AGENT,
    _bounds_intersect, _coerce_float, gba_attribution, gba_tiles_for_selection, write_gba_features,
)
from backend.scene.geodesy import wgs84_to_web_mercator

HOSTED_DATASET = "https://source.coop/tge-labs/globalbuildingatlas-lod1"
DATA_ROOT = "https://data.source.coop/tge-labs/globalbuildingatlas-lod1"
MAX_INDEX = 8 * 1024**2
MAX_RANGE = 8 * 1024**2
MAX_DOWNLOAD = 256 * 1024**2
SOURCE_CHANGED = "Building data changed. Review the area again before preparing it."
RANGES_UNAVAILABLE = "On-demand ranges are unavailable. Try later or choose Full download."
NETWORK_ERROR = "Could not reach the building data service. Check your connection and retry."
BBOX = ("xmin", "ymin", "xmax", "ymax")


@dataclass(frozen=True)
class Version:
    size: int
    etag: str


@dataclass(frozen=True)
class Block:
    start: int
    stop: int  # exclusive
    groups: tuple[int, ...]


@dataclass(frozen=True)
class ParquetTile:
    tile_id: str
    version: Version
    footer: bytes
    blocks: tuple[Block, ...]

    @property
    def index_bytes(self):
        return 8 + len(self.footer)

    @property
    def download_bytes(self):
        return sum(block.stop - block.start for block in self.blocks)


def _fetch(tile_id: str, length: int, *, start: int | None = None, version: Version | None = None):
    """Request a suffix or an exact range. Never consume a whole-file response."""
    span = f"-{length}" if start is None else f"{start}-{start + length - 1}"
    headers = {"User-Agent": USER_AGENT, "Range": f"bytes={span}", "Accept-Encoding": "identity"}
    if version:
        headers["If-Match"] = version.etag
    request = urllib.request.Request(f"{DATA_ROOT}/{tile_id}.parquet", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", response.headers.get("Content-Range", ""))
            etag = response.headers.get("ETag", "")
            if (response.status != 206 or not match or not re.fullmatch(r'"[!-~]+"', etag)
                    or response.headers.get("Content-Encoding", "identity") != "identity"):
                raise GbaSourceError(RANGES_UNAVAILABLE)
            first, last, size = map(int, match.groups())
            current = Version(size, etag)
            if version and version != current:
                raise GbaSourceError(SOURCE_CHANGED)
            if first != (size - length if start is None else start) or last != first + length - 1 or last >= size:
                raise GbaSourceError("Unexpected data range. Review the area again.")
            data = response.read(length + 1)
            if len(data) != length:
                raise GbaSourceError("Download interrupted. Check your connection and retry.")
            return data, current
    except HTTPError as exc:
        exc.close()
        if version and exc.code in (412, 416):
            raise GbaSourceError(SOURCE_CHANGED) from exc
        if exc.code in (404, 410):
            raise GbaSourceError(f"No on-demand tile for {tile_id}. Change the area or choose Full download.") from exc
        if exc.code == 429:
            raise GbaSourceError("Too many requests. Wait a moment and retry.") from exc
        raise GbaSourceError(f"Building data service unavailable (HTTP {exc.code}). Try again later.") from exc
    except (OSError, HTTPException) as exc:
        cause = exc.reason if isinstance(exc, URLError) else exc
        if isinstance(cause, TimeoutError):
            raise GbaSourceError("Building download timed out. Check your connection and retry.") from exc
        raise GbaSourceError(NETWORK_ERROR) from exc


def _metadata(footer: bytes):
    import pyarrow as pa
    import pyarrow.parquet as pq

    # Retain just the reviewed footer in the short-lived plan. Chunk offsets
    # remain absolute even though this in-memory file omits all data pages.
    return pq.read_metadata(pa.BufferReader(b"PAR1" + footer))


def _blocks(metadata, box, data_end: int) -> tuple[Block, ...]:
    geo = json.loads(metadata.metadata[b"geo"])
    geom = geo["columns"]["geometry"]
    # This conversion omits crs, which means longitude/latitude in GeoParquet.
    if (geo["primary_column"] != "geometry" or geom["encoding"] != "WKB" or "crs" in geom
            or not {"source", "id", "region", "geometry", "height", "var"} <= set(metadata.schema.names)):
        raise ValueError("Unsupported GeoParquet schema")
    blocks: list[Block] = []
    for number in range(metadata.num_row_groups):
        group = metadata.row_group(number)
        columns = [group.column(i) for i in range(group.num_columns)]
        stats = {c.path_in_schema: c.statistics for c in columns}
        bounds = []
        for name in BBOX:
            stat = stats["bbox." + name]
            if not stat or not stat.has_min_max or stat.null_count:
                raise ValueError("Missing spatial statistics")
            bounds.append(stat.min if name.endswith("min") else stat.max)
        if not all(map(math.isfinite, bounds)) or bounds[0] > bounds[2] or bounds[1] > bounds[3]:
            raise ValueError("Invalid spatial statistics")
        if not _bounds_intersect(box, tuple(bounds)):
            continue
        starts = [c.dictionary_page_offset if c.has_dictionary_page else c.data_page_offset for c in columns]
        start = min(starts)
        stop = max(offset + c.total_compressed_size for offset, c in zip(starts, columns))
        if (not 4 <= start < stop <= data_end or stop - start > MAX_RANGE
                or group.total_byte_size > 64 * 1024**2 or group.num_rows > 100_000):
            raise ValueError("Unsupported row group")
        # Only combine adjacent pages. A gap could contain an unrelated group.
        if blocks and start == blocks[-1].stop and stop - blocks[-1].start <= MAX_RANGE:
            previous = blocks.pop()
            blocks.append(Block(previous.start, stop, previous.groups + (number,)))
        else:
            blocks.append(Block(start, stop, (number,)))
    return tuple(blocks)


def review_tiles(selection: GbaSelection) -> tuple[ParquetTile, ...]:
    try:
        import pyarrow.parquet  # noqa: F401
        import shapely  # noqa: F401
    except (ImportError, OSError) as exc:
        raise GbaSourceError("Install PyArrow and Shapely from requirements.txt and retry.") from exc
    box = (selection.west, selection.south, selection.east, selection.north)

    def review(tile_id):
        trailer, version = _fetch(tile_id, 8)
        size = int.from_bytes(trailer[:4], "little") + 8
        if trailer[4:] != b"PAR1" or not 8 < size <= min(MAX_INDEX, version.size - 4):
            raise GbaSourceError("Unsupported on-demand index. Try another area or Full download.")
        footer, _ = _fetch(tile_id, size, version=version)
        try:
            blocks = _blocks(_metadata(footer), box, version.size - size)
        except (ValueError, KeyError, TypeError, OSError, OverflowError) as exc:
            raise GbaSourceError(f"Invalid on-demand index for {tile_id}. Try another area or Full download.") from exc
        return ParquetTile(tile_id, version, footer, blocks)

    with ThreadPoolExecutor(max_workers=4) as pool:
        tiles = tuple(pool.map(review, gba_tiles_for_selection(selection)))
    required = sum(tile.download_bytes for tile in tiles)
    if not required:
        raise GbaSourceError("No indexed buildings here. Change the area or choose Full download.")
    if required > MAX_DOWNLOAD:
        raise GbaSourceError("On-demand selection exceeds 256 MiB. Choose a smaller area.")
    return tiles


class _Window(io.RawIOBase):
    """Expose one reviewed block at its real offsets. Arrow cannot fetch more data."""

    def __init__(self, size: int, start: int, data: bytes):
        self.size, self.start, self.data = size, start, data
        self.position = 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=io.SEEK_SET):
        self.position = (0, self.position, self.size)[whence] + offset
        return self.position

    def read(self, size=-1):
        offset = self.position - self.start
        if size < 0 or offset < 0 or offset + size > len(self.data):
            raise OSError("Read outside reviewed range")
        self.position += size
        return self.data[offset:offset + size]


def _rows(tile: ParquetTile, selection: GbaSelection, progress_cb):
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    message = f"Invalid on-demand building data for {tile.tile_id}. Try another area or Full download."
    try:
        metadata = _metadata(tile.footer)
    except (ValueError, TypeError, OSError, OverflowError) as exc:
        raise GbaSourceError(message) from exc
    box = (selection.east, selection.north, selection.west, selection.south)
    for block in tile.blocks:
        # Keep download, cancellation and disk-space errors out of the decoder.
        progress_cb(0)
        data, _ = _fetch(tile.tile_id, block.stop - block.start, start=block.start, version=tile.version)
        progress_cb(len(data))
        window = _Window(tile.version.size, block.start, data)
        try:
            with pq.ParquetFile(window, metadata=metadata, pre_buffer=False) as reader:
                for index in block.groups:
                    table = reader.read_row_group(index, use_threads=False)
                    # Include overhanging buildings without clipping their rings.
                    mask = True
                    for name, limit in zip(BBOX, box):
                        compare = pc.less_equal if name.endswith("min") else pc.greater_equal
                        mask = pc.and_(mask, compare(pc.struct_field(table["bbox"], name), limit))
                    yield from table.filter(mask).to_pylist()
        except (KeyError, ValueError, TypeError, OSError, OverflowError) as exc:
            raise GbaSourceError(message) from exc


def _geometry(data: bytes):
    import shapely

    shape = shapely.from_wkb(data)
    if shape is None or shape.is_empty or shape.geom_type not in ("Polygon", "MultiPolygon"):
        raise ValueError("Invalid footprint")

    def project(polygon):
        return [[wgs84_to_web_mercator(lon, lat) for lon, lat in ring] for ring in polygon]

    rings = shape.__geo_interface__["coordinates"]
    coords = project(rings) if shape.geom_type == "Polygon" else [project(part) for part in rings]
    return {"type": shape.geom_type, "coordinates": coords}


def merge_parquet(
    selection: GbaSelection, tiles: tuple[ParquetTile, ...], output: Path,
    feature_limit: int, progress_cb: ProgressCallback,
) -> GbaMergeResult:
    from shapely.errors import GEOSException

    total = sum(tile.download_bytes for tile in tiles)
    received = 0
    seen = set()
    features = []
    heights = 0
    sources = Counter()

    def report(amount):
        nonlocal received
        received += amount
        progress_cb(received / total, f"Reading buildings · {received / 1024**2:.1f} of {total / 1024**2:.1f} MiB")

    for tile in tiles:
        for row in _rows(tile, selection, report):
            if len(features) % 1000 == 0:
                report(0)
            try:
                props = {k: str(row[k]) for k in ("source", "id", "region")}
                # The conversion reuses IDs (e.g. thousands of 3dglobfp records
                # with id=0 in Shenzhen). Only deduplicate identical footprints.
                key = (*props.values(), hashlib.sha256(row["geometry"]).digest())
                if key in seen:
                    continue
                seen.add(key)
                if len(seen) > feature_limit:
                    raise GbaSourceError(f"More than {feature_limit:,} buildings. Select a smaller area.")
                height = _coerce_float(row["height"])
                variance = _coerce_float(row["var"])
                if height is None or height <= 0:
                    height = variance = None
                else:
                    heights += 1
                    if variance is None:
                        variance = -999.0
                props.update(tile=tile.tile_id, height=height, var=variance)
                sources[props["source"]] += 1
                features.append({"type": "Feature", "properties": props, "geometry": _geometry(row["geometry"])})
            except (KeyError, ValueError, TypeError, GEOSException, OverflowError) as exc:
                raise GbaSourceError(
                    f"Invalid on-demand building data for {tile.tile_id}. Try another area or Full download."
                ) from exc
    if not features:
        raise GbaSourceError("No buildings in this area. Change the area or choose Full download.")
    return write_gba_features(
        output, tuple(t.tile_id for t in tiles), features, heights, dict(sources), progress_cb,
    )


def parquet_metadata(tiles: tuple[ParquetTile, ...]) -> dict:
    return {
        **gba_attribution([tile.tile_id for tile in tiles], True),
        "access": "on_demand",
        "acquisition": "GlobalBuildingAtlas LoD1 converted by Taylor Geospatial on Source Cooperative",
        "hosted_url": HOSTED_DATASET,
        "original_doi": "https://doi.org/10.14459/2025mp1782307",
        "index_bytes": sum(t.index_bytes for t in tiles),
        "download_bytes": sum(t.download_bytes for t in tiles),
        "parquet": {t.tile_id: {
            "etag": t.version.etag, "size": t.version.size,
            "row_groups": [i for block in t.blocks for i in block.groups],
        } for t in tiles},
    }
