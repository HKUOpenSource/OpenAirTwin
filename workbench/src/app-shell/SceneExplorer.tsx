import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Button } from "@astryxdesign/core/Button";
import { IconButton } from "@astryxdesign/core/IconButton";
import { CheckboxInput } from "@astryxdesign/core/CheckboxInput";
import { TextInput } from "@astryxdesign/core/TextInput";
import {
  Globe2,
  Search,
  X,
  MapPin,
  FolderOpen,
  Scan,
  LocateFixed,
} from "lucide-react";
import { WorldMap } from "./WorldMap.tsx";
import {
  coordinates,
  displaySize,
  explorer,
  search,
  type Bounds,
  type Estimate,
  type Job,
  type Library,
  type Place,
  type Point,
  type Scene,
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

function SceneList({
  library,
  choose,
}: {
  library: Library;
  choose: (scene: Scene) => void;
}) {
  return (
    <div className="oat-world-stack">
      {library.scenes.map((scene) => (
        <div
          className="oat-world-card"
          key={scene.key}
          data-current={library.active === scene.key}
        >
          <strong>{scene.label}</strong>
          <p>
            {scene.provider === "open3dhk"
              ? "LoD3 · Local tiles and on-demand downloads"
              : (scene.buildings?.toLocaleString() ?? "–") +
                " buildings · " +
                String(scene.tiles) +
                " tiles"}
          </p>
          {scene.center ? (
            <p>
              {scene.center[1].toFixed(5)}, {scene.center[0].toFixed(5)}
            </p>
          ) : null}
          {library.active === scene.key ? (
            <b>Active scene</b>
          ) : (
            <Button
              size="sm"
              variant="secondary"
              label="Open scene"
              onClick={() => {
                choose(scene);
              }}
            />
          )}
        </div>
      ))}
    </div>
  );
}

export default function SceneExplorer({ open, close, report }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [library, setLibrary] = useState<Library | null>(null);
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
  const [odbl, setOdbl] = useState(true);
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
  const hint = target
    ? target.label
    : saved
      ? "Select a scene to locate it on the map"
      : rectangle
        ? first
          ? "Select the opposite corner"
          : box
            ? "Rectangle selected · Click to start again"
            : "Select the first corner"
        : "Click to place the centre of your scene";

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
        if (!running) return;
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
    if (busy || target) return;
    setSaved(false);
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
  function choose(scene: Scene) {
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
      if (!firstResult)
        throw new Error(
          "No places found. Try another name or enter coordinates.",
        );
      if (results.length === 1) choosePlace(firstResult);
      else setPlaces(results);
    });
  }
  function showReview() {
    void run("Checking sources…", async () => {
      const estimate = await explorer<Estimate>("/estimate", {
        label,
        include_odbl: odbl,
        ...(rectangle
          ? { bbox: box }
          : { lat: Number(lat), lon: Number(lon), radius_m: metres }),
      });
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
      setRevision((value) => value + 1);
    });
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
  const ready = library?.scenes.find(
    (s) => s.key === (review?.ready ? review.key : job?.key),
  );
  return (
    <dialog
      ref={dialog}
      className="oat-world oat-dense-surface"
      aria-label="Global Scene Explorer"
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
    >
      <header>
        <Globe2 size={21} />
        <h1>Global Scene Explorer</h1>
        <span>{active?.label}</span>
        <IconButton
          label="Close explorer"
          tooltip="Return to map"
          size="sm"
          icon={<X size={18} />}
          variant="ghost"
          onClick={close}
        />
      </header>
      <aside>
        <div className="oat-world-row">
          <Button
            label="New area"
            icon={<MapPin size={15} />}
            size="sm"
            variant={saved ? "ghost" : "secondary"}
            onClick={() => {
              setSaved(false);
              setTarget(null);
              setError("");
            }}
          />
          <Button
            label="My scenes"
            icon={<FolderOpen size={15} />}
            size="sm"
            variant={saved ? "secondary" : "ghost"}
            onClick={() => {
              setSaved(true);
              setTarget(null);
              setError("");
              setRevision((v) => v + 1);
            }}
          />
        </div>
        {error ? (
          <div role="alert" className="oat-world-alert">
            {error}
          </div>
        ) : null}
        {busy ? <p role="status">{busy}</p> : null}
        {target ? (
          <div className="oat-world-card">
            <strong>Open {target.label}?</strong>
            <p>
              This changes the shared server scene and resets this workspace,
              including device positions and results. Reload any other open
              tabs.
            </p>
            <div className="oat-world-row">
              <Button
                label="Back"
                size="sm"
                variant="secondary"
                isDisabled={disabled}
                onClick={() => {
                  setTarget(null);
                  setError("");
                }}
              />
              <Button
                label="Switch scene"
                size="sm"
                isDisabled={disabled}
                onClick={activate}
              />
            </div>
          </div>
        ) : (
          <>
            {job &&
            (working ||
              job.status === "failed" ||
              job.status === "cancelled" ||
              (job.status === "ready" &&
                ready &&
                ready.key !== library.active &&
                !review)) ? (
              <div className="oat-world-card" role="status">
                <strong>{job.label}</strong>
                {working ? <progress max={1} value={job.progress} /> : null}
                <p>
                  {working
                    ? String(Math.floor(job.progress * 100)) + "% · "
                    : ""}
                  {job.message}
                </p>
                {working ? (
                  <>
                    <p>You can close this window during preparation.</p>
                    <Button
                      label="Cancel preparation"
                      size="sm"
                      variant="secondary"
                      isDisabled={disabled || job.status === "cancelling"}
                      onClick={() => {
                        jobAction(true);
                      }}
                    />
                  </>
                ) : job.status === "ready" && ready ? (
                  <Button
                    label="Open prepared scene"
                    size="sm"
                    onClick={() => {
                      choose(ready);
                    }}
                  />
                ) : null}
              </div>
            ) : null}
            {saved ? (
              library ? (
                <SceneList library={library} choose={choose} />
              ) : (
                <p>Reading local scenes…</p>
              )
            ) : (
              <>
                <div className="oat-world-row">
                  <TextInput
                    label="Search worldwide"
                    isLabelHidden
                    placeholder="City, address or lat, lon"
                    size="sm"
                    width="100%"
                    value={query}
                    isDisabled={disabled}
                    onChange={(v) => {
                      setQuery(v);
                      setPlaces([]);
                    }}
                    onEnter={find}
                  />
                  <IconButton
                    label="Find worldwide"
                    tooltip="Search OpenStreetMap"
                    size="sm"
                    icon={<Search size={16} />}
                    isDisabled={disabled || !query.trim()}
                    onClick={find}
                  />
                </div>
                {places.length ? (
                  <div className="oat-world-stack">
                    {places.map((place) => (
                      <Button
                        key={place.point.join(",") + place.label}
                        label={place.label}
                        variant="secondary"
                        size="sm"
                        onClick={() => {
                          choosePlace(place);
                        }}
                      />
                    ))}
                  </div>
                ) : null}
                <div className="oat-world-row">
                  <Button
                    label="Centre & radius"
                    icon={<LocateFixed size={14} />}
                    size="sm"
                    variant={rectangle ? "ghost" : "secondary"}
                    isDisabled={disabled}
                    onClick={() => {
                      invalidate();
                      setRectangle(false);
                      setFirst(null);
                      setBox(null);
                    }}
                  />
                  <Button
                    label="Rectangle"
                    icon={<Scan size={14} />}
                    size="sm"
                    variant={rectangle ? "secondary" : "ghost"}
                    isDisabled={disabled}
                    onClick={() => {
                      invalidate();
                      setRectangle(true);
                      setFirst(null);
                      setBox(null);
                    }}
                  />
                </div>
                {rectangle ? (
                  <p>
                    {box
                      ? box.map((x) => x.toFixed(5)).join(", ")
                      : "Click two opposite corners on the map. Up to 20 km per side."}
                  </p>
                ) : (
                  <>
                    <div className="oat-world-row">
                      <TextInput
                        label="Latitude"
                        width="100%"
                        size="sm"
                        value={lat}
                        isDisabled={disabled}
                        onChange={(v) => {
                          invalidate();
                          setLat(v);
                        }}
                      />
                      <TextInput
                        label="Longitude"
                        width="100%"
                        size="sm"
                        value={lon}
                        isDisabled={disabled}
                        onChange={(v) => {
                          invalidate();
                          setLon(v);
                        }}
                      />
                    </div>
                    <div className="oat-world-row">
                      <TextInput
                        label="Radius (m)"
                        width="100%"
                        size="sm"
                        value={radius}
                        isDisabled={disabled}
                        onChange={(v) => {
                          invalidate();
                          setRadius(v);
                        }}
                      />
                      <Button
                        label="Locate"
                        size="sm"
                        variant="secondary"
                        isDisabled={!point || disabled}
                        onClick={() => {
                          if (point) locate(point);
                        }}
                      />
                    </div>
                    <p>WGS84 · Square half-width, 1–10,000 m</p>
                  </>
                )}
                <TextInput
                  label="Scene name"
                  placeholder="Defaults to coordinates"
                  width="100%"
                  size="sm"
                  value={label}
                  isDisabled={disabled}
                  onChange={(v) => {
                    invalidate();
                    setLabel(v.slice(0, 80));
                  }}
                />
                <CheckboxInput
                  label="Include ODbL footprints"
                  size="sm"
                  value={odbl}
                  isDisabled={disabled}
                  onChange={(v) => {
                    invalidate();
                    setOdbl(v);
                  }}
                />
                <p>
                  <a
                    href="https://huggingface.co/datasets/zhu-xlab/GBA.LoD1"
                    target="_blank"
                    rel="noreferrer"
                  >
                    GlobalBuildingAtlas
                  </a>{" "}
                  · CC BY-NC 4.0
                  {odbl ? (
                    <>
                      {" "}
                      +{" "}
                      <a
                        href="https://huggingface.co/datasets/zhu-xlab/GBA.ODbLPolygon"
                        target="_blank"
                        rel="noreferrer"
                      >
                        ODbL 1.0
                      </a>
                    </>
                  ) : null}
                  . Non-commercial use. Full 5° source tiles may require several
                  GB.
                </p>
                {review ? (
                  review.ready ? (
                    <div className="oat-world-card">
                      <strong>Already prepared</strong>
                      <Button
                        label="View my scenes"
                        size="sm"
                        onClick={() => {
                          setSaved(true);
                          setRevision((v) => v + 1);
                        }}
                      />
                    </div>
                  ) : (
                    <div className="oat-world-card">
                      <strong>
                        {review.unknown
                          ? "Size partly unknown"
                          : displaySize(review.bytes) + " to download"}
                      </strong>
                      <p>{review.tiles.join(" · ")}</p>
                      <p>
                        {review.cached} of {review.files} files cached ·{" "}
                        {displaySize(review.free)} free
                      </p>
                      {review.unknown ? (
                        <p>
                          {displaySize(review.bytes)} known + {review.unknown}{" "}
                          unmeasured files. Check available space before
                          proceeding.
                        </p>
                      ) : null}
                      {!review.enough ? <p>Insufficient disk space.</p> : null}
                      <Button
                        label={
                          review.files === review.cached
                            ? "Prepare from cache"
                            : "Download and prepare"
                        }
                        size="sm"
                        isDisabled={disabled || working || !review.enough}
                        onClick={() => {
                          jobAction(false);
                        }}
                      />
                    </div>
                  )
                ) : (
                  <Button
                    label="Review area"
                    size="sm"
                    isDisabled={disabled || !valid || !library}
                    onClick={showReview}
                  />
                )}
                {home &&
                point &&
                point[0] > 22.14 &&
                point[0] < 22.58 &&
                point[1] > 113.8 &&
                point[1] < 114.45 ? (
                  <Button
                    label="Use Hong Kong LoD3"
                    size="sm"
                    variant="secondary"
                    onClick={() => {
                      if (home.key === library?.active) close();
                      else choose(home);
                    }}
                  />
                ) : null}
              </>
            )}
          </>
        )}
      </aside>
      <WorldMap
        focus={focus}
        bounds={saved || target ? null : bounds}
        center={saved || target || (rectangle && !box) ? null : point}
        first={saved || target ? null : first}
        hint={hint}
        select={select}
      />
    </dialog>
  );
}
