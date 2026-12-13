import {expect, test} from "@playwright/test";

async function openExplorer(page) {
  const calls = [];
  const state = {
    version: "local",
    active: "home",
    scenes: [{key: "home", label: "Hong Kong", provider: "open3dhk"}],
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
  await expect(page.getByText(/20% · Reading heights/)).toBeVisible();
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
  await page.getByRole("button", {name: "Rectangle", exact: true}).click();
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
  await page.getByLabel("Scene name", {exact: true}).fill("Edited");
  await expect(page.getByRole("button", {name: "Review area"})).toBeVisible();
  expect(calls).toHaveLength(1);
});
