import { expect, test } from "vitest";
import * as THREE from "/lib/three.module.js";
import {
  addFacadeTints,
  isHongKongScene,
  sunDirection,
} from "/js/viewer/open3dhk.js";

test("only native Hong Kong scenes use the harbour and facade shaders", () => {
  const tiles = [{ id: "11_SW_7A" }, { id: "1_SE_19D" }];
  expect(isHongKongScene({}, tiles)).toBe(true);
  expect(isHongKongScene({ provider: "open3dhk" })).toBe(true);
  expect(isHongKongScene({}, [])).toBe(false);
  expect(isHongKongScene({}, [{ id: "demo" }])).toBe(false);
  expect(isHongKongScene({ source_format: "geojson" }, tiles)).toBe(false);
  expect(isHongKongScene({ provider: "globalbuildingatlas" }, tiles)).toBe(
    false,
  );
  expect(
    isHongKongScene({ gba: { dataset: "GlobalBuildingAtlas" } }, tiles),
  ).toBe(false);
});

test("old or incomplete facade metadata leaves the geometry unpainted", () => {
  const geometry = new THREE.PlaneGeometry();
  for (const ranges of [
    undefined,
    [[3, 53]],
    [
      [2, 0],
      [4, 256],
    ],
    [
      [3, 1],
      [2, 5],
      [4, 10],
    ],
  ]) {
    geometry.userData.oatFacadeRanges = ranges;
    addFacadeTints(geometry);
    expect(geometry.hasAttribute("oatTone")).toBe(false);
  }
});

test("Hong Kong summer daylight follows the local east, north, up axes", () => {
  const am = sunDirection("morning");
  const pm = sunDirection("afternoon");
  expect(am.x).toBeGreaterThan(0.7);
  expect(pm.x).toBeLessThan(-0.7);
  expect(am.z).toBeGreaterThan(0.5);
  expect(pm.z).toBeGreaterThan(0.5);
  expect(sunDirection("noon").z).toBeGreaterThan(0.99);
  expect(pm.length()).toBeCloseTo(1);
});

test("clay gradients follow each building's own base and preserve source vertices", () => {
  const geometry = new THREE.BufferGeometry();
  const position = new THREE.Float32BufferAttribute(
    [0, 0, -5, 0, 0, 95, 1, 0, 120, 1, 0, 160],
    3,
  );
  geometry.setAttribute("position", position);
  geometry.userData.oatFacadeRanges = [
    [2, 50],
    [4, 200],
  ];
  const original = position.array.slice();
  addFacadeTints(geometry);
  expect(geometry.attributes.oatElevation.normalized).toBe(true);
  expect([...geometry.attributes.oatElevation.array]).toEqual([0, 255, 0, 255]);
  expect([...geometry.attributes.oatTone.array]).toEqual([50, 50, 200, 200]);
  expect(position.array).toEqual(original);
});
