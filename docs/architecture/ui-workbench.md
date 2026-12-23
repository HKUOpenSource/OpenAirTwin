# Workbench UI & Interaction Contract

> Scope: Desktop workbench at `1280x720` and larger (`1440x900` reference),
> owned by one React `app-shell` root using `@astryxdesign/core` and
> `@astryxdesign/theme-neutral` in light mode ([ADR 0003](../adr/0003-adopt-astryx-design-system.md)).

## 1. Ownership & Styling Rules

1. **Single rendering owner**: React (`app-shell`) owns all chrome, forms,
   dialogs, popovers, overlays, and result tables. Imperative engines may only
   mutate hosts registered in `ImperativeHostRegistry`.
2. **Astryx primitives first**: Compose controls from `@astryxdesign/core` and
   thin domain wrappers in [`workbench/src/ui/ParamFields.tsx`](../../workbench/src/ui/ParamFields.tsx)
   and [`workbench/src/ui/WorkbenchChrome.tsx`](../../workbench/src/ui/WorkbenchChrome.tsx).
3. **CSS Cascade Layers**: Styles live in
   [`workbench/src/styles/workbench.css`](../../workbench/src/styles/workbench.css)
   using `@layer reset, astryx-base, astryx-theme, oat-theme, oat-layout, oat-charts;`.
   Static inline styles for colors, spacing, radii, shadows, or arbitrary
   z-index are forbidden outside the closed runtime allowlist.
4. **Unidirectional data flow**: Feature panels read immutable snapshots via
   `useSyncExternalStore` (`ShellStore`, `ControlsStore`, `ResultDockModel`,
   `DeepMimoDatasetStore`) and emit typed `UiCommand` objects over `CommandBus`.
   Simulation feature TSX modules never call `fetch` directly; the Global Scene
   Explorer (`SceneExplorer.tsx` → `explorer-api.ts`) is the single documented
   exception because scene management lives outside simulation feature stores.
5. **Retired legacy aliases**: `.btn`, `.miniBtn`, `.miniSelect`, `.primary`,
   `.danger`, `dom_refs.js`, `param_tooltips.js`, and `captureSnapshot` are
   permanently banned and enforced by `workbench/scripts/verify-build.mjs`.

## 2. Production Shell Composition

The machine-checked component registry is
[`contracts/component-manifest.json`](contracts/component-manifest.json).

| Shell Module | Test Anchor | Source | Responsibility |
| --- | --- | --- | --- |
| Top Workspace Bar | `[data-testid="top-workspace-bar"]` | `TopWorkspaceBar.tsx` | `Map` launcher, 5-mode `SegmentedControl`, Datasets popover, `Basemap` toggle, fixed-width (`328 px`) FPS/lighting popover, right drawer toggle |
| Left Inspector | `[data-testid="left-inspector"]` | `LeftInspector.tsx` | Collapsible `356 px` rail, workflow vs. `SharedSolverControls` tabs, sticky run footer |
| Device Bar | `[data-testid="device-bar"]` | `DeviceBar.tsx` | Compact `Tx` / `Rx` / `Draw ROI` / `Orbit Tx` pills and expandable coordinate precision card |
| Right Analysis Drawer | `[data-testid="right-analysis-drawer"]` | `RightAnalysisDrawer.tsx` | Collapsible `392 px` drawer with `MetricGrid`, `KeyValueList`, selectable lists, and SVG/Canvas `ChartFrame` hosts |
| Entry Map Screen | `[data-testid="entry-screen"]` | `EntryMapScreen.tsx` | Place search, tile checklist, Leaflet + MapLibre GL host (`#entryMap`), and Explorer launcher |
| Global Scene Explorer | `[data-testid="world-map"]` | `SceneExplorer.tsx`, `LibraryPanel.tsx`, `ExplorerPanels.tsx`, `WorldMap.tsx` | Area selection map, transfer estimate review, preparation progress, scene library, undoable deletion, and storage cleanup |
| App Overlays | `[data-testid="loading-overlay"]`, Astryx dialogs | `AppOverlays.tsx` | Single-line `LoadingOverlay` with cancel trigger, `AlertDialog`, and `Dialog` |

### Feature Domain Controls & Views

- **Link** (`LinkControls.tsx`): Synchronous path solve, discrete taps, CIR/PDP
  charts, and live drag preview.
- **Mobility** (`MobilityControls.tsx`): Rx waypoints, kinematic estimate,
  async polling, timeline scrubber, and trajectory playback.
- **Radio Map** (`RadiomapControls.tsx`): Receiver patch dimensions, Auto
  `D1–D3` vs. explicit cell size, fixed-width gradient colormap picker, and
  terrain heatmap overlay.
- **DeepMIMO** (`DeepMimoControls.tsx`): Scenario name, rectangular ROI picking,
  receiver candidate estimation, subprocess export jobs, and dataset downloads.
- **Radar** (`RadarControls.tsx`): Monostatic/bistatic Tx/Rx, 4-model 3D drone
  picker with GLB preview canvas, 6-DoF target motion/orientation/RCS, OFDM
  waveform, CA-CFAR detector, Range–Doppler / range profile plots, and 3D
  projected labels (no data export controls).

## 3. CommandBus & Interaction Contract

Commands use `<owner>.<subject>.<verb>` naming with minimal plain-data
payloads (never `HTMLElement`, `Event`, or mutable globals).

### Control Boundary Commands

React feature controls and `DeviceBar` emit three base control commands routed
by `backend/static/js/app.js`:

