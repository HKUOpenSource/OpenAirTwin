import * as THREE from "/lib/three.module.js";

// Approximate world metres per CSS pixel at the nearest part of a cell.
// Separate enter/exit thresholds avoid flickering while orbiting a boundary.
const THRESHOLDS = [0.35, 0.78, 1.45];
export function detailLevel(scale, previous, mode) {
  if (mode === "quality") return 0;
  if (mode === "fast") scale *= 1.5;
  let level = previous ?? 0;
  const margin = previous == null ? 0 : 0.1;
  while (level < 3 && scale > THRESHOLDS[level] * (1 + margin)) ++level;
  while (level > 0 && scale < THRESHOLDS[level-1] * (1 - margin)) --level;
  return level;
}

function drawMesh(object, indices, grouped) {
  const geometry = new THREE.BufferGeometry();
  for (const [name, attr] of Object.entries(object.geometry.attributes)) geometry.setAttribute(name, attr);
  geometry.boundingSphere = object.geometry.boundingSphere;
  geometry.boundingBox = object.geometry.boundingBox;
  geometry.setIndex(new THREE.BufferAttribute(indices, 1));
  const mesh = new THREE.Mesh(geometry, grouped ? [object.material] : object.material);
  mesh.frustumCulled = false; // culled per cell below
  mesh.renderOrder = object.renderOrder;
  object.add(mesh);
  return mesh;
}

function releaseMesh(mesh) {
  mesh.removeFromParent();
  // Shared vertex buffers belong to the source mesh. Dispose only our index.
  for (const name of Object.keys(mesh.geometry.attributes)) mesh.geometry.deleteAttribute(name);
  mesh.geometry.dispose();
}

function attachGrid(object, {cells, levels}) {
  const draws = levels.map(indices => drawMesh(object, indices, true));
  const offsets = [0, 0, 0, 0];
  for (const cell of cells) {
    cell.box = new THREE.Box3(new THREE.Vector3(...cell.min), new THREE.Vector3(...cell.max));
    cell.starts = offsets.slice();
    cell.counts.forEach((count, i) => { offsets[i] += count; });
  }
  return {cells, draws, idle: new Set()};
}

function fullDetail(object, cell) {
  const source = object.geometry.index.array;
  const indices = new source.constructor(cell.count);
  const runs = cell.runs;
  let dst = 0;
  for (let r = 0; r < runs.length; r += 2) {
    for (let i = runs[r]; i < runs[r + 1]; ++i) indices[dst++] = source[i];
  }
  return drawMesh(object, indices, false);
}

function updateDraws(object, grid, fullBundle) {
  const {cells, draws, idle} = grid;
  grid.material = object.material;
  // Layer 1 is still raycastable. Keep the original geometry for picking
  // and baking light maps, even when the camera renders its children.
  object.layers.set(fullBundle ? 0 : 1);
  for (const mesh of draws) {
    mesh.material[0] = object.material;
    mesh.geometry.clearGroups();
  }
  for (const cell of cells) {
    const level = cell.visibleLevel;
    if (level === 0 && !fullBundle) {
      cell.mesh ??= fullDetail(object, cell);
      cell.mesh.material = object.material;
      cell.mesh.visible = true;
      idle.delete(cell);
    } else if (cell.mesh?.visible) {
      cell.mesh.visible = false;
      cell.idle = 0;
      idle.add(cell);
    }
    if (level <= 0) continue;
    const geometry = draws[level - 1].geometry;
    const start = cell.starts[level], count = cell.counts[level];
    const last = geometry.groups.at(-1);
    if (last && last.start + last.count === start) last.count += count;
    else geometry.addGroup(start, count, 0);
  }
  for (const mesh of draws) mesh.visible = mesh.geometry.groups.length > 0;
}

export class HongKongLod {
  constructor() {
    this.queue = [];
    this.grids = new Map();
    this.frustum = new THREE.Frustum();
    this.matrix = new THREE.Matrix4();
    this.stats = {cells: 0, culled: 0, levels: [0, 0, 0, 0]};
  }

