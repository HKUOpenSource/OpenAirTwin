import { expect, test } from "@playwright/test";

const styleUrl = "https://tiles.openfreemap.org/styles/positron";
const fixtureStyle = {
  version: 8,
  sources: {
    land: {
      type: "geojson",
      data: {
        type: "Feature",
        properties: {},
        geometry: {
          type: "Polygon",
          coordinates: [
            [
              [114, 22],
              [114.3, 22],
              [114.3, 22.5],
              [114, 22.5],
              [114, 22],
            ],
          ],
        },
      },
    },
  },
  layers: [
    {
      id: "background",
      type: "background",
      paint: { "background-color": "#d5e5ed" },
    },
    {
      id: "land",
      type: "fill",
      source: "land",
      paint: { "fill-color": "#f5f5f5" },
    },
    ...["label_city_capital", "label_village"].map((id) => ({
      id,
      type: "symbol",
      source: "land",
      minzoom: 3,
      layout: {
        "text-field": ["get", "name"],
        "text-font": ["Noto Sans Bold"],
        "text-size": 20,
      },
      paint: { "text-color": "#000000" },
    })),
  ],
};

async function openEntryMap(page) {
  await page.route("**/api/scene/manifest", (route) =>
    route.fulfill({
      json: {
        scene_id: "entry_fixture",
        mesh_count: 0,
        bundle_count: 0,
        tiles: [{ id: "11_SW_7A", mesh_count: 0, bundle_count: 0 }],
        bsdfs: {},
        bundles: [],
        integrity: {
          orphan_mesh_count: 0,
          orphan_mesh_samples: [],
          missing_mesh_count: 0,
          missing_mesh_samples: [],
        },
      },
    }),
  );
  await page.route("**/api/scene/coverage", (route) =>
    route.fulfill({ json: { scene_id: "browser_fixture", tile_count: 0, tiles: [] } }),
  );
  await page.route("**/assets/open3dhk_tile_coverage.json", (route) =>
    route.fulfill({ json: { tiles: [] } }),
  );
  await page.goto("/");
  await expect(page.locator("#entryScreen")).toBeVisible();
  await expect(page.locator("#loadingScreen")).toBeHidden();
}

async function mapState(page) {
  return page.evaluate(async () => {
    const { entryMap } =
      await import("/js/app_state.js?v=20260723-radar-shared-groups");
    return {
      ready: entryMap.basemapReady,
      fallback: entryMap.fallbackEnabled,
      timer: entryMap.fallbackTimer,
      online: !!entryMap.tileLayer && entryMap.map.hasLayer(entryMap.tileLayer),
      local: entryMap.map.hasLayer(entryMap.fallbackLayer),
    };
  });
}

