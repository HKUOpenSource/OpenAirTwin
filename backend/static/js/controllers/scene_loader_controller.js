import {compareTileIds} from "/js/tile_model.js?v=20260519-mode-isolation";

const LOAD_PROGRESS_RENDER_INTERVAL_MS = 250;

function formatBytes(bytes, digits = 1) {
  const value = Number(bytes);
  if (!Number.isFinite(value) || value <= 0) {
    return "0 MB";
  }
  return `${(value / (1024 * 1024)).toFixed(digits)} MB`;
}

function formatByteRate(bytesPerSecond) {
  const value = Number(bytesPerSecond);
  if (!Number.isFinite(value) || value <= 0) {
    return "-- MB/s";
  }
  return `${(value / (1024 * 1024)).toFixed(1)} MB/s`;
}

function loadProgressPercent(event) {
  const bytePercent = event.totalBytes > 0 && !event.hasUnknownBytes
    ? Math.min(100, (event.downloadedBytes / event.totalBytes) * 100)
    : null;
  const countPercent = event.total > 0 ? (event.completed / event.total) * 100 : 100;
  if (bytePercent !== null && Number.isFinite(bytePercent)) {
    return Math.max(countPercent, bytePercent);
  }
  return countPercent;
}

function loadProgressMessage(event) {
  if (event.phase === "idle") {
    return "Bundles in sync";
  }
  if (event.phase === "start") {
    return event.totalBytes > 0
      ? `Preparing ${event.total} bundles (${formatBytes(event.totalBytes)})...`
      : `Preparing ${event.total} bundles...`;
  }
  if (event.phase === "removing") {
    return `Removing ${event.bundle?.tile || "bundle"} (${event.completed}/${event.total})...`;
  }

  const activeBundles = Array.isArray(event.activeBundles) ? event.activeBundles : [];
  const activeCount = activeBundles.filter((item) => item.phase !== "ready").length;
  const bundleTotal = event.added || 0;
  const visibleBundleCount = Math.min(bundleTotal, (event.completedDownloads || 0) + activeCount);
  const totalSize = event.totalBytes > 0
    ? `${formatBytes(event.downloadedBytes)}/${formatBytes(event.totalBytes)}`
    : formatBytes(event.downloadedBytes);
  const rate = formatByteRate(event.speedBytesPerSec);
  return `Loading ${visibleBundleCount}/${bundleTotal} · ${totalSize} · ${rate}`;
}

function createLoadProgressRenderer({setProgress}) {
  let lastRenderAt = 0;
  let lastPercent = 0;
  let lastMessage = "";
  let pendingEvent = null;
  let timerId = null;

  const render = (event, force = false) => {
    pendingEvent = event;
    const now = window.performance.now();
    if (!force && now - lastRenderAt < LOAD_PROGRESS_RENDER_INTERVAL_MS) {
      if (timerId === null) {
        timerId = window.setTimeout(() => {
          timerId = null;
          if (pendingEvent) {
            render(pendingEvent, true);
          }
        }, LOAD_PROGRESS_RENDER_INTERVAL_MS - (now - lastRenderAt));
      }
      return;
    }

    if (timerId !== null) {
      window.clearTimeout(timerId);
      timerId = null;
    }
    pendingEvent = null;

    const nextPercent = Math.max(lastPercent, loadProgressPercent(event));
    const nextMessage = loadProgressMessage(event);
    if (force || nextMessage !== lastMessage || Math.abs(nextPercent - lastPercent) >= 0.05) {
      setProgress(nextPercent, nextMessage);
      lastPercent = nextPercent;
      lastMessage = nextMessage;
      lastRenderAt = now;
    }
  };

  return {
    update(event) {
      const force = event.phase === "idle"
        || event.phase === "start"
        || event.phase === "removing"
        || event.force === true;
      render(event, force);
    },
    flush() {
      if (timerId !== null) {
        window.clearTimeout(timerId);
        timerId = null;
      }
      if (pendingEvent) {
        render(pendingEvent, true);
      }
    },
  };
}

function sameTileIds(left, right) {
  const leftValues = [...(left || [])].sort(compareTileIds);
  const rightValues = [...(right || [])].sort(compareTileIds);
  return leftValues.length === rightValues.length
    && leftValues.every((value, index) => value === rightValues[index]);
}

function rtSceneReadyForSelection(status, tileIds) {
  return status.status === "ready" && sameTileIds(status.active_tile_ids || [], tileIds);
}

