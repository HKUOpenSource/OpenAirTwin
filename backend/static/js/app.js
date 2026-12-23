import {
  createTileDownloadJob,
  cancelTileDownloadJob,
  getManifest,
  getSceneCoverage,
  isGeneratedScene,
  validateSceneCoverage,
  getOpen3dHkTileCoverage,
  getRtCapabilities,
  getRtSceneSelection,
  getTileDownloadJob,
  setRtSceneSelection,
} from "/js/api.js";
import {entryMap, featureStore, PERFORMANCE_MODES, state, viewerRef} from "/js/app_state.js?v=20260723-radar-shared-groups";
import {FeatureRegistry, PickingRegistry, SettingsBus} from "/js/core/feature_registry.js";
import {FEATURE_CATALOG} from "/js/features/feature_catalog.js?v=20260723-radar-shared-groups";
import {createAppDialogController} from "/js/controllers/app_dialog_controller.js?v=20260604-app-dialog";
import {createDevicePickingController} from "/js/controllers/device_picking_controller.js?v=20260519-mode-isolation";
import {createEntryMapController} from "/js/entry_map.js";
import {createMeasureController} from "/js/measure/measure_controller.js";
import {createPerformancePanelController} from "/js/performance_panel.js";
import {createSceneRenderStateController} from "/js/scene_render_state.js?v=20260723-empty-devices";
import {createSolverControlsController} from "/js/solver_controls.js?v=20260723-empty-devices";
import {mountAppShell} from "/@oat/app-shell/app-shell-runtime.tsx";

const settings = new SettingsBus();
const pickingRegistry = new PickingRegistry();
const featureRegistry = new FeatureRegistry({
  definitions: FEATURE_CATALOG,
  store: featureStore,
  settings,
  picking: pickingRegistry,
});

const context = {
  state,
  entryMap,
  hosts: null,
  viewerRef,
  features: featureRegistry,
  settings,
  picking: pickingRegistry,
  featureServices: {},
  api: {
    createTileDownloadJob,
    cancelTileDownloadJob,
    getManifest,
    getOpen3dHkTileCoverage,
    getRtCapabilities,
    getRtSceneSelection,
    getTileDownloadJob,
    setRtSceneSelection,
  },
  controllers: {},
  utilities: {},
};
let appShellRuntime = null;
let dialogController = null;
let performancePanel = null;
let entryMapController = null;
let solverControls = null;
let sceneRenderState = null;
let devicePicking = null;
let measureController = null;

function initializeControllers() {
  dialogController = createAppDialogController(context);
  performancePanel = createPerformancePanelController(context);
  entryMapController = createEntryMapController(context);
  solverControls = createSolverControlsController(context);
  sceneRenderState = createSceneRenderStateController(context);
  devicePicking = createDevicePickingController(context);
  measureController = createMeasureController({
    state,
    shellUi: appShellRuntime.shell,
    getViewer: currentViewer,
    renderAll: () => sceneRenderState.renderAll(),
    devicePicking,
    viewElement: appShellRuntime.element("view"),
  });
  measureController.attachPointerEvents();
  measureController.refresh();
  Object.assign(context.controllers, {
    dialogs: dialogController,
    performance: performancePanel,
    entry: entryMapController,
    solver: solverControls,
    scene: sceneRenderState,
    devicePicking,
    measure: measureController,
  });
}

function errorMessage(error) {
  return error?.message || String(error || "Unknown error");
}

function showErrorDialog(title, error) {
  return dialogController.alert({
    title,
    message: errorMessage(error),
    variant: "error",
  });
}

function currentViewer() {
  return viewerRef.current;
}

function closeFeatureTransientUi() {
  for (const definition of featureRegistry.definitions()) {
    featureRegistry.instance(definition.id)?.closeTransientUi?.();
  }
}

const activeSolveActions = new Set();

async function runSolveFromDock(actionId, run) {
  if (activeSolveActions.has(actionId)) return;
  activeSolveActions.add(actionId);
  state.busyActionId = actionId;
  devicePicking.clearActiveDevice({render: false});
  solverControls.cancelLivePreview();
  sceneRenderState.renderAll();
  try {
    await run();
  } finally {
    activeSolveActions.delete(actionId);
    state.busyActionId = null;
    sceneRenderState.renderAll();
  }
}

Object.assign(context.utilities, {
  closeModeMenu: () => {},
  runSolveFromDock,
  showErrorDialog,
});

