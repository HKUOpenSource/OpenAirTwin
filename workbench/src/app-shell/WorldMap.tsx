import { useEffect, useEffectEvent, useRef, useState } from "react";
import { IconButton } from "@astryxdesign/core/IconButton";
import { Globe2, Minus, Plus } from "lucide-react";
import type { LeafletMouseEvent, Map as LeafletMap } from "leaflet";
import leaflet from "../runtime/leaflet-runtime.ts";
import { createEntryBasemap } from "../runtime/entry-basemap.ts";
import type { Bounds, Point } from "./explorer-api.ts";

const overview: Point = [23, 35];
const minZoom = 2;
const maxZoom = 18;

interface Props {
  focus: { point: Point; zoom: number } | null;
  bounds: Bounds | null;
  center: Point | null;
  first: Point | null;
  hint: string;
  select: ((point: Point) => void) | null;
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
  const [zoom, setZoom] = useState(minZoom);
  const [offline, setOffline] = useState(false);
  const choose = useEffectEvent((event: LeafletMouseEvent) => {
    const { lat, lng } = event.latlng.wrap();
    select?.([lat, lng]);
  });
  useEffect(() => {
    if (!container.current) return;
    const map = leaflet
      .map(container.current, {
        minZoom,
        maxZoom,
        zoomControl: false,
        worldCopyJump: true,
        doubleClickZoom: false,
      })
      .setView(overview, minZoom);
    owner.current = map;
    map.on("click", choose);
    map.on("zoomend", () => {
      setZoom(map.getZoom());
    });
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
        data-editable={Boolean(select)}
        aria-label="World map"
      />
      <div
        className="oat-entry-toolbar"
        role="group"
        aria-label="World map controls"
      >
        <IconButton
          label="World view"
          variant="ghost"
          size="sm"
          tooltip="World view"
          icon={<Globe2 size={16} />}
          onClick={() => {
            owner.current?.setView(overview, minZoom);
          }}
        />
        <IconButton
          label="Zoom in"
          variant="ghost"
          size="sm"
          tooltip="Zoom in"
          icon={<Plus size={16} />}
          isDisabled={zoom >= maxZoom}
          onClick={() => {
            owner.current?.zoomIn();
          }}
        />
        <IconButton
          label="Zoom out"
          variant="ghost"
          size="sm"
          tooltip="Zoom out"
          icon={<Minus size={16} />}
          isDisabled={zoom <= minZoom}
          onClick={() => {
            owner.current?.zoomOut();
          }}
        />
      </div>
      {hint || offline ? (
        <div className="oat-world-hint" role="status">
          {offline ? "Basemap unavailable" : hint}
        </div>
      ) : null}
    </div>
  );
}
