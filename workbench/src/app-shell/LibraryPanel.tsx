import { Fragment, useEffect, useState } from "react";
import { AlertDialog } from "@astryxdesign/core/AlertDialog";
import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import { Divider } from "@astryxdesign/core/Divider";
import { IconButton } from "@astryxdesign/core/IconButton";
import { MoreMenu } from "@astryxdesign/core/MoreMenu";
import { ProgressBar } from "@astryxdesign/core/ProgressBar";
import { Text } from "@astryxdesign/core/Text";
import { TextInput } from "@astryxdesign/core/TextInput";
import {
  ArrowUpDown,
  Check,
  ChevronLeft,
  ChevronRight,
  HardDrive,
  RefreshCw,
  Search,
} from "lucide-react";
import { Corners, RemovedScenes, SceneList } from "./ExplorerPanels.tsx";
import {
  displaySize,
  explorer,
  sceneName,
  type Library,
  type Removal,
  type Scene,
  type StorageSummary,
} from "./explorer-api.ts";

export type LibraryView =
  { kind: "storage" } | { kind: "details" | "rename"; scene: Scene } | null;

const orders = [
  "Default",
  "Name (A–Z)",
  "Largest first",
  "Most buildings",
] as const;
type Order = (typeof orders)[number];

interface Props {
  view: LibraryView;
  navigate: (view: LibraryView) => void;
  library: Library;
  disabled: boolean;
  latest: string | null;
  restore: (item: Removal) => void;
  manage: (scene: Scene) => void;
  rename: (scene: Scene, name: string) => void;
  choose: (scene: Scene) => void;
  onClear: () => void;
}

function filteredScenes(library: Library, query: string, order: Order) {
  const term = query.trim().toLocaleLowerCase();
  const ready = library.job?.status === "ready" ? library.job.key : null;
  return library.scenes
    .filter((scene) =>
      [sceneName(scene), scene.provider, ...(scene.source_tiles ?? [])].some(
        (value) => value.toLocaleLowerCase().includes(term),
      ),
    )
    .sort((a, b) => {
      switch (order) {
        case "Default":
          return Number(b.key === ready) - Number(a.key === ready);
        case "Name (A–Z)":
          return sceneName(a).localeCompare(sceneName(b), undefined, {
            numeric: true,
            sensitivity: "base",
          });
        case "Largest first":
          return (b.size_bytes ?? -1) - (a.size_bytes ?? -1);
        case "Most buildings":
          return (b.buildings ?? -1) - (a.buildings ?? -1);
      }
    });
}