function handleEnterScene() {
  devicePicking.clearActiveDevice({render: false, status: false});
  return sceneRenderState.enterScene().catch((error) => {
    sceneRenderState.hideOverlay(null, true);
    state.tileLoadBusy = false;
    sceneRenderState.syncTileListUi();
    return showErrorDialog("Enter Scene Failed", error);
  });
}

function handleReturnToScene() {
  devicePicking.clearActiveDevice({render: false});
  sceneRenderState.resetSelectionToLoadedTiles();
  entryMapController.hideEntryScreen();
  sceneRenderState.renderAll();
}

async function handleControlUpdate({scope, field, value}) {
  if (field === "surfaceClearanceM" && !scope) {
    const clearanceScope = pickingRegistry.get(state.deviceControl.activeTarget)?.scope || state.mode;
    solverControls.setSurfaceClearanceM(clearanceScope, value);
    settings.publish("surface-clearance");
    sceneRenderState.renderAll();
    return;
  }
  if (scope === "solver" && field in state.solver) {
    state.solver[field] = typeof state.solver[field] === "boolean" ? Boolean(value) : Number(value);
    settings.publish("common-solver");
    sceneRenderState.renderAll();
    return;
  }
  if (scope === "antenna.tx" || scope === "antenna.rx") {
    if (featureRegistry.get(state.mode)?.sharedControlPolicy?.antenna === "fixed") return;
    const target = scope === "antenna.tx" ? state.antenna.txArray : state.antenna.rxArray;
    if (field in target) {
      target[field] = typeof target[field] === "number" ? Number(value) : String(value);
      settings.publish("antenna");
      sceneRenderState.renderAll();
    }
    return;
  }
  for (const definition of featureRegistry.definitions()) {
    if (await featureRegistry.instance(definition.id)?.handleControlUpdate?.(scope, field, value)) {
      return;
    }
  }
}

