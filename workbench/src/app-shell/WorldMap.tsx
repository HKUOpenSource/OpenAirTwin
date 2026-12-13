import { useEffect, useEffectEvent, useRef, useState } from "react";
import type { LeafletMouseEvent, Map as LeafletMap } from "leaflet";
import leaflet from "../runtime/leaflet-runtime.ts";
import { createEntryBasemap } from "../runtime/entry-basemap.ts";
import type { Bounds, Point } from "./explorer-api.ts";

interface Props {
  focus: { point: Point; zoom: number } | null;
  bounds: Bounds | null;
  center: Point | null;
  first: Point | null;
  hint: string;
  select: (point: Point) => void;
}

export function WorldMap({
  focus,
  bounds,
  center,
  first,
  hint,
  select,
}: Props) {
  const container = useRef<HTMLDivElement>(null);
  const owner = useRef<LeafletMap | null>(null);
  const [offline, setOffline] = useState(false);
  const choose = useEffectEvent((event: LeafletMouseEvent) => {
    const { lat, lng } = event.latlng.wrap();
    select([lat, lng]);
  });
  useEffect(() => {
    if (!container.current) return;
    const map = leaflet
      .map(container.current, {
        minZoom: 2,
        maxZoom: 18,
        worldCopyJump: true,
        doubleClickZoom: false,
      })
      .setView([23, 35], 2);
    owner.current = map;
    map.on("click", choose);
    leaflet.control.scale({ imperial: false }).addTo(map);
    try {
      createEntryBasemap(map, {
        style: "https://tiles.openfreemap.org/styles/positron",
        attribution:
          '<a href="https://openfreemap.org/">OpenFreeMap</a> © <a href="https://www.openmaptiles.org/">OpenMapTiles</a> Data from <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
        onReady: () => {
          setOffline(false);
        },
        onError: () => {
          setOffline(true);
        },
      });
    } catch {
      queueMicrotask(() => {
        setOffline(true);
      });
    }
    const observer = new ResizeObserver(() => {
      map.invalidateSize();
    });
    observer.observe(container.current);
    return () => {
      observer.disconnect();
      map.remove();
      owner.current = null;
    };
  }, []);
  useEffect(() => {
    if (focus)
      owner.current?.setView(focus.point, focus.zoom, { animate: false });
  }, [focus]);
  useEffect(() => {
    const map = owner.current;
    if (!map) return;
    const group = leaflet.layerGroup().addTo(map);
    const style = {
      color: "#1351cc",
      fillColor: "#327cfe",
      fillOpacity: 0.16,
      weight: 2,
      interactive: false,
    };
    if (bounds) {
      const [w, s, e, n] = bounds;
      leaflet
        .rectangle(
          [
            [s, w],
            [n, e],
          ],
          style,
        )
        .addTo(group);
    }
    const point = first ?? center;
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
    const move = (event: LeafletMouseEvent) => {
      if (first)
        preview
          .setBounds([first, [event.latlng.lat, event.latlng.lng]])
          .addTo(group);
    };
    if (first) map.on("mousemove", move);
    return () => {
      map.off("mousemove", move);
      group.remove();
    };
  }, [bounds, center, first]);
  return (
    <div className="oat-world-stage">
      <div
        ref={container}
        className="oat-world-map"
        data-testid="world-map"
        aria-label="World map"
      />
      <div className="oat-world-hint" role="status">
        {offline
          ? "Basemap unavailable. You can still enter coordinates."
          : hint}
      </div>
    </div>
  );
}
