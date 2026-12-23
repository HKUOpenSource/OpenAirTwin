import type { LayerGroup, Map as LeafletMap, LeafletMouseEvent } from "leaflet";

import type { ExplorerMapSnapshot } from "../app-shell/explorer-model.ts";
import { createEntryBasemap } from "./entry-basemap.ts";
import leaflet from "./leaflet-runtime.ts";

const overview: [number, number] = [23, 35];
const minZoom = 2;
const maxZoom = 18;
const style = {
  color: "#1351cc",
  fillColor: "#327cfe",
  fillOpacity: 0.16,
  weight: 2,
  interactive: false,
};

export interface WorldMapCallbacks {
  readonly onSelect: (point: [number, number]) => void;
  readonly onZoom: (zoom: number) => void;
  readonly onStatus: (offline: boolean) => void;
}

function sameSelection(
  left: ExplorerMapSnapshot | null,
  right: ExplorerMapSnapshot,
) {
  return (
    left !== null &&
    JSON.stringify(left.bounds) === JSON.stringify(right.bounds) &&
    JSON.stringify(left.center) === JSON.stringify(right.center) &&
    JSON.stringify(left.first) === JSON.stringify(right.first)
  );
}

export class WorldMapEngine {
  readonly #map: LeafletMap;
  readonly #callbacks: WorldMapCallbacks;
  readonly #observer: ResizeObserver;
  #selectable = false;
  #focus: ExplorerMapSnapshot["focus"] | undefined;
  #snapshot: ExplorerMapSnapshot | null = null;
  #selection: LayerGroup | null = null;
  #move: ((event: LeafletMouseEvent) => void) | null = null;
  #disposed = false;

  constructor(container: HTMLElement, callbacks: WorldMapCallbacks) {
    this.#callbacks = callbacks;
    const map = leaflet
      .map(container, {
        minZoom,
        maxZoom,
        zoomControl: false,
        worldCopyJump: true,
        doubleClickZoom: false,
      })
      .setView(overview, minZoom);
    this.#map = map;
    map.on("click", (event: LeafletMouseEvent) => {
      if (!this.#selectable) return;
      const { lat, lng } = event.latlng.wrap();
      this.#callbacks.onSelect([lat, lng]);
    });
    map.on("zoomend", () => {
      this.#callbacks.onZoom(map.getZoom());
    });
    leaflet.control.scale({ imperial: false }).addTo(map);
    try {
      createEntryBasemap(map, {
        style: "https://tiles.openfreemap.org/styles/positron",
        attribution:
          '<a href="https://openfreemap.org/">OpenFreeMap</a> © <a href="https://www.openmaptiles.org/">OpenMapTiles</a> Data from <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
        onReady: () => {
          this.#callbacks.onStatus(false);
        },
        onError: () => {
          this.#callbacks.onStatus(true);
        },
      });
    } catch {
      queueMicrotask(() => {
        this.#callbacks.onStatus(true);
      });
    }
    const observer = new ResizeObserver(() => {
      map.invalidateSize();
    });
    observer.observe(container);
    this.#observer = observer;
  }

  get zoom() {
    return this.#map.getZoom();
  }

  worldView() {
    this.#map.setView(overview, minZoom);
  }

  zoomIn() {
    this.#map.zoomIn();
  }

  zoomOut() {
    this.#map.zoomOut();
  }

  update(next: ExplorerMapSnapshot) {
    if (this.#disposed) return;
    if (next.focus !== this.#focus) {
      this.#focus = next.focus;
      if (next.focus) {
        this.#map.setView(next.focus.point, next.focus.zoom, {
          animate: false,
        });
      }
    }
    this.#selectable = next.selectable;
    if (!sameSelection(this.#snapshot, next)) {
      this.#drawSelection(next);
    }
    this.#snapshot = next;
  }

  #drawSelection(snapshot: ExplorerMapSnapshot) {
    if (this.#selection) this.#selection.remove();
    if (this.#move) this.#map.off("mousemove", this.#move);
    this.#selection = null;
    this.#move = null;
    const group = leaflet.layerGroup().addTo(this.#map);
    this.#selection = group;
    if (snapshot.bounds) {
      const [west, south, east, north] = snapshot.bounds;
      leaflet
        .rectangle(
          [
            [south, west],
            [north, east],
          ],
          style,
        )
        .addTo(group);
    }
    const point = snapshot.first ?? snapshot.center;
    if (point)
      leaflet
        .circleMarker(point, {
          ...style,
          radius: 6,
          color: "#fff",
          fillOpacity: 1,
        })
        .addTo(group);
    const preview = leaflet.rectangle(
      [
        [0, 0],
        [0, 0],
      ],
      { ...style, dashArray: "6 4" },
    );
    if (snapshot.first) {
      const first = snapshot.first;
      const move = (event: LeafletMouseEvent) => {
        preview
          .setBounds([first, [event.latlng.lat, event.latlng.lng]])
          .addTo(group);
      };
      this.#map.on("mousemove", move);
      this.#move = move;
    }
  }

  dispose() {
    if (this.#disposed) return;
    this.#disposed = true;
    this.#observer.disconnect();
    if (this.#move) this.#map.off("mousemove", this.#move);
    this.#selection?.remove();
    this.#map.remove();
  }
}

export { minZoom };
