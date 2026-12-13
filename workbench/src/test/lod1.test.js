import { expect, test } from "vitest";
import { isAtlasScene } from "/js/viewer/lod1.js";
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
