import { afterEach, expect, test, vi } from "vitest";
import * as THREE from "/lib/three.module.js";
import { buildGrid } from "/js/viewer/workers/open3dhk_grid.js";
import { detailLevel, HongKongLod } from "/js/viewer/open3dhk_lod.js";

afterEach(() => vi.unstubAllGlobals());

test("detail is stable across small zoom changes and responds to performance modes", () => {
  expect([0.1, 0.5, 1, 2].map((s) => detailLevel(s, null, "auto"))).toEqual([
    0, 1, 2, 3,
  ]);
  expect(detailLevel(0.36, 0, "auto")).toBe(0);
  expect(detailLevel(0.34, 1, "auto")).toBe(1);
  expect(detailLevel(5, 3, "quality")).toBe(0);
  expect(detailLevel(1.1, 0, "fast")).toBe(3);
  expect(detailLevel(0.05, 3, "fast")).toBe(0);
});

test("partitions preserve original runs, long triangle bounds and cross-cell edges", () => {
  const positions = new Float32Array([
    120, 5, 1, 120.1, 5, 1, 50, 50, 1, 180, 20, 1, 10, 10, 1,
  ]);
  const indices = new Uint16Array([0, 1, 2, 1, 0, 3, 2, 4, 0]);
  const original = indices.slice();
  const { cells, levels } = buildGrid({ positions, indices });
  expect(indices).toEqual(original);
  expect(cells).toHaveLength(2);
  expect([...cells[0].runs]).toEqual([0, 3, 6, 9]);
  expect(cells[1].min[0]).toBe(120);
  expect(cells[1].max[0]).toBe(180);
  for (const level of levels) {
    expect(level).toEqual(new Uint16Array([0, 1, 2, 2, 4, 0, 1, 0, 3]));
  }
  expect(buildGrid({ positions, indices, smooth: true }).levels).toHaveLength(
    0,
  );
});

test("simplification removes collapsed faces without welding adjacent buildings", () => {
  const positions = new Float32Array([
    20, 20, 1, 20.1, 20, 1, 40, 40, 1, 20, 20, 1, 20, 40, 1, 40, 40, 1,
  ]);
  const indices = new Uint32Array([0, 1, 2, 3, 4, 5]);
  const ranges = [
    [3, 2],
    [6, 3],
  ];
  const { levels } = buildGrid({
    positions,
    indices,
    ranges,
    category: "BUILDING",
  });
  for (const level of levels) expect([...level]).toEqual([3, 4, 5]);
});

function fixture() {
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute(
    "position",
    new THREE.Float32BufferAttribute(
      [-5, -5, 0, 5, -5, 0, 0, 5, 0, 395, -5, 0, 405, -5, 0, 400, 5, 0],
      3,
    ),
  );
  geometry.setIndex([0, 1, 2, 3, 4, 5]);
  const object = new THREE.Mesh(geometry, new THREE.MeshBasicMaterial());
  return { object, faceCount: 10000, bundle: { category: "GENERIC" } };
}
class WorkerStub {
  terminate = vi.fn();
  postMessage(data) {
    this.result = buildGrid(data);
  }
  finish() {
    this.onmessage({ data: this.result });
  }
}

test("only visible cells render, picking stays exact, and materials and buffers follow the bundle", () => {
  vi.stubGlobal("Worker", WorkerStub);
  const lod = new HongKongLod();
  const entry = fixture();
  const { object } = entry;
  const original = object.geometry.index;
  const camera = new THREE.PerspectiveCamera(55, 1, 0.1, 5000);
  const update = (z, mode = "auto") => {
    camera.position.z = z;
    camera.updateMatrixWorld();
    lod.update(camera, 900, mode);
  };
  lod.add(entry);
  lod.worker.finish();
  update(100);
  expect(lod.stats.culled).toBe(1);
  expect(lod.stats.levels).toEqual([1, 0, 0, 0]);
  const full = object.children.find((mesh) => mesh.visible);
  expect([...full.geometry.index.array]).toEqual([0, 1, 2]);
  expect(full.geometry.attributes.position).toBe(
    object.geometry.attributes.position,
  );
  const disposed = vi.fn();
  full.geometry.addEventListener("dispose", disposed);
  update(2000);
  expect(lod.stats.levels).toEqual([0, 0, 0, 2]);
  const far = object.children.find((mesh) => mesh.visible);
  expect(far.geometry.groups).toEqual([
    { start: 0, count: 6, materialIndex: 0 },
  ]);
  const ray = new THREE.Raycaster();
  ray.layers.enable(1);
  ray.setFromCamera({ x: 0, y: 0 }, camera);
  expect(ray.intersectObjects([object], false)[0].object).toBe(object);
  expect(object.geometry.index).toBe(original);
  object.material = new THREE.MeshBasicMaterial();
  update(2000);
  expect(far.material[0]).toBe(object.material);
  object.visible = false;
  update(2000);
  expect(lod.stats.cells).toBe(0);
  object.visible = true;
  for (let i = 0; i < 35; i++) update(2000, "quality");
  expect(disposed).toHaveBeenCalledOnce();
  expect(object.layers.test(camera.layers)).toBe(true);
  expect(object.children.every((mesh) => !mesh.visible)).toBe(true);
  lod.remove(entry);
  expect(object.children).toHaveLength(0);
  expect(lod.grids.size).toBe(0);
  lod.clear();
});

test("removed jobs cannot attach stale results to a different selection", async () => {
  vi.stubGlobal("Worker", WorkerStub);
  const lod = new HongKongLod();
  const a = fixture(),
    b = fixture();
  lod.add(a);
  const first = lod.worker;
  lod.add(b);
  lod.remove(a);
  await Promise.resolve();
  first.finish();
  expect(first.terminate).toHaveBeenCalledOnce();
  expect(lod.pending).toBe(1);
  expect(lod.grids.size).toBe(0);
  lod.worker.finish();
  expect(lod.grids.has(b)).toBe(true);
  lod.clear();
  expect(lod.pending).toBe(0);
  expect(b.object.children).toHaveLength(0);
});
