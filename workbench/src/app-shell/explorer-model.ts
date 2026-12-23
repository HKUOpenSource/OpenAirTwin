import { ObservableStateAdapter } from "../runtime/observable-state.ts";
import { CommandBus, type AnyUiCommand } from "../runtime/ui-command.ts";
import {
  coordinates,
  explorer,
  search,
  type Access,
  type Bounds,
  type Estimate,
  type Job,
  type Library,
  type LibraryView,
  type Place,
  type Point,
  type Scene,
  type StorageSummary,
} from "./explorer-api.ts";

export type ExplorerPage = "confirm" | "library" | "review" | "edit";

export interface ExplorerMapSnapshot {
  readonly focus: { readonly point: Point; readonly zoom: number } | null;
  readonly bounds: Bounds | null;
  readonly center: Point | null;
  readonly first: Point | null;
  readonly hint: string;
  readonly selectable: boolean;
  readonly zoom: number;
  readonly offline: boolean;
}

export interface ExplorerStorageSnapshot {
  readonly summary: StorageSummary | null;
  readonly error: string;
  readonly clearing: boolean;
}

export interface ExplorerSnapshot {
  readonly open: boolean;
  readonly task: string;
  readonly library: Library | null;
  readonly latest: string | null;
  readonly view: LibraryView;
  readonly saved: boolean;
  readonly target: Scene | null;
  readonly error: string;
  readonly busy: string;
  readonly query: string;
  readonly places: readonly Place[];
  readonly label: string;
  readonly lat: string;
  readonly lon: string;
  readonly radius: string;
  readonly rectangle: boolean;
  readonly first: Point | null;
  readonly box: Bounds | null;
  readonly access: Access;
  readonly odbl: boolean;
  readonly refine: boolean;
  readonly review: Estimate | null;
  readonly focus: { readonly point: Point; readonly zoom: number } | null;
  readonly storage: ExplorerStorageSnapshot;
  readonly point: Point | null;
  readonly metres: number;
  readonly valid: boolean;
  readonly bounds: Bounds | null;
  readonly side: string;
  readonly hint: string;
  readonly working: boolean;
  readonly active: Scene | null;
  readonly home: Scene | null;
  readonly inHongKong: boolean;
  readonly sceneLabel: string;
  readonly page: ExplorerPage;
  readonly details: Scene | null;
  readonly disabled: boolean;
  readonly map: ExplorerMapSnapshot;
  readonly scrollToken: number;
}

export interface ExplorerModel {
  readonly store: ObservableStateAdapter<ExplorerSnapshot>;
  readonly dispose: () => void;
}

type RawView =
  { kind: "storage" } | { kind: "details" | "rename"; key: string } | null;

interface ExplorerState {
  open: boolean;
  library: Library | null;
  latest: string | null;
  view: RawView;
  saved: boolean;
  target: string | null;
  error: string;
  busy: string;
  query: string;
  places: Place[];
  label: string;
  lat: string;
  lon: string;
  radius: string;
  rectangle: boolean;
  first: Point | null;
  box: Bounds | null;
  access: Access;
  odbl: boolean;
  refine: boolean;
  review: Estimate | null;
  focus: { point: Point; zoom: number } | null;
  storage: {
    summary: StorageSummary | null;
    error: string;
    clearing: boolean;
  };
  mapZoom: number;
  mapOffline: boolean;
  scrollToken: number;
}

function message(error: unknown) {
  return error instanceof Error
    ? error.message
    : "Could not contact the scene server.";
}

function isWorking(library: Library | null) {
  return (
    library?.job?.status === "preparing" ||
    library?.job?.status === "cancelling"
  );
}

function resolveView(view: RawView, library: Library | null): LibraryView {
  if (!view) return null;
  if (view.kind === "storage") return { kind: "storage" };
  const scene = library?.scenes.find((item) => item.key === view.key);
  return scene ? { kind: view.kind, scene } : null;
}