async function handleAppShellCommand(command) {
  const payload = command.payload || {};
  if (command.name === "workbench.controls.toggle") {
    state.panelCollapsed = !state.panelCollapsed;
    sceneRenderState.syncControlSidebarUi();
    return;
  }
  if (command.name === "entry.sidebar.toggle") {
    state.entry.sidebarCollapsed = !state.entry.sidebarCollapsed;
    entryMapController.syncEntrySidebarUi();
    return;
  }
  if (command.name === "entry.scene.return") return handleReturnToScene();
  if (command.name === "entry.search.query") return entryMapController.setEntrySearchQuery(payload.query);
  if (command.name === "entry.search.submit") return entryMapController.runEntryPlaceSearch();
  if (command.name === "entry.place.select") return entryMapController.focusEntryPlaceResult(payload.index);
  if (command.name === "entry.map.fit") return entryMapController.fitEntryMapToView();
  if (command.name === "entry.map.focusSelection") {
    const selected = sceneRenderState.tileSelections();
    if (selected.length) {
      entryMapController.focusEntryMapTiles(selected, selected.length > 1 ? 0.98 : 1.08);
    }
    return;
  }
  if (command.name === "entry.map.zoomIn") return entryMap.map?.zoomIn(0.5);
  if (command.name === "entry.map.zoomOut") return entryMap.map?.zoomOut(0.5);
  if (command.name === "entry.map.pointerLeave") return entryMapController.hideEntryMapTooltip();
  if (command.name === "entry.scene.enter") return handleEnterScene();
  if (command.name === "entry.scene.open") {
    devicePicking.clearActiveDevice({render: false});
    solverControls.cancelLivePreview();
    entryMapController.showEntryScreen();
    return;
  }
  if (command.name === "entry.tile.toggle") {
    return sceneRenderState.setTileChecked(payload.tileId, Boolean(payload.checked));
  }
  if (command.name === "performance.hongKong.set") {
    currentViewer().setHongKongAppearance(payload);
    performancePanel.syncPerformanceUi();
    return;
  }
  if (command.name === "performance.mode.select") {
    if (!PERFORMANCE_MODES.has(payload.mode)) return;
    state.performance.mode = payload.mode;
    currentViewer().setPerformanceMode(payload.mode);
    performancePanel.syncPerformanceUi();
    return;
  }
  if (command.name === "performance.basemap.retry") {
    return performancePanel.retryBasemap();
  }
  if (command.name === "performance.basemap.toggle") {
    return performancePanel.setBasemapVisibility(payload.checked);
  }
  if (command.name === "performance.lightMaterials.toggle") {
    state.performance.lightweightMaterials = Boolean(payload.checked);
    currentViewer().setLightweightMaterials(state.performance.lightweightMaterials);
    performancePanel.syncPerformanceUi();
    return;
  }
  if (command.name === "results.dock.toggle") {
    state.resultDock.expanded = !state.resultDock.expanded;
    sceneRenderState.syncResultDockUi();
    return;
  }
  if (command.name === "performance.categories.showAll") return performancePanel.showAllCategories();
  if (command.name === "performance.categories.hideHeavy") return performancePanel.hideHeavyCategories();
  if (command.name === "performance.category.toggle") {
    return performancePanel.setCategoryVisibility(payload.category, payload.checked);
  }
  if (command.name === "performance.tick") {
    if (currentViewer().__ready && !state.entry.visible) performancePanel.syncPerformanceUi();
    return;
  }
  if (command.name === "workbench.mode.select") {
    const definition = featureRegistry.get(payload.mode);
    if (!definition) return;
    if (state.workspaceView === "measure") {
      state.workspaceView = "analysis";
      appShellRuntime.shell.patch((current) => ({
        ...current,
        workspaceView: "analysis",
      }));
      measureController.setActive(false);
    }
    solverControls.cancelLivePreview();
    devicePicking.stopTxOrbit();
    devicePicking.clearActiveDevice({render: false});
    featureRegistry.activate(definition.id, context);
    sceneRenderState.renderAll();
    return;
  }
  if (command.name === "workbench.view.select") {
    const view = payload.view === "measure" ? "measure" : "analysis";
    state.workspaceView = view;
    appShellRuntime.shell.patch((current) => ({...current, workspaceView: view}));
    if (view === "measure") {
      devicePicking.clearActiveDevice({render: false});
      measureController.setActive(true);
    } else {
      measureController.setActive(false);
    }
    sceneRenderState.renderAll();
    measureController.refresh();
    return;
  }
  if (command.name === "measure.mode.set") {
    measureController.setMode(payload.mode);
    return;
  }
  if (command.name === "measure.unit.set") {
    measureController.setUnit(payload.unit);
    return;
  }
  if (command.name === "measure.point.pick") {
    measureController.armPick(payload.point);
    return;
  }
  if (command.name === "measure.point.clear") {
    measureController.clearPoint(payload.point || "all");
    return;
  }
  if (command.name === "measure.point.set") {
    measureController.setCoordinate(payload.point, payload.axis, payload.value);
    return;
  }
  if (command.name === "workbench.transient.dismiss") {
    closeFeatureTransientUi();
    return;
  }
  if (command.name === "viewer.precision.escape") {
    if (measureController.cancelPick()) return;
    devicePicking.handleDevicePrecisionEscape({key: "Escape", preventDefault() {}});
    return;
  }
  if (command.name === "workbench.resize") {
    if (!state.entry.visible) return;
    const selected = sceneRenderState.tileSelections();
    if (selected.length) {
      entryMapController.focusEntryMapTiles(selected, selected.length > 1 ? 0.98 : 1.08);
    } else {
      entryMapController.fitEntryMapToView();
    }
    return;
  }
  if (command.name === "workbench.device.coord") {
    solverControls.updateDeviceCoordinate(payload.mode, payload.role, payload.axis, payload.value);
    return;
  }
  if (command.name === "workbench.control.update") {
    await handleControlUpdate(payload);
    return;
  }
  if (command.name === "workbench.control.action") {
    const {actionId, value} = payload;
    if (actionId === "btnOrbitTx") {
      devicePicking.toggleTxOrbit();
      return;
    }
    for (const definition of featureRegistry.definitions()) {
      if (await featureRegistry.instance(definition.id)?.handleControlAction?.(actionId, value)) return;
    }
    return;
  }
  if (command.name === "workbench.control.group.toggle") {
    const {controlId, open} = payload;
    for (const definition of featureRegistry.definitions()) {
      if (await featureRegistry.instance(definition.id)?.handleControlGroupToggle?.(controlId, open)) return;
    }
    return;
  }
  if (command.name === "dialog.primary") return dialogController.confirmActiveDialog();
  if (command.name === "dialog.secondary") return dialogController.finishDialog(false);
  if (command.name === "dialog.close") return dialogController.cancelActiveDialog();
  if (command.name === "loading.cancel") return sceneRenderState.cancelOverlay();
}

