from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import gc
from pathlib import Path
import sys
from threading import Lock, Thread
from time import perf_counter
import traceback

from backend import config
from backend.rt.common import build_scene, create_planar_array, reset_scene_defaults
from backend.scene.tile_scene_xml import TileSceneXmlBuilder, TileSceneXmlResult


def log_timing(label: str, started_at: float, **fields: object) -> None:
    elapsed = perf_counter() - started_at
    details = " ".join(f"{key}={value}" for key, value in fields.items())
    suffix = f" {details}" if details else ""
    print(f"[rt] {label} elapsed={elapsed:.3f}s{suffix}", flush=True)


class SceneNotReady(RuntimeError):
    def __init__(self, status: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


STALE_SCENE_MESSAGE = "Sionna RT scene changed since this job was queued; create a new job"


def current_scene_generation(rt_runtime) -> int | None:
    generation = getattr(rt_runtime, "generation", None)
    if generation is None and hasattr(rt_runtime, "status_dict"):
        generation = rt_runtime.status_dict().get("generation")
    if generation is None:
        return None
    return int(generation)


def require_scene_generation(rt_runtime, expected_generation: int | None) -> None:
    if expected_generation is None:
        return
    current_generation = current_scene_generation(rt_runtime)
    if current_generation is None:
        return
    if current_generation != int(expected_generation):
        raise SceneNotReady("stale", STALE_SCENE_MESSAGE)


@dataclass
class _LoadedScene:
    scene: object
    builder: TileSceneXmlBuilder
    selection: TileSceneXmlResult
    mesh_signature: tuple | None
    geometry_id: int

    def reusable(self, builder: TileSceneXmlBuilder) -> bool:
        # Radar edits replace the underlying Mitsuba scene. Never retain an
        # edited scene or devices left behind by an interrupted solver.
        return (
            self.builder is builder
            and self.mesh_signature is not None
            and self.geometry_id == id(getattr(self.scene, "mi_scene", None))
            and not getattr(self.scene, "transmitters", None)
            and not getattr(self.scene, "receivers", None)
            and not getattr(self.scene, "sensing_targets", None)
        )


@dataclass
class RTRuntime:
    default_frequency_hz: float
    scene_builder: TileSceneXmlBuilder
    scene_loader: Callable[[Path, float], object] = build_scene
    standby_mesh_bytes: int = config.RT_STANDBY_MESH_BYTES
    lock: Lock = field(default_factory=Lock, init=False)
    load_lock: Lock = field(default_factory=Lock, init=False)
    _active: _LoadedScene | None = field(default=None, init=False)
    _standby: _LoadedScene | None = field(default=None, init=False)
    cache_hit: bool = field(default=False, init=False)
    status: str = field(default="empty", init=False)
    message: str = field(default="No Sionna RT tiles selected", init=False)
    generation: int = field(default=0, init=False)
    requested_tile_ids: tuple[str, ...] = field(default_factory=tuple, init=False)
    requested_shape_count: int = field(default=0, init=False)
    preload_seconds: float | None = field(default=None, init=False)

    @property
    def scene(self):
        return self._active.scene if self._active else None

    @property
    def active_tile_ids(self) -> tuple[str, ...]:
        return self._active.selection.tile_ids if self._active else ()

    @property
    def active_scene_xml(self) -> Path | None:
        return self._active.selection.path if self._active else None

    @property
    def active_shape_count(self) -> int:
        return self._active.selection.shape_count if self._active else 0

    def __post_init__(self) -> None:
        print(
            "[rt] scene_preload skipped lazy=true",
            flush=True,
        )

    def _status_dict_unlocked(self) -> dict:
        return {
            "ok": self.status != "failed",
            "status": self.status,
            "active_tile_ids": list(self.active_tile_ids),
            "requested_tile_ids": list(self.requested_tile_ids),
            "generation": int(self.generation),
            "message": self.message,
            "preload_seconds": self.preload_seconds,
            "cache_hit": self.cache_hit,
            "scene_xml": None if self.active_scene_xml is None else str(self.active_scene_xml),
            "shape_count": int(self.active_shape_count),
            "requested_shape_count": int(self.requested_shape_count),
        }

    def status_dict(self) -> dict:
        with self.lock:
            return self._status_dict_unlocked()

    def switch_builder(self, builder: TileSceneXmlBuilder) -> None:
        with self.lock:
            if self.status == "loading" or self.load_lock.locked():
                raise SceneNotReady("busy", "Wait for the current scene to finish loading.")
            self.generation += 1
            release = self._active is not None or self._standby is not None
            self.scene_builder = builder
            self._active = self._standby = None
            self.cache_hit = False
            self.requested_tile_ids = ()
            self.requested_shape_count = 0
            self.preload_seconds = None
            self.status = "empty"
            self.message = "No Sionna RT tiles selected"
        if release:
            self._flush_runtime_memory()

    def _rotate_scenes(self, tile_ids: tuple[str, ...]) -> tuple[_LoadedScene | None, bool]:
        """Detach a potential hit and retain at most one clean scene under the runtime lock."""
        candidate = None
        if self._standby and self._standby.selection.tile_ids == tile_ids:
            candidate, self._standby = self._standby, None

        release = False
        if self._active:
            if self._active.reusable(self.scene_builder):
                release = self._standby is not None
                self._standby = self._active
            else:
                release = True
            self._active = None
        if self._standby and self._standby.builder is not self.scene_builder:
            self._standby = None
            release = True
        return candidate, release

    def request_scene_selection(self, tile_ids: object) -> dict:
        with self.lock:
            normalized_tile_ids = tuple(self.scene_builder.normalize_tile_ids(tile_ids))
            if (
                self._active and self._active.builder is self.scene_builder
                and normalized_tile_ids == self.active_tile_ids
            ):
                self.requested_tile_ids = self.active_tile_ids
                return self._status_dict_unlocked()
            if self.status == "loading" and normalized_tile_ids == self.requested_tile_ids:
                return self._status_dict_unlocked()

            self.generation += 1
            generation = self.generation
            self.requested_tile_ids = normalized_tile_ids
            self.requested_shape_count = self.scene_builder.shape_count_for_tiles(normalized_tile_ids)
            self.preload_seconds = None
            self.cache_hit = False

            if not normalized_tile_ids:
                self._active = self._standby = None
                self.status = "empty"
                self.message = "No Sionna RT tiles selected"
            else:
                candidate, release = self._rotate_scenes(normalized_tile_ids)
                self.status = "loading"
                self.message = f"Load scene for {len(normalized_tile_ids)} tile(s)"
            status = self._status_dict_unlocked()

        if not normalized_tile_ids:
            self._flush_runtime_memory()
        else:
            worker = Thread(
                target=self._load_selection,
                args=(generation, normalized_tile_ids, candidate, release),
                daemon=True,
            )
            worker.start()

        return status

    def require_ready(self):
        if self.scene is None or self.status != "ready":
            message = (
                "Sionna scene is still loading"
                if self.status == "loading"
                else "No Sionna RT scene is ready; select at least one tile"
            )
            if self.status == "failed":
                message = self.message or "Sionna RT scene failed to load"
            raise SceneNotReady(self.status, message)
        return self.scene

    def set_frequency(self, frequency_hz: float) -> None:
        self.require_ready().frequency = float(frequency_hz)

    def set_tx_array(self, array_config: dict) -> None:
        self.require_ready().tx_array = create_planar_array(array_config)

    def set_rx_array(self, array_config: dict) -> None:
        self.require_ready().rx_array = create_planar_array(array_config)

    def set_arrays(self, *, tx_array: dict | None = None, rx_array: dict | None = None) -> None:
        if tx_array is not None:
            self.set_tx_array(tx_array)
        if rx_array is not None:
            self.set_rx_array(rx_array)

    def _load_selection(
        self, generation: int, tile_ids: tuple[str, ...], candidate: _LoadedScene | None, release: bool,
    ) -> None:
        with self.load_lock:
            if generation != self.generation:
                return

            started_at = perf_counter()
            builder = self.scene_builder
            try:
                signature = builder.mesh_signature(tile_ids, self.standby_mesh_bytes)
                if (
                    candidate is not None and candidate.reusable(builder)
                    and candidate.mesh_signature == signature and candidate.selection.path.is_file()
                ):
                    loaded = candidate
                    if self.scene_loader is build_scene:
                        reset_scene_defaults(loaded.scene, self.default_frequency_hz)
                else:
                    if release or candidate is not None:
                        candidate = None
                        self._flush_runtime_memory(keep_kernels=True)
                    selection = builder.write_selection(tile_ids)
                    scene = self.scene_loader(selection.path, self.default_frequency_hz)
                    loaded = _LoadedScene(scene, builder, selection, signature, id(getattr(scene, "mi_scene", None)))
                hit = loaded is candidate
                elapsed = perf_counter() - started_at
            except Exception as exc:
                traceback.print_exception(type(exc), exc, exc.__traceback__, file=sys.stderr)
                with self.lock:
                    if generation == self.generation:
                        self.status = "failed"
                        self.message = str(exc) or "Sionna RT scene failed to load"
                self._flush_runtime_memory(keep_kernels=True)
                return

            with self.lock:
                stale = generation != self.generation
                if not stale:
                    self._active = loaded
                    self.cache_hit = hit
                    self.status = "ready"
                    self.message = f"Sionna RT scene ready for {len(tile_ids)} tile(s)"
                    self.preload_seconds = elapsed

            if stale:
                loaded = candidate = scene = None
                self._flush_runtime_memory(keep_kernels=True)
                return

            print(
                f"[rt] scene_preload elapsed={elapsed:.3f}s cache_hit={hit} "
                f"tiles={','.join(tile_ids)} shapes={loaded.selection.shape_count} scene_xml={loaded.selection.path}",
                flush=True,
            )

    def _flush_runtime_memory(self, *, keep_kernels: bool = False) -> None:
        gc.collect()
        try:
            import drjit as dr

            dr.flush_malloc_cache()
            if not keep_kernels:
                dr.flush_kernel_cache()
        except Exception:
            return
