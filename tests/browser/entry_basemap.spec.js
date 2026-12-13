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

test("a sparse ten-to-one selection maps the cropped snapshot to tile corners", async ({ page }) => {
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
  await page.route("https://tiles.openfreemap.org/styles/*", (route) =>
    route.fulfill({ json: { version: 8, sources: {}, layers: [fixtureStyle.layers[0]] } }),
  );
  await page.route("**/api/scene/manifest", (route) => route.fulfill({
    json: { scene_id: scene.scene_id, scene, tiles, bundles: [], meshes: [], integrity: {} },
  }));
  await page.route("**/api/scene/coverage", (route) =>
    route.fulfill({ json: { scene_id: scene.scene_id, tiles } }),
  );
  await page.route("**/api/rt/scene-selection", (route) => route.fulfill({
    json: { ok: true, status: "ready", generation: 1, selected_tile_ids: ids, active_tile_ids: ids },
  }));
  await page.goto("/");
  await page.getByRole("button", { name: "Load Selected Tiles" }).click();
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
