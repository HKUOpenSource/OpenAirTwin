from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
from threading import Lock
from uuid import uuid4

import numpy as np

from backend import __version__


TRIANGLE_FACE_DTYPE = np.dtype([("count", "u1"), ("indices", "<i4", (3,))])
VERTEX_DTYPE = np.dtype("<f4")
_BUNDLE_BUILD_LOCK = Lock()
_GLB_MAGIC = 0x46546C67
_GLB_VERSION = 2
_GLB_JSON_CHUNK = 0x4E4F534A
_GLB_BIN_CHUNK = 0x004E4942
_GL_ARRAY_BUFFER = 34962
_GL_ELEMENT_ARRAY_BUFFER = 34963
_GL_FLOAT = 5126
_GL_UNSIGNED_SHORT = 5123
_GL_UNSIGNED_INT = 5125
_BUNDLE_SOURCE_MANIFEST_VERSION = 2
_TRIANGLE_DEDUP_QUANTIZATION_M = 1e-5


def _safe_path_component(value: object) -> str:
    text = str(value)
    cleaned = re.sub(r"[^0-9A-Za-z_.() -]+", "_", text)
    cleaned = cleaned.strip("._")
    if not cleaned:
        cleaned = "unnamed"
    if cleaned != text or cleaned in {".", ".."}:
        digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]
        cleaned = f"{cleaned}_{digest}"
    return cleaned


@dataclass(frozen=True)
class TileBundleRecord:
    bundle_id: str
    relative_path: str
    tile: str
    category: str
    bsdf_id: str
    mesh_count: int
    source_relative_paths: tuple[str, ...]
    size_bytes: int | None = None
    cache_exists: bool = False
    cache_key: str | None = None
    compressed_size_bytes: int | None = None
    compressed_cache_exists: bool = False
    tile_ids: tuple[str, ...] = ()

    def to_api_dict(self) -> dict:
        return {
            "bundle_id": self.bundle_id,
            **({"tile_ids": list(self.tile_ids)} if self.tile_ids else {}),
            "path": self.relative_path,
            "asset_format": "glb",
            "tile": self.tile,
            "category": self.category,
            "bsdf_id": self.bsdf_id,
            "mesh_count": self.mesh_count,
            "size_bytes": self.size_bytes,
            "cache_exists": self.cache_exists,
            "cache_key": self.cache_key,
            "compressed_size_bytes": self.compressed_size_bytes,
            "compressed_cache_exists": self.compressed_cache_exists,
        }


@dataclass(frozen=True)
class TileBundleBuildResult:
    bundle: TileBundleRecord
    bundle_path: Path
    built: bool
    vertex_count: int
    face_count: int
    compressed_path: Path | None = None
    compressed: bool = False
    compressed_size_bytes: int | None = None


@dataclass(frozen=True)
class _PlyHeader:
    vertex_count: int
    face_count: int


