import { expect, test } from "@playwright/test";

// Opt in on a dedicated local server with the four sample tiles installed.
// Each pair gets a cold RT selection then a ready selection, both with a
// fresh browser cache. Never clear a user's running workbench selection.
test.skip(process.env.OAT_HK_BENCH !== "1", "requires local Hong Kong sample");
test.use({ launchOptions: { args: ["--use-angle=metal"] } });

test("Hong Kong sample load timings", async ({ browser, request, baseURL }) => {
  test.setTimeout(360000);
  expect(process.env.OAT_REUSE_TEST_SERVER).not.toBe("1");
  const tiles = ["11_SW_7A", "11_SW_7B", "11_SW_7C", "11_SW_7D"];
  for (let run = 0; run < 8; run++) {
    if (run % 2 === 0) {
      const reset = await request.post("/api/rt/scene-selection", {
        data: { tile_ids: [] },
      });
      expect(reset.ok()).toBe(true);
    }
    const page = await browser.newPage({
      baseURL,
      viewport: { width: 1440, height: 900 },
    });
    try {
      await page.goto("/");
      await expect(page.locator("#entryScreen")).toBeVisible();
      await expect(page.locator("#loadingScreen")).toBeHidden({
        timeout: 30000,
      });
      const points = await page.evaluate(async (ids) => {
        const { entryMap, state } =
          await import("/js/app_state.js?v=20260723-radar-shared-groups");
        const map = entryMap.map;
        if (
          !ids.every((id) =>
            state.manifest.tiles.some((tile) => tile.id === id),
          )
        )
          throw new Error("Missing sample tiles");
        const centers = ids.map((id) =>
          entryMap.tilesById.get(id).layer.getBounds().getCenter(),
        );
        map.setView(centers[0], 14, { animate: false });
        const bounds = map.getContainer().getBoundingClientRect();
        return centers.map((center) => {
          const p = map.latLngToContainerPoint(center);
          return { x: bounds.x + p.x, y: bounds.y + p.y };
        });
      }, tiles);
      for (const { x, y } of points) await page.mouse.click(x, y);
      await expect(page.getByText("4 selected", { exact: true })).toBeVisible();
      const metrics = await page.evaluate(async () => {
        const { viewerRef, state } =
          await import("/js/app_state.js?v=20260723-radar-shared-groups");
        performance.setResourceTimingBufferSize(1000);
        const button = [...document.querySelectorAll("button")].find((b) =>
          b.textContent.includes("Load Selected Tiles"),
        );
        const start = performance.now();
        button.click();
        let first, base, all, preview, visible;
        const frame = () =>
          new Promise((resolve) => requestAnimationFrame(resolve));
        for (;;) {
          await frame();
          const ms = Math.round(performance.now() - start);
          if (ms > 90000)
            throw new Error(
              "Loading stalled: " + document.body.innerText.slice(-300),
            );
          const entries = viewerRef.current.modelEntries;
          if (!entries?.size) continue;
          first ??= ms;
          const primary = [...entries.values()].filter((e) =>
            ["BUILDING", "TERRAIN_TB"].includes(e.bundle.category),
          );
          if (primary.length === 8) base ??= ms;
          if (entries.size === 28) all ??= ms;
          if (
            document
              .getElementById("entryScreen")
              .getAttribute("aria-hidden") === "true"
          )
            preview ??= ms;
          if (
            state.sceneVisible &&
            document
              .getElementById("loadingScreen")
              .getAttribute("aria-hidden") === "true"
          ) {
            visible = ms;
            break;
          }
        }
        const viewer = viewerRef.current;
        const arrays = [...viewer.modelEntries.values()].flatMap(
          ({ object: { geometry } }) =>
            [geometry.index, ...Object.values(geometry.attributes)].map(
              (a) => a.array.byteLength,
            ),
        );
        const resources = performance
          .getEntriesByType("resource")
          .filter((r) => r.name.includes("/api/scene/bundle/"));
        const mb = (n) => +(n / 1048576).toFixed(2);
        const gl = viewer.renderer.getContext();
        const ext = gl.getExtension("WEBGL_debug_renderer_info");
        return {
          first,
          base,
          all,
          preview,
          visible,
          files: resources.length,
          lastResponse: Math.round(
            Math.max(...resources.map((r) => r.responseEnd)) - start,
          ),
          gzip: mb(resources.reduce((s, r) => s + r.encodedBodySize, 0)),
          raw: mb(resources.reduce((s, r) => s + r.decodedBodySize, 0)),
          arrays: mb(arrays.reduce((s, v) => s + v, 0)),
          gpu: ext && gl.getParameter(ext.UNMASKED_RENDERER_WEBGL),
        };
      });
      console.log("HK_LOAD", JSON.stringify({ run, ...metrics }));
      expect(metrics.files).toBe(28);
      expect(metrics.all).toBeGreaterThan(0);
      expect(metrics.preview).toBeLessThanOrEqual(metrics.visible);
    } finally {
      await page.close();
    }
  }
});
