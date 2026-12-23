export type ImperativeHostKey =
  | "view"
  | "entryMapScene"
  | "entryMapFigure"
  | "entryMapViewport"
  | "linkTapChart"
  | "mobilityTimelineCanvas"
  | "radarAssetPreviewCanvas"
  | "radarRdCanvas"
  | "radarRangeCanvas"
  | "worldMap";

export interface ImperativeHostRegistry {
  readonly register: (key: ImperativeHostKey, element: Element | null) => void;
  readonly get: (key: ImperativeHostKey) => Element | null;
  readonly require: (key: ImperativeHostKey) => Element;
  readonly subscribe: (
    key: ImperativeHostKey,
    listener: (element: Element | null) => void,
  ) => () => void;
  readonly clear: () => void;
}

export function createImperativeHostRegistry(): ImperativeHostRegistry {
  const hosts = new Map<ImperativeHostKey, Element>();
  const listeners = new Map<
    ImperativeHostKey,
    Set<(element: Element | null) => void>
  >();
  function notify(key: ImperativeHostKey, element: Element | null) {
    for (const listener of [...(listeners.get(key) ?? [])]) {
      listener(element);
    }
  }
  return {
    register(key, element) {
      if (element) {
        hosts.set(key, element);
      } else {
        hosts.delete(key);
      }
      notify(key, element);
    },
    get(key) {
      return hosts.get(key) ?? null;
    },
    require(key) {
      const value = hosts.get(key);
      if (!value) {
        throw new Error(`Imperative host is not mounted: ${key}`);
      }
      return value;
    },
    subscribe(key, listener) {
      const keyListeners = listeners.get(key) ?? new Set();
      keyListeners.add(listener);
      listeners.set(key, keyListeners);
      listener(hosts.get(key) ?? null);
      return () => {
        keyListeners.delete(listener);
        if (keyListeners.size === 0) listeners.delete(key);
      };
    },
    clear() {
      hosts.clear();
      for (const key of [...listeners.keys()]) notify(key, null);
    },
  };
}
