"use client";

import { SlidersHorizontal } from "lucide-react";

import { metricOptions } from "@/lib/api";
import type { MetricKey } from "@/types";
import { SelectControl } from "./SelectControl";

type Props = {
  value: MetricKey;
  onChange: (metric: MetricKey) => void;
  disabled?: boolean;
};

const groups = Array.from(
  new Map(metricOptions.map((option) => [option.group, option.group])).values()
);

export function MetricSelector({ value, onChange, disabled = false }: Props) {
  return (
    <SelectControl
      label="Map metric"
      icon={SlidersHorizontal}
      value={value}
      onChange={metric => onChange(metric as MetricKey)}
      disabled={disabled}
    >
      {groups.map((group) => (
        <optgroup key={group} label={group}>
          {metricOptions
            .filter((option) => option.group === group)
            .map((option) => (
              <option key={option.key} value={option.key}>
                {option.label}
              </option>
            ))}
        </optgroup>
      ))}
    </SelectControl>
  );
}
