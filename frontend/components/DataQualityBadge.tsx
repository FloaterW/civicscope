"use client";

import { BadgeCheck, Calculator, CircleMinus, MapPinned, TriangleAlert } from "lucide-react";

import type { BadgeStatus } from "@/lib/selection-quality";
import type { GeographyLevel } from "@/types";

type Props = {
  geographyLevel: GeographyLevel;
  dataQualityLabel?: string;
  metricStatus?: BadgeStatus;
};

const qualityCopy: Record<
  GeographyLevel,
  { label: string; tone: string; icon: typeof BadgeCheck }
> = {
  municipality: {
    label: "Official municipal metrics",
    tone: "border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950 dark:text-emerald-300",
    icon: BadgeCheck
  },
  census_tract: {
    label: "Official tract metrics",
    tone: "border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950 dark:text-emerald-300",
    icon: BadgeCheck
  }
};

const estimatedTone = "border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-300";
const zoneTone = "border-teal-200 bg-teal-50 text-teal-900 dark:border-teal-800 dark:bg-teal-950 dark:text-teal-300";
const derivedTone = "border-indigo-200 bg-indigo-50 text-indigo-900 dark:border-indigo-800 dark:bg-indigo-950 dark:text-indigo-300";
const unavailableTone = "border-civic-line bg-civic-subtle text-civic-muted";

export function DataQualityBadge({ geographyLevel, dataQualityLabel, metricStatus }: Props) {
  const quality = qualityCopy[geographyLevel];
  const label = dataQualityLabel ?? (metricStatus === "unavailable" ? "Data unavailable" : quality.label);
  const warning = metricStatus === "estimated" || metricStatus === "mixed" || metricStatus === "caution";
  const Icon =
    metricStatus === "unavailable"
      ? CircleMinus
      : metricStatus === "zone"
      ? MapPinned
      : metricStatus === "derived"
        ? Calculator
      : warning
        ? TriangleAlert
        : quality.icon;
  const tone =
    metricStatus === "unavailable" ? unavailableTone :
    metricStatus === "zone" ? zoneTone :
    metricStatus === "derived" ? derivedTone :
    warning ? estimatedTone : quality.tone;

  return (
    <div
      data-testid="data-quality-badge"
      className={`inline-flex max-w-full items-center text-balance gap-1.5 rounded-md border px-2 py-1 text-xs font-medium ${tone}`}
    >
      <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      {label}
    </div>
  );
}
