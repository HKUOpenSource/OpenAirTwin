# Changelog

All notable changes to OpenAirTwin are recorded here. This project follows
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- The **Workbench** now includes a **Measure** workspace for distance and
  building-size measurements. Pick two surface points or edit A/B coordinates,
  switch between metric and imperial units, and read live results with a
  dedicated 3D overlay. **Measure** is the sixth workspace mode item, placed
  after **Radar**.
- The **Global Scene Explorer** supports place search, area selection,
  download estimates, background preparation and scene switching.
  **On demand** retrieves matching data from Source Cooperative.
  **Full download** caches official GlobalBuildingAtlas tiles for offline reuse.
- **My scenes** supports search, sorting, renaming and geographic details.
  Users can undo deletions for 30 seconds, hide or restore CLI imports,
  check storage use and clear unused cache files.
- The **Basemap** control shows or hides the OpenFreeMap layer in flat
  generated scenes. The viewer saves the setting per scene and requests
  snapshots only when the layer is visible.
- LoD1 footprint refinement removes verified duplicates, repairs small
  overlaps and builds stepped roofs for eligible groups. Refinement is on
  by default. **Geometry quality** reports mesh checks, height flags and
  reasons for unresolved overlaps.
- `backend.tools.import_gba_buildings` caches official 5° tiles and builds
  scenes from whole footprints that intersect the selection by bounding
  box. The default import combines Part I (`GBA.ODbLPolygon`) and Part II
  (`GBA.Polygon`). Use `--no-odbl` for Part II alone.
- `backend.tools.import_geojson_buildings` converts EPSG:3857 building
  footprints into tiled Sionna RT scenes with local east and north
  coordinates, coverage metadata and automatic tile selection. The importer
  validates scenes before replacement. Buildings spanning several tiles
  load once. DeepMIMO filters receivers by footprint.
- `GET /api/scene/coverage` provides map bounds and tile coverage.
  `GET /api/scene/manifest` includes scene metadata.

### Changed

- The Global Scene Explorer now uses the app-shell `ExplorerModel` for
  transport and polling, a registered imperative `worldMap` host for map
  rendering, and typed `explorer.*` commands between its React panels and
  model.
- Hong Kong and GlobalBuildingAtlas scenes have three daylight presets
  and an optional city background. The viewer marks the loaded area and
  keeps background geometry out of picking and radio simulations.
- The viewer uses flat face normals and distinct shading for LoD1 roofs
  and walls. **Auto** and **Quality** modes also show contact shadows.
- Hong Kong scenes use smaller render bundles and distance-based detail.
  The viewer can show terrain and buildings while the remaining layers
  load, keeping the camera in place as the workbench opens.
- Sionna RT batches compatible meshes during loading and can reuse the
  previous tile selection. Set `OAT_RT_STANDBY_MESH_BYTES=0` to disable
  standby caching on memory-constrained machines.
- CI tests GBA geometry and cross-tile propagation on CPU, audits npm
  lockfiles directly and uses the tested website build for Pages.
- Workbench test and lint dependency updates address development advisories.
- `install.py` verifies `backend/static/workbench/` and builds missing
  bundles from source with npm. It checks Node.js and npm versions and
  supports `--rebuild-workbench`, `--skip-workbench` and `--doctor`.
  Release archives include the bundle. The sample scene is optional.
- `backend/server.py` returns HTTP `503` with diagnostics for a missing or
  invalid Workbench bundle. It registers MIME types for `.js`, `.mjs`,
  `.css`, `.svg`, `.json`, `.wasm` and `.png` files.
- The entry map uses scene metadata for coverage, default tiles, place
  search and labels. It uses Hong Kong LoD3 defaults when metadata is absent.

### Fixed

- Aligned the Radio Map density selector in `RadiomapControls.tsx` to `D1–D3`,
  matching the backend `MAX_RADIOMAP_DENSITY_LEVEL = 3` limit.
- Removed unused `@astryxdesign/cli` and updated `parse5` in `workbench/` to
  resolve npm development audit advisories, separated blocking production
  `npm audit` checks from advisory dev-dependency reports in CI, ignored the
  unpatched transitive Pillow `ImageMath` advisory (`CVE-2026-137940`) until an
  upstream fix is released, and increased the scheduled browser soak timeout to
  avoid software-WebGL runner timeouts.

