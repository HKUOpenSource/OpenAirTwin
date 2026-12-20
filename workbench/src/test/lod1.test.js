import { expect, test } from "vitest";
import {
  cityBlocks,
  cityFrame,
  AtlasContext,
} from "/js/viewer/atlas_context.js";
import * as THREE from "/lib/three.module.js";
import { atlasSun, isAtlasScene } from "/js/viewer/lod1.js";
import {
  createEntryBasemapStyle,
  createGroundBasemapStyle,
} from "../runtime/entry-basemap.style.ts";

test("only Atlas provenance enables block rendering, including older imports", () => {
  const legacy = {
    source_format: "geojson",
    gba: { dataset: "GlobalBuildingAtlas" },
  };
  expect(isAtlasScene({ provider: "globalbuildingatlas" })).toBe(true);
  expect(isAtlasScene(legacy)).toBe(true);
  expect(isAtlasScene({ ...legacy, provider: "open3dhk" })).toBe(false);
  expect(isAtlasScene({ source_format: "geojson", provider: "geojson" })).toBe(
    false,
  );
  expect(isAtlasScene()).toBe(false);
});

test("3D keeps roads, parks and water while 2D still has labels and footprints", () => {
  const style = {
    version: 8,
    sources: { streets: { type: "vector", attribution: "Example" } },
    layers: [
      { id: "base", type: "background" },
      { id: "blocks", type: "fill", "source-layer": "building" },
      { id: "building-outline", type: "line" },
      { id: "tower", type: "fill-extrusion" },
      { id: "label", type: "symbol", layout: { "text-field": "Name" } },
      {
        id: "lake",
        type: "fill",
        "source-layer": "water",
        paint: { "fill-pattern": "ripples" },
      },
      { id: "park", type: "fill" },
      {
        id: "street",
        type: "line",
        "source-layer": "transportation",
        paint: { "line-width": 2, "line-pattern": "road" },
      },
    ],
  };
  const before = JSON.stringify(style);
  const ground = createGroundBasemapStyle(style);
  expect(ground.layers.map((layer) => layer.id)).toEqual([
    "base",
    "lake",
    "park",
    "street",
  ]);
  const [, water, park, road] = ground.layers;
  expect(water.paint["fill-color"]).not.toBe(park.paint["fill-color"]);
  expect(water.paint).not.toHaveProperty("fill-pattern");
  expect(road.paint).toMatchObject({
    "line-width": 2,
    "line-color": expect.any(String),
  });
  expect(road.paint).not.toHaveProperty("line-pattern");
  expect(ground.sources).toEqual(style.sources);
  expect(
    createEntryBasemapStyle(style).layers.map((layer) => layer.id),
  ).toEqual(style.layers.map((layer) => layer.id));
  expect(JSON.stringify(style)).toBe(before);
});

test("Atlas solar presets follow local east, north, up in both hemispheres", () => {
  for (const latitude of [-85, -35, 0, 35, 85]) {
    const am = atlasSun(latitude, "morning");
    const noon = atlasSun(latitude, "noon");
    const pm = atlasSun(latitude, "afternoon");
    expect(am.x).toBeGreaterThan(0);
    expect(pm.x).toBeLessThan(0);
    expect(noon.x).toBeCloseTo(0);
    expect(pm.z).toBeGreaterThan(0.28);
    expect(noon.z).toBeGreaterThan(pm.z);
    expect(pm.length()).toBeCloseTo(1);
    if (latitude) expect(pm.y * latitude).toBeLessThan(0);
  }
});

test("Atlas background respects offset, sparse cuts, duplicate features and disposal", async () => {
  const tasks = [{ local: [0, 0, 500, 500] }, { local: [1000, 0, 1500, 500] }];
  const bounds = { west: 10, east: 10.015, south: 30, north: 30.005 };
  expect(cityFrame(Array(33).fill(tasks[0]), bounds)).toBeNull();
  expect(cityFrame(tasks, { ...bounds, east: 180 })).toBeNull();
  const frame = cityFrame(tasks, bounds);
  const feature = (x) => ({
    properties: { render_height: 22 },
    geometry: {
      type: "Polygon",
      coordinates: [
        [
          [x, 30.002],
          [x + 0.0002, 30.002],
          [x + 0.0002, 30.0022],
          [x, 30.0022],
          [x, 30.002],
        ],
      ],
    },
  });
  const blocks = await cityBlocks(
    [10.001, 10.011, 10.007, 10.007, 10.00495, 11].map(feature),
    frame,
    () => false,
  );
  expect(blocks).toHaveLength(1);
  expect(blocks[0][0]).toBeCloseTo(710);
  expect(blocks[0][1]).toBeCloseTo(210);
  expect(blocks[0][4]).toBe(22);
  const scene = new THREE.Scene();
  const city = new AtlasContext(scene);
  city.populate(frame, document.createElement("canvas"), blocks);
  expect(city.blocks.count).toBe(1);
  expect(city.uniforms.cutCount.value).toBe(2);
  expect(city.uniforms.center.value.toArray()).toEqual([750, 250]);
  let released = 0;
  for (const resource of [
    city.ground.material.map,
    city.blocks,
    city.ground.geometry,
  ]) {
    resource.addEventListener("dispose", () => released++);
  }
  city.dispose();
  expect(released).toBe(3);
  expect(scene.children).toHaveLength(0);
});
