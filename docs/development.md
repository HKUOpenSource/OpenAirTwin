# OpenAirTwin Development Guide

This guide describes OpenAirTwin's modular-monolith architecture, extension points, Astryx UI ownership boundaries, and the verification suites expected when changing code or adding a new Feature.

> New contributors should also review [`../CONTRIBUTING.md`](../CONTRIBUTING.md) for local toolchain setup and pull request guidelines.

## Architecture at a Glance

OpenAirTwin connects a declarative React 19 + Astryx workstation UI to modular domain runtimes and Sionna RT 2.2.0 solvers through strict unidirectional data flow:

```text
React App Shell (@astryxdesign/core + WorkbenchStore)
  -> typed UiCommand (CommandBus)
  -> frontend Feature catalog & domain runtime
  -> Feature state / transport / controller adapters / renderer
  -> REST API (sync or async job endpoints)
  -> backend Feature catalog & route registry
  -> Feature service
  -> Sionna RT runtime or job manager
  -> Three.js Viewer layer / SVG & Canvas charts
```

Open [`openairtwin-architecture.html`](openairtwin-architecture.html) in a browser (or view the hosted [Architecture Map](https://hkuopensource.github.io/OpenAirTwin/architecture/)) for an interactive module dependency graph.

The current production catalog order is:

1. Link (`link`)
2. Mobility (`mobility`)
3. Radio Map (`radiomap`)
4. DeepMIMO (`deepmimo`)
5. Radar Sensing (`radar`)

## Main Extension Points

### Frontend Domain & Entry Map

Frontend Features live under `backend/static/js/features/<feature-id>/`. Each Feature owns its state, REST transport, controller/runtime integration, and Three.js renderer. Register production Features once in:

```text
backend/static/js/features/feature_catalog.js
```

Shared infrastructure belongs in `backend/static/js/core/` or `backend/static/js/viewer/`. New Features should use Viewer Layers, common primitives, and the shared Asset Manager instead of adding Feature-specific branches to `app.js` or `viewer.js`. Compatibility facades (`api.js` exports, global `state` properties, and Viewer helper methods) remain intact for existing callers.

The Entry Map uses **OpenFreeMap Positron** through the lazy-loaded MapLibre GL Leaflet adapter in `workbench/src/runtime/entry-basemap.ts`. Vite resolves Leaflet imports to `window.L`; Leaflet retains tile-grid selection ownership while MapLibre owns only its tile-pane WebGL canvas. `entry-basemap.style.ts` transforms the map style into OpenAirTwin's muted light palette while preserving OpenMapTiles and OpenStreetMap attribution. Missing WebGL2, style errors, or a 15-second load timeout fall back gracefully to the local overview image. Separate Vite bundle budgets enforce that the basemap runtime stays outside the initial entry graph (`<= 300 KiB` renderer, `<= 160 KiB` worker, `<= 12 KiB` CSS gzip).

### Core Workbench UI & CSS (`workbench/`)

The desktop workbench uses Meta's **Astryx** design system (`@astryxdesign/core` with `@astryxdesign/theme-neutral` and `lucide-react` icons in light mode), bundled with React 19, TypeScript, and Vite from `workbench/src/styles/workbench.css` (see [`adr/0003-adopt-astryx-design-system.md`](adr/0003-adopt-astryx-design-system.md)).

The global CSS Cascade Layer stack declared in `workbench/src/styles/workbench.css` is:

```text
reset, astryx-base, astryx-theme, oat-theme, oat-layout, oat-charts
```

- `reset`, `astryx-base`, and `astryx-theme` import `@astryxdesign/core/reset.css`, `@astryxdesign/core/astryx.css`, and `@astryxdesign/theme-neutral/theme.css`.
- `oat-theme` sets high-density light workstation variables and offline system font stacks.
- `oat-layout` defines the workstation shell geometry (`44 px` Top Workspace Bar with `Map` launcher, 5-mode switcher, Datasets popover, and fixed-width FPS popover; collapsible `356 px` Left Inspector with stepped inputs and concise hover tooltips; full-bleed center 3D viewport with compact `Tx`/`Rx`/`Orbit Tx` DeviceBar; collapsible `392 px` Right Analysis Drawer; and Entry Map screen).
- `oat-charts` styles SVG/Canvas chart framing, fixed-width gradient colormap swatches, Leaflet overrides, and Radar 3D projected target labels.

Dynamic runtime custom properties (Radar label scale, legend colors, chart crosshair positions) remain runtime inputs on closed exception containers. The desktop workbench contract targets `1280x720` and larger (`1440x900` primary reference); do not add mobile breakpoints here (the separate tutorial site in `website/` manages responsive layouts).

UI development is contract-first. Review these specifications before changing workbench markup or styles:

- [`ui/component-contracts.md`](ui/component-contracts.md) & [`ui/component-manifest.json`](ui/component-manifest.json)
- [`ui/interaction-contracts.md`](ui/interaction-contracts.md)
- [`ui/dom-compatibility-contract.json`](ui/dom-compatibility-contract.json)
- [`ui/imperative-ui-exceptions.md`](ui/imperative-ui-exceptions.md) & [`ui/icon-contracts.md`](ui/icon-contracts.md)

Production mounts one React root (`app-shell`) wrapped in `<Theme theme={neutralTheme} mode="light">` via `ReactRootRegistry`, owning all shell panels, controls, DeviceBar, Right Analysis Drawer, LoadingOverlay, and Alert/Modal Dialogs. `python3 install.py` builds the production Workbench locally (`npm --prefix workbench ci && npm --prefix workbench run build`) whenever `backend/static/workbench/` is missing or invalid (use `--rebuild-workbench` to force a rebuild, `--skip-workbench` to skip, and `--doctor` to verify); if the production build is unavailable, `backend/server.py` returns an HTTP `503` diagnostic page rather than silently serving raw Vite sources. Run the Workbench toolchain with:

```bash
npm --prefix workbench ci
npm --prefix workbench test   # typecheck (tsc), eslint, stylelint, prettier, vitest unit tests & verified production build
```

React UI components obey these ownership rules:

1. Compose controls from `@astryxdesign/core` and thin domain wrappers in `workbench/src/ui/` (`ParamFields.tsx`, `WorkbenchChrome.tsx`).
2. Receive immutable snapshots as Props and dispatch typed `UiCommand` actions through `CommandBus`; never issue raw `fetch` requests or import mutable feature globals directly inside TSX.
3. Bridge domain state into React strictly through `ObservableStateAdapter` + `useSyncExternalStore`.
4. Mount production UI once as `app-shell`; clean up all listeners and timers on dispose and let unmount/dialog dismiss restore focus.
5. Keep imperative engines (Three.js 3D viewer, Leaflet + MapLibre GL entry map, SVG/Canvas plots, Radar GLB asset preview) outside React via `ImperativeHostRegistry`.
6. Maintain one React renderer per production subtree without parallel DOM factories, templates, `dom_refs.js`, or hidden scraping bridges.

### Backend (`backend/`)

Backend Features live under `backend/features/`. Each Feature declares its service factory, REST routes, and required resources through `BackendFeatureDefinition` and registers once in:

```text
backend/features/catalog.py
```

The server core owns static files, scene selection, manifests, coverage,
Open3Dhk downloads and the [Global Scene Explorer](#global-scene-explorer).
The five analysis Features share the active scene.

- **Link** (`POST /api/link/solve`): synchronous Sionna RT `PathSolver` execution.
- **Mobility** & **Radiomap**: shared `InProcessJobManager` queue (`/api/mobility/jobs`, `/api/radiomap/jobs`) tracking queued/running/succeeded/failed states with TTL eviction.
- **Radar Sensing**: bounded in-memory `RadarJobManager` (`/api/radar/jobs`) combining Sionna RT 2.2.0 `RCSSolver` (target echoes, up to 4,096 samples and 512 buffered legs per scattering point) and `PathSolver` (clutter/direct paths) with OFDM + CA-CFAR post-processing, isolated 3D Viewer Layers, and 4 CC BY 4.0 drone models. Results stay in memory with no export route.
- **DeepMIMO**: dedicated worker subprocess (`/api/deepmimo/jobs`) supporting cancellation, persistent job metadata across restarts, and ZIP download leases.

### Hong Kong render cache and loading benchmark

Open3Dhk render bundles preserve Float32 positions, triangle order and facade
boundaries. Meshes with unshared corners use indexed positions and flat shading.
Bundles with shared source corners retain their vertex normals. The compact
format invalidates older Hong Kong render caches once. Sionna RT continues to
load the original XML and PLY files.

To benchmark the four installed sample tiles on macOS, build the Workbench,
install the browser test dependencies and run from the repository root:

```bash
set -a; . ./.oat-env; set +a
./.venv/bin/python -m backend.tools.build_tile_bundles --compress
OAT_PORT=8091 OAT_HK_BENCH=1 OAT_TEST_PYTHON="$PWD/.venv/bin/python" \
  npm --prefix tests/browser test -- hong_kong_load.spec.js
```

The benchmark starts a dedicated server. Each pair of `HK_LOAD` rows measures a
fresh RT selection followed by the same selection with RT ready. Every run uses
a new browser context. Times in milliseconds start at **Load Selected Tiles**.
`base` and `all` count registered geometry bundles, `preview` marks the map
giving way to the canvas and `visible` marks the interactive workbench.
`arrays` counts attribute and index bytes in MiB, excluding textures and other
browser allocations. Cache generation is outside these timings.

### Hong Kong rendering detail

The viewer starts drawing the original GLBs while a module worker partitions
large opaque bundles into 125 × 120 m cells. Each triangle belongs to one
cell. Its entire extent contributes to the cell bounds for frustum culling.
The worker encodes the original faces as contiguous index ranges and generates
three coarser index sets for flat-shaded meshes. They share the original vertex
attributes. Smooth meshes use spatial culling at full resolution. Small or
transparent bundles retain the standard Three.js rendering path.

Auto selects detail from projected scale with a 10% hysteresis band. Fast
switches to coarser geometry earlier. Quality keeps full resolution and still
culls off-screen cells. Picking and baked shadows use the original mesh in
every mode. Changes to the display indices never reach Sionna RT.

For profiling, wait for `viewer.cityLod.pending` to reach zero, then sample
`viewer.cityLod.stats` and `viewer.renderer.info.render` after a frame. The
four entries in `stats.levels` count visible cells from full to coarsest
detail. Loaded category counts describe the source geometry.

### Hong Kong architectural materials, sunlight and city background

Hong Kong scenes use matte architectural materials and brighter roof planes.
Render bundles contain geometry and facade tones only. The FPS menu offers
three approximate summer solstice daylight presets for 22.29° N and a sky
and city background switch. Fast mode turns off contact shadows. Changes to
these controls leave the current RT selection unchanged.

To build the optional city background for the installed survey, use the
normal Python runtime with the following extra dependencies.

```bash
./.venv/bin/python -m pip install Pillow==12.2.0 mapbox-vector-tile==2.3.0 pyproj==3.7.2 scipy
./.venv/bin/python -m backend.tools.build_hk_context
```

The context builder downloads a 10 km square of map and terrain tiles, using
the scene origin in HK1980 Grid metres. The independent background is clipped
at the selected survey rectangles. Its simplified buildings, roads, vegetation
and relief provide visual context only. Neither picking nor RT reads this
group. Rebuild context after changing the installed survey area. A missing
context cache leaves the sky available. If the active selection exceeds 32
tiles or includes an unknown rectangle, the viewer hides the backdrop terrain
and blocks to avoid obscuring the survey.

The builder writes `scene/cache/open3dhk/context.json` and caches source
tiles in the generated data directory. Restart the server and refresh
the browser after rebuilding to update versioned bundle URLs. Review
[the data credits and terms](data-licenses.md) before sharing results.

### Sionna RT loading and reuse

The RT selection XML groups long runs of plain, flat-shaded PLY shapes with
the same material into Mitsuba merge batches. The outer Sionna merge still
receives every original vertex and triangle in source order within each
material. The shape count tracks the original input meshes.

The runtime keeps one previous selection in memory. A return to that selection
gets a new generation and restores the default carrier and antenna arrays.
Reuse requires the same catalog snapshot, unchanged PLY file metadata, a
matching scene and no leftover devices. Clearing the selection or switching
scenes releases both entries. `OAT_RT_STANDBY_MESH_BYTES` limits the total input
file size eligible for standby (default 512 MiB, zero disables it). Actual
resident memory also includes acceleration structures and device buffers.
`cache_hit` in `/api/rt/scene-selection` reports the last completed load's
standby hit. Requesting the already active selection keeps its current status.

Run the following command from the repository root in the configured runtime
environment for each fresh process.

```bash
PYTHONPATH="$PWD" ./.venv/bin/python tests/benchmark_hk_rt.py
```

The `HK_RT` JSON line includes request-to-ready times in seconds for the four
Hong Kong tiles, a repeat, tile C alone and the return to all four. Catalog
construction, hashing and link solving are outside the timers. Compare the
ordered geometry hashes, path interactions, powers, delays and taps across
runs on the same backend. Mitsuba object IDs and raw path indices can vary
between runs. The benchmark uses temporary selection XML and an isolated runtime.

### Global Scene Explorer

The Explorer prepares scenes in the background. **Switch scene** activates
a prepared scene for everyone on the server. For the user workflow, see
[GlobalBuildingAtlas building data](gba-buildings.md#global-scene-explorer).

1. **Select and estimate.**
   [SceneExplorer.tsx](../workbench/src/app-shell/SceneExplorer.tsx) sends
   the area and access mode through [explorer-api.ts](../workbench/src/app-shell/explorer-api.ts).
   [SceneExplorer](../backend/scene/explorer.py) checks for a prepared scene
   or a reusable merged GeoJSON before querying either source.
2. **Acquire data.** [gba_parquet.py](../backend/scene/gba_parquet.py) reads
   GeoParquet metadata and requests matching byte ranges from Source
   Cooperative. [gba_source.py](../backend/scene/gba_source.py) resolves
   official 5° tiles for full downloads and caches them in `gba-cache/`.
   Switching from on-demand access to a full download requires a new
   estimate and confirmation.
3. **Build and publish.** [gba_import.py](../backend/scene/gba_import.py)
   feeds both sources into [geojson_buildings.py](../backend/scene/geojson_buildings.py).
   The importer projects EPSG:3857 coordinates into local east/north metres,
   checks the footprints and builds the meshes and receiver index.
   [LoD1 refinement](gba-buildings.md#lod1-footprint-refinement-and-quality-checks)
   records repairs and unresolved overlaps. After validation, the Explorer
   moves the staged scene into `world-scenes/` under `OAT_GENERATED_ROOT`.
4. **Activate and load.** [AppState](../backend/server.py) checks the active
   scene version and outstanding work under the scene lock. Switching
   invalidates the previous workspace for all clients. The reloaded entry
   map reads the scene manifest and coverage. Loading the selected tiles
   supplies geometry to the viewer and Sionna RT. The viewer renders the
   3D basemap and contact shadows as separate visual layers.

#### Explorer HTTP requests

Use `GET /api/explorer` to read the active key, workspace `version`, scene
library and current job. Poll this endpoint during preparation. The paths
below are relative to `/api/explorer`. Send POST requests from the same
origin with `Content-Type: application/json` and `X-OAT-Explorer: 1`.

| Method | Path | Contract |
| --- | --- | --- |
| POST | `/estimate` | Send `lat`, `lon` and `radius_m` (square half-width), or `bbox` in west, south, east, north order. An existing scene returns `ready: true`. Otherwise the response includes an estimate and a temporary `token`. |
| POST | `/prepare`, `/cancel` | Submit the estimate `token` to start preparation (HTTP 202). Cancel by job `id`. Cancellation takes effect at a checkpoint. |
| POST | `/activate` | Send the scene `key` and current `version`. Reload after a successful switch. |
| POST | `/rename`, `/delete`, `/hide` | Send `key`, `generation` and `version`. Renaming also requires `previous` and `label`. Use the removal action returned for the scene. |
| POST | `/restore` | Send the removal `token` and current `version`. Explorer deletions have a 30-second undo window. Hidden imports retain their files. |
| GET | `/storage` | Preview reclaimable cache space and read the storage `revision`. |
| POST | `/clear-cache` | Confirm with the preview's `version` and `revision`. Refresh the preview after a conflict. |

The UI sends `access: "on_demand"` by default. The API defaults to
`"full"` when a request omits `access`. Only full downloads accept
`include_odbl: false`. Both modes default to `refine: true`.
Request a fresh estimate if the inputs change or the 15-minute token expires.
On HTTP 409, read the conflict message and refresh the library or storage
preview before asking the user to confirm another change.

## Adding a Feature

1. Define the REST contract, immutable snapshot shape, `UiCommand` actions, solver/antenna dependencies, picking targets, and Viewer layer contract.
2. Create `backend/static/js/features/<feature-id>/` with isolated `index.js`, `state.js`, `transport.js`, `runtime.js`, `renderer.js`, and UI view adapters.
3. Build TSX controls (`workbench/src/features/controls/`) and result views (`RightAnalysisDrawer.tsx`) over `ParamFields.tsx` and `WorkbenchChrome.tsx`, registering picking targets cleanly in `PickingRegistry`.
4. Implement the backend module under `backend/features/` + `backend/rt/` (reusing `InProcessJobManager` unless dedicated subprocess isolation or downloadable archives require otherwise), then register both frontend and backend definitions in their catalogs.
5. Add unit, contract, lifecycle, accessibility (`axe-core`), and end-to-end Playwright tests covering the new Feature.

## Compatibility Expectations

Unless deliberately versioning a public contract, preserve:

- REST endpoint paths, HTTP methods, status codes, polling semantics, and JSON field names;
- synchronous vs. asynchronous execution guarantees;
- Feature result invalidation behavior across device moves and scene selection changes;
- Three.js Viewer layer isolation and resource cleanup invariants;
- public compatibility exports expected by regression tests and external callers.

## Continuous Integration & Testing

Pull requests run Workbench quality checks, unit tests, verified production build checks, the Python suite, and core browser behavior tests. `tools/ci_scope.py` selects optional jobs based on changed files:

- Website or docs changes build and verify `website/`.
- Changes to the Python backend, scene data, installer, Python requirements or
  runtime test files trigger Sionna RT CPU smoke tests. The same job checks
  GBA courtyard visibility, facade reflections, stepped roofs and cross-tile
  outdoor receiver export.
- Dependency and license changes trigger `pip-audit`, `npm audit` and license
  checks. Install `requirements-audit.txt` to run the Python audit locally.
  CI audits the three npm lockfiles directly, including development
  dependencies, and keeps each report even if another audit fails.
- Installer, packaging or build tool changes run reproducible archive smoke checks.
- Pushes to `master` and manual or scheduled workflows run the full matrix.
  Manual and scheduled runs also enable browser soak tests.
- Changes under `.github/actions/` or `.github/workflows/` select all checks.
  The shared actions pin Python, Node and npm and key download caches on the
  dependency files used by each job.

### Tutorial publishing

CI builds the tutorial once per run. For a push to `master` that touches
`website/`, `docs/`, the tutorial build action or the Pages workflow, the
Pages build job runs the same tutorial checks and uploads the tested
`website/dist`. The deployment job uses the artifact name from that build.
PRs, scheduled checks and manual runs of **CI** never publish.

To publish separately, run **Deploy tutorial site to GitHub Pages** manually
on `master`. This also works if a force-push made the previous commit
unavailable for the path comparison. Check the **Select CI checks** log
for the `pages` decision.

### Commands

Run these commands from the repository root after [local setup](../CONTRIBUTING.md#local-development-setup).

```bash
# Install the pinned test runner and run the complete Python suite
./.venv/bin/python -m pip install -r requirements-test.txt
./.venv/bin/python -m pytest -q tests/

# CPU smoke tests with the full runtime, LLVM and the pinned pytest runner
./.venv/bin/python -m pip install -r requirements.txt -c requirements-test.txt pytest
CUDA_VISIBLE_DEVICES="" OAT_RUN_REAL_RUNTIME_TESTS=1 ./.venv/bin/python -m unittest discover -s tests -p 'test_real_runtime.py' -v
CUDA_VISIBLE_DEVICES="" OAT_RUN_REAL_RUNTIME_TESTS=1 ./.venv/bin/python -m pytest -v tests/test_gba_geometry.py tests/test_gba_integration.py -k "_cpu"

# Workbench lint, typecheck, unit tests & production build
npm --prefix workbench test

# Playwright browser suite (with optional OAT_RUN_SOAK_TESTS=true)
(cd tests/browser && npm ci && npx playwright install chromium && npm run test:ci)

# Tutorial website & architecture copy check
npm --prefix website ci && npm --prefix website test && npm --prefix website run build
```

Visual snapshot baselines in `tests/browser/` remain a local macOS (`1440x900` / `1280x720`) review gate; use `npm run test:update` only after manually inspecting changed images. Resource soak tests track active timers, frame callbacks, canvases, DOM nodes, and Radar projected labels across consecutive mode cycles.

## Configuration & Documentation Checks

Runtime `OAT_*` options are defined and bounds-checked in `backend/config.py`. Treat changes binding beyond loopback (`127.0.0.1`), enlarging request limits, or raising job queue limits as security changes.

Before merging user-visible changes, verify:

- root [`../README.md`](../README.md) accurately reflects installation, configuration, repository layout, and citation details;
- [`openairtwin-architecture.html`](openairtwin-architecture.html) stays synchronized with active files, module connections, and REST flows;
- [`website/`](../website/src/data/siteData.ts) presents OpenAirTwin's centered-hero showcase, 3D interactive physics lab (`Link`, `Mobility`, `Radio Map`, `DeepMIMO`, `Radar`), and 3x2 capability matrix without static UI screenshot or GIF assets;
- third-party datasets and models remain properly attributed in [`data-licenses.md`](data-licenses.md).
