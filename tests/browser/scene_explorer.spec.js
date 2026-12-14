import {expect, test} from "@playwright/test";

async function openExplorer(page, {offline = false, reuse = false, jobError} = {}) {
  const calls = [];
  const state = {
    version: "local",
    active: "home",
    scenes: [
      {key: "home", label: "Hong Kong", provider: "open3dhk"},
      {key: "paris", label: "Paris · GlobalBuildingAtlas", provider: "globalbuildingatlas", center: [2.35, 48.86], buildings: 1000, repaired: 5, skipped: 2,
        lod1_quality: {
          version: 3, layered_groups: 12, layered_buildings: 28, checked_meshes: 4,
          hidden_roof_m2: 97.48, retained_reasons: {small_seam: 11, tile_membership: 4},
          covered_solids: 3, aligned_pairs: 2, snapped_corners: 1,
          resolved_overlaps: 7, overlap_area_m2: 42.56,
          refined: true, adjusted: 42, squared: 32, vertices_removed: 17, merged: 1, duplicates: 0,
          max_shift_m: 0.082, max_area_fraction: 0.0031, overlaps: 15, contained: 3,
          shared_walls: 10, solids: 1001, courtyards: 3, low: 0, clamped: 3, fallback: 1, thin_roofs: 100,
        }, tiles: 4, generation: "v1", can_rename: true, bounds: [2.34, 48.85, 2.36, 48.87], source_tiles: ["e000_n50_e005_n45"], odbl: true, removal: "delete", size_bytes: 1048576},
      {key: "import", label: "Futian", provider: "globalbuildingatlas", buildings: 28521, tiles: 36, generation: "v2", can_rename: true, removal: "hide", size_bytes: 100000000},
    ],
    job: null,
    removed: [],
  };
  const removed = new Map();
  const storage = {
    disk_bytes: 100 * 1024 ** 3, free_bytes: 30 * 1024 ** 3, cache_bytes: 2 * 1024 ** 3,
    scenes_bytes: 104857600, pending_bytes: 0, unused_bytes: 256 * 1024 ** 2,
    unused_files: 3, partial_bytes: 8 * 1024 ** 2, revision: "r1", version: "local", blocked: false,
  };
  await page.route("https://tiles.openfreemap.org/**", route => route.abort());
  await page.route("**/api/explorer**", route => {
    const request = route.request();
    const action = new URL(request.url()).pathname.split("/").pop();
    if (action === "explorer") return route.fulfill({json: state});
    if (action === "storage") return route.fulfill({json: storage});
    expect(request.headers()["x-oat-explorer"]).toBe("1");
    calls.push([action, request.postDataJSON()]);
    if (action === "clear-cache") {
      storage.cleared_bytes = storage.unused_bytes;
      storage.cache_bytes -= storage.unused_bytes;
      storage.unused_bytes = storage.unused_files = 0;
      return route.fulfill({json: storage});
    }
    if (action === "rename") {
      const {key, label} = request.postDataJSON();
      state.scenes.find(item => item.key === key).label = label;
      return route.fulfill({json: {...state, token: null}});
    }
    if (action === "delete" || action === "hide") {
      const {key} = request.postDataJSON();
      const scene = state.scenes.find(item => item.key === key);
      const token = "receipt-" + key;
      state.scenes = state.scenes.filter(item => item.key !== key);
      removed.set(token, scene);
      state.removed.push({token, key, label: scene.label, remaining_ms: action === "hide" ? null : 30000});
      return route.fulfill({json: {...state, token}});
    }
    if (action === "restore") {
      const {token} = request.postDataJSON();
      state.scenes.push(removed.get(token));
      state.removed = state.removed.filter(item => item.token !== token);
      return route.fulfill({json: {...state, token: null}});
    }
    if (action === "estimate") {
      const {access, refine} = request.postDataJSON();
      if (offline && access === "on_demand") {
        return route.fulfill({status: 400, json: {error: "On-demand ranges are unavailable. Try later or choose Full download."}});
      }
      return route.fulfill({json: {
        access, refine, index_bytes: access === "on_demand" && !reuse ? 262144 : 0,
        token: "estimate", key: "city", ready: false, bounds: [2.34, 48.85, 2.36, 48.87],
        tiles: ["e000_n50_e005_n45"], bytes: reuse ? 0 : 1048576,
        ...(access === "on_demand" ? {cached: reuse ? 1 : 0, files: 1} : {cached: 1, files: 3}),
        unknown: 0, enough: true, free: 8 * 1024 ** 3,
      }});
    }
    if (action === "prepare") {
      state.job = {key: "city", id: "abc", label: "Paris", status: "preparing", progress: 0.2, message: "Reading heights"};
      if (jobError) state.job = {...state.job, status: "failed", message: jobError};
    }
    if (action === "cancel") {
      state.job = {...state.job, status: "cancelled", message: "Preparation cancelled"};
    }
    return route.fulfill({json: state.job});
  });
  await page.goto("/");
  await expect(page.locator("#loadingScreen")).toBeHidden();
  await page.getByRole("button", {name: "Explore world"}).click();
  await expect(page.getByRole("dialog", {name: "Global Scene Explorer"})).toBeVisible();
  return calls;
}

