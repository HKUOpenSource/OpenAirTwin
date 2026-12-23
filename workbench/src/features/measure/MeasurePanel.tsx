import { Button } from "@astryxdesign/core/Button";
import { Text } from "@astryxdesign/core/Text";

import { useUiCommand } from "../../app/use-ui-command.ts";
import type { MeasureSnapshot } from "../../runtime/workbench-store.ts";
import { KeyValueList } from "../../ui/WorkbenchChrome.tsx";
import { InspectorSection } from "../../ui/ParamFields.tsx";

export function MeasurePanel({
  measure,
}: {
  readonly measure: MeasureSnapshot;
}) {
  const dispatch = useUiCommand();
  const unitName = measure.unit === "in" ? "Imperial (in)" : "Metric (m)";

  return (
    <div className="oat-measure-panel" data-testid="measure-panel">
      <InspectorSection title="What to measure">
        <div
          className="oat-measure-toggle-row"
          role="group"
          aria-label="Measurement type"
        >
          <Button
            id="measureModeDistance"
            label="Distance"
            size="sm"
            variant={measure.mode === "distance" ? "primary" : "secondary"}
            width="100%"
            aria-pressed={measure.mode === "distance"}
            onClick={() => {
              void dispatch({
                name: "measure.mode.set",
                payload: { mode: "distance" },
              });
            }}
          />
          <Button
            id="measureModeSize"
            label="Size"
            size="sm"
            variant={measure.mode === "size" ? "primary" : "secondary"}
            width="100%"
            aria-pressed={measure.mode === "size"}
            onClick={() => {
              void dispatch({
                name: "measure.mode.set",
                payload: { mode: "size" },
              });
            }}
          />
        </div>
        <Text type="supporting" id="measureModeHint">
          {measure.mode === "size"
            ? "Pick two opposite building corners to read width, depth and height."
            : "Pick any two surface points to read the straight-line distance and its X/Y/Z components."}
        </Text>
      </InspectorSection>

      <InspectorSection title="Units">
        <div
          className="oat-measure-toggle-row"
          role="group"
          aria-label="Measurement units"
        >
          <Button
            id="measureUnitMetric"
            label="Metric (m)"
            size="sm"
            variant={measure.unit === "m" ? "primary" : "secondary"}
            width="100%"
            aria-pressed={measure.unit === "m"}
            onClick={() => {
              void dispatch({
                name: "measure.unit.set",
                payload: { unit: "m" },
              });
            }}
          />
          <Button
            id="measureUnitImperial"
            label="Imperial (in)"
            size="sm"
            variant={measure.unit === "in" ? "primary" : "secondary"}
            width="100%"
            aria-pressed={measure.unit === "in"}
            onClick={() => {
              void dispatch({
                name: "measure.unit.set",
                payload: { unit: "in" },
              });
            }}
          />
        </div>
        <Text type="supporting">
          {`Active unit: ${unitName}. Coordinates stay editable in the device bar.`}
        </Text>
      </InspectorSection>

      <InspectorSection
        title={measure.mode === "size" ? "Building size" : "Distance"}
      >
        <span className="oat-measure-summary" id="measurePanelSummary">
          {measure.summary}
        </span>
        <Text type="supporting" id="measurePanelSecondary">
          {measure.secondary}
        </Text>
        <KeyValueList
          items={measure.rows.map((row) => ({
            ...row,
            valueId: `measureRow-${row.id}`,
          }))}
          testId="measure-panel-rows"
        />
      </InspectorSection>

      <InspectorSection title="Points">
        <KeyValueList
          items={[
            {
              id: "pointA",
              label: "Point A",
              value: measure.hasA ? "Placed" : "Not placed",
            },
            {
              id: "pointB",
              label: "Point B",
              value: measure.hasB ? "Placed" : "Not placed",
            },
          ]}
          testId="measure-panel-points"
        />
        <Text type="supporting" id="measurePanelHint">
          {measure.hint}
        </Text>
        <Button
          id="btnMeasureClearPanel"
          label={measure.mode === "size" ? "Clear points" : "Clear measurement"}
          size="sm"
          variant="ghost"
          width="100%"
          isDisabled={!measure.hasA && !measure.hasB}
          onClick={() => {
            void dispatch({
              name: "measure.point.clear",
              payload: { point: "all" },
            });
          }}
        />
      </InspectorSection>
    </div>
  );
}
