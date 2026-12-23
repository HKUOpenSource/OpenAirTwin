import { useEffect, useLayoutEffect, useRef } from "react";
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
import { useUiCommand } from "../app/use-ui-command.ts";
import type { ImperativeHostRegistry } from "../runtime/host-registry.ts";
import { useFeatureSnapshot } from "../runtime/observable-state.ts";
import {
  Corners,
  Preparation,
  ReviewSummary,
  SearchResults,
  SwitchSummary,
} from "./ExplorerPanels.tsx";
import { LibraryPanel } from "./LibraryPanel.tsx";
import { WorldMap } from "./WorldMap.tsx";
import { sceneName } from "./explorer-api.ts";
import type { ExplorerModel } from "./explorer-model.ts";

interface Props {
  readonly model: ExplorerModel;
  readonly hosts: ImperativeHostRegistry;
}

export default function SceneExplorer({ model, hosts }: Props) {
  const snapshot = useFeatureSnapshot(model.store);
  const dispatch = useUiCommand();
  const dialog = useRef<HTMLDialogElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const send = (name: string, payload?: unknown) => {
    void dispatch({ name, payload });
  };
  const {
    library,
    latest,
    view,
    saved,
    target,
    error,
    busy,
    query,
    places,
    label,
    lat,
    lon,
    radius,
    rectangle,
    box,
    first,
    access,
    odbl,
    refine,
    review,
    working,
    home,
    inHongKong,
    sceneLabel,
    page,
    disabled,
    active,
  } = snapshot;
  const job = library?.job;

  useLayoutEffect(() => {
    const node = dialog.current;
    if (!node) return;
    node.showModal();
    return () => {
      node.close();
    };
  }, []);
  useEffect(() => {
    panel.current?.scrollTo({ top: 0 });
  }, [snapshot.scrollToken]);

  function actions() {
    if (target)
      return (
        <>
          <Button
            label="Back"
            variant="secondary"
            isDisabled={disabled}
            onClick={() => {
              send("explorer.scene.back");
            }}
          />
          <Button
            label="Switch scene"
            variant="primary"
            isLoading={disabled}
            onClick={() => {
              send("explorer.scene.switch");
            }}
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
            onClick={() => {
              send("explorer.review.edit");
            }}
          />
          {review.ready ? (
            <Button
              label="My scenes"
              variant="primary"
              onClick={() => {
                send("explorer.library.page", { value: "library" });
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
                send("explorer.job.start");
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
        isDisabled={disabled || !snapshot.valid || !library}
        onClick={() => {
          send("explorer.review.submit");
        }}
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
        send("explorer.close");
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
          onClick={() => {
            send("explorer.close");
          }}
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
          onChange={(value) => {
            send("explorer.library.page", { value });
          }}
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
          data-page={page === "library" && view ? view.kind : page}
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
                send("explorer.job.cancel");
              }}
            />
          ) : null}
          {target ? (
            <SwitchSummary scene={target} />
          ) : saved ? (
            library ? (
              <LibraryPanel
                view={view}
                navigate={(next) => {
                  send("explorer.library.view", next);
                }}
                library={library}
                latest={latest}
                working={working}
                storage={snapshot.storage}
                disabled={disabled}
                choose={(scene) => {
                  send("explorer.library.choose", { key: scene.key });
                }}
                manage={(scene) => {
                  send("explorer.library.manage", { key: scene.key });
                }}
                rename={(scene, name) => {
                  send("explorer.library.rename", {
                    key: scene.key,
                    name,
                  });
                }}
                restore={(item) => {
                  send("explorer.library.restore", { token: item.token });
                }}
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
                    onChange={(value) => {
                      send("explorer.search.query", { query: value });
                    }}
                    onEnter={() => {
                      send("explorer.search.submit");
                    }}
                  />
                  <IconButton
                    label="Find worldwide"
                    isLoading={busy === "Searching…"}
                    tooltip="Search"
                    size="lg"
                    variant="secondary"
                    icon={<Search size={17} />}
                    isDisabled={disabled || !query.trim()}
                    onClick={() => {
                      send("explorer.search.submit");
                    }}
                  />
                </div>
                {places.length ? (
                  <SearchResults
                    places={[...places]}
                    choose={(index) => {
                      send("explorer.place.select", { index });
                    }}
                  />
                ) : null}
              </section>
              <section className="oat-world-group" aria-label="Area">
                <SegmentedControl
                  label="Selection method"
                  value={rectangle ? "rectangle" : "radius"}
                  layout="fill"
                  size="md"
                  isDisabled={disabled}
                  onChange={(value) => {
                    send("explorer.shape.select", { value });
                  }}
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
                            send("explorer.shape.select", {
                              value: "rectangle",
                            });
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
                        onChange={(value) => {
                          send("explorer.selection.update", {
                            field: "lat",
                            value,
                          });
                        }}
                      />
                      <TextInput
                        label="Longitude"
                        placeholder="−180 to 180"
                        width="100%"
                        value={lon}
                        isDisabled={disabled}
                        onChange={(value) => {
                          send("explorer.selection.update", {
                            field: "lon",
                            value,
                          });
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
                        onChange={(value) => {
                          send("explorer.selection.update", {
                            field: "radius",
                            value,
                          });
                        }}
                      />
                      <Button
                        label="Locate"
                        width="100%"
                        variant="secondary"
                        icon={<Crosshair size={15} />}
                        isDisabled={!snapshot.point || disabled}
                        onClick={() => {
                          send("explorer.area.locate");
                        }}
                      />
                    </div>
                    {!Number.isFinite(snapshot.metres) ||
                    snapshot.metres < 1 ||
                    snapshot.metres > 10000 ? (
                      <span role="alert" className="oat-world-validation">
                        Enter 1–10,000 m.
                      </span>
                    ) : null}
                  </>
                )}
                {home && inHongKong && (!rectangle || box) ? (
                  <Button
                    label="Use Hong Kong LoD3"
                    variant="secondary"
                    isDisabled={disabled}
                    onClick={() => {
                      if (home.key === library?.active) send("explorer.close");
                      else send("explorer.library.choose", { key: home.key });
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
                  onChange={(value) => {
                    send("explorer.selection.update", {
                      field: "label",
                      value,
                    });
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
                    onChange={(value) => {
                      send("explorer.selection.update", {
                        field: "access",
                        value,
                      });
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
                    onChange={(value) => {
                      send("explorer.selection.update", {
                        field: "odbl",
                        value,
                      });
                    }}
                  />
                ) : null}
                <CheckboxInput
                  label="Refine footprints"
                  size="md"
                  value={refine}
                  isDisabled={disabled}
                  onChange={(value) => {
                    send("explorer.selection.update", {
                      field: "refine",
                      value,
                    });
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
      <WorldMap hosts={hosts} map={snapshot.map} />
    </dialog>
  );
}
