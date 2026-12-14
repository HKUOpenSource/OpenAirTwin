import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import { CheckboxInput } from "@astryxdesign/core/CheckboxInput";
import { Divider } from "@astryxdesign/core/Divider";
import { IconButton } from "@astryxdesign/core/IconButton";
import {
  SegmentedControl,
  SegmentedControlItem,
} from "@astryxdesign/core/SegmentedControl";
import { StatusDot } from "@astryxdesign/core/StatusDot";
import { Tab, TabList } from "@astryxdesign/core/TabList";
import { Text } from "@astryxdesign/core/Text";
import { TextInput } from "@astryxdesign/core/TextInput";
import {
  ArrowRight,
  Crosshair,
  FolderOpen,
  Globe2,
  LocateFixed,
  MapPin,
  Scan,
  Search,
  X,
} from "lucide-react";
import {
  Corners,
  Preparation,
  ReviewSummary,
  SearchResults,
  SwitchSummary,
} from "./ExplorerPanels.tsx";
import { LibraryPanel, type LibraryView } from "./LibraryPanel.tsx";
import { WorldMap } from "./WorldMap.tsx";
import {
  coordinates,
  sceneName,
  explorer,
  search,
  type Access,
  type Bounds,
  type Estimate,
  type Job,
  type Library,
  type Place,
  type Point,
  type Scene,
  type Removal,
} from "./explorer-api.ts";

interface Props {
  open: boolean;
  close: () => void;
  report: (value: string) => void;
}

function message(error: unknown) {
  return error instanceof Error
    ? error.message
    : "Could not contact the scene server.";
}