test("global search, explicit review, resume and cancellation preserve the HK map", async ({page}) => {
  await page.route("https://nominatim.openstreetmap.org/**", route => {
    const params = new URL(route.request().url()).searchParams;
    expect(params.get("q")).toBe("Paris");
    expect(params.has("bounded") || params.has("countrycodes")).toBe(false);
    return route.fulfill({json: [{display_name: "Paris, France", lat: "48.86", lon: "2.35"}]});
  });
  const calls = await openExplorer(page);
  await page.getByPlaceholder("City, address or lat, lon").fill("Paris");
  await page.getByRole("button", {name: "Find worldwide"}).click();
  await expect(page.getByLabel("Latitude", {exact: true})).toHaveValue("48.860000");
  expect(calls).toEqual([]);
  await expect(page.getByRole("radio", {name: "On demand"})).toBeChecked();
  await expect(page.getByText("Include ODbL footprints")).toHaveCount(0);
  await page.getByRole("button", {name: "Review area"}).click();
  await expect(page.getByText("1.0 MiB to download")).toBeVisible();
  expect(calls).toEqual([["estimate", {
    lat: 48.86, lon: 2.35, radius_m: 1000, label: "Paris", access: "on_demand", refine: true,
  }]]);
  await expect(page.getByText("256.0 KiB")).toBeVisible();
  await expect(page.getByRole("link", {name: /Taylor Geospatial/})).toBeVisible();
  await page.getByRole("button", {name: "Prepare scene"}).click();
  await expect(page.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "20");
  await expect(page.getByText("Reading heights")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("button", {name: /World · 20%/}).click();
  await page.getByRole("button", {name: "Cancel preparation"}).click();
  await expect(page.getByText("Preparation cancelled")).toBeVisible();
  expect(calls.slice(1)).toEqual([["prepare", {token: "estimate"}], ["cancel", {id: "abc"}]]);
  await page.getByRole("button", {name: "Close explorer"}).click();
  await expect(page.getByTestId("entry-sidebar")).toBeVisible();
});

test("an unavailable range needs a manual switch, a new review and confirmation", async ({page}) => {
  const calls = await openExplorer(page, {offline: true});
  await page.getByLabel("Latitude", {exact: true}).fill("48.86");
  await page.getByLabel("Longitude", {exact: true}).fill("2.35");
  const review = page.getByRole("button", {name: "Review area"});
  await review.click();
  await expect(page.getByText("On-demand ranges are unavailable. Try later or choose Full download.")).toBeVisible();
  await page.getByRole("radio", {name: "Full download"}).click();
  await page.getByText("Include ODbL footprints").click();
  await page.getByText("Refine footprints").click();
  expect(calls).toHaveLength(1);
  await review.click();
  await expect(page.getByText("1 of 3")).toBeVisible();
  await expect(page.getByText("Original", {exact:true})).toBeVisible();
  await expect(page.getByRole("link", {name: /ODbL/})).toHaveCount(0);
  expect(calls[1]).toEqual(["estimate", {
    lat: 48.86, lon: 2.35, radius_m: 1000, label: "", access: "full", include_odbl: false, refine: false,
  }]);
  await page.getByRole("button", {name: "Download and prepare"}).click();
  await expect(page.getByRole("progressbar")).toBeVisible();
  expect(calls.slice(2)).toEqual([["prepare", {token: "estimate"}]]);
});

test("local refinement skips index downloads and still asks for confirmation", async ({page}) => {
  const calls = await openExplorer(page, {reuse: true});
  await page.getByLabel("Latitude", {exact: true}).fill("48.86");
  await page.getByLabel("Longitude", {exact: true}).fill("2.35");
  await page.getByRole("button", {name: "Review area"}).click();
  await expect(page.getByText("Refined", {exact:true})).toBeVisible();
  await expect(page.getByText("No download needed")).toBeVisible();
  await expect(page.getByText("Index received")).toHaveCount(0);
  await expect(page.getByRole("button", {name: "Prepare from cache"})).toBeVisible();
  expect(calls.map(([action]) => action)).toEqual(["estimate"]);
});

test("rectangle uses ordered WGS84 corners and edits invalidate an estimate", async ({page}) => {
  const calls = await openExplorer(page);
  await page.getByPlaceholder("City, address or lat, lon").fill("48.86, 2.35");
  await page.getByRole("button", {name: "Find worldwide"}).click();
  await page.getByRole("radio", {name: "Rectangle", exact: true}).click();
  const map = page.getByTestId("world-map");
  await map.click({position: {x: 620, y: 450}});
  await expect(page.getByRole("button", {name: "Review area"})).toBeDisabled();
  await map.click({position: {x: 460, y: 350}});
  await page.getByRole("button", {name: "Review area"}).click();
  await expect(page.getByRole("button", {name: "Prepare scene"})).toBeVisible();
  const [west, south, east, north] = calls[0][1].bbox;
  expect(west).toBeLessThan(2.35);
  expect(east).toBeGreaterThan(2.35);
  expect(south).toBeLessThan(48.86);
  expect(north).toBeGreaterThan(48.86);
  await page.getByRole("button", {name: "Edit area"}).click();
  await page.getByLabel("Scene name", {exact: true}).fill("Edited");
  await expect(page.getByRole("button", {name: "Review area"})).toBeVisible();
  expect(calls).toHaveLength(1);
});

test("compact explorer keeps scene selection separate and actions visible on narrow screens", async ({page}) => {
  await page.setViewportSize({width: 375, height: 740});
  const calls = await openExplorer(page);
  const dialog = page.getByRole("dialog", {name: "Global Scene Explorer"});
  const review = dialog.getByRole("button", {name: "Review area"});
  await expect(review).toBeInViewport({ratio: 1});
  await expect(dialog.getByRole("link", {name: "GlobalBuildingAtlas"})).toHaveCount(0);
  await dialog.getByRole("tab", {name: "My scenes"}).click();
  await expect(dialog.getByText("Active", {exact: true})).toBeVisible();
  await expect(review).toHaveCount(0);
  await dialog.getByText("Paris", {exact: true}).click();
  await expect(dialog.getByRole("button", {name: "Switch scene"})).toBeInViewport({ratio: 1});
  await dialog.getByRole("button", {name: "Back"}).click();
  await dialog.getByRole("tab", {name: "New area"}).click();
  await dialog.getByLabel("Latitude", {exact: true}).fill("48.86");
  await dialog.getByLabel("Longitude", {exact: true}).fill("2.35");
  await review.click();
  await expect(dialog.getByRole("link", {name: "GlobalBuildingAtlas"})).toBeVisible();
  await expect(dialog.getByRole("button", {name: "Prepare scene"})).toBeInViewport({ratio: 1});
  expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  expect(calls.map(([action]) => action)).toEqual(["estimate"]);
});

test("deletion requires confirmation and supports undo without switching scenes", async ({page}) => {
  const calls = await openExplorer(page);
  await page.getByRole("tab", {name: "My scenes"}).click();
  await expect(page.getByRole("button", {name: "Manage Hong Kong"})).toHaveCount(0);
  await expect(page.getByText("1.0 MiB", {exact: true})).toBeVisible();
  const manage = page.getByRole("button", {name: "Manage Paris"});
  await manage.click();
  await page.getByText("Delete scene", {exact: true}).click();
  await expect(page.getByRole("button", {name: "Cancel", exact: true})).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(manage).toBeVisible();
  expect(calls).toEqual([]);
  await manage.click();
  await page.getByText("Delete scene", {exact: true}).click();
  await page.getByRole("button", {name: "Delete", exact: true}).click();
  await expect(manage).toHaveCount(0);
  await page.getByRole("button", {name: "Undo"}).click();
  await expect(manage).toBeVisible();
  expect(calls).toEqual([
    ["delete", {key: "paris", generation: "v1", version: "local"}],
    ["restore", {token: "receipt-paris", version: "local"}],
  ]);
});

test("on mobile an imported scene can be removed and shown again", async ({page}) => {
  await page.setViewportSize({width: 375, height: 740});
  const calls = await openExplorer(page);
  const saved = page.getByRole("tab", {name: "My scenes"});
  await saved.click();
  const manage = page.getByRole("button", {name: "Manage Futian"});
  await manage.click();
  await page.getByText("Remove from library").click();
  await expect(page.getByText(/files stay on disk/)).toBeVisible();
  await page.getByRole("button", {name: "Remove", exact: true}).click();
  await expect(manage).toHaveCount(0);
  await page.getByRole("button", {name: "Close explorer"}).click();
  await page.getByRole("button", {name: "Explore world"}).click();
  await saved.click();
  await page.getByRole("button", {name: "Removed imports (1)"}).click();
  const show = page.getByRole("button", {name: "Show", exact: true});
  await expect(show).toBeInViewport();
  await show.click();
  await expect(manage).toBeVisible();
  expect(calls).toEqual([
    ["hide", {key: "import", generation: "v2", version: "local"}],
    ["restore", {token: "receipt-import", version: "local"}],
  ]);
});

test("a server conflict keeps the scene and shows the reason", async ({page}) => {
  await openExplorer(page);
  await page.route("**/api/explorer/delete", route => route.fulfill({
    status: 409, json: {error: "Scene in use or unavailable. Try again later."},
  }));
  await page.getByRole("tab", {name: "My scenes"}).click();
  const manage = page.getByRole("button", {name: "Manage Paris"});
  await manage.click();
  await page.getByText("Delete scene", {exact: true}).click();
  await page.getByRole("button", {name: "Delete", exact: true}).click();
  await expect(page.getByText("Scene in use or unavailable. Try again later.")).toBeVisible();
  await expect(manage).toBeEnabled();
  await expect(page.getByRole("button", {name: "Undo"})).toHaveCount(0);
});

test("library search, sorting, details and rename preserve the active scene", async ({page}) => {
  const calls = await openExplorer(page);
  await page.getByRole("tab", {name: "My scenes"}).click();
  const filter = page.getByPlaceholder("Search scenes");
  await filter.fill("unknown");
  await expect(page.getByText("No matching scenes")).toBeVisible();
  await page.getByRole("button", {name:"Clear search", exact:true}).click();
  await page.getByRole("button", {name:/Sort scenes/}).click();
  await page.getByText("Largest first", {exact:true}).click();
  await expect(page.getByRole("button", {name:/^Manage /}).first()).toHaveAccessibleName("Manage Futian");
  await filter.fill("E000_N50");
  await expect(page.getByRole("button",{name:"Manage Futian"})).toHaveCount(0);
  await page.getByRole("button", {name:"Manage Paris"}).click();
  await page.getByText("Scene details", {exact:true}).click();
  await expect(page.getByText("Repaired footprints")).toBeVisible();
  await expect(page.getByText("Remaining overlaps")).toBeVisible();
  await expect(page.getByText("Resolved overlaps")).toBeVisible();
  await expect(page.getByText("42.56 m²")).toBeVisible();
  await expect(page.getByText("Layered groups")).toBeVisible();
  await expect(page.getByText("Small seams")).toBeHidden();
  await page.getByText("Why overlaps remain").click();
  await expect(page.getByText("Small seams")).toBeVisible();
  await expect(page.getByText("Different tile sets")).toBeVisible();
  await page.getByText("Why overlaps remain").click();
  await expect(page.getByText("Covered solids removed")).toBeHidden();
  await expect(page.getByText("Max. boundary shift")).toBeHidden();
  await page.getByText("View metrics").click();
  await expect(page.getByText("Covered solids removed")).toBeVisible();
  await expect(page.getByText("97.48 m²")).toBeVisible();
  await expect(page.getByText("4 passed", {exact: true})).toBeVisible();
  await expect(page.getByText("Walls aligned")).toBeVisible();
  await expect(page.getByText("Corners snapped")).toBeVisible();
  await expect(page.getByText("8.2 cm")).toBeVisible();
  await expect(page.getByText("0.31%")).toBeVisible();
  await expect(page.getByText("Skipped footprints")).toBeVisible();
  await expect(page.getByText("48.86000, 2.35000")).toBeVisible();
  await expect(page.getByText("48.85000, 2.34000")).toBeVisible();
  await expect(page.getByText("e000_n50_e005_n45")).toBeVisible();
  await page.getByRole("button", {name:"Rename",exact:true}).click();
  const input = page.getByLabel("Scene name", {exact:true});
  await input.fill("   ");
  const save = page.getByRole("button", {name:"Save",exact:true});
  await expect(save).toBeDisabled();
  await input.fill("a".repeat(81));
  await expect(save).toBeDisabled();
  await input.fill(" Paris nord ");
  await save.click();
  await expect(page.getByRole("button", {name:"Manage Paris nord"})).toBeVisible();
  await expect(page.getByText("Active", {exact:true})).toBeVisible();
  await filter.fill("NORD");
  await expect(page.getByText("Paris nord", {exact:true})).toBeVisible();
  expect(calls).toEqual([["rename", {
    key:"paris", generation:"v1", previous:"Paris · GlobalBuildingAtlas", label:"Paris nord", version:"local",
  }]]);
});

test("storage previews cache cleanup and requires explicit confirmation on mobile", async ({page}) => {
  await page.setViewportSize({width: 375, height: 740});
  const calls = await openExplorer(page);
  await page.getByRole("tab", {name:"My scenes"}).click();
  await page.getByRole("button", {name:"Storage",exact:true}).click();
  await expect(page.getByText("256.0 MiB", {exact:true})).toBeVisible();
  await expect(page.getByText("Includes 8.0 MiB of unfinished downloads.")).toBeVisible();
  const clear = page.getByRole("button", {name:"Clear unused cache"});
  await clear.click();
  const cancel = page.getByRole("button", {name:"Cancel",exact:true});
  await expect(cancel).toBeFocused();
  await cancel.click();
  expect(calls).toEqual([]);
  await clear.click();
  await page.getByRole("button", {name:"Clear cache",exact:true}).click();
  await expect(page.getByText("256.0 MiB cleared")).toBeVisible();
  await expect(clear).toHaveCount(0);
  await page.getByRole("button", {name:"Back to scenes"}).click();
  await expect(page.getByRole("button", {name:"Manage Paris"})).toBeVisible();
  expect(calls).toEqual([["clear-cache", {version:"local",revision:"r1"}]]);
});

test("an on-demand disk error preserves the cause and never starts a full download", async ({page}) => {
  const jobError = "Not enough disk space. Free up space and retry.";
  const calls = await openExplorer(page, {jobError});
  await page.getByLabel("Latitude", {exact: true}).fill("48.86");
  await page.getByLabel("Longitude", {exact: true}).fill("2.35");
  await page.getByRole("button", {name: "Review area"}).click();
  await page.getByRole("button", {name: "Prepare scene"}).click();
  await expect(page.getByRole("alert").filter({hasText: jobError})).toBeVisible();
  await page.getByRole("tab", {name: "New area"}).click();
  await expect(page.getByRole("radio", {name: "On demand"})).toBeChecked();
  expect(calls.map(([action]) => action)).toEqual(["estimate", "prepare"]);
});
