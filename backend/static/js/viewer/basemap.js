import * as THREE from "/lib/three.module.js";

import {AtlasContext, cityFrame, cityBlocks} from "/js/viewer/atlas_context.js";

const BASEMAP_STYLE = "https://tiles.openfreemap.org/styles/bright";
const BASEMAP_ELEVATION_M = 0.02;
const SNAPSHOT_MAX_SIZE = 1536;
const ATTRIBUTION_HTML =
  '&copy; <a href="https://openfreemap.org/" target="_blank" rel="noreferrer">OpenFreeMap</a> &copy; <a href="https://www.openmaptiles.org/" target="_blank" rel="noreferrer">OpenMapTiles</a> Data from <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a>';

function coverageBounds(corners) {
  if (!Array.isArray(corners) || corners.length < 3) {
    return null;
  }
  let west = Infinity;
  let east = -Infinity;
  let south = Infinity;
  let north = -Infinity;
  for (const corner of corners) {
    const lon = Number(corner?.[0]);
    const lat = Number(corner?.[1]);
    if (!Number.isFinite(lon) || !Number.isFinite(lat)) {
      continue;
    }
    west = Math.min(west, lon);
    east = Math.max(east, lon);
    south = Math.min(south, lat);
    north = Math.max(north, lat);
  }
  if (![west, east, south, north].every(Number.isFinite) || west >= east || south >= north) {
    return null;
  }
  return {west, east, south, north};
}

