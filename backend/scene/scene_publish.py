"""Publish complete importer-owned scene trees on one filesystem."""

from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import tempfile
from uuid import uuid4

from backend.scene.scene_catalog import IMPORT_MARKER
from backend.scene.xml_catalog import load_scene_manifest


@contextmanager
def exclusive_writer(lock: Path):
    try:
        lock.mkdir()
    except FileExistsError as exc:
        raise FileExistsError(f"Another writer may be active. Check the import lock: {lock}") from exc
    try:
        yield
    finally:
        lock.rmdir()


def check_destination(path: Path, replace: bool) -> Path:
    if path.is_symlink():
        raise ValueError("Scene root cannot be a symbolic link")
    root = path.resolve()
    if not root.exists() or (root.is_dir() and not any(root.iterdir())):
        return root
    if not replace:
        raise FileExistsError(f"Scene root {root} is not empty. Choose another root or use --replace")
    try:
        marker = json.loads((root / IMPORT_MARKER).read_text(encoding="utf-8"))
        files = set(marker["files"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"Refusing to replace an unowned scene: {root}") from exc
    # Never recursively remove a mixed tree, even if it was originally generated here.
    for item in root.rglob("*"):
        name = item.relative_to(root).as_posix()
        if item.is_symlink():
            raise ValueError(f"Refusing to replace a scene containing a symbolic link: {item}")
        if item.is_dir() or name in files or name == IMPORT_MARKER:
            continue
        raise ValueError(f"Refusing to remove an unrelated file: {item}")
    return root


@contextmanager
def stage_scene(path: Path, replace: bool):
    root = check_destination(path, replace)
    root.parent.mkdir(parents=True, exist_ok=True)
    with exclusive_writer(root.with_name(f".{root.name}.import-lock")):
        check_destination(path, replace)
        with tempfile.TemporaryDirectory(dir=root.parent, prefix=f".{root.name}.stage-") as tmp:
            stage = Path(tmp) / "scene"
            yield stage
            manifest = load_scene_manifest(stage)
            coverage = json.loads((stage / "coverage.json").read_text(encoding="utf-8"))
            defaults = manifest.metadata.get("default_tile_ids")
            if (not defaults or not set(defaults) <= manifest.tiles.keys()
                    or coverage.get("generation_id") != manifest.metadata.get("generation_id")
                    or coverage.get("scene_id") != manifest.metadata.get("scene_id")
                    or any(not (stage / mesh.relative_path).with_suffix(".npz").is_file()
                           for mesh in manifest.meshes if mesh.category == "BUILDING")
                    or {tile["id"] for tile in coverage["tiles"]} != manifest.tiles.keys()
                    or manifest.integrity["missing_mesh_count"] or manifest.integrity["orphan_mesh_count"]):
                raise ValueError("Generated scene failed mesh or tile validation")
            files = {p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file()}
            # Only allow the exact files the lazy bundle writer may create.
            for bundle in manifest.bundles:
                files.update(bundle.relative_path + suffix for suffix in ("", ".gz", ".sources.json"))
            (stage / IMPORT_MARKER).write_text(json.dumps({"files": sorted(files)}), encoding="utf-8")
            backup = root.with_name(f".{root.name}.backup-{uuid4().hex}")
            if check_destination(path, replace) != root:
                raise ValueError("Scene path changed during generation")
            if root.exists():
                root.rename(backup)
            try:
                stage.rename(root)
            except BaseException:
                if backup.exists():
                    backup.rename(root)
                raise
            if backup.exists():
                shutil.rmtree(backup)