function attachRuntimeEvents() {
  featureRegistry.attachEvents(context);
  devicePicking.attachPointerEvents(appShellRuntime.hosts.require("view"));
}

async function loadCoverage(manifestRequest) {
  const request = getSceneCoverage().catch(() => null);
  const manifest = await manifestRequest;
  const coverage = await request;
  if (!isGeneratedScene(manifest.scene) && !coverage) return getOpen3dHkTileCoverage();
  return validateSceneCoverage(manifest, coverage);
}

async function bootstrap() {
  appShellRuntime = mountAppShell({
    activeMode: state.mode,
    container: document.body,
    reportError: ({error}) => {
      console.error("[app-shell]", error);
    },
  });
  context.hosts = appShellRuntime.hosts;
  context.featureServices.controls = appShellRuntime.controls;
  context.featureServices.resultDock = appShellRuntime.results;
  context.featureServices.shellUi = appShellRuntime.shell;
  context.featureServices.deepMimoDatasets = {
    update: appShellRuntime.datasets.update,
    setToggleHandler: appShellRuntime.setDatasetToggleHandler,
  };
  initializeControllers();
  appShellRuntime.setCommandHandler(handleAppShellCommand);
  appShellRuntime.setDatasetToggleHandler(null);
  featureRegistry.initialize(context);
  featureRegistry.activate(state.mode, context);
  sceneRenderState.showOverlay({title: "Loading Scene", message: "Loading manifest...", percent: 10, force: true});
  attachRuntimeEvents();
  sceneRenderState.showOverlay({title: "Loading Scene", message: "Loading capabilities...", percent: 14, force: true});
  const manifestRequest = getManifest();
  const [rtCapabilities, manifest, coverage] = await Promise.all([
    getRtCapabilities(),
    manifestRequest,
    loadCoverage(manifestRequest),
  ]);
  state.rtCapabilities = rtCapabilities;
  solverControls.applyRtCapabilities(state.rtCapabilities);
  sceneRenderState.showOverlay({title: "Loading Scene", message: "Loading manifest...", percent: 18, force: true});
  state.manifest = manifest;
  sceneRenderState.showOverlay({title: "Loading Scene", message: "Loading tile coverage...", percent: 22, force: true});
  state.entry.coverage = coverage;
  sceneRenderState.populateTileList(state.manifest);
  performancePanel.populatePerformanceControls(state.manifest);
  const sceneTileIds = new Set(state.manifest.tiles.map((tile) => tile.id));
  const defaultTileIds = Array.isArray(state.manifest.scene?.default_tile_ids)
    ? state.manifest.scene.default_tile_ids.filter((tileId) => sceneTileIds.has(tileId))
    : [];
  sceneRenderState.setTileSelection(defaultTileIds);
  state.entry.overview = entryMapController.buildEntryOverview(state.manifest, state.entry.coverage);
  entryMapController.renderEntryOverview();
  sceneRenderState.hideOverlay(null, true);

  sceneRenderState.renderAll();
  if (state.entry.overview) {
    entryMapController.showEntryScreen({syncOverview: false});
  } else {
    state.sceneVisible = true;
    sceneRenderState.syncControlSidebarUi();
  }
  window.__OPENAIRTWIN_UI_READY_MS__ = window.performance.now();
  window.dispatchEvent(new CustomEvent("openairtwin:ui-ready"));
}

window.addEventListener("pagehide", () => {
  featureRegistry.dispose(context);
  measureController?.dispose?.();
  devicePicking?.dispose?.();
  sceneRenderState?.dispose?.();
  viewerRef.current?.dispose?.();
  entryMapController?.dispose?.();
  performancePanel?.dispose?.();
  dialogController?.dispose?.();
  appShellRuntime?.dispose();
  appShellRuntime = null;
}, {once: true});

bootstrap().catch((error) => {
  try {
    sceneRenderState?.hideOverlay(null, true);
  } catch (cleanupError) {
    console.error("Failed to restore the UI after startup error", cleanupError);
  }
  if (dialogController) {
    return dialogController.confirm({
      title: "Startup Failed",
      message: errorMessage(error),
      confirmLabel: "Reload",
      variant: "error",
    }).then((retry) => {
      if (retry) window.location.reload();
    });
  }
  console.error("Startup Failed", error);
});