function tileGeometry(tasks, bounds) {
  // Use the same projected corners as the entry map. A single indexed mesh
  // leaves gaps in sparse selections and never stretches to building bounds.
  const mercatorY = (lat) => Math.asinh(Math.tan(lat * Math.PI / 180));
  const south = mercatorY(bounds.south);
  const height = mercatorY(bounds.north) - south;
  const positions = [];
  const uvs = [];
  const indices = [];
  for (const {local, corners, grid} of tasks) {
    if (grid) {
      // New GBA tiles sample their WGS84 rectangle south to north. Use
      // the projected ENU positions, including along shared curved edges.
      const cols = grid[0].length;
      const [[west, north], , [east, bottom]] = corners;
      for (const [row, points] of grid.entries()) {
        const lat = bottom + (north - bottom) * row / (grid.length - 1);
        for (const [col, [x, y]] of points.entries()) {
          const lon = west + (east - west) * col / (cols - 1);
          const i = positions.length / 3;
          positions.push(x, y, 0);
          uvs.push((lon - bounds.west) / (bounds.east - bounds.west), (mercatorY(lat) - south) / height);
          if (row && col) indices.push(i - cols - 1, i - cols, i, i - cols - 1, i, i - 1);
        }
      }
      continue;
    }
    const [w, s, e, n] = local;
    const i = positions.length / 3;
    positions.push(w, n, 0, e, n, 0, e, s, 0, w, s, 0);
    for (const [lon, lat] of corners) {
      uvs.push((lon - bounds.west) / (bounds.east - bounds.west), (mercatorY(lat) - south) / height);
    }
    indices.push(i, i + 3, i + 1, i + 1, i + 3, i + 2);
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  geometry.setAttribute("uv", new THREE.Float32BufferAttribute(uvs, 2));
  geometry.setIndex(indices);
  return geometry;
}

/**
 * Renders a decorative OpenFreeMap snapshot in the Three.js scene.
 *
 * This group is deliberately separate from the model group: it is never
 * ray-cast, never sent to Sionna RT, and never included in scene bounds or
 * performance estimates. It exists only to give the 3D view a map underlay.
 */
export class ViewerBasemap {
  constructor({scene, renderer, contacts, appearance = "original"} = {}) {
    this.appearance = appearance;
    this.contacts = contacts;
    this.showCity = true;
    this.cityPending = false;
    this.scene = scene;
    this.renderer = renderer;
    this.group = new THREE.Group();
    this.group.name = "viewer-basemap";
    this.group.renderOrder = 1;
    this.scene.add(this.group);
    this.selection = null;
    this.planes = [];
    this.active = false;
    this.attribution = null;
    this.snapshotCache = new Map();
    this.attributionVisible = false;
  }

  #ensureAttribution() {
    if (this.attribution) {
      return this.attribution;
    }
    const existing = document.querySelector(".viewerBasemapAttribution");
    if (existing) {
      this.attribution = existing;
      return this.attribution;
    }
    const element = document.createElement("div");
    element.className = "viewerBasemapAttribution hidden";
    element.innerHTML = ATTRIBUTION_HTML;
    document.body.appendChild(element);
    this.attribution = element;
    return this.attribution;
  }

  get status() {
    if (!this.group.visible || !this.selection) return "idle";
    if (this.active) return "ready";
    return this.selection.pending ? "loading" : "failed";
  }

  retry() {
    if (this.status === "failed") this.#ensurePlanes();
  }

  setCityAppearance(enabled, sun) {
    this.showCity = enabled;
    this.sun = sun;
    this.#syncCity();
  }

  #syncCity() {
    const city = this.city;
    if (!city) return;
    if (this.sun) city.sun.value.copy(this.sun);
    city.group.visible = this.showCity && this.group.visible;
    const {frame, vector} = this.selection;
    if (!city.group.visible || !frame || !vector || this.cityPending || city.ground) return;
    this.cityPending = true;
    this.#snapshot(frame.bounds, this.selection, frame).then((snapshot) => {
      if (this.city === city && snapshot) city.populate(frame, snapshot.canvas, snapshot.blocks);
    }).catch((error) => {
      if (this.city === city) console.warn("City background unavailable", error);
    }).finally(() => {
      if (this.city === city) this.cityPending = false;
    });
  }

  setVisible(visible) {
    this.group.visible = Boolean(visible);
    this.#syncCity();
    this.#syncAttribution();
    if (this.group.visible) {
      this.#ensurePlanes();
    }
  }

  setAttributionVisible(visible) {
    this.attributionVisible = Boolean(visible);
    this.#syncAttribution();
  }

  setHongKongCredits(active, context) {
    this.hkCredits = active;
    const element = this.#ensureAttribution();
    if (active && !this.credits) {
      element.classList.add("hk-credits");
      document.querySelector(".oat-center-stage")?.appendChild(element);
      element.innerHTML = `
        <details>
          <summary aria-label="Data sources" title="Data sources">
            <svg aria-hidden="true" width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6">
              <circle cx="10" cy="10" r="8"/>
              <path d="M10 9v5M10 6v1" stroke-linecap="round"/>
            </svg>
          </summary>
          <div>
            <a href="https://www.landsd.gov.hk/en/survey-mapping/mapping/3d-mapping.html" target="_blank" rel="noreferrer">Open3Dhk</a> © Lands Department, HKSAR Government / CSDI
            <div class="hk-context-credits">${ATTRIBUTION_HTML} contributors<br>
              <a href="https://github.com/tilezen/joerd/blob/master/docs/attribution.md" target="_blank" rel="noreferrer">Terrain · Mapzen / USGS / NOAA</a>
            </div>
          </div>
        </details>`;
      const credits = element.querySelector("details");
      credits.addEventListener("keydown", (event) => {
        if (event.key === "Escape" && credits.open) {
          event.stopPropagation();
          credits.open = false;
          credits.querySelector("summary").focus();
        }
      });
      this.credits = credits;
    } else if (!active && this.credits) {
      clearTimeout(this.creditTimer);
      this.credits = null;
      element.classList.remove("hk-credits");
      element.innerHTML = ATTRIBUTION_HTML;
      document.body.appendChild(element);
    }
    if (this.credits) this.credits.querySelector(".hk-context-credits").hidden = !context;
    this.#syncAttribution();
  }

  #syncAttribution() {
    const shouldShow = Boolean(this.attributionVisible && (this.hkCredits || (this.group.visible && this.active)));
    if (!shouldShow && !this.attribution) {
      return;
    }
    const element = this.#ensureAttribution();
    const wasVisible = !element.classList.contains("hidden");
    element.classList.toggle("hidden", !shouldShow);
    if (this.credits && wasVisible !== shouldShow) {
      clearTimeout(this.creditTimer);
      this.credits.open = shouldShow;
      if (shouldShow) {
        this.creditTimer = setTimeout(() => {
          if (!element.matches(":hover, :focus-within")) this.credits.open = false;
        }, 5000);
      }
    }
  }

  #clearPlanes() {
    for (const plane of this.planes) {
      this.group.remove(plane.mesh);
      plane.mesh.geometry?.dispose();
      plane.mesh.material?.map?.dispose?.();
      plane.mesh.material?.dispose?.();
    }
    this.planes = [];
  }

  clear() {
    this.selection = null;
    this.city?.dispose();
    this.city = null;
    this.cityPending = false;
    this.#clearPlanes();
    this.active = false;
    this.#syncAttribution();
  }

  async #snapshot(bounds, selection, frame = null) {
    const key = [
      // Equal extents can contain different selections, e.g. sparse tiles.
      frame ? JSON.stringify(frame.cuts) : "ground",
      bounds.west.toFixed(6),
      bounds.east.toFixed(6),
      bounds.south.toFixed(6),
      bounds.north.toFixed(6),
    ].join(":");
    const cached = this.snapshotCache.get(key);
    if (cached) {
      return cached;
    }
    const {renderBasemapSnapshot} = await import("/@oat/runtime/entry-basemap.ts");
    if (selection !== this.selection) return null;
    const snapshot = {};
    let features;
    snapshot.canvas = await renderBasemapSnapshot({
      style: BASEMAP_STYLE,
      bounds,
      maxSize: SNAPSHOT_MAX_SIZE,
      appearance: this.appearance,
      inspectMap: (map) => {
        if (this.appearance !== "ground" || selection !== this.selection) return;
        const vector = Object.entries(map.getStyle().sources).find(([, src]) => src.type === "vector");
        snapshot.vector = Boolean(vector);
        if (frame) {
          features = vector ? map.querySourceFeatures(vector[0], {sourceLayer: "building"}) : [];
        }
      },
    });
    if (selection !== this.selection) return null;
    if (frame) {
      snapshot.blocks = await cityBlocks(features, frame, () => selection !== this.selection);
      if (selection !== this.selection) return null;
    }
    this.snapshotCache.set(key, snapshot);
    while (this.snapshotCache.size > 4) {
      const oldest = this.snapshotCache.keys().next().value;
      if (oldest === undefined) break;
      this.snapshotCache.delete(oldest);
    }
    return snapshot;
  }

  async update({tileIds = [], coverageTiles = [], onSettled} = {}) {
    const previous = this.selection;
    if (!previous || previous.coverageTiles !== coverageTiles || previous.tileIds.length !== tileIds.length
        || tileIds.some((id, i) => previous.tileIds[i] !== id)) {
      this.clear();
      this.selection = {tileIds: [...tileIds], coverageTiles, pending: null};
    }
    this.selection.onSettled = onSettled;
    return this.#ensurePlanes();
  }

  #ensurePlanes() {
    const selection = this.selection;
    if (!selection || !this.group.visible) return false;
    if (this.active) return true;
    // A toggle keeps the same snapshot and texture. A new selection owns a
    // separate promise so an older completion cannot change the current map.
    selection.pending ??= this.#buildPlanes(selection)
      .catch((error) => {
        if (selection === this.selection) console.warn("3D basemap snapshot unavailable", error);
        return false;
      })
      .finally(() => {
        selection.pending = null;
        if (selection === this.selection && this.group.visible) selection.onSettled?.();
      });
    return selection.pending;
  }

  async #buildPlanes(selection) {
    const {tileIds, coverageTiles} = selection;
    const coverageById = new Map(
      (Array.isArray(coverageTiles) ? coverageTiles : [])
        .filter((tile) => tile?.id)
        .map((tile) => [tile.id, tile]),
    );
    const tasks = [];
    for (const tileId of [...new Set(tileIds)]) {
      const coverage = coverageById.get(tileId);
      const wgs84 = coverageBounds(coverage?.wgs84_corners);
      const local = coverage?.local_bounds;
      const corners = coverage?.wgs84_corners;
      if (!wgs84 || corners.length !== 4 || !Array.isArray(local) || local.length !== 4
          || !local.every(Number.isFinite) || local[0] >= local[2] || local[1] >= local[3]) {
        return false;
      }
      tasks.push({wgs84, local, corners, grid: coverage.local_grid});
    }
    if (!tasks.length) {
      return false;
    }

    const wgs84Union = tasks.reduce(
      (acc, task) => ({
        west: Math.min(acc.west, task.wgs84.west),
        east: Math.max(acc.east, task.wgs84.east),
        south: Math.min(acc.south, task.wgs84.south),
        north: Math.max(acc.north, task.wgs84.north),
      }),
      {west: 180, east: -180, south: 90, north: -90},
    );

    const snapshot = await this.#snapshot(wgs84Union, selection);
    if (!snapshot || selection !== this.selection) {
      return false;
    }

    if (this.appearance === "ground") {
      this.city = new AtlasContext(this.scene);
      selection.frame = cityFrame(tasks, wgs84Union);
      selection.vector = snapshot.vector;
      this.#syncCity();
    }
    const texture = new THREE.CanvasTexture(snapshot.canvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.anisotropy = Math.min(
      8,
      this.renderer?.capabilities?.getMaxAnisotropy?.() || 1,
    );
    texture.needsUpdate = true;

    const geometry = tileGeometry(tasks, wgs84Union);
    const material = new THREE.MeshBasicMaterial({
      map: texture,
      side: THREE.DoubleSide,
      transparent: false,
      depthWrite: true,
      depthTest: true,
      // Ground does not write depth. A negative slope bias here can pull
      // the underlay in front of low buildings at oblique angles.
      polygonOffset: false,
    });
    material.toneMapped = false;
    this.contacts?.apply(material);
    const mesh = new THREE.Mesh(geometry, material);
    mesh.position.z = BASEMAP_ELEVATION_M;
    mesh.renderOrder = 1;
    mesh.frustumCulled = false;
    mesh.userData.viewerBasemap = true;
    this.group.add(mesh);
    this.planes.push({mesh});

    this.active = true;
    this.#syncAttribution();
    return true;
  }

  dispose() {
    clearTimeout(this.creditTimer);
    this.clear();
    this.snapshotCache.clear();
    this.scene.remove(this.group);
    this.attribution?.remove?.();
    this.attribution = null;
  }
}
