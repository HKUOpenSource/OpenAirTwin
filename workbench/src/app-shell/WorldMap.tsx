import { useEffect, useRef } from "react";
import { IconButton } from "@astryxdesign/core/IconButton";
import { Globe2, Minus, Plus } from "lucide-react";

import { useUiCommand } from "../app/use-ui-command.ts";
import type { ImperativeHostRegistry } from "../runtime/host-registry.ts";
import type { ExplorerMapSnapshot } from "./explorer-model.ts";

const minZoom = 2;
const maxZoom = 18;

interface Props {
  readonly hosts: ImperativeHostRegistry;
  readonly map: ExplorerMapSnapshot;
}

export function WorldMap({ hosts, map }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const dispatch = useUiCommand();

  useEffect(() => {
    hosts.register("worldMap", container.current);
    return () => {
      hosts.register("worldMap", null);
    };
  }, [hosts]);

  return (
    <div className="oat-world-stage">
      <div
        ref={container}
        className="oat-world-map"
        data-testid="world-map"
        data-editable={map.selectable}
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
            void dispatch({
              name: "explorer.map.worldView",
              payload: undefined,
            });
          }}
        />
        <IconButton
          label="Zoom in"
          variant="ghost"
          size="sm"
          tooltip="Zoom in"
          icon={<Plus size={16} />}
          isDisabled={map.zoom >= maxZoom}
          onClick={() => {
            void dispatch({ name: "explorer.map.zoomIn", payload: undefined });
          }}
        />
        <IconButton
          label="Zoom out"
          variant="ghost"
          size="sm"
          tooltip="Zoom out"
          icon={<Minus size={16} />}
          isDisabled={map.zoom <= minZoom}
          onClick={() => {
            void dispatch({ name: "explorer.map.zoomOut", payload: undefined });
          }}
        />
      </div>
      {map.hint || map.offline ? (
        <div className="oat-world-hint" role="status">
          {map.offline ? "Basemap unavailable" : map.hint}
        </div>
      ) : null}
    </div>
  );
}
