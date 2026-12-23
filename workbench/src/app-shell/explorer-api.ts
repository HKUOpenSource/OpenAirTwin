export type Point = [lat: number, lon: number];
export type Bounds = [west: number, south: number, east: number, north: number];
export type Access = "on_demand" | "full";
interface GeometryQuality {
  version: 1 | 2 | 3;
  layered_groups?: number;
  layered_buildings?: number;
  hidden_roof_m2?: number;
  checked_meshes?: number;
  retained_reasons?: Record<string, number>;
  refined: boolean;
  covered_solids?: number;
  aligned_pairs?: number;
  snapped_corners?: number;
  resolved_overlaps?: number;
  overlap_area_m2?: number;
  adjusted: number;
  squared: number;
  vertices_removed: number;
  duplicates: number;
  merged: number;
  overlaps: number;
  contained: number;
  shared_walls: number;
  low: number;
  fallback: number;
  clamped: number;
  solids: number;
  courtyards: number;
  thin_roofs: number;
  max_shift_m: number;
  max_area_fraction: number;
}
export interface Scene {
  lod1_quality?: GeometryQuality | null;
  access?: Access | null;
  key: string;
  label: string;
  provider: string;
  generation: string | null;
  removal: "delete" | "hide" | null;
  size_bytes: number | null;
  can_rename: boolean;
  bounds: Bounds | null;
  source_tiles: string[] | null;
  odbl: boolean | null;
  center: [number, number] | null;
  buildings: number | null;
  repaired?: number | null;
  skipped?: number | null;
  tiles: number | null;
}
export type LibraryView =
  { kind: "storage" } | { kind: "details" | "rename"; scene: Scene } | null;
export function sceneName(scene: Pick<Scene, "label">) {
  return scene.label.replace(/ · (Open3D HK|GlobalBuildingAtlas)$/u, "");
}
export interface Job {
  id: string;
  key: string;
  label: string;
  status: "preparing" | "cancelling" | "ready" | "failed" | "cancelled";
  progress: number;
  message: string;
}
export interface Removal {
  key: string;
  token: string;
  label: string;
  remaining_ms: number | null;
}

export interface StorageSummary {
  version: string;
  revision: string;
  scenes_bytes: number | null;
  pending_bytes: number | null;
  cache_bytes: number;
  free_bytes: number;
  disk_bytes: number;
  unused_bytes: number;
  unused_files: number;
  partial_bytes: number;
  blocked: boolean;
  cleared_bytes?: number;
}

export interface Library {
  removed?: Removal[];
  active: string;
  version: string;
  scenes: Scene[];
  job: Job | null;
}
export type Estimate = {
  key: string;
  bounds: Bounds;
  access: Access;
  refine: boolean;
} & (
  | { ready: true }
  | {
      ready: false;
      token: string;
      tiles: string[];
      cached: number;
      files: number;
      bytes: number;
      index_bytes: number;
      unknown: number;
      free: number;
      enough: boolean;
    }
);
export async function explorer<T>(action = "", body?: object): Promise<T> {
  const response = await fetch("/api/explorer" + action, {
    signal: AbortSignal.timeout(90000),
    ...(body
      ? {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-OAT-Explorer": "1",
          },
          body: JSON.stringify(body),
        }
      : {}),
  }).catch((reason: unknown) => {
    if (reason instanceof DOMException && reason.name === "TimeoutError") {
      throw new Error(
        "Scene server timed out. Check My scenes before retrying.",
      );
    }
    throw new Error("Cannot reach the scene server. Check your connection.");
  });
  const value = (await response.json()) as T & { error?: string };
  if (!response.ok) throw new Error(value.error ?? "Explorer request failed.");
  return value;
}

export function displaySize(bytes: number) {
  if (!bytes) return "0 B";
  const unit = Math.min(4, Math.floor(Math.log(bytes) / Math.log(1024)));
  return (
    (bytes / 1024 ** unit).toFixed(1) +
    " " +
    String(["B", "KiB", "MiB", "GiB", "TiB"][unit])
  );
}

export function coordinates(lat: string, lon: string): Point | null {
  const point: Point = [Number(lat), Number(lon)];
  return lat.trim() &&
    lon.trim() &&
    Math.abs(point[0]) <= 85 &&
    Math.abs(point[1]) <= 180
    ? point
    : null;
}

export interface Place {
  label: string;
  point: Point;
}
let lastSearch = 0;
export async function search(query: string): Promise<Place[]> {
  const pair = query.split(",");
  if (pair.length === 2) {
    const point = coordinates(pair[0] ?? "", pair[1] ?? "");
    if (point) return [{ label: query, point }];
  }
  if (Date.now() - lastSearch < 1100) throw new Error("Try again in a second.");
  lastSearch = Date.now();
  const params = new URLSearchParams({
    q: query.trim(),
    format: "jsonv2",
    limit: "5",
  });
  const response = await fetch(
    "https://nominatim.openstreetmap.org/search?" + params.toString(),
    { signal: AbortSignal.timeout(12000) },
  );
  if (!response.ok) throw new Error("Search unavailable. Enter coordinates.");
  const results = (await response.json()) as {
    display_name: string;
    lat: string;
    lon: string;
  }[];
  return results.flatMap((item) => {
    const point = coordinates(item.lat, item.lon);
    return point ? [{ label: item.display_name, point }] : [];
  });
}
