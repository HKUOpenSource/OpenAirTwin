from __future__ import annotations

import json
from pathlib import Path

from backend.scene.open3dhk_coverage import OPEN3DHK_COVERAGE_PATH


IMPORT_MARKER = ".openairtwin-geojson.json"
SCENE_METADATA_FILENAME = "scene_metadata.json"
SCENE_COVERAGE_FILENAME = "coverage.json"


def load_scene_metadata(scene_root: Path) -> dict:
    """Read optional scene metadata written by the GeoJSON importer."""

    path = Path(scene_root) / SCENE_METADATA_FILENAME
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if (path.parent / IMPORT_MARKER).exists():
            raise ValueError("Generated scene metadata is missing")
        return {}
    if not isinstance(payload, dict):
        raise ValueError("Invalid scene metadata")
    if (path.parent / IMPORT_MARKER).exists() and payload.get("source_format") != "geojson":
        raise ValueError("Generated scene metadata is incomplete")
    return payload


def allows_tile_downloads(metadata: dict) -> bool:
    return (metadata.get("source_format") != "geojson"
            and metadata.get("provider", "open3dhk") == "open3dhk"
            and metadata.get("capabilities", {}).get("incremental_download", True))


def _load_json_object(path: Path) -> dict | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def load_scene_coverage(scene_root: Path) -> dict:
    """Return the scene's tile coverage, falling back to bundled Open3DHK data."""

    scene_root = Path(scene_root)
    payload = _load_json_object(scene_root / SCENE_COVERAGE_FILENAME)
    if payload is not None and isinstance(payload.get("tiles"), list):
        return payload
    metadata = load_scene_metadata(scene_root)
    if not allows_tile_downloads(metadata):
        # A generated scene without coverage is incomplete; do not present the
        # bundled Hong Kong coverage as if it belonged to that scene.
        return {"tile_count": 0, "tiles": []}
    fallback = _load_json_object(OPEN3DHK_COVERAGE_PATH)
    if fallback is None:
        return {"tile_count": 0, "tiles": []}
    return fallback