test("Positron renders below the selectable grid and follows zoom and resize", async ({
  page,
}) => {
  const requests = [];
  const errors = [];
  page.on("request", (request) => requests.push(request.url()));
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route(styleUrl, (route) => route.fulfill({ json: fixtureStyle }));
  await openEntryMap(page);
  await expect
    .poll(() => mapState(page))
    .toMatchObject({ ready: true, fallback: false, timer: null, online: true });
  await expect(page.locator(".leaflet-control-attribution")).toContainText(
    "OpenMapTiles",
  );
  expect(requests).toContain(styleUrl);
  expect(requests.some((url) => url.includes("cartocdn.com"))).toBe(false);

  const labels = await page.evaluate(async () => {
    const { entryMap } =
      await import("/js/app_state.js?v=20260723-radar-shared-groups");
    return entryMap.tileLayer
      .getMaplibreMap()
      .getStyle()
      .layers.filter((layer) => layer.type === "symbol");
  });
  expect(labels[0].layout["text-font"]).toEqual(["Noto Sans Regular"]);
  expect(labels[0].layout["text-size"].at(-1)).toBeLessThanOrEqual(13);
  expect(labels[0].paint["text-color"]).not.toBe("#000000");
  expect(labels[1].minzoom).toBeGreaterThan(labels[0].minzoom);
  expect(labels[0].layout["text-field"]).toEqual(["get", "name"]);

  const pixelColors = await page.evaluate(async () => {
    const { entryMap } =
      await import("/js/app_state.js?v=20260723-radar-shared-groups");
    const renderer = entryMap.tileLayer.getMaplibreMap();
    return new Promise((resolve) => {
      renderer.once("render", () => {
        const canvas = renderer.getCanvas();
        const gl = canvas.getContext("webgl2") || canvas.getContext("webgl");
        const pixels = new Uint8Array(canvas.width * canvas.height * 4);
        gl.readPixels(
          0,
          0,
          canvas.width,
          canvas.height,
          gl.RGBA,
          gl.UNSIGNED_BYTE,
          pixels,
        );
        const colors = new Set();
        for (let index = 0; index < pixels.length; index += 64) {
          if (pixels[index + 3])
            colors.add(
              `${pixels[index]},${pixels[index + 1]},${pixels[index + 2]}`,
            );
        }
        resolve(colors.size);
      });
      renderer.triggerRepaint();
    });
  });
  expect(pixelColors).toBeGreaterThan(1);

  const tile = await page.evaluate(async () => {
    const { entryMap } =
      await import("/js/app_state.js?v=20260723-radar-shared-groups");
    const tile = entryMap.tilesById.get("11_SW_7A");
    const center = tile.layer.getBounds().getCenter();
    entryMap.map.setView(center, 14, { animate: false });
    const point = entryMap.map.latLngToContainerPoint(center);
    const bounds = entryMap.map.getContainer().getBoundingClientRect();
    return {
      x: bounds.x + point.x,
      y: bounds.y + point.y,
      selected: tile.selected,
    };
  });
  await page.mouse.click(tile.x, tile.y);
  await expect
    .poll(() =>
      page.evaluate(async () => {
        const { entryMap } =
          await import("/js/app_state.js?v=20260723-radar-shared-groups");
        return entryMap.tilesById.get("11_SW_7A").selected;
      }),
    )
    .toBe(!tile.selected);
  for (const size of [
    { width: 1440, height: 900 },
    { width: 1280, height: 720 },
  ]) {
    await page.setViewportSize(size);
    await expect
      .poll(() =>
        page.evaluate(async () => {
          const { entryMap } =
            await import("/js/app_state.js?v=20260723-radar-shared-groups");
          const renderer = entryMap.tileLayer.getMaplibreMap();
          const center = renderer.getCenter();
          return (
            Math.abs(renderer.getZoom() - (entryMap.map.getZoom() - 1)) <
              0.001 &&
            Math.abs(center.lng - entryMap.map.getCenter().lng) < 0.00001
          );
        }),
      )
      .toBe(true);
    await page.screenshot({
      path: test.info().outputPath(`entry-${size.width}.png`),
    });
  }
  expect(errors).toEqual([]);
});

test("Hong Kong preview keeps one camera fit through RT readiness", async ({ page }) => {
  await page.route(styleUrl, (route) => route.fulfill({ json: fixtureStyle }));
  let release;
  const pending = new Promise((resolve) => { release = resolve; });
  await page.route("**/api/rt/scene-selection", async (route) => {
    await pending;
    await route.fulfill({ json: { status: "ready", active_tile_ids: ["11_SW_7A"] } });
  });
  await openEntryMap(page);
  const point = await page.evaluate(async () => {
    const { entryMap, state, viewerRef } =
      await import("/js/app_state.js?v=20260723-radar-shared-groups");
    const { Viewer } = await import("/js/viewer.js");
    const THREE = await import("/lib/three.module.js");
    const tile = "11_SW_7A";
    state.manifest.bundles = ["BUILDING", "WATERBODY"].map((category) => ({
      tile, category, bundle_id: category, mesh_count: 1,
    }));
    window.fits = [];
    viewerRef.modulePromise = Promise.resolve({
      Viewer: class extends Viewer {
        constructor(...args) {
          super(...args);
          this.loader.loadAsync = async (url) => url.endsWith("BUILDING")
            ? new THREE.BoxGeometry(20, 20, 80)
            : new THREE.PlaneGeometry(1000, 10).translate(800, 0, 0);
        }
        focusOnTiles(...args) {
          const result = super.focusOnTiles(...args);
          window.fits.push(this.controls.target.x);
          return result;
        }
      },
    });
    const map = entryMap.map;
    const center = entryMap.tilesById.get(tile).layer.getBounds().getCenter();
    map.setView(center, 14, { animate: false });
    const p = map.latLngToContainerPoint(center);
    const bounds = map.getContainer().getBoundingClientRect();
    return { x: bounds.x + p.x, y: bounds.y + p.y };
  });
  await page.mouse.click(point.x, point.y);
  await page.getByRole("button", { name: "Load Selected Tiles" }).click();
  const overlay = page.locator("#loadingScreen");
  try {
    await expect(overlay).toContainText("Preparing ray tracing");
    await expect(page.locator("#entryScreen")).toBeHidden();
    await expect(page.getByTestId("top-workspace-bar")).toBeHidden();
  } finally {
    release();
  }
  await expect(overlay).toBeHidden();
  await expect(page.getByTestId("top-workspace-bar")).toBeVisible();
  expect(await page.evaluate(() => window.fits)).toEqual([0]);
});

