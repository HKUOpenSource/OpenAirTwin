import { Badge } from "@astryxdesign/core/Badge";
import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import { Divider } from "@astryxdesign/core/Divider";
import { List, ListItem } from "@astryxdesign/core/List";
import { ProgressBar } from "@astryxdesign/core/ProgressBar";
import { Text } from "@astryxdesign/core/Text";
import { Building2, ChevronRight, Layers, MapPin } from "lucide-react";
import {
  displaySize,
  sceneName,
  type Bounds,
  type Estimate,
  type Job,
  type Library,
  type Place,
  type Scene,
} from "./explorer-api.ts";

function sceneDetails(scene: Scene) {
  if (scene.provider === "open3dhk") return "Open3D HK · LoD3";
  const buildings = scene.buildings?.toLocaleString();
  const tiles = String(scene.tiles) + (scene.tiles === 1 ? " tile" : " tiles");
  return [buildings && buildings + " buildings", scene.tiles && tiles]
    .filter(Boolean)
    .join(" · ");
}

export function SceneList({
  library,
  choose,
}: {
  library: Library;
  choose: (scene: Scene) => void;
}) {
  const readyKey = library.job?.status === "ready" ? library.job.key : null;
  // Keep a just-prepared scene visible even in a long library.
  const scenes = readyKey
    ? library.scenes.toSorted(
        (a, b) => Number(b.key === readyKey) - Number(a.key === readyKey),
      )
    : library.scenes;
  return (
    <List hasDividers density="spacious" edge="outset">
      {scenes.map((scene) => {
        const active = scene.key === library.active;
        const ready = scene.key === readyKey;
        const name = sceneName(scene);
        const content = {
          label: (
            <Text type="body" weight="semibold" maxLines={2}>
              {name}
            </Text>
          ),
          description: sceneDetails(scene),
          startContent: (
            <span className="oat-world-icon">
              {scene.provider === "open3dhk" ? (
                <Building2 size={18} />
              ) : (
                <Layers size={18} />
              )}
            </span>
          ),
        };
        return active ? (
          <ListItem
            key={scene.key}
            {...content}
            endContent={<Badge label="Active" variant="success" />}
          />
        ) : (
          <ListItem
            key={scene.key}
            {...content}
            aria-label={"Open " + name}
            onClick={() => {
              choose(scene);
            }}
            endContent={
              <span className="oat-world-line">
                {ready ? <Badge label="Ready" variant="info" /> : null}
                <ChevronRight size={16} />
              </span>
            }
          />
        );
      })}
    </List>
  );
}

export function SearchResults({
  places,
  choose,
}: {
  places: Place[];
  choose: (place: Place) => void;
}) {
  return (
    <List density="compact" edge="outset">
      {places.map((place) => {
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
              choose(place);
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
      <Banner
        status={job.status === "failed" ? "error" : "info"}
        title={job.message}
      />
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
        <Banner status="success" title="Already in My scenes" />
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
            <dt>Cached files</dt>
            <dd>
              {review.cached} of {review.files}
            </dd>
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
            <div>Non-commercial use only.</div>
          </div>
        </>
      )}
    </section>
  );
}
