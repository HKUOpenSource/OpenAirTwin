import { afterEach, expect, test, vi } from "vitest";
import { createPerformancePanelController } from "/js/performance_panel.js";

afterEach(() => localStorage.clear());

function createPanel() {
  const state = { performance: { categoryVisibility: new Map() } };
  const viewer = {
    getPerformanceStats: () => ({}),
    getLoadedCategoryStats: () => [],
    setBasemapVisible: vi.fn(),
  };
  const panel = createPerformancePanelController({
    state,
    viewerRef: { current: viewer },
    featureServices: { shellUi: { patch: vi.fn() } },
  });
  return { panel, viewer, settings: state.performance };
}

test("Explorer preferences survive upgrades without affecting a CLI copy of the same scene", () => {
  const { panel, settings } = createPanel();
  const id = "gba-" + "a".repeat(24);
  const manifest = {
    scene_id: id,
    scene_key: id,
    scene: { source_format: "geojson", generation_id: "1" },
  };
  localStorage.setItem("openairtwin.basemap." + id, "off");
  panel.populatePerformanceControls(manifest);
  expect(settings.basemapVisible).toBe(false);
  const copy = { ...manifest, scene_key: "local-copy" };
  panel.populatePerformanceControls(copy);
  expect(settings.basemapVisible).toBe(true);
  panel.setBasemapVisibility(false);
  panel.populatePerformanceControls({ ...copy, scene_token: "new-session" });
  expect(settings.basemapVisible).toBe(false);
  panel.setBasemapVisibility(true);
  panel.populatePerformanceControls(manifest);
  expect(settings.basemapVisible).toBe(false);
});

test("storage errors leave the switch usable and Hong Kong stays unsupported", () => {
  const { panel, settings, viewer } = createPanel();
  const blocked = () => {
    throw new DOMException("Blocked", "SecurityError");
  };
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(blocked);
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(blocked);
  panel.populatePerformanceControls({
    scene_id: "local",
    scene_key: "home",
    scene: { source_format: "geojson", generation_id: "a" },
  });
  expect(settings.basemapVisible).toBe(true);
  panel.setBasemapVisibility(false);
  expect(viewer.setBasemapVisible).toHaveBeenCalledWith(false);
  panel.populatePerformanceControls({
    scene_id: "hku_main",
    scene: { provider: "open3dhk" },
  });
  expect(settings.basemapVisible).toBeNull();
  panel.setBasemapVisibility(true);
  expect(viewer.setBasemapVisible).toHaveBeenCalledTimes(1);
});