export function createSceneLoaderController(context, {
  ensureViewer,
  getViewer,
  hideEntryScreen,
  hideOverlay,
  renderAll,
  setProgress,
  showOverlay,
  solver,
  syncPerformanceUi,
  syncTileListUi,
  syncViewerMarkers,
  tileSelectionView,
}) {
  const {api, state, ui} = context;

  async function waitForRtSceneSelection(generation, tileIds) {
    while (true) {
      const status = await api.getRtSceneSelection();
      if (status.generation === generation && rtSceneReadyForSelection(status, tileIds)) {
        return status;
      }
      if (status.generation === generation && status.status === "failed") {
        throw new Error(status.message || "Sionna RT scene failed to load");
      }
      if (Number(status.generation) > Number(generation)) {
        if (rtSceneReadyForSelection(status, tileIds)) {
          return status;
        }
        throw new Error("Sionna RT scene selection changed before this load completed");
      }
      showOverlay({
        title: state.loading.scenePreview ? "Preparing ray tracing" : "Loading Scene",
        message: status.message || "Loading scene...",
        scenePreview: state.loading.scenePreview,
        indeterminate: true,
        force: true,
      });
      await new Promise((resolve) => window.setTimeout(resolve, 500));
    }
  }

  async function syncRtSceneSelection(selectedTileIds) {
    const tileIds = [...selectedTileIds].sort(compareTileIds);
    showOverlay({
      title: state.loading.scenePreview ? "Preparing ray tracing" : "Loading Scene",
      message: "Loading scene...",
      scenePreview: state.loading.scenePreview,
      indeterminate: true,
      force: true,
    });
    const status = await api.setRtSceneSelection(tileIds);
    if (status.status === "ready") {
      if (!rtSceneReadyForSelection(status, tileIds)) {
        throw new Error("Sionna RT scene selection changed before this load completed");
      }
      return status;
    }
    if (status.status === "failed") {
      throw new Error(status.message || "Sionna RT scene failed to load");
    }
    if (status.status === "empty") {
      return status;
    }
    return waitForRtSceneSelection(status.generation, tileIds);
  }

  function focusSelection(tileIds) {
    return getViewer().focusOnTiles(tileIds, {coverageTiles: state.entry.coverage?.tiles || []});
  }

  async function enterScene() {
    if (state.tileLoadBusy) {
      return;
    }
    const selectedTileIds = tileSelectionView.tileSelections();
    if (!state.manifest || !selectedTileIds.length) {
      return;
    }
    await loadScene({entering: true});
  }

  async function loadScene({entering = false} = {}) {
    if (!state.manifest || state.tileLoadBusy) return;
    state.tileLoadBusy = true;
    syncTileListUi();
    try {
      if (entering) {
        showOverlay({title: "Preparing 3D Scene", message: "Initializing viewer...", indeterminate: true, force: true});
      }
      await ensureViewer();
      await syncScene();
      if (entering) {
        state.entry.sceneReady = true;
        context.features.activate("link", context);
        state.pickTarget = null;
        state.sceneVisible = true;
        state.panelCollapsed = false;
        // Switch screens before dropping the preview. Otherwise React can
        // briefly redisplay the tile map between the two updates.
        hideEntryScreen();
      }
    } finally {
      state.tileLoadBusy = false;
      hideOverlay(null, true);
      syncTileListUi();
      syncPerformanceUi();
    }
    if (entering) renderAll();
  }

  async function syncScene() {
    const diff = tileSelectionView.tileDiff();
    const selectedTiles = diff.selected;
    const changed = diff.toAdd.length || diff.toRemove.length;
    let framed = !changed && state.entry.sceneReady;
    const bundles = state.manifest.bundles.filter((bundle) =>
      (bundle.tile_ids || [bundle.tile]).some((id) => selectedTiles.has(id)),
    );
    if (changed) {
      solver().invalidateLinkResult({clearOverlay: false, clearPaths: false});
      solver().invalidateRadarResult({clearOverlay: false, clearPaths: false});
      solver().invalidateMobilityResult({clearOverlay: false, clearPaths: false});
      solver().invalidateRadiomapResult({clearOverlay: false});
      solver().invalidateDeepMimoResult({clearOverlay: false});
      getViewer().clearOverlay();

      showOverlay({title: "Loading Scene", message: "Syncing bundles...", percent: 0, force: true});
      const loadProgressRenderer = createLoadProgressRenderer({setProgress});

      try {
        await getViewer().syncBundles(bundles, (event) => {
          if (event.previewReady && state.entry.visible) {
            // Reveal only the canvas. The entry selection and solver controls
            // remain locked until both rendering and RT selection succeed.
            framed = focusSelection([...selectedTiles]);
            showOverlay({title: "Loading scene details", scenePreview: true, force: true});
          }
          loadProgressRenderer.update(event);
        }, selectedTiles);
      } finally {
        loadProgressRenderer.flush();
      }
    }

    await syncRtSceneSelection(selectedTiles);
    syncViewerMarkers();
    if (!framed) focusSelection([...selectedTiles]);
    // Keep the latest selection even while hidden. The viewer defers
    // requesting its snapshot until the user turns the basemap back on.
    if (state.performance.basemapVisible !== null) {
      getViewer().setBasemapSelection?.(
        [...selectedTiles],
        state.entry.coverage?.tiles || [],
        syncPerformanceUi,
      );
    } else {
      getViewer().clearBasemap?.();
    }
  }

  return {
    enterScene,
    loadScene,
    waitForRtSceneSelection,
    syncRtSceneSelection,
  };
}