test("an unavailable style uses the local map and releases the vector canvas", async ({
  page,
}) => {
  await page.route(styleUrl, (route) =>
    route.fulfill({ status: 503, body: "Unavailable" }),
  );
  await openEntryMap(page);
  await expect
    .poll(() => mapState(page))
    .toMatchObject({ fallback: true, timer: null, online: false, local: true });
  await expect(page.locator(".maplibregl-canvas")).toHaveCount(0);
  await expect(page.locator(".entryFallbackImageLayer")).toBeVisible();
});

test("WebGL initialization failure leaves an interactive local map", async ({
  page,
}) => {
  await page.addInitScript(() => {
    const original = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (kind, ...args) {
      if (kind.includes("webgl")) return null;
      return original.call(this, kind, ...args);
    };
  });
  await openEntryMap(page);
  await expect
    .poll(() => mapState(page))
    .toMatchObject({ fallback: true, timer: null, local: true });
  await expect(page.locator(".leaflet-gl-layer")).toHaveCount(0);
});

test("fallback cancels a pending basemap resize frame", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.clock.install();
  await page.route(styleUrl, (route) => route.fulfill({ json: fixtureStyle }));
  await openEntryMap(page);
  await expect.poll(() => mapState(page)).toMatchObject({ ready: true });
  await page.clock.pauseAt(new Date(Date.now() + 1000));
  await page.evaluate(async () => {
    const { entryMap } =
      await import("/js/app_state.js?v=20260723-radar-shared-groups");
    entryMap.map.fire("resize");
    entryMap.tileLayer.getMaplibreMap().fire("error", {
      error: new Error("Basemap failure during resize"),
    });
  });
  expect(await mapState(page)).toMatchObject({ fallback: true, online: false });
  await page.clock.fastForward(1000);
  await expect(page.locator(".maplibregl-canvas")).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("a stalled style times out and cannot replace the local fallback later", async ({
  page,
}) => {
  let finish;
  const pending = new Promise((resolve) => {
    finish = resolve;
  });
  await page.route(styleUrl, async (route) => {
    await pending;
    await route.fulfill({ json: fixtureStyle }).catch(() => {});
  });
  await page.clock.install();
  await openEntryMap(page);
  await page.clock.fastForward(16000);
  await expect
    .poll(() => mapState(page))
    .toMatchObject({ fallback: true, timer: null, online: false, local: true });
  finish();
  await page.clock.fastForward(1000);
  expect(await mapState(page)).toMatchObject({
    fallback: true,
    ready: false,
    online: false,
    local: true,
  });
});

test("generated coverage failure stays isolated and reloads the same scene", async ({ page }) => {
  const tile = {
    id: "gba_000_000", mesh_count: 1, bundle_count: 0,
    wgs84_corners: [[51.38, 35.7], [51.39, 35.7], [51.39, 35.69], [51.38, 35.69]],
    local_bounds: [-500, -500, 500, 500],
  };
  const scene = { scene_id: "test_gba", source_format: "geojson", generation_id: "new",
    default_tile_ids: [tile.id], label: "GBA test" };
  const hkRequests = [];
  page.on("request", (request) => {
    if (/open3dhk_tile_coverage|tile-downloads/.test(request.url())) hkRequests.push(request.url());
  });
  await page.route(styleUrl, (route) => route.fulfill({ json: fixtureStyle }));
  await page.route("**/api/scene/manifest", (route) => route.fulfill({ json: {
    scene_id: scene.scene_id, scene, tiles: [tile], bundles: [], meshes: [], integrity: {},
  }}));
  let attempt = 0;
  await page.route("**/api/scene/coverage", (route) => {
    attempt += 1;
    if (attempt === 1) return route.fulfill({ status: 503, json: {} });
    return route.fulfill({ json: {
      scene_id: scene.scene_id, generation_id: attempt === 2 ? "old" : "new", tiles: [tile],
    }});
  });
  await page.goto("/");
  for (const expected of [2, 3]) {
    await page.getByRole("button", { name: "Reload" }).click();
    await expect.poll(() => attempt).toBe(expected);
  }
  await expect(page.getByRole("button", { name: "Load Selected Tiles" })).toBeEnabled();
  const overview = await page.evaluate(async () => {
    const { entryMap } = await import("/js/app_state.js?v=20260723-radar-shared-groups");
    return { ids: [...entryMap.tilesById.keys()], center: entryMap.map.getCenter() };
  });
  expect(overview.ids).toEqual([tile.id]);
  expect(overview.center.lng).toBeCloseTo(51.385, 2);
  expect(hkRequests).toEqual([]);
});

async function installFlatScene(page, { beforeSnapshot, identity = {} } = {}) {
  const tiles = [0, 9].map((i) => {
    const west = i / 100;
    const east = (i + 1) / 100;
    return {
      id: "gba_00" + i + "_000",
      mesh_count: 1,
      bundle_count: 0,
      wgs84_corners: [[west, 0.01], [east, 0.01], [east, 0], [west, 0]],
      local_bounds: [1000 * i, 0, 1000 * (i + 1), 1000],
    };
  });
  const ids = tiles.map((tile) => tile.id);
  const scene = { scene_id: "strip", source_format: "geojson", default_tile_ids: ids };
  const requests = { snapshots: 0, selections: [] };
  await page.route("https://tiles.openfreemap.org/styles/*", async (route) => {
    if (route.request().url().endsWith("/bright")) {
      requests.snapshots += 1;
      await beforeSnapshot?.();
    }
    await route.fulfill({ json: { version: 8, sources: {}, layers: [fixtureStyle.layers[0]] } });
  });
  await page.route("**/api/scene/manifest", (route) => route.fulfill({
    json: { ...identity, scene_id: scene.scene_id, scene, tiles, bundles: [], meshes: [], integrity: {} },
  }));
  await page.route("**/api/scene/coverage", (route) =>
    route.fulfill({ json: { scene_id: scene.scene_id, generation_id: scene.generation_id, tiles } }),
  );
  await page.route("**/api/rt/scene-selection", (route) => {
    const selected = route.request().postDataJSON().tile_ids;
    requests.selections.push(selected);
    return route.fulfill({
      json: { ok: true, status: "ready", generation: 1, selected_tile_ids: selected, active_tile_ids: selected },
    });
  });
  return { requests, scene, ids, tiles };
}

async function enterFlatScene(page) {
  await page.goto("/");
  await page.getByRole("button", { name: "Load Selected Tiles" }).click();
  // Software WebGL can take a while to initialise after a full navigation.
  await expect(page.getByTestId("top-workspace-bar")).toBeVisible({ timeout: 30000 });
}

async function mapLayer(page) {
  return page.evaluate(async () => {
    const { viewerRef } = await import("/js/app_state.js?v=20260723-radar-shared-groups");
    const viewer = viewerRef.current;
    const mesh = viewer.basemap.planes[0]?.mesh;
    return {
      visible: viewer.getBasemapActive(),
      count: viewer.basemap.group.children.length,
      texture: mesh?.material.map.uuid,
      west: mesh?.geometry.attributes.position.getX(0),
    };
  });
}

test("a sparse ten-to-one selection maps the cropped snapshot to tile corners", async ({ page }) => {
  await installFlatScene(page);
  await enterFlatScene(page);
  await expect.poll(() => page.evaluate(async () => {
    const { viewerRef } = await import("/js/app_state.js?v=20260723-radar-shared-groups");
    const mesh = viewerRef.current?.basemap?.planes?.[0]?.mesh;
    if (!mesh) return null;
    const { width, height } = mesh.material.map.image;
    const { position, uv } = mesh.geometry.attributes;
    return {
      aspect: Math.round(10 * width / height) / 10,
      x: Array.from({ length: position.count }, (_, i) => position.getX(i)),
      u: Array.from({ length: uv.count }, (_, i) => Math.round(10 * uv.getX(i))),
      v: Array.from({ length: uv.count }, (_, i) => uv.getY(i)),
    };
  }), { timeout: 30000 }).toEqual({
    aspect: 10,
    x: [0, 1000, 1000, 0, 9000, 10000, 10000, 9000],
    u: [0, 1, 1, 0, 9, 10, 10, 9],
    v: [1, 1, 0, 0, 1, 1, 0, 0],
  });
});

test("projected ground frames the selected area even when the 3D basemap is off", async ({ page }) => {
  const { tiles } = await installFlatScene(page);
  for (const [i, tile] of tiles.entries()) {
    const left = i * 9000;
    tile.local_grid = [
      [[left, 0], [left + 1000, 0]],
      [[left + 2, 1000], [left + 998, 1000]],
    ];
  }
  await page.addInitScript(() => localStorage.setItem("openairtwin.basemap.strip", "off"));
  await enterFlatScene(page);
  const center = await page.evaluate(async () => {
    const { viewerRef } = await import("/js/app_state.js?v=20260723-radar-shared-groups");
    return viewerRef.current.controls.target.toArray();
  });
  expect(center[0]).toBeCloseTo(5000, 5);
  expect(center[1]).toBeCloseTo(500, 5);
  expect(await mapLayer(page)).toMatchObject({ visible: false, count: 0 });
  await page.getByRole("switch", { name: "Basemap" }).press("Space");
  await expect.poll(() => mapLayer(page), { timeout: 30000 }).toMatchObject({ visible: true });
  const positions = await page.evaluate(async () => {
    const { viewerRef } = await import("/js/app_state.js?v=20260723-radar-shared-groups");
    const { position } = viewerRef.current.basemap.planes[0].mesh.geometry.attributes;
    return Array.from({ length: position.count }, (_, i) => position.getX(i));
  });
  expect(positions).toEqual([0, 1000, 2, 998, 9000, 10000, 9002, 9998]);
});

test("Basemap hides only the 3D layer and reuses the texture across modes and screen sizes", async ({ page }) => {
  const { requests } = await installFlatScene(page);
  await enterFlatScene(page);
  const toggle = page.getByRole("switch", { name: "Basemap" });
  const attribution = page.locator(".viewerBasemapAttribution");
  await expect(toggle).toBeChecked();
  await expect(attribution).toBeVisible();
  const initial = await mapLayer(page);
  expect(initial).toMatchObject({ visible: true, count: 1, west: 0 });
  await page.getByText("Basemap", { exact: true }).click();
  await expect(toggle).not.toBeChecked();
  await expect(attribution).toBeHidden();
  await page.getByRole("radio", { name: "Radio Map", exact: true }).click();
  expect(await mapLayer(page)).toEqual({ ...initial, visible: false });

  await page.setViewportSize({ width: 768, height: 700 });
  const compact = page.getByRole("button", { name: "Basemap", exact: true });
  await expect(compact).toBeInViewport({ ratio: 1 });
  await expect(compact).toHaveAttribute("aria-pressed", "false");
  await page.setViewportSize({ width: 375, height: 740 });
  await expect(compact).toBeInViewport({ ratio: 1 });
  await expect(page.getByRole("radio", { name: "Radar", exact: true })).toBeInViewport({ ratio: 1 });
  await compact.click();
  await expect(compact).toHaveAttribute("aria-pressed", "true");
  await expect(attribution).toBeVisible();
  expect(await mapLayer(page)).toEqual(initial);
  expect(requests.snapshots).toBe(1);
  expect(requests.selections).toHaveLength(1);
});

test("a hidden scene remembers the latest tiles and defers its snapshot until enabled", async ({ page }) => {
  const { requests, scene, ids } = await installFlatScene(page);
  await enterFlatScene(page);
  const toggle = page.getByRole("switch", { name: "Basemap" });
  await expect(page.locator(".viewerBasemapAttribution")).toBeVisible();
  await toggle.press("Space");
  await expect(toggle).not.toBeChecked();
  await page.reload();
  await page.getByRole("button", { name: "Load Selected Tiles" }).click();
  await expect(toggle).not.toBeChecked();
  expect(await mapLayer(page)).toMatchObject({ count: 0, visible: false });
  await page.getByRole("button", { name: /^Map \d/ }).click();
  await expect(page.locator("#entryScreen")).toBeVisible();
  const tilePoint = await page.evaluate(async (id) => {
    const { entryMap } = await import("/js/app_state.js?v=20260723-radar-shared-groups");
    const center = entryMap.tilesById.get(id).layer.getBounds().getCenter();
    entryMap.map.setView(center, 14, { animate: false });
    const point = entryMap.map.latLngToContainerPoint(center);
    const bounds = entryMap.map.getContainer().getBoundingClientRect();
    return { x: bounds.x + point.x, y: bounds.y + point.y };
  }, ids[0]);
  await page.mouse.click(tilePoint.x, tilePoint.y);
  await page.getByRole("button", { name: "Apply Tile Selection" }).click();
  await expect(toggle).not.toBeChecked();
  expect(requests.selections.at(-1)).toEqual([ids[1]]);
  expect(requests.snapshots).toBe(1);
  await toggle.press("Space");
  await expect(page.locator(".viewerBasemapAttribution")).toBeVisible();
  expect(await mapLayer(page)).toMatchObject({ count: 1, visible: true, west: 9000 });
  expect(requests.snapshots).toBe(2);
  await toggle.press("Space");
  scene.scene_id = "different-scene";
  await enterFlatScene(page);
  await expect(toggle).toBeChecked();
  await expect(page.locator(".viewerBasemapAttribution")).toBeVisible();
  expect(requests.snapshots).toBe(3);
});

test("a pending snapshot cannot undo a toggle or start a duplicate request", async ({ page }) => {
  let release;
  const paused = new Promise((resolve) => { release = resolve; });
  const { requests } = await installFlatScene(page, { beforeSnapshot: () => paused });
  const toggle = page.getByRole("switch", { name: "Basemap" });
  try {
    await enterFlatScene(page);
    await expect.poll(() => requests.snapshots).toBe(1);
    await toggle.press("Space");
    await toggle.press("Space");
    await toggle.press("Space");
    await expect(toggle).not.toBeChecked();
    await expect(page.getByText("Loading basemap…")).toHaveCount(0);
  } finally {
    release();
  }
  await expect.poll(() => mapLayer(page)).toMatchObject({ visible: false, count: 1 });
  await expect(page.locator(".viewerBasemapAttribution")).toBeHidden();
  await toggle.press("Space");
  await expect(page.locator(".viewerBasemapAttribution")).toBeVisible();
  expect(requests.snapshots).toBe(1);
});

test("a failed basemap retries in place without changing the loaded tiles", async ({ page }) => {
  const { requests, scene } = await installFlatScene(page);
  scene.provider = "globalbuildingatlas";
  const style = "https://tiles.openfreemap.org/styles/bright";
  let release;
  const paused = new Promise((resolve) => { release = resolve; });
  const fail = async (route) => {
    await paused;
    await route.abort();
  };
  await page.route(style, fail);
  const status = page.locator(".oat-basemap-status");
  const attribution = page.locator(".viewerBasemapAttribution");
  try {
    await enterFlatScene(page);
    await expect(status).toHaveText("Loading basemap…");
    await expect(attribution).toBeHidden();
  } finally {
    release();
  }
  await expect(status).toContainText("Basemap unavailable", { timeout: 22000 });
  await expect(page.getByRole("switch", { name: "Basemap" })).toBeChecked();
  await expect(attribution).toBeHidden();
  expect(await mapLayer(page)).toMatchObject({ visible: false, count: 0 });
  const retry = status.getByRole("button", { name: "Retry" });
  await expect(retry).toBeInViewport({ ratio: 1 });
  await page.setViewportSize({ width: 375, height: 740 });
  await expect(retry).toBeInViewport({ ratio: 1 });
  const message = await status.boundingBox();
  const stage = await page.locator(".oat-stage").boundingBox();
  expect(message.y + message.height).toBeLessThanOrEqual(stage.y);
  await page.unroute(style, fail);
  await retry.click();
  await expect(attribution).toBeVisible({ timeout: 22000 });
  await expect(status).toHaveCount(0);
  expect(await mapLayer(page)).toMatchObject({ visible: true, count: 1 });
  expect(requests.snapshots).toBe(1);
  expect(requests.selections).toHaveLength(1);
});

test("shared scene IDs keep independent basemap preferences across library entries", async ({ page }) => {
  test.setTimeout(100000);
  const identity = { scene_key: "local-a" };
  const { scene } = await installFlatScene(page, { identity });
  scene.generation_id = "shared-import";
  const toggle = page.getByRole("switch", { name: "Basemap" });
  await enterFlatScene(page);
  await toggle.press("Space");
  await expect(toggle).not.toBeChecked();
  identity.scene_key = "local-b";
  await enterFlatScene(page);
  await expect(toggle).toBeChecked();
  identity.scene_key = "local-a";
  scene.label = "Renamed";
  await enterFlatScene(page);
  await expect(toggle).not.toBeChecked();
  scene.generation_id = "new-import";
  await enterFlatScene(page);
  await expect(toggle).toBeChecked();
});