function computeSnapshot(state: ExplorerState): ExplorerSnapshot {
  const library = state.library;
  const job = library?.job;
  const working = isWorking(library);
  const active =
    library?.scenes.find((scene) => scene.key === library.active) ?? null;
  const home =
    library?.scenes.find((scene) => scene.provider === "open3dhk") ?? null;
  const target = state.target
    ? (library?.scenes.find((scene) => scene.key === state.target) ?? null)
    : null;
  const view = resolveView(state.view, library);
  const point = coordinates(state.lat, state.lon);
  const metres = Number(state.radius);
  const valid = state.rectangle
    ? Boolean(state.box)
    : Boolean(point && metres >= 1 && metres <= 10000);
  const delta = metres / 111320;
  const dx = delta / Math.cos(((point?.[0] ?? 0) * Math.PI) / 180);
  const bounds: Bounds | null =
    state.review?.bounds ??
    (state.rectangle
      ? state.box
      : point && valid
        ? [point[1] - dx, point[0] - delta, point[1] + dx, point[0] + delta]
        : null);
  const side =
    metres >= 500 ? String(metres / 500) + " km" : String(metres * 2) + " m";
  const hint = state.rectangle
    ? state.first
      ? "Select the opposite corner"
      : state.box
        ? "Click to redraw"
        : "Select the first corner"
    : valid
      ? side + " square"
      : "Click to set the centre";
  const disabled = Boolean(state.busy);
  const page: ExplorerPage = target
    ? "confirm"
    : state.saved
      ? "library"
      : state.review
        ? "review"
        : "edit";
  const details =
    page === "library" && view?.kind === "details" ? view.scene : null;
  const inHongKong = Boolean(
    home &&
    point &&
    point[0] > 22.14 &&
    point[0] < 22.58 &&
    point[1] > 113.8 &&
    point[1] < 114.45,
  );
  const sceneLabel =
    state.label.trim() ||
    (point ? point[0].toFixed(5) + ", " + point[1].toFixed(5) : "New scene");
  const task =
    job && (job.status === "preparing" || job.status === "cancelling")
      ? String(Math.floor(job.progress * 100)) + "%"
      : job?.status === "ready" && library?.active !== job.key
        ? "Ready"
        : "";
  const map: ExplorerMapSnapshot = {
    focus: state.focus,
    bounds: state.saved || target ? (details?.bounds ?? null) : bounds,
    center:
      target || details
        ? (state.focus?.point ?? null)
        : state.saved || (state.rectangle && !state.box)
          ? null
          : point,
    first: page === "edit" ? state.first : null,
    hint: page === "edit" ? hint : "",
    selectable: page === "edit" && !disabled,
    zoom: state.mapZoom,
    offline: state.mapOffline,
  };
  return {
    open: state.open,
    task,
    library,
    latest: state.latest,
    view,
    saved: state.saved,
    target,
    error: state.error,
    busy: state.busy,
    query: state.query,
    places: state.places,
    label: state.label,
    lat: state.lat,
    lon: state.lon,
    radius: state.radius,
    rectangle: state.rectangle,
    first: state.first,
    box: state.box,
    access: state.access,
    odbl: state.odbl,
    refine: state.refine,
    review: state.review,
    focus: state.focus,
    storage: state.storage,
    point,
    metres,
    valid,
    bounds,
    side,
    hint,
    working,
    active,
    home,
    inHongKong,
    sceneLabel,
    page,
    details,
    disabled,
    map,
    scrollToken: state.scrollToken,
  };
}

function recordOf(command: AnyUiCommand): Record<string, unknown> {
  const payload = command.payload;
  return typeof payload === "object" && payload !== null
    ? (payload as Record<string, unknown>)
    : {};
}

function textValue(value: unknown) {
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean")
    return String(value);
  return "";
}

function pointValue(value: unknown): Point | null {
  return Array.isArray(value) &&
    value.length === 2 &&
    typeof value[0] === "number" &&
    typeof value[1] === "number"
    ? [value[0], value[1]]
    : null;
}