export function LibraryPanel({
  view,
  navigate,
  library,
  disabled,
  latest,
  restore,
  manage,
  rename,
  choose,
  onClear,
}: Props) {
  const [query, setQuery] = useState("");
  const [order, setOrder] = useState<Order>("Default");
  const back = () => {
    navigate(null);
  };
  const edit = (scene: Scene) => {
    navigate({ kind: "rename", scene });
  };
  if (view?.kind === "rename")
    return (
      <RenameScene
        scene={view.scene}
        disabled={disabled}
        cancel={back}
        save={(name) => {
          setQuery("");
          rename(view.scene, name);
        }}
      />
    );
  if (view)
    return (
      <section className="oat-world-group">
        <div className="oat-world-line">
          <IconButton
            label="Back to scenes"
            icon={<ChevronLeft size={18} />}
            variant="ghost"
            size="sm"
            isDisabled={disabled}
            onClick={back}
          />
          <h2>{view.kind === "storage" ? "Storage" : "Scene details"}</h2>
        </div>
        {view.kind === "storage" ? (
          <StoragePanel
            onClear={onClear}
            working={
              library.job?.status === "preparing" ||
              library.job?.status === "cancelling"
            }
          />
        ) : (
          <SceneInfo
            scene={view.scene}
            active={library.active === view.scene.key}
            choose={choose}
            edit={edit}
          />
        )}
      </section>
    );
  const scenes = filteredScenes(library, query, order);
  return (
    <>
      <RemovedScenes
        items={library.removed ?? []}
        latest={latest}
        restore={restore}
        disabled={disabled}
      />
      <div className="oat-world-search oat-library-filter">
        <TextInput
          label="Search scenes"
          isLabelHidden
          placeholder="Search scenes"
          startIcon={<Search size={16} />}
          hasClear
          width="100%"
          value={query}
          onChange={setQuery}
        />
        <MoreMenu
          icon={<ArrowUpDown size={16} />}
          label={"Sort scenes · " + order}
          variant={order === "Default" ? "ghost" : "secondary"}
          alignment="end"
          items={orders.map((value) => ({
            label: value,
            endContent: value === order ? <Check size={16} /> : null,
            onClick: () => {
              setOrder(value);
            },
          }))}
        />
      </div>
      {scenes.length ? (
        <SceneList
          library={library}
          scenes={scenes}
          disabled={disabled}
          choose={choose}
          manage={manage}
          inspect={(scene) => {
            navigate({ kind: "details", scene });
          }}
          rename={edit}
        />
      ) : (
        <div className="oat-world-line">
          <Text color="secondary">No matching scenes</Text>
          <Button
            label="Clear search"
            variant="ghost"
            size="sm"
            onClick={() => {
              setQuery("");
            }}
          />
        </div>
      )}
      <div className="oat-library-storage">
        <Divider />
        <Button
          variant="ghost"
          label="Storage"
          icon={<HardDrive size={16} />}
          endContent={<ChevronRight size={16} />}
          isDisabled={disabled}
          onClick={() => {
            navigate({ kind: "storage" });
          }}
        />
      </div>
    </>
  );
}

function RenameScene({
  scene,
  disabled,
  cancel,
  save,
}: {
  scene: Scene;
  disabled: boolean;
  cancel: () => void;
  save: (name: string) => void;
}) {
  const [name, setName] = useState(sceneName(scene));
  const valid =
    name.trim() && name.length <= 80 && name.trim() !== sceneName(scene);
  function submit() {
    if (valid && !disabled) save(name.trim());
  }
  return (
    <section className="oat-world-group">
      <h2>Rename scene</h2>
      <TextInput
        label="Scene name"
        value={name}
        hasAutoFocus
        hasClear
        width="100%"
        isDisabled={disabled}
        onChange={setName}
        onEnter={submit}
        description={name.length > 80 ? "Use 80 characters or fewer." : ""}
      />
      <div className="oat-world-line">
        <Button
          label="Cancel"
          variant="secondary"
          isDisabled={disabled}
          onClick={cancel}
        />
        <Button
          label="Save"
          variant="primary"
          isDisabled={!valid}
          isLoading={disabled}
          onClick={submit}
        />
      </div>
    </section>
  );
}

const overlapReasons: Record<string, string> = {
  small_seam: "Small seams",
  thin_roofs: "Thin roof triangles",
  source: "Uncertain source data",
  single_level: "Single height",
  precision: "Rounding limits",
  topology: "Complex boundaries",
  surface: "Mesh constraints",
  tile_membership: "Different tile sets",
  courtyard: "Courtyard conflicts",
  neighbour: "Adjacent buildings",
  complexity: "Large groups",
};

function squareMetres(area: number) {
  const value =
    area > 0 && area < 0.01
      ? "< 0.01"
      : area.toLocaleString(undefined, { maximumFractionDigits: 2 });
  return value + " m²";
}