  get pending() {
    return this.queue.length + (this.active ? 1 : 0);
  }

  add(entry) {
    if (this.disabled || entry.faceCount < 10000 || !entry.object.geometry.index
        || entry.object.material.transparent) return;
    this.queue.push(entry);
    this.startNext();
  }

  startNext() {
    if (this.active || !this.queue.length) return;
    clearTimeout(this.idleTimer);
    try {
      if (!this.worker) {
        const worker = new Worker(new URL("./workers/open3dhk_worker.js", import.meta.url), {type: "module"});
        this.worker = worker;
        worker.onerror = (event) => {
          if (this.worker === worker) this.disable(event.message);
        };
        worker.onmessage = ({data}) => {
          if (this.worker !== worker) return;
          const entry = this.active;
          this.active = null;
          if (entry) this.grids.set(entry, attachGrid(entry.object, data));
          if (this.queue.length) this.startNext();
          else this.idleTimer = setTimeout(() => this.stopWorker(), 1000);
        };
      }
      // Only one copy in flight. Do not detach the GLB used by the picker.
      this.active = this.queue.shift();
      const {object, bundle} = this.active;
      const geometry = object.geometry;
      const positions = geometry.attributes.position.array.slice();
      const indices = geometry.index.array.slice();
      this.worker.postMessage({
        positions, indices, category: bundle.category,
        smooth: geometry.hasAttribute("normal"),
        ranges: geometry.userData.oatFacadeRanges,
      }, [positions.buffer, indices.buffer]);
    } catch (error) {
      this.disable(error);
    }
  }

  disable(error) {
    console.warn("Using original geometry for remaining Hong Kong bundles", error);
    this.disabled = true;
    this.stopWorker();
    this.queue.length = 0;
  }

  stopWorker() {
    clearTimeout(this.idleTimer);
    this.worker?.terminate();
    this.worker = this.active = null;
  }

  remove(entry) {
    this.queue = this.queue.filter(item => item !== entry);
    if (this.active === entry) {
      this.stopWorker();
      queueMicrotask(() => this.startNext());
    }
    const grid = this.grids.get(entry);
    if (!grid) return;
    for (const mesh of grid.draws) releaseMesh(mesh);
    for (const cell of grid.cells) if (cell.mesh) releaseMesh(cell.mesh);
    entry.object.layers.set(0);
    this.grids.delete(entry);
  }

  clear() {
    this.queue.length = 0;
    this.stopWorker();
    for (const entry of this.grids.keys()) this.remove(entry);
  }

  update(camera, height, mode) {
    this.frustum.setFromProjectionMatrix(this.matrix.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse));
    const pixelScale = 2 / (Math.max(height, 1) * camera.projectionMatrix.elements[5]);
    const stats = this.stats;
    stats.cells = stats.culled = 0;
    stats.levels.fill(0);
    for (const [{object}, grid] of this.grids) {
      const {cells, draws, idle} = grid;
      // Keep recently hidden full-detail cells briefly for small camera movements.
      for (const cell of idle) {
        if (++cell.idle > 30) {
          releaseMesh(cell.mesh);
          cell.mesh = null;
          idle.delete(cell);
        }
      }
      if (!object.visible) continue;
      stats.cells += cells.length;
      let changed = grid.material !== object.material;
      let fullBundle = true;
      for (const cell of cells) {
        if (!this.frustum.intersectsBox(cell.box)) {
          ++stats.culled;
          if (cell.visibleLevel !== -1) changed = true;
          cell.visibleLevel = -1;
          fullBundle = false;
          continue;
        }
        const scale = cell.box.distanceToPoint(camera.position) * pixelScale;
        let level = draws.length ? detailLevel(scale, cell.level, mode) : 0;
        cell.level = level;
        while (level && !cell.counts[level]) --level;
        ++stats.levels[level];
        if (cell.visibleLevel !== level) changed = true;
        cell.visibleLevel = level;
        if (level > 0) fullBundle = false;
      }
      if (changed) updateDraws(object, grid, fullBundle);
    }
  }
}