def build_tile_bundle_records(meshes: list[object], scene_root: Path | None = None) -> list[TileBundleRecord]:
    grouped: dict[tuple[str, str, str, tuple[str, ...]], list[str]] = defaultdict(list)
    for mesh in meshes:
        grouped[(mesh.tile, mesh.category, mesh.bsdf_id, getattr(mesh, "tile_ids", ()))].append(mesh.relative_path)

    bundles: list[TileBundleRecord] = []
    for tile, category, bsdf_id, members in sorted(grouped):
        mesh_paths = tuple(sorted(grouped[(tile, category, bsdf_id, members)]))
        suffix = ""
        if members:
            suffix = "__" + hashlib.sha256(json.dumps(members).encode()).hexdigest()[:16]
        if not mesh_paths:
            continue
        relative_path = (
            f"cache/render_bundles/{_safe_path_component(tile)}/"
            f"{_safe_path_component(category)}__{_safe_path_component(bsdf_id)}{suffix}.glb"
        )
        bundle_path = None if scene_root is None else scene_root / relative_path
        cache_exists = bool(bundle_path is not None and bundle_path.is_file())
        size_bytes = None
        cache_key = None
        compressed_cache_exists = False
        compressed_size_bytes = None
        if cache_exists and bundle_path is not None:
            size_bytes = bundle_path.stat().st_size
            cache_key = bundle_source_cache_key(scene_root, TileBundleRecord(
                bundle_id=f"{tile}__{category}__{bsdf_id}{suffix}",
                tile_ids=members,
                relative_path=relative_path,
                tile=tile,
                category=category,
                bsdf_id=bsdf_id,
                mesh_count=len(mesh_paths),
                source_relative_paths=mesh_paths,
                size_bytes=None,
                cache_exists=False,
                cache_key=None,
                compressed_size_bytes=None,
                compressed_cache_exists=False,
            )) or bundle_cache_key(bundle_path)
            compressed_path = compressed_tile_bundle_path(bundle_path)
            compressed_cache_exists = compressed_tile_bundle_is_fresh(bundle_path, compressed_path)
            compressed_size_bytes = compressed_path.stat().st_size if compressed_cache_exists else None
        bundles.append(
            TileBundleRecord(
                bundle_id=f"{tile}__{category}__{bsdf_id}{suffix}",
                tile_ids=members,
                relative_path=relative_path,
                tile=tile,
                category=category,
                bsdf_id=bsdf_id,
                mesh_count=len(mesh_paths),
                source_relative_paths=mesh_paths,
                size_bytes=size_bytes,
                cache_exists=cache_exists,
                cache_key=cache_key,
                compressed_size_bytes=compressed_size_bytes,
                compressed_cache_exists=compressed_cache_exists,
            )
        )
    return bundles


def ensure_tile_bundle(
    scene_root: Path,
    bundle: TileBundleRecord,
    force: bool = False,
    *,
    compress: bool = True,
    compress_existing: bool = False,
) -> TileBundleBuildResult:
    resolved_scene_root = Path(scene_root).resolve()
    bundle_root = (resolved_scene_root / "cache" / "render_bundles").resolve()
    bundle_path = (resolved_scene_root / bundle.relative_path).resolve()
    try:
        bundle_path.relative_to(bundle_root)
    except ValueError:
        raise ValueError(f"Bundle path escapes the render bundle cache: {bundle.relative_path}") from None
    built = False
    compressed = False
    vertex_count = 0
    face_count = 0

    with _BUNDLE_BUILD_LOCK:
        if force or _bundle_needs_build(scene_root, bundle, bundle_path):
            vertex_count, face_count = _build_tile_bundle(scene_root, bundle, bundle_path)
            built = True
        if compress and (built or compress_existing):
            _, compressed = ensure_compressed_tile_bundle(bundle_path)

    if not built:
        header = _read_glb_geometry_counts(bundle_path)
        vertex_count = header.vertex_count
        face_count = header.face_count

    compressed_path = compressed_tile_bundle_path(bundle_path)
    compressed_exists = compressed_tile_bundle_is_fresh(bundle_path, compressed_path)
    return TileBundleBuildResult(
        bundle=bundle,
        bundle_path=bundle_path,
        built=built,
        vertex_count=vertex_count,
        face_count=face_count,
        compressed_path=compressed_path if compressed_exists else None,
        compressed=compressed,
        compressed_size_bytes=compressed_path.stat().st_size if compressed_exists else None,
    )


def build_all_tile_bundles(
    scene_root: Path,
    bundles: list[TileBundleRecord],
    *,
    tile_ids: set[str] | None = None,
    bundle_ids: set[str] | None = None,
    force: bool = False,
    compress: bool = True,
    compress_existing: bool = False,
) -> list[TileBundleBuildResult]:
    selected = [
        bundle
        for bundle in bundles
        if (tile_ids is None or tile_ids.intersection(bundle.tile_ids or (bundle.tile,)))
        and (bundle_ids is None or bundle.bundle_id in bundle_ids)
    ]
    return [
        ensure_tile_bundle(
            scene_root,
            bundle,
            force=force,
            compress=compress,
            compress_existing=compress_existing,
        )
        for bundle in selected
    ]


