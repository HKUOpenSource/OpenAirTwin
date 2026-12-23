import { Button } from "@astryxdesign/core/Button";
import { HStack } from "@astryxdesign/core/HStack";
import { NumberInput } from "@astryxdesign/core/NumberInput";
import { Text } from "@astryxdesign/core/Text";
import { ToggleButton } from "@astryxdesign/core/ToggleButton";
import { VStack } from "@astryxdesign/core/VStack";

import { useUiCommand } from "../../app/use-ui-command.ts";
import type {
  MeasurePointItem,
  MeasureSnapshot,
} from "../../runtime/workbench-store.ts";

const AXES = ["x", "y", "z"] as const;

function readCoordinate(
  point: MeasurePointItem | null,
  axis: (typeof AXES)[number],
): number | null {
  if (!point) {
    return null;
  }
  return point[axis];
}

function MeasurePointRow({
  point,
  label,
  unit,
  disabled,
}: {
  readonly point: MeasurePointItem | null;
  readonly label: "A" | "B";
  readonly unit: "m" | "in";
  readonly disabled: boolean;
}) {
  const dispatch = useUiCommand();
  const formatValue = (value: number) => value.toFixed(unit === "in" ? 1 : 2);

  return (
    <div className="oat-measure-coordinate-row">
      <span className="oat-measure-point-badge" aria-hidden="true">
        {label}
      </span>
      <div className="oat-axis-triple">
        {AXES.map((axis) => (
          <NumberInput
            key={axis}
            id={`measure${label}${axis.toUpperCase()}`}
            label={`Point ${label} ${axis.toUpperCase()}`}
            isLabelHidden
            size="sm"
            width="100%"
            value={readCoordinate(point, axis)}
            formatValue={formatValue}
            hasNumberSteppers={false}
            isWheelEnabled={false}
            isDisabled={disabled || point === null}
            onChange={(value) => {
              void dispatch({
                name: "measure.point.set",
                payload: { point: label.toLowerCase(), axis, value },
              });
            }}
          />
        ))}
      </div>
    </div>
  );
}

export function MeasureDeviceBar({
  measure,
  disabled,
}: {
  readonly measure: MeasureSnapshot;
  readonly disabled: boolean;
}) {
  const dispatch = useUiCommand();

  return (
    <div className="oat-device-bar-wrap" data-testid="device-bar">
      <div
        className="oat-device-precision-card oat-card-compact oat-dense-surface"
        id="measureCoordPanel"
        aria-label="Measurement points"
        data-testid="measure-coordinate-card"
      >
        <VStack gap={2}>
          <HStack hAlign="between" vAlign="center" gap={2}>
            <Text type="label" weight="semibold">
              Measurement Coordinates
            </Text>
            <Text type="supporting" id="measureDistance">
              {measure.ready ? measure.summary : "--"}
            </Text>
          </HStack>
          <MeasurePointRow
            point={measure.aDisplay}
            label="A"
            unit={measure.unit}
            disabled={disabled}
          />
          <MeasurePointRow
            point={measure.bDisplay}
            label="B"
            unit={measure.unit}
            disabled={disabled}
          />
        </VStack>
      </div>

      <div
        className="oat-device-bar"
        role="toolbar"
        aria-label="Measurement controls"
      >
        <ToggleButton
          id="btnMeasurePickA"
          label="Pick A"
          size="sm"
          isPressed={measure.pickTarget === "a"}
          isDisabled={disabled}
          tooltip="Pick point A on the 3D scene"
          onPressedChange={() => {
            void dispatch({
              name: "measure.point.pick",
              payload: { point: "a" },
            });
          }}
        />
        <ToggleButton
          id="btnMeasurePickB"
          label="Pick B"
          size="sm"
          isPressed={measure.pickTarget === "b"}
          isDisabled={disabled}
          tooltip="Pick point B on the 3D scene"
          onPressedChange={() => {
            void dispatch({
              name: "measure.point.pick",
              payload: { point: "b" },
            });
          }}
        />
        <span className="oat-bar-divider" aria-hidden="true" />
        <Button
          id="btnMeasureClear"
          label="Clear"
          size="sm"
          variant="ghost"
          isDisabled={disabled || (!measure.hasA && !measure.hasB)}
          onClick={() => {
            void dispatch({
              name: "measure.point.clear",
              payload: { point: "all" },
            });
          }}
        />
      </div>
    </div>
  );
}
