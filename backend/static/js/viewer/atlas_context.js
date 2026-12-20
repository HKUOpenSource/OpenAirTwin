import * as THREE from "/lib/three.module.js";
import {CityContext, MAX_CUTS} from "/js/viewer/open3dhk_context.js";

// A single instanced draw for the neighbouring streets. Align each proxy
// with the footprint's longest edge. No proxy belongs to the model group.
function orientedBox(points, height) {
  let angle = 0, longest = 0;
  for (let i = 1; i < points.length; i++) {
    const dx = points[i][0] - points[i - 1][0];
    const dy = points[i][1] - points[i - 1][1];
    const length = dx * dx + dy * dy;
    if (length > longest) {
      longest = length;
      angle = Math.atan2(dy, dx);
    }
  }
  const c = Math.cos(angle), s = Math.sin(angle);
  let left = Infinity, bottom = Infinity, right = -Infinity, top = -Infinity;
  for (const [x, y] of points) {
    const u = x * c + y * s, v = y * c - x * s;
    left = Math.min(left, u);
    right = Math.max(right, u);
    bottom = Math.min(bottom, v);
    top = Math.max(top, v);
  }
  const u = (left + right) / 2, v = (bottom + top) / 2;
  const width = right - left, depth = top - bottom;
  if (!(width * depth >= 65 && width * depth < 42000 && Math.min(width, depth) >= 4)) return null;
  return [u * c - v * s, u * s + v * c, width * 0.93, depth * 0.93, height, THREE.MathUtils.radToDeg(angle)];
}

export function cityFrame(tasks, bounds) {
  if (!tasks.length || tasks.length > MAX_CUTS) return null;
  const cuts = tasks.map(({local}) => local);
  const west = Math.min(...cuts.map(r => r[0])), east = Math.max(...cuts.map(r => r[2]));
  const south = Math.min(...cuts.map(r => r[1])), north = Math.max(...cuts.map(r => r[3]));
  const x = (west + east) / 2, y = (south + north) / 2;
  const span = Math.max(east - west, north - south);
  const radius = Math.max(1850, span * 1.35);
  const lon = (bounds.west + bounds.east) / 2, lat = (bounds.south + bounds.north) / 2;
  const dx = (bounds.east - bounds.west) / (east - west);
  const dy = (bounds.north - bounds.south) / (north - south);
  if (Math.abs(lon) + dx * radius > 180 || Math.abs(lat) + dy * radius > 85) return null;
  return {
    x, y, radius, cuts,
    bounds: {west: lon - dx * radius, east: lon + dx * radius, south: lat - dy * radius, north: lat + dy * radius},
    project: ([a, b]) => [x + (a - lon) / dx, y + (b - lat) / dy],
  };
}

// Keep the work interruptible when a dense urban tile has tens of
// thousands of lazy GeoJSON geometries to decode on the main thread.
export async function cityBlocks(features, frame, stale) {
  const {x, y, radius, cuts, project} = frame;
  const seen = new Set();
  const blocks = [];
  let start = performance.now();
  for (const [i, feature] of features.entries()) {
    if (i % 256 === 0 && performance.now() - start > 5) {
      await new Promise(resolve => setTimeout(resolve, 0));
      if (stale()) return [];
      start = performance.now();
    }
    const {properties} = feature;
    if (properties.render_min_height > 0) continue;
    const height = Number(properties.render_height ?? properties.height ?? 9);
    if (!(height >= 4 && height <= 900)) continue;
    const geometry = feature.geometry;
    const polygons = geometry.type === "Polygon" ? [geometry.coordinates]
      : geometry.type === "MultiPolygon" ? geometry.coordinates : [];
    for (const [outline] of polygons) {
      if (!outline?.length) continue;
      const box = orientedBox(outline.map(project), height);
      if (!box) continue;
      const [cx, cy, w, d] = box;
      const pad = Math.hypot(w, d) / 2;
      if (Math.max(Math.abs(cx - x), Math.abs(cy - y)) + pad > radius * 0.97) continue;
      if (cuts.some(([l,b,r,t]) => cx + pad > l && cy + pad > b && cx - pad < r && cy - pad < t)) continue;
      // Vector tiles may repeat features in their overlap buffers.
      const key = Math.round(cx) + ":" + Math.round(cy);
      if (seen.has(key)) continue;
      seen.add(key);
      const weight = w * d * height / (radius + Math.hypot(cx - x, cy - y));
      blocks.push({box, weight});
    }
  }
  if (blocks.length > 3600) {
    blocks.sort((a, b) => b.weight - a.weight);
    blocks.length = 3600;
  }
  return blocks.map(({box}) => box);
}

export class AtlasContext extends CityContext {
  populate({x, y, radius, cuts}, canvas, blocks) {
    this.uniforms.center.value.set(x, y);
    this.uniforms.radius.value = radius;
    this.uniforms.cutCount.value = cuts.length;
    cuts.forEach((rect, i) => this.uniforms.cuts.value[i].fromArray(rect));
    const plane = new THREE.PlaneGeometry(radius * 2, radius * 2);
    plane.translate(x, y, -0.1);
    this.attach(plane, new THREE.CanvasTexture(canvas), blocks);
  }
}