def bundle_cache_key(bundle_path: Path) -> str:
    stat = bundle_path.stat()
    return f"{stat.st_mtime_ns:x}-{stat.st_size:x}"


def bundle_source_cache_key(scene_root: Path | None, bundle: TileBundleRecord) -> str | None:
    if scene_root is None or not bundle.source_relative_paths:
        return None
    try:
        source_manifest = _bundle_source_manifest(scene_root, bundle)
    except (FileNotFoundError, OSError, ValueError):
        return None
    payload = json.dumps(source_manifest, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return f"src-{hashlib.sha1(payload.encode('utf-8')).hexdigest()[:20]}"


def _bundle_source_manifest_path(bundle_path: Path) -> Path:
    return bundle_path.with_name(f"{bundle_path.name}.sources.json")


def _source_fingerprint(path: Path) -> dict[str, int]:
    stat = path.stat()
    return {"mtime_ns": int(stat.st_mtime_ns), "size_bytes": int(stat.st_size)}


def _resolve_source_path(scene_root: Path, relative_path: str) -> tuple[Path, str]:
    resolved_scene_root = Path(scene_root).resolve()
    source_path = (resolved_scene_root / relative_path).resolve()
    try:
        normalized_relative_path = source_path.relative_to(resolved_scene_root).as_posix()
    except ValueError:
        raise ValueError(f"Source mesh path escapes the scene root: {relative_path}") from None
    if not normalized_relative_path.startswith("meshes/"):
        raise ValueError(f"Source mesh must be under the scene meshes directory: {relative_path}")
    return source_path, normalized_relative_path


def _is_hong_kong_bundle(bundle: TileBundleRecord) -> bool:
    return bool(re.fullmatch(r"\d+_[NS][EW]_\d+[A-D]", bundle.tile))


def _bundle_source_manifest(scene_root: Path, bundle: TileBundleRecord) -> dict:
    sources = []
    for relative_path in bundle.source_relative_paths:
        source_path, normalized_relative_path = _resolve_source_path(scene_root, relative_path)
        if not source_path.is_file():
            raise FileNotFoundError(f"Missing source mesh for bundle {bundle.bundle_id}: {source_path}")
        sources.append({"path": normalized_relative_path, **_source_fingerprint(source_path)})
    return {
        "version": _BUNDLE_SOURCE_MANIFEST_VERSION,
        **({"compact_geometry": 1} if _is_hong_kong_bundle(bundle) else {}),
        "bundle_id": bundle.bundle_id,
        "sources": sources,
    }


def _write_bundle_source_manifest(bundle_path: Path, manifest: dict) -> None:
    manifest_path = _bundle_source_manifest_path(bundle_path)
    temp_path = manifest_path.with_name(f"{manifest_path.name}.{uuid4().hex}.tmp")
    temp_path.write_text(json.dumps(manifest, allow_nan=False, indent=2), encoding="utf-8")
    temp_path.replace(manifest_path)


def compressed_tile_bundle_path(bundle_path: Path) -> Path:
    return bundle_path.with_name(f"{bundle_path.name}.gz")


def compressed_tile_bundle_is_fresh(bundle_path: Path, compressed_path: Path | None = None) -> bool:
    compressed_path = compressed_path or compressed_tile_bundle_path(bundle_path)
    return (
        bundle_path.is_file()
        and compressed_path.is_file()
        and compressed_path.stat().st_mtime_ns >= bundle_path.stat().st_mtime_ns
    )


def ensure_compressed_tile_bundle(bundle_path: Path, *, force: bool = False) -> tuple[Path, bool]:
    if not bundle_path.is_file():
        raise FileNotFoundError(f"Cannot compress missing bundle: {bundle_path}")

    compressed_path = compressed_tile_bundle_path(bundle_path)
    if not force and compressed_tile_bundle_is_fresh(bundle_path, compressed_path):
        return compressed_path, False

    compressed_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = compressed_path.with_name(f"{compressed_path.name}.{uuid4().hex}.tmp")
    source_stat = bundle_path.stat()
    try:
        with open(bundle_path, "rb") as source, open(temp_path, "wb") as target:
            with gzip.GzipFile(filename="", mode="wb", fileobj=target, compresslevel=1, mtime=int(source_stat.st_mtime)) as gz:
                shutil.copyfileobj(source, gz, length=1024 * 1024 * 4)

        temp_path.replace(compressed_path)
        os.utime(compressed_path, ns=(source_stat.st_mtime_ns, source_stat.st_mtime_ns))
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise
    return compressed_path, True


def _bundle_needs_build(scene_root: Path, bundle: TileBundleRecord, bundle_path: Path) -> bool:
    if not bundle_path.is_file():
        return True
    if not bundle.source_relative_paths:
        return False

    expected_manifest = _bundle_source_manifest(scene_root, bundle)
    manifest_path = _bundle_source_manifest_path(bundle_path)
    try:
        cached_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return True
    return cached_manifest != expected_manifest


def _build_tile_bundle(scene_root: Path, bundle: TileBundleRecord, bundle_path: Path) -> tuple[int, int]:
    source_manifest = _bundle_source_manifest(scene_root, bundle)
    mesh_paths = [Path(scene_root).resolve() / source["path"] for source in source_manifest["sources"]]
    headers = [_read_source_ply_header(path) for path in mesh_paths]
    total_vertices = sum(header.vertex_count for header in headers)

    vertices = np.empty((total_vertices, 3), dtype=np.float32)
    triangle_blocks: list[np.ndarray] = []
    facade_ranges = []

    vertex_offset = 0
    for mesh_path, header in zip(mesh_paths, headers):
        mesh_vertices, triangles = _read_source_mesh(mesh_path, header)
        next_offset = vertex_offset + header.vertex_count
        vertices[vertex_offset:next_offset] = mesh_vertices
        # Vertex order survives triangle deduplication. Keep split parts of the
        # same Open3Dhk building on one palette without splitting draw calls.
        if source_manifest.get("compact_geometry") and bundle.category == "BUILDING" and header.vertex_count:
            building = re.sub(r"__part_\d+$", "", mesh_path.stem)
            tint = hashlib.sha256(building.encode()).digest()[0]
            facade_ranges.append((next_offset, tint))

        shifted_triangles = triangles + vertex_offset
        triangle_blocks.append(shifted_triangles)

        vertex_offset = next_offset

    merged_triangles = np.concatenate(triangle_blocks, axis=0) if triangle_blocks else np.empty((0, 3), dtype=np.uint32)
    del triangle_blocks
    merged_triangles = _deduplicate_triangles(vertices, merged_triangles)
    # Only omit normals when no corner is shared by two faces in the source.
    # Smooth meshes must retain the original area-weighted vertex normals.
    if source_manifest.get("compact_geometry") and np.bincount(merged_triangles.ravel()).max(initial=0) <= 1:
        vertices, merged_triangles, facade_ranges = _index_flat_mesh(
            vertices, merged_triangles, facade_ranges,
        )
        normals = None
    else:
        normals = _vertex_normals(vertices, merged_triangles)
    total_vertices = len(vertices)
    total_faces = int(merged_triangles.shape[0])

    bundle_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = bundle_path.with_name(f"{bundle_path.name}.{uuid4().hex}.tmp")
    try:
        with open(temp_path, "wb") as handle:
            handle.write(_build_glb_blob(bundle, vertices, normals, merged_triangles, facade_ranges))
        temp_path.replace(bundle_path)
        _write_bundle_source_manifest(bundle_path, source_manifest)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise
    return total_vertices, total_faces


def _index_flat_mesh(
    vertices: np.ndarray, triangles: np.ndarray, facade_ranges: list[tuple[int, int]],
) -> tuple[np.ndarray, np.ndarray, list[tuple[int, int]]]:
    """Weld bit-identical positions without moving corners or changing face order."""
    # Keep separate building attributes even at coincident party walls.
    remap = np.empty(len(vertices), dtype=np.uint32)
    blocks = []
    ranges = []
    start = count = 0
    for end, tint in facade_ranges or [(len(vertices), 0)]:
        block = vertices[start:end]
        data = block.view(np.uint32)
        keys = data.view(np.dtype((np.void, data.strides[0]))).ravel()
        _, first, inverse = np.unique(keys, return_index=True, return_inverse=True)
        # First-use order keeps nearby triangles close in the vertex buffer.
        order = first.argsort()
        ids = np.empty(len(order), dtype=np.uint32)
        ids[order] = np.arange(count, count + len(order), dtype=np.uint32)
        remap[start:end] = ids[inverse]
        blocks.append(block[first[order]])
        count += len(order)
        if facade_ranges:
            ranges.append((count, tint))
        start = end
    positions = blocks[0] if len(blocks) == 1 else np.concatenate(blocks)
    return positions, remap[triangles], ranges


def _vertex_normals(vertices: np.ndarray, merged_triangles: np.ndarray) -> np.ndarray:
    total_vertices = len(vertices)
    normal_accum = np.zeros((total_vertices, 3), dtype=np.float64)
    if merged_triangles.size:
        triangle_vertices = vertices[merged_triangles]
        triangle_normals = np.cross(
            triangle_vertices[:, 1] - triangle_vertices[:, 0],
            triangle_vertices[:, 2] - triangle_vertices[:, 0],
        )
        np.add.at(normal_accum, merged_triangles[:, 0], triangle_normals)
        np.add.at(normal_accum, merged_triangles[:, 1], triangle_normals)
        np.add.at(normal_accum, merged_triangles[:, 2], triangle_normals)

    normal_lengths = np.linalg.norm(normal_accum, axis=1)
    valid_normals = normal_lengths > 0
    normal_accum[valid_normals] /= normal_lengths[valid_normals, None]

    return normal_accum.astype(np.float32)


def _deduplicate_triangles(vertices: np.ndarray, triangles: np.ndarray) -> np.ndarray:
    if triangles.size == 0:
        return triangles

    triangle_vertices = vertices[triangles]
    quantized = np.rint(triangle_vertices / _TRIANGLE_DEDUP_QUANTIZATION_M).astype(np.int64)
    order = np.lexsort(
        (quantized[:, :, 2], quantized[:, :, 1], quantized[:, :, 0]),
        axis=1,
    )
    canonical = np.take_along_axis(quantized, order[:, :, None], axis=1)
    keys = np.ascontiguousarray(canonical.reshape(canonical.shape[0], 9))
    # These fixed-width integer rows need only equality, not lexicographic
    # ordering. Compare each row as a single key, then restore source order.
    rows = keys.view(np.dtype((np.void, keys.strides[0]))).ravel()
    _, unique_indices = np.unique(rows, return_index=True)
    if len(unique_indices) == len(triangles):
        return triangles
    unique_indices.sort()
    return triangles[unique_indices]


def _read_source_mesh(path: Path, header: _PlyHeader) -> tuple[np.ndarray, np.ndarray]:
    with open(path, "rb") as handle:
        _read_source_ply_header(handle)
        vertex_blob = handle.read(header.vertex_count * 12)
        if len(vertex_blob) != header.vertex_count * 12:
            raise ValueError(f"Incomplete vertex section in {path}")
        vertices = np.frombuffer(vertex_blob, dtype=VERTEX_DTYPE).reshape(header.vertex_count, 3).copy()
        face_blob = handle.read()

    expected_triangle_bytes = header.face_count * TRIANGLE_FACE_DTYPE.itemsize
    if len(face_blob) == expected_triangle_bytes:
        face_block = np.frombuffer(face_blob, dtype=TRIANGLE_FACE_DTYPE, count=header.face_count)
        if np.all(face_block["count"] == 3):
            indices = face_block["indices"].astype(np.int64, copy=True)
            _validate_face_indices(indices, header.vertex_count, path)
            return vertices, indices.astype(np.uint32, copy=False)

    triangles: list[tuple[int, int, int]] = []
    blob = memoryview(face_blob)
    offset = 0
    for _ in range(header.face_count):
        if offset >= len(blob):
            raise ValueError(f"Incomplete face section in {path}")
        vertex_count = blob[offset]
        offset += 1
        index_bytes = vertex_count * 4
        if offset + index_bytes > len(blob):
            raise ValueError(f"Incomplete face section in {path}")
        face = np.frombuffer(blob[offset:offset + index_bytes], dtype="<i4", count=vertex_count).copy()
        _validate_face_indices(face, header.vertex_count, path)
        triangles.extend(_triangulate_face(face.astype(np.uint32, copy=False)))
        offset += index_bytes

    if offset != len(blob):
        raise ValueError(f"Unexpected trailing face data in {path}")

    if not triangles:
        return vertices, np.empty((0, 3), dtype=np.uint32)

    return vertices, np.asarray(triangles, dtype=np.uint32)


def _validate_face_indices(indices: np.ndarray, vertex_count: int, path: Path) -> None:
    if indices.size == 0:
        return
    min_index = int(np.min(indices))
    max_index = int(np.max(indices))
    if min_index < 0 or max_index >= int(vertex_count):
        raise ValueError(
            f"Face index out of bounds in {path}: valid range is 0..{int(vertex_count) - 1}, "
            f"got {min_index}..{max_index}"
        )


def _read_source_ply_header(path_or_handle: Path | object) -> _PlyHeader:
    return _read_ply_header(
        path_or_handle,
        expected_vertex_layouts={
            ("property float x", "property float y", "property float z"),
        },
    )


def _read_ply_header(
    path_or_handle: Path | object,
    *,
    expected_vertex_layouts: set[tuple[str, ...]],
) -> _PlyHeader:
    close_after = False
    if isinstance(path_or_handle, Path):
        handle = open(path_or_handle, "rb")
        close_after = True
    else:
        handle = path_or_handle

    try:
        vertex_count = None
        face_count = None
        current_element = None
        vertex_properties: list[str] = []
        face_properties: list[str] = []

        while True:
            raw_line = handle.readline()
            if not raw_line:
                raise ValueError("Unexpected EOF while reading PLY header")
            line = raw_line.decode("ascii").strip()
            if line == "end_header":
                break
            if line == "ply" or line.startswith("comment "):
                continue
            if line != "format binary_little_endian 1.0" and line.startswith("format "):
                raise ValueError(f"Unsupported PLY format: {line}")
            if line.startswith("element "):
                _, element_name, element_count = line.split()
                current_element = element_name
                if element_name == "vertex":
                    vertex_count = int(element_count)
                elif element_name == "face":
                    face_count = int(element_count)
                continue
            if line.startswith("property "):
                if current_element == "vertex":
                    vertex_properties.append(line)
                elif current_element == "face":
                    face_properties.append(line)

        if vertex_count is None or face_count is None:
            raise ValueError("PLY header missing vertex or face counts")

        if tuple(vertex_properties) not in expected_vertex_layouts:
            raise ValueError(f"Unsupported vertex layout: {vertex_properties}")
        if tuple(face_properties) != ("property list uchar int vertex_indices",):
            raise ValueError(f"Unsupported face layout: {face_properties}")

        return _PlyHeader(vertex_count=vertex_count, face_count=face_count)
    finally:
        if close_after:
            handle.close()


def _triangulate_face(indices: np.ndarray) -> list[tuple[int, int, int]]:
    if len(indices) < 3:
        return []
    if len(indices) == 3:
        return [(int(indices[0]), int(indices[1]), int(indices[2]))]

    anchor = int(indices[0])
    return [
        (anchor, int(indices[offset]), int(indices[offset + 1]))
        for offset in range(1, len(indices) - 1)
    ]


def _build_glb_blob(
    bundle: TileBundleRecord,
    vertices: np.ndarray,
    normals: np.ndarray | None,
    triangles: np.ndarray,
    facade_ranges: list[tuple[int, int]] | None = None,
) -> bytes:
    if len(vertices) < 1 or int(np.asarray(triangles).size) < 3:
        raise ValueError(f"Cannot build GLB bundle {bundle.bundle_id} without triangle geometry")

    bin_blob = bytearray()
    views = []
    accessors = []

    def append(data, component_type, target, layout, **bounds):
        payload = data.tobytes(order="C")
        offset = _append_aligned(bin_blob, payload)
        index = len(views)
        views.append({
            "buffer": 0, "byteOffset": offset, "byteLength": len(payload), "target": target,
        })
        accessors.append({
            "bufferView": index, "componentType": component_type,
            "count": len(data), "type": layout, **bounds,
        })
        return index

    position = append(
        np.asarray(vertices, dtype="<f4"), _GL_FLOAT, _GL_ARRAY_BUFFER, "VEC3",
        min=vertices.min(axis=0).tolist(), max=vertices.max(axis=0).tolist(),
    )
    attributes = {"POSITION": position}
    if normals is not None:
        attributes["NORMAL"] = append(np.asarray(normals, dtype="<f4"), _GL_FLOAT, _GL_ARRAY_BUFFER, "VEC3")
    max_index = int(triangles.max())
    # glTF reserves the largest value of the index type for primitive restart.
    short = normals is None and max_index < 65535
    indices = append(
        np.asarray(triangles, dtype="<u2" if short else "<u4").reshape(-1),
        _GL_UNSIGNED_SHORT if short else _GL_UNSIGNED_INT, _GL_ELEMENT_ARRAY_BUFFER, "SCALAR",
        min=[int(triangles.min())], max=[max_index],
    )
    gltf = {
        "asset": {"version": "2.0", "generator": f"OpenAirTwin v{__version__}"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": bundle.bundle_id}],
        "meshes": [{
            "name": bundle.bundle_id,
            "primitives": [{"attributes": attributes, "indices": indices, "mode": 4}],
        }],
        "buffers": [{"byteLength": len(bin_blob)}],
        "bufferViews": views,
        "accessors": accessors,
    }

    if facade_ranges:
        gltf["meshes"][0]["extras"] = {"oatFacadeRanges": facade_ranges}
    json_blob = json.dumps(gltf, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    json_padding = (4 - (len(json_blob) % 4)) % 4
    bin_padding = (4 - (len(bin_blob) % 4)) % 4

    json_chunk = json_blob + (b" " * json_padding)
    bin_chunk = bytes(bin_blob) + (b"\x00" * bin_padding)
    total_length = 12 + 8 + len(json_chunk) + 8 + len(bin_chunk)

    return b"".join(
        [
            struct.pack("<III", _GLB_MAGIC, _GLB_VERSION, total_length),
            struct.pack("<II", len(json_chunk), _GLB_JSON_CHUNK),
            json_chunk,
            struct.pack("<II", len(bin_chunk), _GLB_BIN_CHUNK),
            bin_chunk,
        ]
    )


def _append_aligned(blob: bytearray, payload: bytes) -> int:
    offset = len(blob)
    blob.extend(payload)
    while len(blob) % 4:
        blob.append(0)
    return offset


def _read_glb_geometry_counts(path: Path) -> _PlyHeader:
    with open(path, "rb") as handle:
        header = handle.read(12)
        if len(header) != 12:
            raise ValueError(f"Invalid GLB header in {path}")
        magic, version, _ = struct.unpack("<III", header)
        if magic != _GLB_MAGIC or version != _GLB_VERSION:
            raise ValueError(f"Unsupported GLB header in {path}")

        json_length, json_type = struct.unpack("<II", handle.read(8))
        if json_type != _GLB_JSON_CHUNK:
            raise ValueError(f"Missing JSON chunk in {path}")
        json_payload = handle.read(json_length).decode("utf-8").rstrip(" \t\r\n\x00")
        document = json.loads(json_payload)

    position_accessor_index = int(document["meshes"][0]["primitives"][0]["attributes"]["POSITION"])
    index_accessor_index = int(document["meshes"][0]["primitives"][0]["indices"])
    accessors = document["accessors"]
    vertex_count = int(accessors[position_accessor_index]["count"])
    face_count = int(accessors[index_accessor_index]["count"]) // 3
    return _PlyHeader(vertex_count=vertex_count, face_count=face_count)