export default function SceneExplorer({ open, close, report }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const [library, setLibrary] = useState<Library | null>(null);
  const [latest, setLatest] = useState<string | null>(null);
  const [libraryView, setLibraryView] = useState<LibraryView>(null);
  const [saved, setSaved] = useState(false);
  const [target, setTarget] = useState<Scene | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [query, setQuery] = useState("");
  const [places, setPlaces] = useState<Place[]>([]);
  const [label, setLabel] = useState("");
  const [lat, setLat] = useState("");
  const [lon, setLon] = useState("");
  const [radius, setRadius] = useState("1000");
  const [rectangle, setRectangle] = useState(false);
  const [first, setFirst] = useState<Point | null>(null);
  const [box, setBox] = useState<Bounds | null>(null);
  const [access, setAccess] = useState<Access>("on_demand");
  const [odbl, setOdbl] = useState(true);
  const [refine, setRefine] = useState(true);
  const [review, setReview] = useState<Estimate | null>(null);
  const [focus, setFocus] = useState<{ point: Point; zoom: number } | null>(
    null,
  );
  const [revision, setRevision] = useState(0);
  const job = library?.job;
  const working = job?.status === "preparing" || job?.status === "cancelling";
  const active = library?.scenes.find((s) => s.key === library.active);
  const home = library?.scenes.find((s) => s.provider === "open3dhk");
  const point = coordinates(lat, lon);
  const metres = Number(radius);
  const valid = rectangle
    ? Boolean(box)
    : point && metres >= 1 && metres <= 10000;
  const delta = metres / 111320;
  const dx = delta / Math.cos(((point?.[0] ?? 0) * Math.PI) / 180);
  const bounds: Bounds | null =
    review?.bounds ??
    (rectangle
      ? box
      : point && valid
        ? [point[1] - dx, point[0] - delta, point[1] + dx, point[0] + delta]
        : null);
  const side =
    metres >= 500 ? String(metres / 500) + " km" : String(metres * 2) + " m";
  const hint = rectangle
    ? first
      ? "Select the opposite corner"
      : box
        ? "Click to redraw"
        : "Select the first corner"
    : valid
      ? side + " square"
      : "Click to set the centre";

  useLayoutEffect(() => {
    const node = dialog.current;
    if (!node || !open) return;
    node.showModal();
    return () => {
      node.close();
    };
  }, [open]);
  useEffect(() => {
    if (!open && !working) return;
    let live = true;
    let timer: number | undefined;
    async function refresh() {
      try {
        const next = await explorer<Library>();
        if (!live) return;
        setLibrary(next);
        const task = next.job;
        const running =
          task?.status === "preparing" || task?.status === "cancelling";
        report(
          running
            ? String(Math.floor(task.progress * 100)) + "%"
            : task?.status === "ready" && next.active !== task.key
              ? "Ready"
              : "",
        );
        if (!running) {
          const deadlines = (next.removed ?? []).flatMap((item) =>
            item.remaining_ms === null ? [] : [item.remaining_ms],
          );
          if (deadlines.length)
            timer = window.setTimeout(
              () => {
                void refresh();
              },
              Math.min(...deadlines) + 50,
            );
          return;
        }
      } catch (reason) {
        if (!live) return;
        setError(message(reason));
      }
      timer = window.setTimeout(() => {
        void refresh();
      }, 1500);
    }
    void refresh();
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [open, working, revision, report]);

  function invalidate() {
    setReview(null);
    setError("");
  }
  function locate(p: Point, zoom = 14) {
    setFocus({ point: p, zoom });
  }
  function setPoint(p: Point) {
    setLat(p[0].toFixed(6));
    setLon(p[1].toFixed(6));
  }
  function choosePlace(place: Place) {
    invalidate();
    setRectangle(false);
    setFirst(null);
    setBox(null);
    setPlaces([]);
    setQuery(place.label);
    setLabel((place.label.split(",")[0] ?? "").slice(0, 80));
    setPoint(place.point);
    locate(place.point);
  }
  function select(p: Point) {
    if (busy || target || saved || review) return;
    invalidate();
    setPlaces([]);
    if (!rectangle) {
      setPoint(p);
      return;
    }
    if (!first) {
      setBox(null);
      setFirst(p);
      return;
    }
    setFirst(null);
    if (Math.abs(p[1] - first[1]) > 180) {
      setError("Choose an area on one side of the date line.");
      return;
    }
    setPoint([(p[0] + first[0]) / 2, (p[1] + first[1]) / 2]);
    setBox([
      Math.min(p[1], first[1]),
      Math.min(p[0], first[0]),
      Math.max(p[1], first[1]),
      Math.max(p[0], first[0]),
    ]);
  }
  function navigate(view: LibraryView) {
    setLibraryView(view);
    setError("");
    panel.current?.scrollTo({ top: 0 });
    if (view?.kind === "details") {
      const { center, bounds } = view.scene;
      const zoom = bounds
        ? Math.min(
            16,
            Math.max(
              9,
              Math.floor(
                13 - Math.log2(Math.max(1, (bounds[3] - bounds[1]) * 55)),
              ),
            ),
          )
        : 13;
      locate(
        center ? [center[1], center[0]] : [22.32, 114.17],
        center ? zoom : 10,
      );
    }
  }
  function choose(scene: Scene) {
    setLatest(null);
    setError("");
    setTarget(scene);
    locate(
      scene.center ? [scene.center[1], scene.center[0]] : [22.32, 114.17],
      scene.center ? 13 : 10,
    );
  }
  async function run(action: string, task: () => Promise<void>) {
    if (busy) return;
    setBusy(action);
    setError("");
    try {
      await task();
    } catch (reason) {
      setError(message(reason));
    } finally {
      setBusy("");
    }
  }
  function find() {
    if (!query.trim()) return;
    void run("Searching…", async () => {
      setPlaces([]);
      const results = await search(query);
      const firstResult = results[0];
      if (!firstResult) throw new Error("No matches. Try coordinates.");
      if (results.length === 1) choosePlace(firstResult);
      else setPlaces(results);
    });
  }
  function showReview() {
    void run("Checking sources…", async () => {
      const estimate = await explorer<Estimate>("/estimate", {
        label,
        access,
        refine,
        ...(access === "full" ? { include_odbl: odbl } : {}),
        ...(rectangle
          ? { bbox: box }
          : { lat: Number(lat), lon: Number(lon), radius_m: metres }),
      });
      if (estimate.access !== access || estimate.refine !== refine) {
        throw new Error(
          "Server does not support this selection. Update it and review again.",
        );
      }
      setReview(estimate);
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
    });
  }
  function jobAction(cancel: boolean) {
    void run(cancel ? "Stopping…" : "Starting…", async () => {
      const next = cancel
        ? await explorer<Job>("/cancel", { id: job?.id })
        : review && !review.ready
          ? await explorer<Job>("/prepare", { token: review.token })
          : null;
      if (!next) return;
      setLibrary((current) => (current ? { ...current, job: next } : current));
      setReview(null);
      setLibraryView(null);
      setSaved(true);
      setRevision((value) => value + 1);
    });
  }
  function changeLibrary(
    action: "hide" | "delete" | "restore" | "rename",
    payload: object,
  ) {
    if (!library) return;
    void run("Updating scenes…", async () => {
      try {
        const next = await explorer<Library & { token: string | null }>(
          "/" + action,
          { ...payload, version: library.version },
        );
        setLibrary(next);
        setLatest(next.token);
        setLibraryView(null);
        setReview(null);
        if (!next.job) report("");
      } finally {
        // Keep Undo and failures visible even when editing a long list.
        panel.current?.scrollTo({ top: 0 });
        setRevision((value) => value + 1);
      }
    });
  }
  function manage(scene: Scene) {
    if (scene.removal)
      changeLibrary(scene.removal, {
        key: scene.key,
        generation: scene.generation,
      });
  }
  function rename(scene: Scene, name: string) {
    changeLibrary("rename", {
      key: scene.key,
      generation: scene.generation,
      previous: scene.label,
      label: name,
    });
  }
  function restore(item: Removal) {
    changeLibrary("restore", { token: item.token });
  }

  function activate() {
    if (!target || !library) return;
    void run("Opening scene…", async () => {
      await explorer("/activate", {
        key: target.key,
        version: library.version,
      });
      window.location.reload();
    });
  }
  if (!open) return null;
  const disabled = Boolean(busy);
  const page = target
    ? "confirm"
    : saved
      ? "library"
      : review
        ? "review"
        : "edit";
  const details =
    page === "library" && libraryView?.kind === "details"
      ? libraryView.scene
      : null;
  const inHongKong =
    home &&
    point &&
    point[0] > 22.14 &&
    point[0] < 22.58 &&
    point[1] > 113.8 &&
    point[1] < 114.45;
  const sceneLabel =
    label.trim() ||
    (point ? point.map((v) => v.toFixed(5)).join(", ") : "New scene");
  function showPage(value: string) {
    if (disabled) return;
    if (value === "edit" && point && (target || saved)) locate(point);
    setLatest(null);
    setLibraryView(null);
    setSaved(value === "library");
    setTarget(null);
    setError("");
    if (value === "library") setRevision((v) => v + 1);
  }
  function dismiss() {
    setLibraryView(null);
    setLatest(null);
    close();
  }
  function changeShape(next: string) {
    invalidate();
    setRectangle(next === "rectangle");
    setFirst(null);
    setBox(null);
  }

  function actions() {
    if (target)
      return (
        <>
          <Button
            label="Back"
            variant="secondary"
            isDisabled={disabled}
            onClick={() => {
              setTarget(null);
              setError("");
              if (!saved && point) locate(point);
            }}
          />
          <Button
            label="Switch scene"
            variant="primary"
            isLoading={disabled}
            onClick={activate}
          />
        </>
      );
    if (saved) return null;
    if (review)
      return (
        <>
          <Button
            label="Edit area"
            variant="secondary"
            isDisabled={disabled}
            onClick={invalidate}
          />
          {review.ready ? (
            <Button
              label="My scenes"
              variant="primary"
              onClick={() => {
                showPage("library");
              }}
            />
          ) : (
            <Button
              label={
                review.files === review.cached
                  ? "Prepare from cache"
                  : review.access === "on_demand"
                    ? "Prepare scene"
                    : "Download and prepare"
              }
              isLoading={disabled}
              variant="primary"
              isDisabled={working || !review.enough}
              onClick={() => {
                jobAction(false);
              }}
            />
          )}
        </>
      );
    return (
      <Button
        label="Review area"
        endContent={<ArrowRight size={16} />}
        width="100%"
        variant="primary"
        size="lg"
        isLoading={busy === "Checking sources…"}
        isDisabled={disabled || !valid || !library}
        onClick={showReview}
      />
    );
  }

  return (
    <dialog
      ref={dialog}
      className="oat-world"
      aria-label="Global Scene Explorer"
      onCancel={(e) => {
        e.preventDefault();
        dismiss();
      }}
    >
      <header className="oat-world-header">
        <Globe2 size={20} aria-hidden />
        <h1>Global Scene Explorer</h1>
        {active ? (
          <div className="oat-world-current">
            <StatusDot variant="success" label="Active scene" />
            <Text type="label" color="secondary" maxLines={1}>
              {sceneName(active)}
            </Text>
          </div>
        ) : null}
        <IconButton
          label="Close explorer"
          tooltip="Close"
          size="md"
          icon={<X size={18} />}
          variant="ghost"
          onClick={dismiss}
        />
      </header>
      <aside aria-label="Scene tools">
        <TabList
          role="tablist"
          aria-label="Explorer pages"
          value={saved ? "library" : "edit"}
          size="lg"
          layout="fill"
          hasDivider
          onChange={showPage}
        >
          <Tab
            value="edit"
            icon={<MapPin size={16} />}
            label="New area"
            panelId="explorer-edit"
          />
          <Tab
            value="library"
            icon={<FolderOpen size={16} />}
            label="My scenes"
            panelId="explorer-library"
          />
        </TabList>
        <div
          hidden
          role="tabpanel"
          id={saved ? "explorer-edit" : "explorer-library"}
          aria-label={saved ? "New area" : "My scenes"}
        />
        <div
          ref={panel}
          className="oat-world-scroll"
          data-page={
            page === "library" && libraryView ? libraryView.kind : page
          }
          role="tabpanel"
          aria-label={saved ? "My scenes" : "New area"}
          id={saved ? "explorer-library" : "explorer-edit"}
          key={page}
        >
          {error ? (
            <div role="alert">
              <Banner status="error" title={error} />
            </div>
          ) : null}
          {busy ? (
            <span className="oat-world-sr" role="status">
              {busy}
            </span>
          ) : null}
          {!target && job && (saved || working) ? (
            <Preparation
              job={job}
              disabled={disabled}
              cancel={() => {
                jobAction(true);
              }}
            />
          ) : null}
          {target ? (
            <SwitchSummary scene={target} />
          ) : saved ? (
            library ? (
              <LibraryPanel
                view={libraryView}
                navigate={navigate}
                library={library}
                latest={latest}
                restore={restore}
                disabled={disabled}
                choose={choose}
                manage={manage}
                rename={rename}
                onClear={invalidate}
              />
            ) : (
              <Text color="secondary">Loading scenes…</Text>
            )
          ) : review ? (
            <ReviewSummary
              review={review}
              odbl={review.access === "on_demand" || odbl}
              label={sceneLabel}
            />
          ) : (
            <>
              <section className="oat-world-group" aria-label="Place">
                <div className="oat-world-search">
                  <TextInput
                    label="Search worldwide"
                    isLabelHidden
                    placeholder="City, address or lat, lon"
                    width="100%"
                    size="lg"
                    value={query}
                    hasClear
                    isDisabled={disabled}
                    onChange={(v) => {
                      setQuery(v);
                      setPlaces([]);
                    }}
                    onEnter={find}
                  />
                  <IconButton
                    label="Find worldwide"
                    isLoading={busy === "Searching…"}
                    tooltip="Search"
                    size="lg"
                    variant="secondary"
                    icon={<Search size={17} />}
                    isDisabled={disabled || !query.trim()}
                    onClick={find}
                  />
                </div>
                {places.length ? (
                  <SearchResults places={places} choose={choosePlace} />
                ) : null}
              </section>
              <section className="oat-world-group" aria-label="Area">
                <SegmentedControl
                  label="Selection method"
                  value={rectangle ? "rectangle" : "radius"}
                  layout="fill"
                  size="md"
                  isDisabled={disabled}
                  onChange={changeShape}
                >
                  <SegmentedControlItem
                    value="radius"
                    label="Centre & radius"
                    icon={<LocateFixed size={15} />}
                  />
                  <SegmentedControlItem
                    value="rectangle"
                    label="Rectangle"
                    icon={<Scan size={15} />}
                  />
                </SegmentedControl>
                {rectangle ? (
                  <>
                    {box ? (
                      <Corners bounds={box} />
                    ) : (
                      <Text type="body" color="secondary">
                        {first
                          ? "Choose the opposite corner."
                          : "Pick two corners on the map."}
                      </Text>
                    )}
                    <div className="oat-world-line">
                      <Text type="supporting" color="secondary">
                        Up to 20 km per side
                      </Text>
                      {first || box ? (
                        <Button
                          label="Clear"
                          size="sm"
                          variant="ghost"
                          isDisabled={disabled}
                          onClick={() => {
                            changeShape("rectangle");
                          }}
                        />
                      ) : null}
                    </div>
                  </>
                ) : (
                  <>
                    <div className="oat-world-pair">
                      <TextInput
                        label="Latitude"
                        placeholder="−85 to 85"
                        width="100%"
                        value={lat}
                        isDisabled={disabled}
                        onChange={(v) => {
                          invalidate();
                          setLat(v);
                        }}
                      />
                      <TextInput
                        label="Longitude"
                        placeholder="−180 to 180"
                        width="100%"
                        value={lon}
                        isDisabled={disabled}
                        onChange={(v) => {
                          invalidate();
                          setLon(v);
                        }}
                      />
                    </div>
                    <div className="oat-world-pair">
                      <TextInput
                        label="Radius (m)"
                        labelTooltip="Square half-width, 1–10,000 m"
                        width="100%"
                        value={radius}
                        isDisabled={disabled}
                        onChange={(v) => {
                          invalidate();
                          setRadius(v);
                        }}
                      />
                      <Button
                        label="Locate"
                        width="100%"
                        variant="secondary"
                        icon={<Crosshair size={15} />}
                        isDisabled={!point || disabled}
                        onClick={() => {
                          if (point) locate(point);
                        }}
                      />
                    </div>
                    {!Number.isFinite(metres) ||
                    metres < 1 ||
                    metres > 10000 ? (
                      <span role="alert" className="oat-world-validation">
                        Enter 1–10,000 m.
                      </span>
                    ) : null}
                  </>
                )}
                {inHongKong && (!rectangle || box) ? (
                  <Button
                    label="Use Hong Kong LoD3"
                    variant="secondary"
                    isDisabled={disabled}
                    onClick={() => {
                      if (home.key === library?.active) close();
                      else choose(home);
                    }}
                  />
                ) : null}
              </section>
              <Divider />
              <section className="oat-world-group" aria-label="Scene details">
                <TextInput
                  label="Scene name"
                  placeholder="Use coordinates"
                  width="100%"
                  value={label}
                  isDisabled={disabled}
                  onChange={(v) => {
                    invalidate();
                    setLabel(v.slice(0, 80));
                  }}
                />
                <div className="oat-world-access">
                  <Text type="label">Data access</Text>
                  <SegmentedControl
                    label="Data access"
                    value={access}
                    layout="fill"
                    size="md"
                    isDisabled={disabled}
                    onChange={(next) => {
                      invalidate();
                      setAccess(next === "full" ? "full" : "on_demand");
                    }}
                  >
                    <SegmentedControlItem value="on_demand" label="On demand" />
                    <SegmentedControlItem value="full" label="Full download" />
                  </SegmentedControl>
                  <div className="oat-world-terms">
                    {access === "on_demand"
                      ? "Selected area via Source Cooperative · includes ODbL"
                      : "Official tiles · may require several GB"}
                  </div>
                </div>
                {access === "full" ? (
                  <CheckboxInput
                    label="Include ODbL footprints"
                    size="md"
                    value={odbl}
                    isDisabled={disabled}
                    onChange={(v) => {
                      invalidate();
                      setOdbl(v);
                    }}
                  />
                ) : null}
                <CheckboxInput
                  label="Refine footprints"
                  size="md"
                  value={refine}
                  isDisabled={disabled}
                  onChange={(v) => {
                    invalidate();
                    setRefine(v);
                  }}
                />
              </section>
            </>
          )}
        </div>
        {!saved || target ? (
          <footer className="oat-world-actions">{actions()}</footer>
        ) : null}
      </aside>
      <WorldMap
        focus={focus}
        bounds={saved || target ? (details?.bounds ?? null) : bounds}
        center={
          target || details
            ? (focus?.point ?? null)
            : saved || (rectangle && !box)
              ? null
              : point
        }
        first={page === "edit" ? first : null}
        hint={page === "edit" ? hint : ""}
        select={page === "edit" && !disabled ? select : null}
      />
    </dialog>
  );
}