function GeometryReport({
  quality: q,
}: {
  quality: NonNullable<Scene["lod1_quality"]>;
}) {
  return (
    <>
      <Divider />
      <h3>Geometry quality</h3>
      <dl className="oat-world-facts">
        <dt>Footprints</dt>
        <dd>{q.refined ? "Refined" : "Original"}</dd>
        {q.refined && q.layered_groups != null ? (
          <>
            <dt>Layered groups</dt>
            <dd>{q.layered_groups.toLocaleString()}</dd>
          </>
        ) : null}
        <dt>Verified solids</dt>
        <dd>{q.solids.toLocaleString()}</dd>
        {q.refined && q.resolved_overlaps != null ? (
          <>
            <dt>Resolved overlaps</dt>
            <dd>{q.resolved_overlaps.toLocaleString()}</dd>
          </>
        ) : null}
        <dt>Remaining overlaps</dt>
        <dd>{q.overlaps.toLocaleString()}</dd>
        {q.overlap_area_m2 != null ? (
          <>
            <dt>Overlap area</dt>
            <dd>{squareMetres(q.overlap_area_m2)}</dd>
          </>
        ) : null}
      </dl>
      {q.refined && q.overlaps > 0 && q.retained_reasons ? (
        <details className="oat-world-quality">
          <summary>Why overlaps remain</summary>
          <dl className="oat-world-facts">
            {Object.entries(q.retained_reasons)
              .sort(([, a], [, b]) => b - a)
              .map(([reason, count]) => (
                <Fragment key={reason}>
                  <dt>{overlapReasons[reason] ?? "Other constraints"}</dt>
                  <dd>{count.toLocaleString()}</dd>
                </Fragment>
              ))}
          </dl>
        </details>
      ) : null}
      <details className="oat-world-quality">
        <summary>View metrics</summary>
        <dl className="oat-world-facts">
          {q.refined ? (
            <>
              {q.layered_buildings != null && q.hidden_roof_m2 != null ? (
                <>
                  <dt>Buildings in groups</dt>
                  <dd>{q.layered_buildings.toLocaleString()}</dd>
                  <dt>Hidden roof area</dt>
                  <dd>{squareMetres(q.hidden_roof_m2)}</dd>
                </>
              ) : null}
              <dt>Adjusted footprints</dt>
              <dd>{q.adjusted.toLocaleString()}</dd>
              <dt>Right-angle fits</dt>
              <dd>{q.squared.toLocaleString()}</dd>
              <dt>Vertices removed</dt>
              <dd>{q.vertices_removed.toLocaleString()}</dd>
              <dt>Duplicates removed</dt>
              <dd>{q.duplicates.toLocaleString()}</dd>
              <dt>Pairs merged</dt>
              <dd>{q.merged.toLocaleString()}</dd>
              {q.covered_solids != null ? (
                <>
                  <dt>Covered solids removed</dt>
                  <dd>{q.covered_solids.toLocaleString()}</dd>
                  <dt>Walls aligned</dt>
                  <dd>{q.aligned_pairs?.toLocaleString()}</dd>
                  <dt>Corners snapped</dt>
                  <dd>{q.snapped_corners?.toLocaleString()}</dd>
                </>
              ) : null}
              {q.max_shift_m > 0 || q.adjusted > 0 ? (
                <>
                  <dt>Max. boundary shift</dt>
                  <dd>{(q.max_shift_m * 100).toFixed(1)} cm</dd>
                  <dt>Max. area difference</dt>
                  <dd>{(q.max_area_fraction * 100).toFixed(2)}%</dd>
                </>
              ) : null}
            </>
          ) : null}
          {q.checked_meshes != null ? (
            <>
              <dt>Mesh and index checks</dt>
              <dd>{q.checked_meshes.toLocaleString()} passed</dd>
            </>
          ) : null}
          <dt>Contained pairs</dt>
          <dd>{q.contained.toLocaleString()}</dd>
          <dt>Shared walls</dt>
          <dd>{q.shared_walls.toLocaleString()}</dd>
          <dt>Courtyards</dt>
          <dd>{q.courtyards.toLocaleString()}</dd>
          <dt>Thin roof triangles</dt>
          <dd>{q.thin_roofs.toLocaleString()}</dd>
          <dt>Heights under 1 m</dt>
          <dd>{q.low.toLocaleString()}</dd>
          <dt>Default heights</dt>
          <dd>{q.fallback.toLocaleString()}</dd>
          <dt>Clamped heights</dt>
          <dd>{q.clamped.toLocaleString()}</dd>
        </dl>
      </details>
    </>
  );
}

