import { useState } from "react";
import { AlertDialog } from "@astryxdesign/core/AlertDialog";
import { MoreMenu } from "@astryxdesign/core/MoreMenu";
import { Toast } from "@astryxdesign/core/Toast";
import { Badge } from "@astryxdesign/core/Badge";
import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import { Divider } from "@astryxdesign/core/Divider";
import { List, ListItem } from "@astryxdesign/core/List";
import { ProgressBar } from "@astryxdesign/core/ProgressBar";
import { Text } from "@astryxdesign/core/Text";
import { Building2, Info, Layers, MapPin, Trash2, EyeOff } from "lucide-react";
import {
  displaySize,
  sceneName,
  type Bounds,
  type Estimate,
  type Job,
  type Library,
  type Place,
  type Scene,
  type Removal,
} from "./explorer-api.ts";

function sceneDetails(scene: Scene) {
  if (scene.provider === "open3dhk") return "Open3D HK · LoD3";
  const buildings = scene.buildings?.toLocaleString();
  const tiles = String(scene.tiles) + (scene.tiles === 1 ? " tile" : " tiles");
  const mode = scene.lod1_quality
    ? scene.lod1_quality.refined
      ? scene.lod1_quality.version < 3
        ? `Refined v${String(scene.lod1_quality.version)}`
        : "Refined"
      : "Original"
    : null;
  return [mode, buildings && buildings + " buildings", scene.tiles && tiles]
    .filter(Boolean)
    .join(" · ");
}

export function SceneList({
  library,
  scenes,
  choose,
  disabled,
  manage,
  inspect,
  rename,
}: {
  library: Library;
  scenes: Scene[];
  disabled: boolean;
  manage: (scene: Scene) => void;
  choose: (scene: Scene) => void;
  inspect: (scene: Scene) => void;
  rename: (scene: Scene) => void;
}) {
  const [pending, setPending] = useState<Scene | null>(null);
  const deleting = pending?.removal === "delete";
  const readyKey = library.job?.status === "ready" ? library.job.key : null;
  return (
    <>
      <List hasDividers density="spacious" edge="outset">
        {scenes.map((scene) => {
          const active = scene.key === library.active;
          const name = sceneName(scene);
          const menu = [
            ...(!active
              ? [
                  {
                    label: "Open scene",
                    onClick: () => {
                      choose(scene);
                    },
                  },
                ]
              : []),
            {
              label: "Scene details",
              onClick: () => {
                inspect(scene);
              },
            },
            ...(scene.can_rename
              ? [
                  {
                    label: "Rename",
                    onClick: () => {
                      rename(scene);
                    },
                  },
                ]
              : []),
          ];
          const remove = scene.removal === "delete";
          return (
            <ListItem
              key={scene.key}
              label={
                <Text type="body" weight="semibold" maxLines={2}>
                  {name}
                </Text>
              }
              description={
                <span className="oat-world-scene-info">
                  {sceneDetails(scene)}
                  {scene.size_bytes != null ? (
                    <span>{displaySize(scene.size_bytes)}</span>
                  ) : null}
                </span>
              }
              startContent={
                <span className="oat-world-icon">
                  {scene.provider === "open3dhk" ? (
                    <Building2 size={18} />
                  ) : (
                    <Layers size={18} />
                  )}
                </span>
              }
              aria-label={(active ? "Details for " : "Open ") + name}
              isDisabled={disabled}
              onClick={() => {
                if (active) inspect(scene);
                else choose(scene);
              }}
              endContent={
                <span className="oat-world-line">
                  {active ? (
                    <Badge label="Active" variant="success" />
                  ) : scene.key === readyKey ? (
                    <Badge label="Ready" variant="info" />
                  ) : null}
                  {active && !scene.can_rename ? (
                    <Info size={16} />
                  ) : (
                    <MoreMenu
                      label={"Manage " + name}
                      size="sm"
                      variant="ghost"
                      isDisabled={disabled}
                      items={
                        scene.removal
                          ? [
                              ...menu,
                              { type: "divider" },
                              {
                                label: remove
                                  ? "Delete scene"
                                  : "Remove from library",
                                icon: remove ? (
                                  <Trash2 size={16} />
                                ) : (
                                  <EyeOff size={16} />
                                ),
                                variant: remove ? "destructive" : "default",
                                onClick: () => {
                                  setPending(scene);
                                },
                              },
                            ]
                          : menu
                      }
                    />
                  )}
                </span>
              }
            />
          );
        })}
      </List>
      {pending ? (
        <AlertDialog
          isOpen
          title={(deleting ? "Delete " : "Remove ") + sceneName(pending) + "?"}
          description={
            deleting
              ? (pending.size_bytes != null
                  ? displaySize(pending.size_bytes) + " of scene files"
                  : "Scene files") +
                " will be deleted in 30 seconds. Downloaded source data stays cached."
              : "Remove this import from My scenes. Its files stay on disk."
          }
          cancelLabel="Cancel"
          actionLabel={deleting ? "Delete" : "Remove"}
          actionVariant={deleting ? "destructive" : "primary"}
          onOpenChange={(open) => {
            if (!open) setPending(null);
          }}
          onAction={() => {
            setPending(null);
            manage(pending);
          }}
        />
      ) : null}
    </>
  );
}

