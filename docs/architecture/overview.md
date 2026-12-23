# OpenAirTwin Architecture & Development Guide

This guide describes OpenAirTwin's modular-monolith architecture, extension
points, UI ownership boundaries, and verification suites. For local environment
setup and PR workflow, see [`CONTRIBUTING.md`](../../CONTRIBUTING.md).

## Architecture at a Glance

OpenAirTwin connects a declarative React 19 + Astryx desktop workbench to
isolated domain runtimes and Sionna RT 2.2.0 solvers through unidirectional
data flow:

```text
React App Shell (@astryxdesign/core + ShellStore / ControlsStore)
  -> typed UiCommand (CommandBus)
  -> frontend Feature catalog & domain runtime
  -> Feature state / transport / controller adapters / renderer
  -> REST API (sync or async job endpoints)
  -> backend Feature catalog & route registry
  -> Feature service
  -> Sionna RT runtime or job manager
  -> Three.js Viewer layer / SVG & Canvas charts
```

Explore the module dependency graph in the
[Interactive Architecture Map](https://hkuopensource.github.io/OpenAirTwin/architecture/).

Production catalog order for the five analysis Features:

1. Link (`link`)
2. Mobility (`mobility`)
3. Radio Map (`radiomap`)
4. DeepMIMO (`deepmimo`)
5. Radar Sensing (`radar`)

## Main Extension Points

### Frontend Domain & Entry Map (`backend/static/js/`)

Each frontend Feature lives under `backend/static/js/features/<feature-id>/` and
owns its state, REST transport, controller/runtime adapter, and Three.js
renderer. Register production Features once in
[`backend/static/js/features/feature_catalog.js`](../../backend/static/js/features/feature_catalog.js).

Place shared infrastructure in `backend/static/js/core/` or
`backend/static/js/viewer/`. New Features must use Viewer Layers, common
primitives, and the shared Asset Manager instead of adding mode-specific
branches to `app.js` or `viewer.js`. Existing compatibility facades (`api.js`
exports, global `state` fields, and Viewer helpers) remain intact.

The Measurement workspace is a shell-level tool rather than a Feature catalog
entry. It is the sixth `Measure` segment in the top-bar workspace mode radio
group. Its `backend/static/js/measure/measure_controller.js` owns surface
picking and publishes its snapshot into `ShellStore`; the viewer exposes a
dedicated measure layer and `measure-overlay` primitive for its point markers
and guides.

The Entry Map uses **OpenFreeMap Positron** through the lazy-loaded MapLibre GL
Leaflet adapter in [`workbench/src/runtime/entry-basemap.ts`](../../workbench/src/runtime/entry-basemap.ts).
Leaflet owns tile-grid selection while MapLibre renders only the tile-pane WebGL
canvas. Missing WebGL2, style errors, or a 15-second load timeout fall back to
the local overview image. Vite build verification enforces separate budgets so
the basemap stays out of the initial entry graph (`<= 300 KiB` renderer,
`<= 160 KiB` worker, `<= 12 KiB` CSS gzip).

### Desktop Workbench UI (`workbench/`)

The desktop workbench targets `1280x720` and larger (`1440x900` reference;
mobile layouts live in `website/`) using Meta's **Astryx** design system
(`@astryxdesign/core`, `@astryxdesign/theme-neutral`, `lucide-react`) in light
mode ([ADR 0003](../adr/0003-adopt-astryx-design-system.md)).

- **CSS Cascade Layers** (`workbench/src/styles/workbench.css`):
  `reset, astryx-base, astryx-theme, oat-theme, oat-layout, oat-charts`.
- **Single React Root**: Production mounts one `app-shell` root wrapped in
  `<Theme theme={neutralTheme} mode="light">` via `ReactRootRegistry`.
- **Unidirectional State**: Domain controllers, the Measurement controller, and the app-shell Explorer model
  publish immutable snapshots to `ShellStore`, `ControlsStore`,
  `ResultDockModel`, `DeepMimoDatasetStore`, and `ExplorerModel`
  (`ObservableStateAdapter` + `useSyncExternalStore`); React components dispatch
  typed `UiCommand` actions through `CommandBus`.
- **Explorer State**: The Global Scene Explorer modal
  (`workbench/src/app-shell/SceneExplorer.tsx`, `LibraryPanel.tsx`,
  `ExplorerPanels.tsx`, `WorldMap.tsx`) renders the `ExplorerModel` snapshot and
  dispatches typed `explorer.*` commands. `explorer-model.ts` owns
  `/api/explorer/*` access through
  [`workbench/src/app-shell/explorer-api.ts`](../../workbench/src/app-shell/explorer-api.ts)
  and the polling loop; `WorldMap.tsx` only owns the registered `worldMap` host.
- **Imperative Boundaries**: Three.js (`#view`), Leaflet + MapLibre GL
  (`#entryMap` and the Explorer `worldMap` host), SVG/Canvas charts, and the
  Radar GLB preview canvas remain isolated behind `ImperativeHostRegistry`.
  Measurement surface picking and its guide overlay also stay inside the
  viewer host rather than the React tree.

See the [Workbench UI Contract](ui-workbench.md) and its machine-checked
manifests ([`component-manifest.json`](contracts/component-manifest.json),
[`imperative-ui-exceptions.json`](contracts/imperative-ui-exceptions.json))
before changing UI components, commands, or styles.

`python3 install.py` builds `backend/static/workbench/` automatically when
missing or invalid (`--rebuild-workbench`, `--skip-workbench`, `--doctor`). If
the production bundle is missing or damaged, `backend/server.py` returns an
English HTTP `503` diagnostic page rather than falling back to raw Vite sources.

### Backend (`backend/`)

Backend Features live under `backend/features/`, declare their service factory,
REST routes, and injected resources via `BackendFeatureDefinition`, and register
once in [`backend/features/catalog.py`](../../backend/features/catalog.py).

The server core ([`backend/server.py`](../../backend/server.py)) owns static
assets, scene manifests, coverage, Open3Dhk tile downloads, and the
[Global Scene Explorer API](../reference/explorer-api.md). The five analysis
Features share the active RT scene:

- **Link** (`POST /api/link/solve`): synchronous Sionna RT `PathSolver`.
- **Mobility** & **Radio Map** (`/api/mobility/jobs`, `/api/radiomap/jobs`):
  shared `InProcessJobManager` queue with TTL eviction.
- **Radar Sensing** (`/api/radar/jobs`): bounded in-memory `RadarJobManager`
  combining Sionna RT 2.2.0 native `RCSSolver` (up to 4,096 samples and 512
  buffered legs per scattering point) and `PathSolver` (clutter/direct paths)
  with OFDM + CA-CFAR post-processing, isolated 3D layers, and 4 CC BY 4.0 drone
  models. Results remain in memory with no export or download route.
- **DeepMIMO** (`/api/deepmimo/jobs`): dedicated worker subprocess supporting
  cancellation, persistent job metadata across restarts, and ZIP download leases.

For Open3Dhk rendering optimization, architectural shading/context, and Sionna
RT mesh batching / standby scene reuse, see
[Rendering Pipeline & Sionna RT Cache](rendering-and-rt-cache.md).

## Adding a Feature

1. Define the REST contract, immutable snapshot shape, `UiCommand` actions,
   solver/antenna dependencies, picking targets, and Viewer layer contract.
2. Create `backend/static/js/features/<feature-id>/` with isolated `index.js`,
   `state.js`, `transport.js`, `runtime.js`, `renderer.js`, and result view
   adapters, then register it in `backend/static/js/features/feature_catalog.js`.
3. Add TSX controls (`workbench/src/features/controls/`) and result views
   (`RightAnalysisDrawer.tsx`) over `workbench/src/ui/` wrappers, registering
   any picking targets in `PickingRegistry`.
4. Implement the backend module under `backend/features/` and `backend/rt/`
   (reusing `InProcessJobManager` unless subprocess isolation or archive
   downloads require otherwise) and register it in `backend/features/catalog.py`.
5. Add Python unit/contract tests, Vitest unit tests, and Playwright E2E +
   `axe-core` accessibility tests.

## Compatibility Expectations

Unless deliberately versioning a public contract, preserve:

- REST paths, HTTP methods, status codes, polling semantics, and JSON keys;
- synchronous vs. asynchronous execution guarantees;
- result invalidation behavior across device moves and scene selection changes;
- Three.js Viewer layer isolation and disposal invariants;
- compatibility exports expected by regression tests and external callers.

## Continuous Integration & Verification

Pull requests run Workbench checks, unit tests, production build verification,
the Python test suite, and deterministic Playwright browser contracts.
[`tools/ci_scope.py`](../../tools/ci_scope.py) selects optional jobs from
changed paths:

- `website/` or `docs/` changes validate and build `website/`.
- Backend Python, scene data, installer, `requirements*.txt`, or runtime test
  changes trigger Sionna RT CPU smoke and GBA propagation checks.
- Dependency or license changes trigger `pip-audit`, `npm audit` across all
  three lockfiles (blocking on production High/Critical advisories; reporting
  dev-dependency advisories as artifacts), and
  `tools/audit_release_dependencies.py`.
- Packaging, installer, or build script changes run deterministic archive and
  clean-install smoke checks.
- Pushes to `master`, scheduled runs, and manual dispatches run the full matrix;
  scheduled and manual runs also enable browser resource soak tests.
- Pushes to `master` touching `website/`, `docs/`, `.github/actions/test-tutorial/`,
  or `.github/workflows/deploy-pages.yml` publish the tested `website/dist`
  bundle (including `/architecture/`) to GitHub Pages.

### Local Verification Commands

```bash
# Python unit, contract, and architecture suites
./.venv/bin/python -m pip install -r requirements-test.txt
./.venv/bin/python -m pytest -q tests/

# Sionna RT CPU smoke and GBA propagation tests (requires full runtime + LLVM)
./.venv/bin/python -m pip install -r requirements.txt -c requirements-test.txt pytest
CUDA_VISIBLE_DEVICES="" OAT_RUN_REAL_RUNTIME_TESTS=1 ./.venv/bin/python -m unittest discover -s tests -p 'test_real_runtime.py' -v
CUDA_VISIBLE_DEVICES="" OAT_RUN_REAL_RUNTIME_TESTS=1 ./.venv/bin/python -m pytest -v tests/test_gba_geometry.py tests/test_gba_integration.py -k "_cpu"

# Workbench typecheck, ESLint, Stylelint, Prettier, Vitest & verified build
npm --prefix workbench test

# Playwright browser suite (set OAT_RUN_SOAK_TESTS=true for resource soak checks)
(cd tests/browser && npm ci && npx playwright install chromium && npm run test:ci)

# Website contracts and build (also copies architecture HTML)
npm --prefix website ci && npm --prefix website test && npm --prefix website run build
```

## Configuration & Documentation Hygiene

Runtime `OAT_*` options are declared in [`backend/config.py`](../../backend/config.py)
and validated in solver/request parsers; see
[Configuration & Troubleshooting](../guides/configuration.md) for common options
and security-sensitive settings.

Before merging user-visible changes, verify:

- [`README.md`](../../README.md) matches current setup, configuration, layout,
  and citation metadata;
- [`openairtwin-architecture.html`](openairtwin-architecture.html) stays aligned
  with active modules and REST flows;
- [`website/src/data/siteData.ts`](../../website/src/data/siteData.ts) matches
  the five-mode interactive 3D Lab without static screenshot or video assets;
- third-party datasets and models remain attributed in
  [`data-licenses.md`](../guides/data-licenses.md) and
  [`THIRD_PARTY_NOTICES.md`](../../THIRD_PARTY_NOTICES.md).
