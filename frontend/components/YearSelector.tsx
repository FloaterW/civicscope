"use client";

import { Calendar } from "lucide-react";
import { SelectControl } from "./SelectControl";

type Props = {
  id?: string;
  value: number | undefined;
  availableYears: number[];
  disabled: boolean;
  label?: string;
  onChange: (year: number) => void;
};

export function YearSelector({
  id,
  value,
  availableYears,
  disabled,
  label = "CMHC data year",
  onChange
}: Props) {
  return (
    <SelectControl id={id} label={label} value={value ?? ""} onChange={value => onChange(Number(value))} disabled={disabled || value == null}
      icon={Calendar}>
        {value == null && <option value="">Latest</option>}
        {availableYears.map((year) => (
          <option key={year} value={year}>
            {year}
          </option>
        ))}
    </SelectControl>
  );
}