function SceneInfo({
  scene,
  active,
  choose,
  edit,
}: {
  scene: Scene;
  active: boolean;
  choose: (scene: Scene) => void;
  edit: (scene: Scene) => void;
}) {
  const home = scene.key === "home";
  const source =
    scene.provider === "open3dhk"
      ? "Open3D HK · LoD3"
      : "GlobalBuildingAtlas · LoD1";
  return (
    <>
      <h3>{sceneName(scene)}</h3>
      <dl className="oat-world-facts">
        <dt>Source</dt>
        <dd>{source}</dd>
        {scene.access ? (
          <>
            <dt>Data access</dt>
            <dd>
              {scene.access === "on_demand"
                ? "On demand · Source Cooperative"
                : "Full download"}
            </dd>
          </>
        ) : null}
        <dt>Scene</dt>
        <dd>
          {home
            ? "Startup"
            : scene.key.startsWith("local-")
              ? "Imported"
              : "Explorer"}
          {active ? " · Active" : ""}
        </dd>
        {scene.buildings != null ? (
          <>
            <dt>Buildings</dt>
            <dd>{scene.buildings.toLocaleString()}</dd>
          </>
        ) : null}
        {scene.repaired ? (
          <>
            <dt>Repaired footprints</dt>
            <dd>{scene.repaired.toLocaleString()}</dd>
          </>
        ) : null}
        {scene.skipped ? (
          <>
            <dt>Skipped footprints</dt>
            <dd>{scene.skipped.toLocaleString()}</dd>
          </>
        ) : null}
        {scene.tiles != null ? (
          <>
            <dt>Scene tiles</dt>
            <dd>{scene.tiles.toLocaleString()}</dd>
          </>
        ) : null}
        {scene.size_bytes != null ? (
          <>
            <dt>On disk</dt>
            <dd>{displaySize(scene.size_bytes)}</dd>
          </>
        ) : null}
        {scene.odbl != null ? (
          <>
            <dt>ODbL polygons</dt>
            <dd>{scene.odbl ? "Included" : "Excluded"}</dd>
          </>
        ) : null}
      </dl>
      {scene.lod1_quality ? (
        <GeometryReport quality={scene.lod1_quality} />
      ) : null}
      {scene.center ? (
        <>
          <Divider />
          <h3>WGS84 · latitude, longitude</h3>
          <dl className="oat-world-facts">
            <dt>Centre</dt>
            <dd>
              {scene.center[1].toFixed(5)}, {scene.center[0].toFixed(5)}
            </dd>
          </dl>
          {scene.bounds ? <Corners bounds={scene.bounds} /> : null}
        </>
      ) : null}
      {scene.source_tiles?.length ? (
        <dl className="oat-world-facts">
          <dt>Source tiles</dt>
          <dd>{scene.source_tiles.join(", ")}</dd>
        </dl>
      ) : null}
      <div className="oat-world-line">
        {scene.can_rename ? (
          <Button
            label="Rename"
            variant="secondary"
            onClick={() => {
              edit(scene);
            }}
          />
        ) : null}
        {!active ? (
          <Button
            label="Open scene"
            variant="primary"
            onClick={() => {
              choose(scene);
            }}
          />
        ) : null}
      </div>
    </>
  );
}