export function createExplorerModel({
  commandBus,
}: {
  readonly commandBus: CommandBus;
}): ExplorerModel {
  const state: ExplorerState = {
    open: false,
    library: null,
    latest: null,
    view: null,
    saved: false,
    target: null,
    error: "",
    busy: "",
    query: "",
    places: [],
    label: "",
    lat: "",
    lon: "",
    radius: "1000",
    rectangle: false,
    first: null,
    box: null,
    access: "on_demand",
    odbl: true,
    refine: true,
    review: null,
    focus: null,
    storage: { summary: null, error: "", clearing: false },
    mapZoom: 2,
    mapOffline: false,
    scrollToken: 0,
  };
  let snapshot = computeSnapshot(state);
  const store = new ObservableStateAdapter<ExplorerSnapshot>(() => snapshot);
  let disposed = false;
  let refreshing = false;
  let refreshAgain = false;
  let pollTimer: number | null = null;

  function isDisposed() {
    return disposed;
  }

  function publish() {
    if (disposed) return;
    snapshot = computeSnapshot(state);
    store.refresh();
  }

  function clearPoll() {
    if (pollTimer !== null) {
      window.clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function schedulePoll(delay: number) {
    clearPoll();
    pollTimer = window.setTimeout(() => {
      pollTimer = null;
      void refreshLibrary();
    }, delay);
  }

  async function refreshLibrary(): Promise<void> {
    if (disposed) return;
    if (refreshing) {
      refreshAgain = true;
      return;
    }
    refreshing = true;
    try {
      const next = await explorer<Library>();
      if (isDisposed()) return;
      state.library = next;
      publish();
      if (!state.open && !isWorking(next)) {
        clearPoll();
      } else if (isWorking(next)) {
        schedulePoll(1500);
      } else {
        const deadlines = (next.removed ?? []).flatMap((item) =>
          item.remaining_ms === null ? [] : [item.remaining_ms],
        );
        if (deadlines.length) schedulePoll(Math.min(...deadlines) + 50);
        else clearPoll();
      }
    } catch (reason) {
      if (isDisposed()) return;
      state.error = message(reason);
      publish();
      if (state.open || isWorking(state.library)) schedulePoll(1500);
      else clearPoll();
    } finally {
      refreshing = false;
      if (refreshAgain && !isDisposed()) {
        refreshAgain = false;
        void refreshLibrary();
      }
    }
  }

  function invalidate() {
    state.review = null;
    state.error = "";
  }

  function setPoint(point: Point) {
    state.lat = point[0].toFixed(6);
    state.lon = point[1].toFixed(6);
  }

  function locate(point: Point, zoom = 14) {
    state.focus = { point, zoom };
  }

  function choosePlace(place: Place) {
    invalidate();
    state.rectangle = false;
    state.first = null;
    state.box = null;
    state.places = [];
    state.query = place.label;
    state.label = (place.label.split(",")[0] ?? "").slice(0, 80);
    setPoint(place.point);
    locate(place.point);
  }

  function select(point: Point) {
    if (state.busy || state.target || state.saved || state.review) return;
    invalidate();
    state.places = [];
    if (!state.rectangle) {
      setPoint(point);
      return;
    }
    if (!state.first) {
      state.box = null;
      state.first = point;
      return;
    }
    const first = state.first;
    state.first = null;
    if (Math.abs(point[1] - first[1]) > 180) {
      state.error = "Choose an area on one side of the date line.";
      return;
    }
    setPoint([(point[0] + first[0]) / 2, (point[1] + first[1]) / 2]);
    state.box = [
      Math.min(point[1], first[1]),
      Math.min(point[0], first[0]),
      Math.max(point[1], first[1]),
      Math.max(point[0], first[0]),
    ];
  }

  function changeShape(value: string) {
    invalidate();
    state.rectangle = value === "rectangle";
    state.first = null;
    state.box = null;
  }

  function updateField(field: string, value: unknown) {
    switch (field) {
      case "label":
        invalidate();
        state.label = textValue(value).slice(0, 80);
        break;
      case "lat":
        invalidate();
        state.lat = textValue(value);
        break;
      case "lon":
        invalidate();
        state.lon = textValue(value);
        break;
      case "radius":
        invalidate();
        state.radius = textValue(value);
        break;
      case "access":
        invalidate();
        state.access = value === "full" ? "full" : "on_demand";
        break;
      case "odbl":
        invalidate();
        state.odbl = Boolean(value);
        break;
      case "refine":
        invalidate();
        state.refine = Boolean(value);
        break;
      default:
        break;
    }
  }

  async function run(label: string, task: () => Promise<void>) {
    if (state.busy) return;
    state.busy = label;
    state.error = "";
    publish();
    try {
      await task();
    } catch (reason) {
      state.error = message(reason);
    } finally {
      state.busy = "";
      publish();
    }
  }

  function find() {
    const query = state.query.trim();
    if (!query) return;
    void run("Searching…", async () => {
      state.places = [];
      publish();
      const results = await search(query);
      const firstResult = results[0];
      if (!firstResult) throw new Error("No matches. Try coordinates.");
      if (results.length === 1) choosePlace(firstResult);
      else state.places = results;
      publish();
    });
  }

  function showReview() {
    void run("Checking sources…", async () => {
      const point = coordinates(state.lat, state.lon);
      const estimate = await explorer<Estimate>("/estimate", {
        label: state.label,
        access: state.access,
        refine: state.refine,
        ...(state.access === "full" ? { include_odbl: state.odbl } : {}),
        ...(state.rectangle
          ? { bbox: state.box }
          : {
              lat: Number(state.lat),
              lon: Number(state.lon),
              radius_m: Number(state.radius),
            }),
      });
      if (
        estimate.access !== state.access ||
        estimate.refine !== state.refine
      ) {
        throw new Error(
          "Server does not support this selection. Update it and review again.",
        );
      }
      state.review = estimate;
      if (point)
        locate(
          point,
          Math.min(
            16,
            Math.max(
              9,
              Math.floor(
                14 -
                  Math.log2(
                    Math.max(1, (estimate.bounds[3] - estimate.bounds[1]) * 55),
                  ),
              ),
            ),
          ),
        );
      publish();
    });
  }

  function jobAction(cancel: boolean) {
    void run(cancel ? "Stopping…" : "Starting…", async () => {
      const id = state.library?.job?.id;
      const next = cancel
        ? await explorer<Job>("/cancel", { id })
        : state.review && !state.review.ready
          ? await explorer<Job>("/prepare", { token: state.review.token })
          : null;
      if (!next) return;
      if (state.library) state.library = { ...state.library, job: next };
      state.review = null;
      state.view = null;
      state.saved = true;
      publish();
      void refreshLibrary();
    });
  }

  function changeLibrary(
    action: "hide" | "delete" | "restore" | "rename",
    payload: Record<string, unknown>,
  ) {
    if (!state.library) return;
    void run("Updating scenes…", async () => {
      try {
        const next = await explorer<Library & { token: string | null }>(
          "/" + action,
          { ...payload, version: state.library?.version },
        );
        state.library = next;
        state.latest = next.token ?? null;
        state.view = null;
        state.review = null;
        publish();
      } finally {
        state.scrollToken += 1;
        publish();
        if (state.open || isWorking(state.library)) void refreshLibrary();
      }
    });
  }

  function manage(key: string) {
    const scene = state.library?.scenes.find((item) => item.key === key);
    if (scene?.removal)
      changeLibrary(scene.removal, {
        key: scene.key,
        generation: scene.generation,
      });
  }

  function renameScene(key: string, name: string) {
    const scene = state.library?.scenes.find((item) => item.key === key);
    if (!scene) return;
    changeLibrary("rename", {
      key: scene.key,
      generation: scene.generation,
      previous: scene.label,
      label: name,
    });
  }

  function restoreScene(token: string) {
    changeLibrary("restore", { token });
  }

  function chooseScene(key: string) {
    const scene = state.library?.scenes.find((item) => item.key === key);
    if (!scene) return;
    state.latest = null;
    state.error = "";
    state.target = scene.key;
    const center: Point = scene.center
      ? [scene.center[1], scene.center[0]]
      : [22.32, 114.17];
    locate(center, scene.center ? 13 : 10);
    publish();
  }

  function navigateView(payload: Record<string, unknown>) {
    const kind = payload.kind;
    if (kind === null || kind === undefined) {
      state.view = null;
    } else if (kind === "storage") {
      state.view = { kind: "storage" };
    } else if (
      (kind === "details" || kind === "rename") &&
      typeof payload.key === "string"
    ) {
      state.view = { kind, key: payload.key };
    }
    state.error = "";
    state.scrollToken += 1;
    publish();
  }

  function showPage(value: string) {
    if (state.busy) return;
    const current = coordinates(state.lat, state.lon);
    if (value === "edit" && current && (state.target || state.saved))
      locate(current);
    state.latest = null;
    state.view = null;
    state.saved = value === "library";
    state.target = null;
    state.error = "";
    publish();
    if (value === "library") void refreshLibrary();
  }

  function activate() {
    const target = state.target
      ? state.library?.scenes.find((scene) => scene.key === state.target)
      : null;
    const version = state.library?.version;
    if (!target || !version) return;
    void run("Opening scene…", async () => {
      await explorer("/activate", { key: target.key, version });
      window.location.reload();
    });
  }

  async function refreshStorage() {
    state.storage = { summary: null, error: "", clearing: false };
    publish();
    try {
      const summary = await explorer<StorageSummary>("/storage");
      state.storage = { summary, error: "", clearing: false };
    } catch (reason) {
      state.storage = {
        summary: null,
        error: message(reason),
        clearing: false,
      };
    }
    publish();
  }

  async function clearStorage() {
    const summary = state.storage.summary;
    if (!summary || state.storage.clearing || isWorking(state.library)) return;
    state.storage = { ...state.storage, clearing: true };
    publish();
    try {
      const result = await explorer<StorageSummary>("/clear-cache", {
        version: summary.version,
        revision: summary.revision,
      });
      state.storage = { summary: result, error: "", clearing: false };
      invalidate();
    } catch (reason) {
      state.storage = {
        summary: null,
        error: message(reason),
        clearing: false,
      };
    }
    publish();
  }

  const handlers: Record<
    string,
    (payload: Record<string, unknown>) => void | Promise<void>
  > = {
    "explorer.open": () => {
      state.open = true;
      publish();
      clearPoll();
      void refreshLibrary();
    },
    "explorer.close": () => {
      state.view = null;
      state.latest = null;
      state.open = false;
      publish();
      if (isWorking(state.library)) void refreshLibrary();
      else clearPoll();
    },
    "explorer.search.query": (payload) => {
      state.query = textValue(payload.query);
      state.places = [];
      publish();
    },
    "explorer.search.submit": () => {
      find();
    },
    "explorer.place.select": (payload) => {
      const place = state.places[Number(payload.index)];
      if (!place) return;
      choosePlace(place);
      publish();
    },
    "explorer.selection.update": (payload) => {
      updateField(textValue(payload.field), payload.value);
      publish();
    },
    "explorer.shape.select": (payload) => {
      changeShape(textValue(payload.value));
      publish();
    },
    "explorer.area.locate": () => {
      const point = coordinates(state.lat, state.lon);
      if (!point) return;
      locate(point);
      publish();
    },
    "explorer.review.submit": () => {
      showReview();
    },
    "explorer.review.edit": () => {
      invalidate();
      publish();
    },
    "explorer.job.start": () => {
      jobAction(false);
    },
    "explorer.job.cancel": () => {
      jobAction(true);
    },
    "explorer.scene.switch": () => {
      activate();
    },
    "explorer.scene.back": () => {
      state.target = null;
      state.error = "";
      const point = coordinates(state.lat, state.lon);
      if (!state.saved && point) locate(point);
      publish();
    },
    "explorer.library.page": (payload) => {
      showPage(textValue(payload.value));
    },
    "explorer.library.view": (payload) => {
      navigateView(payload);
    },
    "explorer.library.refresh": () => {
      void refreshLibrary();
    },
    "explorer.library.choose": (payload) => {
      chooseScene(textValue(payload.key));
    },
    "explorer.library.manage": (payload) => {
      manage(textValue(payload.key));
    },
    "explorer.library.rename": (payload) => {
      renameScene(textValue(payload.key), textValue(payload.name));
    },
    "explorer.library.restore": (payload) => {
      restoreScene(textValue(payload.token));
    },
    "explorer.storage.refresh": () => {
      void refreshStorage();
    },
    "explorer.storage.clear": () => {
      void clearStorage();
    },
    "explorer.map.select": (payload) => {
      const point = pointValue(payload.point);
      if (!point) return;
      select(point);
      publish();
    },
    "explorer.map.zoom": (payload) => {
      const zoom = Number(payload.zoom);
      if (!Number.isFinite(zoom)) return;
      state.mapZoom = zoom;
      publish();
    },
    "explorer.map.status": (payload) => {
      state.mapOffline = Boolean(payload.offline);
      publish();
    },
  };
  const unsubscribes = Object.entries(handlers).map(([name, handler]) =>
    commandBus.subscribe(name, (command) => handler(recordOf(command))),
  );

  return {
    store,
    dispose() {
      if (disposed) return;
      disposed = true;
      clearPoll();
      for (const unsubscribe of unsubscribes) unsubscribe();
      store.dispose();
    },
  };
}