export function RemovedScenes({
  items,
  latest,
  restore,
  disabled,
}: {
  items: Removal[];
  latest: string | null;
  restore: (item: Removal) => void;
  disabled: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const [dismissed, setDismissed] = useState<string[]>([]);
  const imports = items.filter((item) => item.remaining_ms === null);
  const receipts = items.filter(
    (item) =>
      (item.remaining_ms !== null || latest === item.token) &&
      !dismissed.includes(item.token),
  );
  if (!items.length) return null;
  return (
    <>
      {receipts.map((item) => (
        <div className="oat-world-notice" key={item.token}>
          <Toast
            type="info"
            body={
              sceneName(item) +
              (item.remaining_ms === null ? " removed" : " deleted")
            }
            endContent={
              <Button
                label="Undo"
                size="sm"
                variant="secondary"
                isDisabled={disabled}
                onClick={() => {
                  restore(item);
                }}
              />
            }
            isAutoHide={item.remaining_ms === null}
            autoHideDuration={6000}
            onDismiss={() => {
              setDismissed((current) => [...current, item.token]);
            }}
          />
        </div>
      ))}
      {imports.length ? (
        <section className="oat-world-group">
          <Button
            label={
              (expanded ? "Hide removed imports" : "Removed imports") +
              " (" +
              String(imports.length) +
              ")"
            }
            size="sm"
            variant="ghost"
            onClick={() => {
              setExpanded(!expanded);
            }}
          />
          {expanded ? (
            <List density="compact" edge="outset">
              {imports.map((item) => (
                <ListItem
                  key={item.token}
                  label={sceneName(item)}
                  endContent={
                    <Button
                      label="Show"
                      size="sm"
                      variant="secondary"
                      isDisabled={disabled}
                      onClick={() => {
                        restore(item);
                      }}
                    />
                  }
                />
              ))}
            </List>
          ) : null}
        </section>
      ) : null}
    </>
  );
}

export function SearchResults({
  places,
  choose,
}: {
  places: Place[];
  choose: (index: number) => void;
}) {
  return (
    <List density="compact" edge="outset">
      {places.map((place, index) => {
        const [title, ...detail] = place.label.split(", ");
        return (
          <ListItem
            key={place.point.join(",") + place.label}
            label={title}
            description={
              <Text type="supporting" color="secondary" maxLines={2}>
                {detail.join(", ")}
              </Text>
            }
            startContent={<MapPin size={16} />}
            onClick={() => {
              choose(index);
            }}
          />
        );
      })}
    </List>
  );
}

export function SwitchSummary({ scene }: { scene: Scene }) {
  return (
    <section className="oat-world-group">
      <h2>Open {sceneName(scene)}?</h2>
      <Text color="secondary">{sceneDetails(scene)}</Text>
      {scene.center ? (
        <Text type="supporting" color="secondary" hasTabularNumbers>
          {scene.center[1].toFixed(5)}, {scene.center[0].toFixed(5)}
        </Text>
      ) : null}
      <Divider />
      <Text>
        Switching resets devices and results across the server. Reload other
        tabs.
      </Text>
    </section>
  );
}

export function Preparation({
  job,
  disabled,
  cancel,
}: {
  job: Job;
  disabled: boolean;
  cancel: () => void;
}) {
  if (job.status === "ready") return null;
  if (job.status === "failed" || job.status === "cancelled")
    return (
      <div role={job.status === "failed" ? "alert" : "status"}>
        <Banner
          status={job.status === "failed" ? "error" : "info"}
          title={job.message}
        />
      </div>
    );
  return (
    <section className="oat-world-group" aria-label="Scene preparation">
      <ProgressBar
        label={job.label}
        value={Math.floor(job.progress * 100)}
        max={100}
        hasValueLabel
      />
      <Text type="supporting" color="secondary">
        {job.message}
      </Text>
      <div className="oat-world-line">
        <Text type="supporting" color="secondary">
          Runs in the background
        </Text>
        <Button
          size="sm"
          label={
            job.status === "cancelling" ? "Cancelling…" : "Cancel preparation"
          }
          variant="secondary"
          isDisabled={disabled || job.status === "cancelling"}
          onClick={cancel}
        />
      </div>
      <Divider />
    </section>
  );
}

export function Corners({ bounds }: { bounds: Bounds }) {
  const [west, south, east, north] = bounds;
  return (
    <dl className="oat-world-facts">
      <dt>Southwest</dt>
      <dd>
        {south.toFixed(5)}, {west.toFixed(5)}
      </dd>
      <dt>Northeast</dt>
      <dd>
        {north.toFixed(5)}, {east.toFixed(5)}
      </dd>
    </dl>
  );
}

export function ReviewSummary({
  review,
  odbl,
  label,
}: {
  review: Estimate;
  odbl: boolean;
  label: string;
}) {
  return (
    <section className="oat-world-group">
      <h2>{label}</h2>
      <Corners bounds={review.bounds} />
      <Divider />
      {review.ready ? (
        <Banner
          status="success"
          title="Already in My scenes"
          description={
            review.refine ? "Refined footprints" : "Original footprints"
          }
        />
      ) : (
        <>
          <h3>
            {review.unknown
              ? "Download size incomplete"
              : review.files === review.cached
                ? "No download needed"
                : displaySize(review.bytes) + " to download"}
          </h3>
          <dl className="oat-world-facts">
            <dt>Data access</dt>
            <dd>
              {review.access === "on_demand" ? "On demand" : "Full download"}
            </dd>
            <dt>Footprints</dt>
            <dd>{review.refine ? "Refined" : "Original"}</dd>
            {review.access === "on_demand" && !review.cached ? (
              <>
                <dt>Index received</dt>
                <dd>{displaySize(review.index_bytes)}</dd>
              </>
            ) : (
              <>
                <dt>Cached files</dt>
                <dd>
                  {review.cached} of {review.files}
                </dd>
              </>
            )}
            <dt>Free space</dt>
            <dd>{displaySize(review.free)}</dd>
            <dt>Source tiles</dt>
            <dd>{review.tiles.join(", ")}</dd>
          </dl>
          {review.unknown ? (
            <Banner
              status="warning"
              title={
                displaySize(review.bytes) +
                " known · " +
                String(review.unknown) +
                " unknown"
              }
              description="Full tiles can take several GB."
            />
          ) : null}
          {!review.enough ? (
            <Banner status="error" title="Insufficient disk space" />
          ) : null}
          <Divider />
          <div className="oat-world-terms">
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
            {review.access === "on_demand" ? (
              <div>
                <a
                  href="https://source.coop/tge-labs/globalbuildingatlas-lod1"
                  target="_blank"
                  rel="noreferrer"
                >
                  Taylor Geospatial · Source Cooperative
                </a>
              </div>
            ) : null}
            <div>Non-commercial use only.</div>
          </div>
        </>
      )}
    </section>
  );
}