### Documentation

- Documented the Measurement workspace commands and controls, and the
  `ExplorerModel`/`worldMap` host architecture, in the workbench and
  architecture references.
- Reorganized `docs/` by audience into `guides/`, `architecture/`, `reference/`,
  `adr/`, and `maintainers/`, consolidating UI contracts, adding
  [`docs/guides/configuration.md`](docs/guides/configuration.md), redesigning
  the light/dark README architecture diagrams, and removing retired pre-Astryx
  DOM/pixel-freeze baseline artifacts.
- Updated [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) runtime versions
  for Sionna RT 2.2.0, Mitsuba 3.9.1, and Dr.Jit 1.5.0, and extended
  `tools/audit_release_dependencies.py` to enforce notice version parity.
- The README covers [checkout upgrades](README.md#updating-an-existing-checkout)
  and links to the [Global Scenes Guide](docs/guides/global-scenes.md),
  [LoD1 Pipeline Reference](docs/reference/lod1-pipeline.md), and
  [Scene Data and Third-Party Terms](docs/guides/data-licenses.md).


## [1.2.0] - 2026-11-22

### Added

- Upgraded the official website (`website/`) to an Astryx `centered-hero` landing page featuring a Three.js WebGL interactive 3D Lab (`Link`, `Mobility`, `Radio Map`, `DeepMIMO`, `Radar`), capability matrix, architecture map link, and cross-platform Quick Start guide, replacing ~70 MB of static screenshots, GIFs, and videos.
- Stratified the 3D Lab `Radar` mode airspace with collision-free 3D UAV orbits dispersed across X–Y, azimuth, and altitude tiers, synchronized Tx detection sector coverage, exact 3D line-of-sight occlusion filtering, and a unified `Range–Doppler · CA-CFAR` overlay aligned 1:1 with heatmap peaks.

### Changed

- Upgraded the ray-tracing runtime stack in `requirements.txt` to **Sionna RT `2.2.0`** (`mitsuba==3.9.1`, `drjit==1.5.0`) and switched Radar target propagation to Sionna's native `RCSSolver`. Re-running `install.py` is recommended when upgrading an existing environment.
- Replaced the custom workbench UI system with Meta's Astryx React component library (`@astryxdesign/core` and `@astryxdesign/theme-neutral`, high-density light theme) and reorganized the workstation layout into a Top Workspace Bar, collapsible Left Inspector, floating DeviceBar, and collapsible Right Analysis Drawer (`ADR-0003`).
- Refined workstation ergonomics and UI density: renamed `Tiles` to `Map`, simplified bottom DeviceBar controls to uniform `Tx` / `Rx` labels, shortened single-line loading overlays, fixed FPS popover width, enabled numeric steppers, and added gradient colorbar swatches across all six Radio Map colormaps.
- Adopted unidirectional data flow (`Domain State -> WorkbenchStore -> React/Astryx -> CommandBus`) and `ImperativeHostRegistry`, removing legacy CSS chains, `dom_refs.js`, `param_tooltips.js`, and the retired development UI catalog.
- Replaced CARTO raster tiles on the entry map with custom-styled OpenFreeMap Positron vector tiles (no API key required; Leaflet tile selection and local fallback map retained).
- Overhauled [`README.md`](README.md), added [`CONTRIBUTING.md`](CONTRIBUTING.md), updated `docs/openairtwin-architecture.html`, `docs/development.md`, and `docs/ui/component-contracts.md` for the Astryx workbench architecture, and added scoped CI execution (`tools/ci_scope.py`).

### Fixed

- Fixed `.github/workflows/deploy-pages.yml` step ordering so `npm run build` runs before `npm run test:tutorial-site`, ensuring `vite preview` serves a built `website/dist/` bundle on GitHub Pages deployments.
- Transpiled `website/src/physics/urbanModel.ts` in-memory via TypeScript inside `website/scripts/validate-tutorial.mjs` for Node.js 22 compatibility.
- Fixed Range–Doppler spectral peak vs. CA-CFAR marker misalignment by eliminating SVG aspect-ratio letterboxing, unifying coordinate transforms, and computing clutter suppression inside `computeRadarScene`.

## [1.1.0] - 2026-08-01

### Added

- Added a production React and TypeScript Workbench with explicit component,
  DOM compatibility, state ownership and styling contracts.
- Added deterministic Workbench identity and integrity manifests, immutable
  hashed assets, startup failure recovery and a complete application archive
  containing all tracked project source plus a prebuilt Workbench, so installation
  and normal operation do not require Node.js.
- Added English-only repository and package gates, deterministic size budgets,
  dependency and license auditing, third-party notices, CycloneDX SBOM output,
  clean-install smoke tests, accessibility checks and lifecycle soak coverage.
- Added a complete Radar Sensing workflow with monostatic and bistatic Tx/Rx,
  a four-model 3D drone target picker, editable target motion and orientation,
  OFDM waveform controls, CA-CFAR detection and a dedicated propagation solver.
- Added bounded asynchronous Radar jobs with progress, cancellation, stale-scene
  protection and in-memory results, exposed through `/api/radar/jobs`.
- Added Radar-specific Range–Doppler, range-profile, detection, target-truth and
  classified-path views with isolated Viewer Layers and no data-export route.
- Added a CPU-only CI smoke gate that loads a real Sionna RT scene and exercises
  Link, Radio Map and DeepMIMO export workflows with the pinned runtime stack.
- Added a responsive interactive screenshot tutorial covering six modes and 24
  steps, with stable deep links, saved progress, accessible hotspots and
  deterministic browser contracts.

### Changed

- Migrated the application shell, Entry Map, controls, forms, device workflows
  and repeated result views to standardized React components while preserving
  desktop geometry, DOM IDs, REST APIs and Feature lifecycle behavior.
- Hardened JSON requests with explicit timeout, cancellation, offline and server
  error states while preventing stale generations from replacing current data.
- Standardized release-facing text, documentation, metadata and CI output in
  English and fixed the release toolchain at Node.js 22.13.0, npm 11.9.0 and
  Python 3.11.
- Replaced the 20 legacy MP4/WebVTT tutorial pairs with nine manually reviewed
  4064x2144 PNG interface states and restored the original Features → Tutorial
  → Installation page flow.
- Updated the Radar Sensing feature preview with a dedicated drone-target image
  while keeping the approved Radar tutorial screenshot independent.

### Fixed

- Prevented a selected Link path detail card from leaking into another
  Feature's result dock.
- Restored the complete active Feature controls after returning to the Entry
  Map, changing the tile selection and loading the scene again.
- Restored persisted DeepMIMO jobs across server restarts, enforced TTL and
  storage limits for historical job directories, and hardened server shutdown
  so active DeepMIMO workers are terminated and reaped.
- Prevented Radar state from disabling the shared Tx Orbit control while Link,
  Mobility, Radio Map or DeepMIMO is the active Feature.

## [1.0.0] - 2026-07-19

### Added

- Explicit frontend and backend Feature registries for Link, Mobility,
  Radiomap and DeepMIMO.
- Feature-owned state, transport, lifecycle and renderer modules, with shared
  viewer layers, primitives and model asset management.
- Shared in-process job infrastructure for Mobility and Radiomap while
  preserving the existing REST contracts and asynchronous behavior.
- Python contract tests, Playwright behavior and visual baselines, and GitHub
  Actions checks for backend, browser and tutorial changes.
- Interactive architecture documentation, development guidance and data-license
  notices.
- Cross-platform installation guidance and Windows environment support.

### Changed

- Simplified the core application and server entry points so production
  Features are registered through catalogs instead of mode-specific branches.
- Improved the tutorial's navigation, accessibility, installation instructions,
  media delivery and public project links.
- GitHub Pages now validates the tutorial and publishes the architecture map at
  `/OpenAirTwin/architecture/`.

### Compatibility

- Existing REST URLs, response fields, polling behavior and synchronous versus
  asynchronous execution are preserved.
- Existing UI labels, DOM IDs, control order and Feature operation flows remain
  compatible.
- Existing global state, API exports and Viewer methods remain available as
  compatibility facades.

[Unreleased]: https://github.com/HKUOpenSource/OpenAirTwin/compare/v1.2.0...HEAD
[1.2.0]: https://github.com/HKUOpenSource/OpenAirTwin/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/HKUOpenSource/OpenAirTwin/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/HKUOpenSource/OpenAirTwin/releases/tag/v1.0.0
