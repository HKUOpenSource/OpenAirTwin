# Rendering Pipeline & Sionna RT Cache

This document covers Open3Dhk render bundles, Web Worker spatial LoD culling,
optional Hong Kong city backdrop generation, and Sionna RT scene batching and
standby reuse.

## Open3Dhk Render Bundles & Load Benchmark

Open3Dhk render bundles preserve Float32 vertex positions, triangle order, and
facade boundaries. Meshes with unshared corners use indexed positions and flat
shading; meshes with shared source corners retain vertex normals. Sionna RT
always reads the original XML and PLY meshes directly.

To benchmark the four sample tiles on macOS (after building the Workbench and
installing Playwright dependencies):

```bash
set -a; . ./.oat-env; set +a
./.venv/bin/python -m backend.tools.build_tile_bundles --compress
OAT_PORT=8091 OAT_HK_BENCH=1 OAT_TEST_PYTHON="$PWD/.venv/bin/python" \
  npm --prefix tests/browser test -- hong_kong_load.spec.js
```

Each pair of `HK_LOAD` rows measures a fresh RT tile selection followed by the
same selection with RT already loaded, each in a fresh browser context. Timings
(ms) start at **Load Selected Tiles**: `base`/`all` count registered bundles,
`preview` marks the map transitioning to the 3D canvas, `visible` marks the
interactive workbench, and `arrays` reports geometry attribute + index bytes in
MiB (excluding textures).

## Distance-Based LoD & Spatial Culling

While the viewer immediately renders original GLB bundles, a Web Worker
(`backend/static/js/viewer/workers/open3dhk_worker.js`) partitions large opaque
bundles into `125 × 120 m` cells. Each triangle belongs to one cell and extends
that cell's frustum-culling bounds:

- Original faces are encoded as contiguous index ranges; flat-shaded meshes
  also generate three coarser index sets sharing the original vertex buffers.
- Smooth meshes use spatial frustum culling at full resolution; small or
  transparent bundles keep the standard Three.js draw path.
- **Auto** switches detail by projected scale with a 10% hysteresis band;
  **Fast** selects coarser detail earlier; **Quality** keeps full resolution
  with off-screen culling.
- Ray picking and baked shadows always use the original geometry, and display
  index changes never affect Sionna RT.

For profiling, wait until `viewer.cityLod.pending === 0`, then inspect
`viewer.cityLod.stats` (four entries in `stats.levels` from full to coarsest)
and `viewer.renderer.info.render`.

## Hong Kong Daylight Presets & Optional City Backdrop

Hong Kong scenes use matte architectural materials with brighter roof planes.
The FPS popover provides three approximate summer solstice daylight presets
(**08:30**, **12:30**, and **16:15** at `22.29° N`) and a **Sky and city
background** (or **Sky** when the backdrop cache is absent) toggle. Fast mode
disables contact shadows. Display toggles leave the active RT scene untouched.

To build the optional 10 km display-only backdrop for the installed survey,
install the extra Python dependencies and run `build_hk_context`:

```bash
./.venv/bin/python -m pip install Pillow==12.2.0 mapbox-vector-tile==2.3.0 pyproj==3.7.2 scipy
./.venv/bin/python -m backend.tools.build_hk_context
```

The builder fetches OpenFreeMap vector tiles and Mapzen terrain tiles around
the HK1980 Grid origin, writes `scene/cache/open3dhk/context.json`, and clips
the backdrop cleanly outside selected survey rectangles. Neither picking nor
Sionna RT reads the backdrop; selections exceeding 32 tiles or containing
unknown rectangles hide it automatically. Restart the server and refresh the
browser after rebuilding. Review [Scene Data and Third-Party Terms](../guides/data-licenses.md#hong-kong-display-caches)
before sharing screenshots or derived data.

## Sionna RT Mesh Batching & Standby Cache Reuse

When generating RT selection XML, long runs of plain, flat-shaded PLY shapes
sharing a material are grouped into Mitsuba merge batches while preserving
every original vertex and triangle in source order.

[`RTRuntime`](../../backend/rt/runtime.py) retains one standby tile selection
in memory so switching back to a recent selection avoids a cold reload:

- Reuse requires an identical catalog snapshot, unchanged PLY metadata, a
  matching scene, and no leftover devices; the reused scene receives a new
  generation and restored default carrier/antenna arrays.
- Clearing the selection or switching scenes releases both active and standby
  entries.
- `OAT_RT_STANDBY_MESH_BYTES` caps eligible input mesh bytes (default
  `536870912`, i.e. 512 MiB; set to `0` to disable standby caching on
  memory-constrained hosts).
- `/api/rt/scene-selection` reports `cache_hit` for the last completed load.

Benchmark RT selection load and reuse in a fresh process:

```bash
set -a; . ./.oat-env; set +a
PYTHONPATH="$PWD" ./.venv/bin/python tests/benchmark_hk_rt.py
```

The `HK_RT` JSON output reports request-to-ready timings (seconds) for all four
Hong Kong tiles, a repeat, tile C alone, and returning to all four, alongside
ordered geometry hashes and link path/tap parity checks.
