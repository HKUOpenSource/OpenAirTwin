import type { ObservableStateAdapter } from "../runtime/observable-state.ts";
import type { CommandBus } from "../runtime/ui-command.ts";
import { minZoom, WorldMapEngine } from "../runtime/world-map.ts";
import type { ExplorerSnapshot } from "./explorer-model.ts";

export interface WorldMapController {
  readonly attach: (host: Element) => void;
  readonly detach: () => void;
  readonly dispose: () => void;
}

export function createWorldMapController({
  store,
  commandBus,
}: {
  readonly store: ObservableStateAdapter<ExplorerSnapshot>;
  readonly commandBus: CommandBus;
}): WorldMapController {
  let engine: WorldMapEngine | null = null;
  let attached: Element | null = null;
  let disposed = false;
  let unsubscribeStore: (() => void) | null = null;
  let unsubscribeCommands: (() => void)[] = [];

  function send(name: string, payload: unknown) {
    if (disposed) return;
    void commandBus.dispatch({ name, payload }).catch((reason: unknown) => {
      console.error("[explorer-map]", reason);
    });
  }

  function detach() {
    unsubscribeStore?.();
    unsubscribeStore = null;
    for (const unsubscribe of unsubscribeCommands) unsubscribe();
    unsubscribeCommands = [];
    engine?.dispose();
    engine = null;
    attached = null;
  }

  function attach(host: Element) {
    if (disposed || attached === host) return;
    if (!(host instanceof HTMLElement)) return;
    detach();
    attached = host;
    engine = new WorldMapEngine(host, {
      onSelect: (point) => {
        send("explorer.map.select", { point });
      },
      onZoom: (zoom) => {
        send("explorer.map.zoom", { zoom });
      },
      onStatus: (offline) => {
        send("explorer.map.status", { offline });
      },
    });
    send("explorer.map.zoom", { zoom: minZoom });
    send("explorer.map.status", { offline: false });
    engine.update(store.getSnapshot().map);
    unsubscribeStore = store.subscribe(() => {
      engine?.update(store.getSnapshot().map);
    });
    unsubscribeCommands = [
      commandBus.subscribe("explorer.map.worldView", () => {
        engine?.worldView();
      }),
      commandBus.subscribe("explorer.map.zoomIn", () => {
        engine?.zoomIn();
      }),
      commandBus.subscribe("explorer.map.zoomOut", () => {
        engine?.zoomOut();
      }),
    ];
  }

  return {
    attach,
    detach,
    dispose() {
      if (disposed) return;
      disposed = true;
      detach();
    },
  };
}
