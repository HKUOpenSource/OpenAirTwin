import {expect, test} from "@playwright/test";

async function openExplorer(page) {
  const calls = [];
  const state = {
    version: "local",
    active: "home",
    scenes: [
      {key: "home", label: "Hong Kong", provider: "open3dhk"},
      {key: "paris", label: "Paris · GlobalBuildingAtlas", provider: "globalbuildingatlas", center: [2.35, 48.86], buildings: 1000, tiles: 4},
    ],
    job: null,
  };
  await page.route("https://tiles.openfreemap.org/**", route => route.abort());
  await page.route("**/api/explorer**", route => {
    const request = route.request();
    const action = new URL(request.url()).pathname.split("/").pop();
    if (action === "explorer") return route.fulfill({json: state});
    expect(request.headers()["x-oat-explorer"]).toBe("1");
    calls.push([action, request.postDataJSON()]);
    if (action === "estimate") {
      return route.fulfill({json: {
        token: "estimate", key: "city", ready: false, bounds: [2.34, 48.85, 2.36, 48.87],
        tiles: ["e000_n50_e005_n45"], cached: 1, files: 3, bytes: 1048576,
        unknown: 0, enough: true, free: 8 * 1024 ** 3,
      }});
    }
    if (action === "prepare") {
      state.job = {key: "city", id: "abc", label: "Paris", status: "preparing", progress: 0.2, message: "Reading heights"};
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
  await page.getByRole("button", {name: "Review area"}).click();
  await expect(page.getByText("1.0 MiB to download")).toBeVisible();
  expect(calls).toEqual([["estimate", {
    lat: 48.86, lon: 2.35, radius_m: 1000, label: "Paris", include_odbl: true,
  }]]);
  await page.getByRole("button", {name: "Download and prepare"}).click();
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
  await expect(page.getByRole("button", {name: "Download and prepare"})).toBeVisible();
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
  await expect(dialog.getByRole("button", {name: "Download and prepare"})).toBeInViewport({ratio: 1});
  expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  expect(calls.map(([action]) => action)).toEqual(["estimate"]);
});