function StoragePanel({
  working,
  onClear,
}: {
  working: boolean;
  onClear: () => void;
}) {
  const [summary, setSummary] = useState<StorageSummary | null>(null);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const [confirm, setConfirm] = useState(false);
  const [clearing, setClearing] = useState(false);
  useEffect(() => {
    let live = true;
    void explorer<StorageSummary>("/storage")
      .then((result) => {
        if (live) setSummary(result);
      })
      .catch((reason: unknown) => {
        if (live)
          setError(
            reason instanceof Error ? reason.message : "Storage unavailable.",
          );
      });
    return () => {
      live = false;
    };
  }, [revision]);
  function refresh() {
    setError("");
    setSummary(null);
    setRevision((v) => v + 1);
  }
  async function clear() {
    if (!summary || clearing || working) return;
    setConfirm(false);
    setClearing(true);
    try {
      const result = await explorer<StorageSummary>("/clear-cache", {
        version: summary.version,
        revision: summary.revision,
      });
      setSummary(result);
      onClear();
    } catch (reason) {
      setSummary(null);
      setError(
        reason instanceof Error ? reason.message : "Could not clear cache.",
      );
    } finally {
      setClearing(false);
    }
  }
  if (error)
    return (
      <>
        <Banner status="error" title={error} />
        <Button label="Refresh storage" variant="secondary" onClick={refresh} />
      </>
    );
  if (!summary) return <Text color="secondary">Checking storage…</Text>;
  const {
    disk_bytes,
    free_bytes,
    unused_bytes,
    unused_files,
    cache_bytes,
    scenes_bytes,
    pending_bytes,
    blocked,
  } = summary;
  const unused = displaySize(unused_bytes);
  const partial = summary.partial_bytes
    ? "Includes " +
      displaySize(summary.partial_bytes) +
      " of unfinished downloads."
    : "";
  return (
    <>
      <div className="oat-world-line">
        <Text weight="semibold">
          {displaySize(free_bytes)} free of {displaySize(disk_bytes)}
        </Text>
        <IconButton
          label="Refresh storage"
          icon={<RefreshCw size={15} />}
          variant="ghost"
          size="sm"
          isDisabled={clearing}
          onClick={refresh}
        />
      </div>
      <ProgressBar
        label="Disk used"
        value={Math.round(100 * (1 - free_bytes / disk_bytes))}
        max={100}
        hasValueLabel
      />
      <dl className="oat-world-facts">
        <dt>Scene files</dt>
        <dd>{scenes_bytes === null ? "Unknown" : displaySize(scenes_bytes)}</dd>
        {pending_bytes ? (
          <>
            <dt>Pending deletion</dt>
            <dd>{displaySize(pending_bytes)}</dd>
          </>
        ) : null}
        <dt>Download cache</dt>
        <dd>{displaySize(cache_bytes)}</dd>
      </dl>
      <Divider />
      {summary.cleared_bytes != null ? (
        <Banner
          status="success"
          title={displaySize(summary.cleared_bytes) + " cleared"}
        />
      ) : null}
      {working || blocked ? (
        <Text color="secondary">
          {working
            ? "Wait for scene preparation to finish."
            : "Cannot verify all cache references."}
        </Text>
      ) : unused_files ? (
        <>
          <div className="oat-world-line">
            <h3>Unused cache</h3>
            <Text weight="semibold">{unused}</Text>
          </div>
          <Text color="secondary" type="supporting">
            {partial || "Only files unused by local scenes are eligible."}
          </Text>
          <Button
            label="Clear unused cache"
            variant="secondary"
            isLoading={clearing}
            onClick={() => {
              setConfirm(true);
            }}
          />
        </>
      ) : !summary.cleared_bytes ? (
        <Text color="secondary">No unused cache</Text>
      ) : null}
      {confirm ? (
        <AlertDialog
          isOpen
          title={"Clear " + unused + "?"}
          description={
            "Permanently remove " +
            String(unused_files) +
            (unused_files === 1 ? " unused file." : " unused files.") +
            (partial ? " " + partial : "") +
            " Future imports may download this data again."
          }
          cancelLabel="Cancel"
          actionLabel="Clear cache"
          actionVariant="destructive"
          onOpenChange={setConfirm}
          onAction={() => {
            void clear();
          }}
        />
      ) : null}
    </>
  );
}
