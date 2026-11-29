"""Authoritative GlobalBuildingAtlas (GBA) acquisition helpers.

OpenAirTwin reads GBA data directly from the official dataset distribution:

* ``zhu-xlab/GBA.LoD1`` on Hugging Face provides the official 5° x 5° LoD1
  height index (``LoD1/<continent>/<tile>.json``) and the Part II building
  polygons (``Polygon/<continent>/<tile>.geojson``).
* ``zhu-xlab/GBA.ODbLPolygon`` on Hugging Face provides the ODbL-licensed
  Part I building polygons.

The official tile index (``representative/lod1.geojson``) maps each 5° tile to
its continent directory, so no third-party manifest or tile explorer is needed.
Dataset files are large; they are downloaded into a local, git-ignored cache on
demand and are never committed to the repository.

License summary (see ``docs/data-licenses.md``):

* GBA.LoD1 / GBA.Polygon / GBA.Height: CC BY-NC 4.0 (non-commercial).
* GBA.ODbLPolygon: ODbL 1.0. Combining the parts may create additional
  obligations; users are responsible for reviewing the official terms.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
import re
import time
from typing import Callable, Iterable, Iterator
import urllib.error
import urllib.request

from backend import config
from backend.scene.geojson_buildings import wgs84_to_web_mercator, web_mercator_to_wgs84


GBA_TILE_SIZE_DEGREES = 5.0
GBA_LOD1_REPOSITORY = "zhu-xlab/GBA.LoD1"
GBA_ODBL_REPOSITORY = "zhu-xlab/GBA.ODbLPolygon"
GBA_REVISION = "main"
GBA_HUGGING_FACE_DATASETS = "https://huggingface.co/datasets"
GBA_LOD1_DATASET_URL = f"{GBA_HUGGING_FACE_DATASETS}/{GBA_LOD1_REPOSITORY}"
GBA_ODBL_DATASET_URL = f"{GBA_HUGGING_FACE_DATASETS}/{GBA_ODBL_REPOSITORY}"
GBA_TILE_INDEX_URL = f"{GBA_LOD1_DATASET_URL}/resolve/{GBA_REVISION}/representative/lod1.geojson"
GBA_LICENSE = "CC BY-NC 4.0"
GBA_ODBL_LICENSE = "ODbL 1.0"
GBA_DATASET_CITATION = (
    "Zhu, X. X., Chen, S., Zhang, F., Shi, Y., and Wang, Y. (2025). "
    "GlobalBuildingAtlas: an open global and complete dataset of building "
    "polygons, heights and LoD1 3D models. Earth System Science Data, 17, "
    "6647-6668. https://doi.org/10.5194/essd-17-6647-2025"
)
DEFAULT_TILE_INDEX_CACHE = config.GENERATED_ROOT / "gba-cache"
DOWNLOAD_CHUNK_BYTES = 1024 * 1024
USER_AGENT = "OpenAirTwin-GBA/1.0 (+https://github.com/HKUOpenSource/OpenAirTwin)"
_HEIGHT_ENTRY_PATTERN = re.compile(
    rb'"([^"\\]{1,192})"\s*:\s*\{\s*"height"\s*:\s*([^,}]+?)\s*,\s*"var"\s*:\s*([^}]+?)\s*\}'
)
_TILE_ID_PATTERN = re.compile(r"^([ew])(\d{3})_([ns])(\d{2})_([ew])(\d{3})_([ns])(\d{2})$")


class GbaSourceError(RuntimeError):
    """Base error for GBA acquisition failures."""


class GbaTileUnavailable(GbaSourceError):
    """Raised when the official dataset does not publish a requested tile."""


ProgressCallback = Callable[[float, str], None]


@dataclass(frozen=True)
class GbaSelection:
    """WGS84 bounding box used to select GBA tiles and buildings."""

    west: float
    south: float
    east: float
    north: float

    def validated(self) -> "GbaSelection":
        values = (self.west, self.south, self.east, self.north)
        if not all(math.isfinite(float(value)) for value in values):
            raise ValueError("GBA selection bounds must be finite")
        if not (-180.0 <= self.west < self.east <= 180.0):
            raise ValueError("GBA selection longitude bounds are invalid")
        if not (-85.05112878 <= self.south < self.north <= 85.05112878):
            raise ValueError(
                "GBA selection latitude bounds must be inside the Web Mercator range"
            )
        return self

    @property
    def center(self) -> tuple[float, float]:
        return ((self.west + self.east) / 2.0, (self.south + self.north) / 2.0)

    @classmethod
    def from_center_radius_m(cls, longitude: float, latitude: float, radius_m: float) -> "GbaSelection":
        longitude = float(longitude)
        latitude = float(latitude)
        radius = float(radius_m)
        if not math.isfinite(radius) or radius <= 0.0:
            raise ValueError("radius_m must be a positive number")
        if not math.isfinite(longitude) or not -180.0 <= longitude <= 180.0:
            raise ValueError("longitude must be between -180 and 180")
        if not math.isfinite(latitude) or not -85.0 <= latitude <= 85.0:
            raise ValueError("latitude must be between -85 and 85")
        origin_x, origin_y = wgs84_to_web_mercator(longitude, latitude)
        scale = math.cos(math.radians(latitude))
        # Convert true metres to Web Mercator metres at the selection latitude.
        mercator_radius = radius / max(scale, 1e-9)
        west, south = web_mercator_to_wgs84(origin_x - mercator_radius, origin_y - mercator_radius)
        east, north = web_mercator_to_wgs84(origin_x + mercator_radius, origin_y + mercator_radius)
        return cls(
            west=max(-180.0, west),
            south=max(-90.0, south),
            east=min(180.0, east),
            north=min(90.0, north),
        ).validated()

    @classmethod
    def from_bbox(cls, west: float, south: float, east: float, north: float) -> "GbaSelection":
        return cls(float(west), float(south), float(east), float(north)).validated()

    def to_web_mercator_bounds(self) -> tuple[float, float, float, float]:
        """Return ``(min_x, min_y, max_x, max_y)`` in EPSG:3857."""

        corners = [
            wgs84_to_web_mercator(self.west, self.south),
            wgs84_to_web_mercator(self.west, self.north),
            wgs84_to_web_mercator(self.east, self.south),
            wgs84_to_web_mercator(self.east, self.north),
        ]
        xs = [point[0] for point in corners]
        ys = [point[1] for point in corners]
        return min(xs), min(ys), max(xs), max(ys)


@dataclass(frozen=True)
class GbaTile:
    """One official 5° x 5° GBA tile and its dataset directory."""

    tile_id: str
    continent: str

    @property
    def relative_path(self) -> str:
        return f"{self.continent}/{self.tile_id}"

    def lod1_url(self) -> str:
        return _resolve_url(GBA_LOD1_REPOSITORY, f"LoD1/{self.relative_path}.json")

    def polygon_url(self) -> str:
        return _resolve_url(GBA_LOD1_REPOSITORY, f"Polygon/{self.relative_path}.geojson")

    def odbl_polygon_url(self) -> str:
        return _resolve_url(GBA_ODBL_REPOSITORY, f"{self.relative_path}.geojson")


@dataclass(frozen=True)
class GbaMergeResult:
    geojson_path: Path
    feature_count: int
    height_count: int
    source_counts: dict[str, int]
    tiles: tuple[str, ...]


def _resolve_url(repository: str, relative_path: str) -> str:
    return f"{GBA_HUGGING_FACE_DATASETS}/{repository}/resolve/{GBA_REVISION}/{relative_path}"


def _format_longitude(value: float) -> str:
    normalized = 0.0 if abs(value) < 1e-9 else float(value)
    letter = "e" if normalized >= 0.0 else "w"
    return f"{letter}{abs(int(round(normalized))):03d}"


def _format_latitude(value: float) -> str:
    normalized = 0.0 if abs(value) < 1e-9 else float(value)
    letter = "n" if normalized >= 0.0 else "s"
    return f"{letter}{abs(int(round(normalized))):02d}"


def gba_tile_id(longitude: float, latitude: float) -> str:
    """Return the official GBA 5° tile id containing a WGS84 point."""

    longitude = float(longitude)
    latitude = float(latitude)
    if not math.isfinite(longitude) or not -180.0 <= longitude <= 180.0:
        raise ValueError("longitude must be between -180 and 180")
    if not math.isfinite(latitude) or not -90.0 <= latitude <= 90.0:
        raise ValueError("latitude must be between -90 and 90")
    west = math.floor(longitude / GBA_TILE_SIZE_DEGREES) * GBA_TILE_SIZE_DEGREES
    south = math.floor(latitude / GBA_TILE_SIZE_DEGREES) * GBA_TILE_SIZE_DEGREES
    # The official grid is half-open; longitude 180 belongs to the last tile.
    if west >= 180.0:
        west = 180.0 - GBA_TILE_SIZE_DEGREES
    if south >= 90.0:
        south = 90.0 - GBA_TILE_SIZE_DEGREES
    east = west + GBA_TILE_SIZE_DEGREES
    north = south + GBA_TILE_SIZE_DEGREES
    return f"{_format_longitude(west)}_{_format_latitude(north)}_{_format_longitude(east)}_{_format_latitude(south)}"


def gba_tile_bounds(tile_id: str) -> GbaSelection:
    """Parse an official GBA tile id into WGS84 bounds."""

    match = _TILE_ID_PATTERN.match(str(tile_id).strip().lower())
    if not match:
        raise ValueError(f"Invalid GBA tile id: {tile_id!r}")
    west_letter, west_text, north_letter, north_text, east_letter, east_text, south_letter, south_text = match.groups()
    west = int(west_text) * (-1 if west_letter == "w" else 1)
    east = int(east_text) * (-1 if east_letter == "w" else 1)
    north = int(north_text) * (-1 if north_letter == "s" else 1)
    south = int(south_text) * (-1 if south_letter == "s" else 1)
    bounds = GbaSelection(float(west), float(south), float(east), float(north))
    if bounds.east - bounds.west != GBA_TILE_SIZE_DEGREES or bounds.north - bounds.south != GBA_TILE_SIZE_DEGREES:
        raise ValueError(f"Invalid GBA tile id: {tile_id!r}")
    return bounds


def gba_tiles_for_selection(selection: GbaSelection, *, max_tiles: int = 9) -> tuple[str, ...]:
    """Return the official GBA tiles intersecting a WGS84 selection."""

    selection = selection.validated()
    west_index = int(math.floor((selection.west + 1e-12) / GBA_TILE_SIZE_DEGREES))
    east_index = int(math.ceil((selection.east - 1e-12) / GBA_TILE_SIZE_DEGREES)) - 1
    south_index = int(math.floor((selection.south + 1e-12) / GBA_TILE_SIZE_DEGREES))
    north_index = int(math.ceil((selection.north - 1e-12) / GBA_TILE_SIZE_DEGREES)) - 1
    west_index = max(-36, min(35, west_index))
    east_index = max(-36, min(35, east_index))
    south_index = max(-18, min(17, south_index))
    north_index = max(-18, min(17, north_index))
    tile_ids: list[str] = []
    for row in range(south_index, north_index + 1):
        for col in range(west_index, east_index + 1):
            tile_ids.append(gba_tile_id(col * GBA_TILE_SIZE_DEGREES + 1e-9, row * GBA_TILE_SIZE_DEGREES + 1e-9))
    unique = tuple(dict.fromkeys(tile_ids))
    if not unique:
        raise GbaSourceError("No GBA tile intersects the requested selection")
    if len(unique) > max_tiles:
        raise ValueError(
            f"Selection spans {len(unique)} GBA tiles; narrow the area to at most {max_tiles} tiles"
        )
    return unique


def load_tile_index(
    cache_dir: Path = DEFAULT_TILE_INDEX_CACHE,
    *,
    index_path: Path | None = None,
    refresh: bool = False,
    progress_cb: ProgressCallback | None = None,
    opener=None,
) -> dict[str, str]:
    """Load the official tile → continent map from ``representative/lod1.geojson``.

    Returns a mapping of official tile id to the continent directory used by
    the Hugging Face dataset. A local copy can be supplied with ``index_path``
    for air-gapped verification; otherwise the official index is downloaded and
    cached under ``cache_dir``.
    """

    if index_path is not None:
        path = Path(index_path)
        if not path.is_file():
            raise FileNotFoundError(f"GBA tile index does not exist: {path}")
    else:
        cache_dir = Path(cache_dir)
        path = cache_dir / "representative_lod1.geojson"
        if refresh or not path.is_file():
            cache_dir.mkdir(parents=True, exist_ok=True)
            _report(progress_cb, 0.0, "Downloading official GBA tile index")
            download_file(GBA_TILE_INDEX_URL, path, progress_cb=None, opener=opener)
            _report(progress_cb, 1.0, "Official GBA tile index ready")
    return _parse_tile_index(path)


def _parse_tile_index(path: Path) -> dict[str, str]:
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise GbaSourceError(f"Could not read the official GBA tile index {path}: {exc}") from exc
    features = payload.get("features") if isinstance(payload, dict) else None
    if not isinstance(features, list):
        raise GbaSourceError(f"Official GBA tile index {path} has no features array")
    index: dict[str, str] = {}
    for feature in features:
        if not isinstance(feature, dict):
            continue
        properties = feature.get("properties") if isinstance(feature.get("properties"), dict) else {}
        tile = str(properties.get("tile") or "").strip()
        if "/" not in tile:
            continue
        continent, tile_id = tile.split("/", 1)
        try:
            gba_tile_bounds(tile_id)
        except ValueError:
            continue
        if continent:
            index[tile_id] = continent
    if not index:
        raise GbaSourceError(f"Official GBA tile index {path} did not contain any canonical tiles")
    return index


def resolve_tiles(
    selection: GbaSelection,
    index: dict[str, str],
) -> tuple[GbaTile, ...]:
    """Resolve the official tiles for a selection and reject unpublished tiles."""

    tile_ids = gba_tiles_for_selection(selection)
    resolved: list[GbaTile] = []
    missing: list[str] = []
    for tile_id in tile_ids:
        continent = index.get(tile_id)
        if not continent:
            missing.append(tile_id)
            continue
        resolved.append(GbaTile(tile_id=tile_id, continent=continent))
    if missing:
        raise GbaTileUnavailable(
            "The official GlobalBuildingAtlas release does not publish data for: "
            + ", ".join(missing)
            + ". Try a nearby area covered by the dataset; the official tile index "
            "lists all published 5° tiles."
        )
    return tuple(resolved)


def _report(progress_cb: ProgressCallback | None, progress: float, message: str) -> None:
    if progress_cb:
        progress_cb(max(0.0, min(1.0, float(progress))), message)


def download_file(
    url: str,
    destination: Path,
    *,
    progress_cb: ProgressCallback | None = None,
    opener=None,
    max_bytes: int | None = None,
) -> Path:
    """Download ``url`` to ``destination`` atomically, resuming partial files."""

    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name(f"{destination.name}.part")
    existing = partial.stat().st_size if partial.is_file() else 0
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    if existing > 0:
        request.add_header("Range", f"bytes={existing}-")
        _report(progress_cb, 0.0, f"Resuming {destination.name} at {existing} bytes")
    try:
        response = _open_with(request, opener)
    except urllib.error.HTTPError as exc:
        if exc.code == 416 and existing > 0:
            _validate_download(destination=partial, suffix=destination.suffix.lower(), url=url)
            partial.replace(destination)
            return destination
        raise GbaSourceError(f"Could not download {url}: HTTP {exc.code} {exc.reason}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise GbaSourceError(f"Could not download {url}: {exc}") from exc

    with response:
        status = getattr(response, "status", 200)
        headers = getattr(response, "headers", {}) or {}
        total_text = headers.get("Content-Length") if hasattr(headers, "get") else None
        try:
            total = int(total_text) if total_text is not None else 0
        except (TypeError, ValueError):
            total = 0
        if status == 200 and existing > 0:
            existing = 0
        write_mode = "ab" if status == 206 and existing > 0 else "wb"
        downloaded = existing
        if total and max_bytes is not None and existing + total > max_bytes:
            raise GbaSourceError(
                f"{destination.name} is larger than the configured {max_bytes} byte limit"
            )
        started = time.monotonic()
        last_report = 0.0
        try:
            with open(partial, write_mode) as handle:
                while True:
                    chunk = response.read(DOWNLOAD_CHUNK_BYTES)
                    if not chunk:
                        break
                    handle.write(chunk)
                    downloaded += len(chunk)
                    if max_bytes is not None and downloaded > max_bytes:
                        raise GbaSourceError(
                            f"{destination.name} exceeded the configured {max_bytes} byte limit"
                        )
                    if total and progress_cb:
                        now = time.monotonic()
                        if now - last_report < 0.5 and downloaded < existing + total:
                            continue
                        last_report = now
                        elapsed = max(1e-6, now - started)
                        speed = (downloaded - existing) / elapsed / (1024 * 1024)
                        _report(
                            progress_cb,
                            min(0.99, downloaded / (existing + total)),
                            f"Downloading {destination.name}: "
                            f"{downloaded / (1024 * 1024):.1f} MB "
                            f"({speed:.1f} MB/s)",
                        )
        except Exception:
            # Keep the .part file for an explicit retry/resume.
            raise
    if total and downloaded < existing + total and status == 206:
        # A truncated range transfer stays partial and is retried next run.
        raise GbaSourceError(
            f"Incomplete download for {url}: {downloaded} of {existing + total} bytes"
        )
    _validate_download(destination=partial, suffix=destination.suffix.lower(), url=url)
    partial.replace(destination)
    _report(progress_cb, 1.0, f"Cached {destination.name}")
    return destination


def _open_with(request: urllib.request.Request, opener):
    if opener is not None:
        return opener(request)
    return urllib.request.urlopen(request, timeout=60)


def _validate_download(*, destination: Path, suffix: str, url: str) -> None:
    """Cheap structural check so an HTML error page is never cached as data."""

    try:
        with open(destination, "rb") as handle:
            head = handle.read(512).lstrip()
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - 64))
            tail = handle.read().rstrip()
    except OSError as exc:
        raise GbaSourceError(f"Could not read downloaded file for {url}: {exc}") from exc
    if suffix in {".json", ".geojson"}:
        if not head.startswith(b"{"):
            raise GbaSourceError(f"Downloaded file for {url} is not JSON; the download may have failed")
        if not tail.endswith(b"}"):
            raise GbaSourceError(
                f"Downloaded file for {url} is truncated (missing final JSON brace); retry the download"
            )
    if head[:15].lower().startswith(b"<!doctype html") or head[:5].lower() == b"<html":
        raise GbaSourceError(f"Downloaded file for {url} is an HTML page; the download may have failed")


def _cached_json_is_usable(path: Path) -> bool:
    try:
        with open(path, "rb") as handle:
            head = handle.read(1).lstrip()
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - 64))
            tail = handle.read().rstrip()
    except OSError:
        return False
    return size > 1 and head == b"{" and tail.endswith(b"}")


def fetch_gba_tile_files(
    tile: GbaTile,
    cache_dir: Path = DEFAULT_TILE_INDEX_CACHE,
    *,
    include_odbl: bool = False,
    refresh: bool = False,
    progress_cb: ProgressCallback | None = None,
    opener=None,
) -> dict[str, Path]:
    """Download (or reuse) the official files for one GBA tile."""

    tile_dir = Path(cache_dir) / "tiles" / tile.tile_id
    tile_dir.mkdir(parents=True, exist_ok=True)
    sources = {
        "lod1": (tile.lod1_url(), tile_dir / "lod1.json"),
        "polygon": (tile.polygon_url(), tile_dir / "polygon.geojson"),
    }
    if include_odbl:
        sources["odbl"] = (tile.odbl_polygon_url(), tile_dir / "odbl.geojson")
    files: dict[str, Path] = {}
    for dataset, (url, path) in sources.items():
        if refresh or not path.is_file() or not _cached_json_is_usable(path):
            _report(progress_cb, 0.0, f"Fetching {dataset} data for {tile.tile_id}")
            download_file(url, path, progress_cb=progress_cb, opener=opener)
        files[dataset] = path
    return files


def iter_geojson_features(path: Path) -> Iterator[dict]:
    """Yield features from the official line-delimited GBA GeoJSON files."""

    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            stripped = line.strip()
            if not stripped.startswith("{"):
                continue
            # Official files are line-delimited JSON with a trailing comma
            # after every feature except the last one in the array.
            if stripped.endswith(","):
                stripped = stripped[:-1]
            try:
                payload = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict) and payload.get("type") == "Feature":
                yield payload


def feature_key(properties: dict) -> str:
    """Return the official LoD1 join key: source + id + region."""

    return (
        str(properties.get("source", ""))
        + str(properties.get("id", ""))
        + str(properties.get("region", ""))
    )


def _geometry_bounds(geometry: dict) -> tuple[float, float, float, float] | None:
    geometry_type = geometry.get("type")
    coordinates = geometry.get("coordinates")
    polygons: list = []
    if geometry_type == "Polygon" and isinstance(coordinates, list):
        polygons = [coordinates]
    elif geometry_type == "MultiPolygon" and isinstance(coordinates, list):
        polygons = [polygon for polygon in coordinates if isinstance(polygon, list)]
    xs: list[float] = []
    ys: list[float] = []
    for polygon in polygons:
        for ring in polygon if isinstance(polygon, list) else []:
            for point in ring if isinstance(ring, list) else []:
                if not isinstance(point, (list, tuple)) or len(point) < 2:
                    continue
                try:
                    x = float(point[0])
                    y = float(point[1])
                except (TypeError, ValueError):
                    continue
                if math.isfinite(x) and math.isfinite(y):
                    xs.append(x)
                    ys.append(y)
    if not xs or not ys:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def _bounds_intersect(
    left: tuple[float, float, float, float],
    right: tuple[float, float, float, float],
) -> bool:
    return not (
        left[2] < right[0] or right[2] < left[0] or left[3] < right[1] or right[3] < left[1]
    )


def _coerce_float(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def read_selected_heights(
    path: Path,
    keys: set[str],
    *,
    progress_cb: ProgressCallback | None = None,
    chunk_bytes: int = DOWNLOAD_CHUNK_BYTES,
) -> dict[str, tuple[float, float]]:
    """Stream the official LoD1 height index and keep only requested keys.

    The official ``LoD1/*.json`` files are a single JSON object that can exceed
    300 MB. Streaming avoids loading the full object while preserving the
    official ``source + id + region`` join key and ``height``/``var`` values.
    """

    if not keys:
        return {}
    heights: dict[str, tuple[float, float]] = {}
    total = Path(path).stat().st_size
    read_bytes = 0
    buffer = b""
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(chunk_bytes)
            if not chunk:
                break
            read_bytes += len(chunk)
            buffer += chunk
            last_end = 0
            for match in _HEIGHT_ENTRY_PATTERN.finditer(buffer):
                last_end = match.end()
                try:
                    key = match.group(1).decode("utf-8")
                except UnicodeDecodeError:
                    continue
                if key not in keys:
                    continue
                height = _coerce_float(match.group(2))
                variance = _coerce_float(match.group(3))
                if height is None:
                    continue
                heights[key] = (height, variance if variance is not None else -999.0)
            buffer = buffer[last_end:]
            if len(buffer) > 65536:
                buffer = buffer[-65536:]
            if progress_cb and total:
                _report(
                    progress_cb,
                    min(0.99, read_bytes / total),
                    f"Reading GBA heights: {read_bytes / (1024 * 1024):.1f} MB",
                )
    _report(progress_cb, 1.0, "GBA height index parsed")
    return heights


def merge_gba_tile(
    *,
    selection: GbaSelection,
    tiles: Iterable[GbaTile],
    files_by_tile: dict[str, dict[str, Path]],
    output_path: Path,
    include_odbl: bool = False,
    max_features: int | None = None,
    progress_cb: ProgressCallback | None = None,
) -> GbaMergeResult:
    """Filter official GBA polygons to a selection and attach LoD1 heights."""

    selection = selection.validated()
    bounds = selection.to_web_mercator_bounds()
    features: list[dict] = []
    keys: set[str] = set()
    source_counts: dict[str, int] = {}
    seen_keys: set[str] = set()
    tile_list = tuple(tiles)

    for tile in tile_list:
        files = files_by_tile[tile.tile_id]
        polygon_paths = [files["polygon"]]
        if include_odbl and "odbl" in files:
            polygon_paths.insert(0, files["odbl"])
        for polygon_path in polygon_paths:
            for feature in iter_geojson_features(polygon_path):
                properties = feature.get("properties") if isinstance(feature.get("properties"), dict) else {}
                geometry = feature.get("geometry")
                if not isinstance(geometry, dict):
                    continue
                geometry_bounds = _geometry_bounds(geometry)
                if geometry_bounds is None or not _bounds_intersect(geometry_bounds, bounds):
                    continue
                key = feature_key(properties)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                features.append(
                    {
                        "type": "Feature",
                        "properties": {
                            "source": str(properties.get("source", "")),
                            "id": str(properties.get("id", "")),
                            "region": str(properties.get("region", "")),
                            "tile": tile.tile_id,
                        },
                        "geometry": geometry,
                    }
                )
                keys.add(key)
                source = str(properties.get("source", "unknown"))
                source_counts[source] = source_counts.get(source, 0) + 1
                if max_features is not None and len(features) >= int(max_features):
                    break
            if max_features is not None and len(features) >= int(max_features):
                break
        if max_features is not None and len(features) >= int(max_features):
            break

    if not features:
        if not include_odbl:
            raise GbaSourceError(
                "No GBA Part II buildings intersect the requested area. This area may "
                "only have ODbL (Part I) footprints, or the official tile may be sparse. "
                "Re-run with ODbL enabled (omit --no-odbl), or use a larger radius."
            )
        raise GbaSourceError(
            "No GBA buildings intersect the requested area. The official tile may be "
            "sparsely populated; try a larger radius or a different location."
        )

    heights: dict[str, tuple[float, float]] = {}
    for tile in tile_list:
        files = files_by_tile[tile.tile_id]
        _report(progress_cb, 0.0, f"Reading GBA heights for {tile.tile_id}")
        heights.update(read_selected_heights(files["lod1"], keys, progress_cb=None))

    height_count = 0
    for feature in features:
        key = feature_key(feature["properties"])
        height, variance = heights.get(key, (None, None))
        if height is not None and height > 0.0:
            feature["properties"]["height"] = height
            feature["properties"]["var"] = variance
            height_count += 1
        else:
            # Missing and sentinel heights are left unset so the importer
            # applies its documented default instead of extruding a -999 m box.
            feature["properties"]["height"] = None
            feature["properties"]["var"] = None

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "type": "FeatureCollection",
        "name": f"gba_{'_'.join(tile.tile_id for tile in tile_list)}",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::3857"}},
        "features": features,
    }
    temporary = output_path.with_name(f"{output_path.name}.tmp")
    temporary.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    temporary.replace(output_path)
    _report(progress_cb, 1.0, f"Merged {len(features):,} GBA buildings")
    return GbaMergeResult(
        geojson_path=output_path,
        feature_count=len(features),
        height_count=height_count,
        source_counts=dict(sorted(source_counts.items())),
        tiles=tuple(tile.tile_id for tile in tile_list),
    )


def gba_metadata(
    *,
    tiles: Iterable[GbaTile],
    include_odbl: bool,
) -> dict[str, object]:
    """Return provenance/licensing metadata stored with a generated scene."""

    tile_list = tuple(tiles)
    return {
        "dataset": "GlobalBuildingAtlas",
        "dataset_url": GBA_LOD1_DATASET_URL,
        "tile_ids": [tile.tile_id for tile in tile_list],
        "license": GBA_LICENSE,
        "odbl_polygons_included": bool(include_odbl),
        "odbl_license": GBA_ODBL_LICENSE if include_odbl else None,
        "odbl_dataset_url": GBA_ODBL_DATASET_URL if include_odbl else None,
        "citation": GBA_DATASET_CITATION,
        "acquisition": "downloaded directly from the official Hugging Face dataset",
    }