- `workbench.control.update` — `{scope, field, value}` for controlled field
  edits (`NumberInput`, `TextInput`, `Selector`, `Switch`, `CheckboxInput`,
  `Slider`, `SegmentedControl`, `ToggleButtonGroup`).
- `workbench.control.action` — `{actionId, value?}` for run/cancel/retry,
  picking, waypoint/target list actions, and device bar triggers. Busy state is
  deduplicated by `actionId` with `aria-busy="true"` while active.
- `workbench.control.group.toggle` — `{groupId, open}` for persisted section
  disclosure state.

### Registered Shell & Control Commands (`app-shell-runtime.tsx`)

All shell-level commands subscribed on the production `CommandBus`:

- **Dialogs & Loading**: `dialog.close`, `dialog.primary`, `dialog.secondary`,
  `loading.cancel`
- **Entry Map**: `entry.map.fit`, `entry.map.focusSelection`,
  `entry.map.pointerLeave`, `entry.map.zoomIn`, `entry.map.zoomOut`,
  `entry.place.select`, `entry.scene.enter`, `entry.scene.open`,
  `entry.scene.return`, `entry.search.query`, `entry.search.submit`,
  `entry.sidebar.toggle`, `entry.tile.toggle`
- **Performance, Basemap & Lighting**: `performance.basemap.retry`,
  `performance.basemap.toggle`, `performance.categories.hideHeavy`,
  `performance.categories.showAll`, `performance.category.toggle`,
  `performance.hongKong.set`, `performance.lightMaterials.toggle`,
  `performance.mode.select`, `performance.tick`
- **Workbench & Viewer**: `results.dock.toggle`, `viewer.precision.escape`,
  `workbench.control.action`, `workbench.control.group.toggle`,
  `workbench.control.update`, `workbench.controls.toggle`,
  `workbench.device.coord`, `workbench.mode.select`, `workbench.resize`,
  `workbench.transient.dismiss`

### Accessibility, Focus & Async Guarantees

- **Native semantics**: Use native buttons/inputs via Astryx components; never
  emulate interactive controls with `<div>`. Interactive states (`selected`,
  `error`, `disabled`, `busy`) never rely on color alone.
- **Tooltips**: Inspector labels and compact inline sub-inputs use Astryx
  `Tooltip` with `focusTrigger="never"` (pointer hover only, avoiding noisy
  popups during rapid keyboard Tab traversal); every control retains an
  explicit accessible `label` / `aria-label` so keyboard and screen-reader users
  do not depend on tooltips.
- **Dialogs & Escape priority**: `AlertDialog` and `Dialog` trap focus, support
  `Escape`, and restore focus to the trigger on close. Escape dismisses dialogs
  and popovers first, then picking or precision editing, then Tx orbit.
- **Feature switching & staleness**: Switching modes cancels live preview,
  stops Tx orbit, clears picking/transient overlays, and isolates feature
  layers. Async requests tag `scene_generation` and request ID so stale or
  cancelled responses never overwrite newer state.

## 4. Icons & Axis Glyphs

Desktop icons come from `lucide-react` (stroke-only, `currentColor`):

- `14 px` standard for toolbar, inspector, device bar, and card actions;
- `14–16 px` for panel triggers and navigation controls;
- `12 px` compact prefix glyphs in `ParamFields.tsx`: `X`, `Y`, `Z`, `W`, `L`,
  `R`, `P`, `D`, `C`, `V`, `H`, `Min`, `Max`, `L0`, `L1`.

Icon-only buttons must provide a descriptive `label` / `aria-label`. Decorative
icons accompanying visible text use `aria-hidden="true"`. Data-bearing chart
SVGs retain `role="img"` and accessible descriptions.

## 5. Imperative Engine & Runtime Style Exceptions

The closed machine-checked allowlist is
[`contracts/imperative-ui-exceptions.json`](contracts/imperative-ui-exceptions.json)
(enforced by `tests/test_ui_contracts.py`). Only these boundaries may perform
imperative DOM or runtime style updates:

| Boundary | Owner | Rationale & Cleanup |
| --- | --- | --- |
| Leaflet Entry Map | `shell:entry-map` (`entry_map.js`) | Leaflet manages panes, markers, and tooltips inside `#entryMap`; disposed on teardown |
| OpenFreeMap vector basemap | `shell:entry-map` (`entry-basemap.ts`) | MapLibre GL Leaflet adapter renders into Leaflet's tile pane; layer removal releases WebGL resources |
| Three.js 3D Viewer | `shell:viewer` (`viewer.js`) | WebGL canvas, OrbitControls, pointer capture, and scene graph; disposed via `Viewer.dispose()` |
| 3D basemap underlay & attribution | `shell:viewer` (`viewer/basemap.js`) | Decorative Three.js ground snapshot and fixed attribution node for generated GeoJSON/GBA scenes; cleaned by `ViewerBasemap.dispose()` |
| SVG & Canvas scientific charts | Feature result views (`link_result_view.js`, `mobility_result_view.js`, `radar_result_view.js`, `result_formatters.js`) | Live pixel plotting, crosshairs, and hover readouts inside React-owned `ChartFrame` hosts |
| Radar 3D labels & connectors | `feature:radar` (`features/radar/renderer.js`) | Per-frame 3D-to-2D projection, occlusion, scaling, and connector lines via runtime CSS custom properties (`--radar-*`); cleared on deactivate/dispose |

Runtime inline styles are permitted **only** for dynamic coordinates (crosshairs,
tooltips, 3D projected labels), domain palettes/gradients, and engine cursor or
Leaflet pane z-index properties.
