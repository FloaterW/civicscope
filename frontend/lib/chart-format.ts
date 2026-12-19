import { formatMetric } from "@/lib/api";
import type { MetricKey } from "@/types";

const AXIS_NUMBER = new Intl.NumberFormat("en-CA", {
  notation: "compact",
  maximumFractionDigits: 1
});

/** Bar labels match the table at every width. Only the narrow numeric axis needs abbreviations. */
export function formatChartLabel(metric: MetricKey, value: unknown, kind: "value" | "axis" = "value"): string {
  // Recharts can pass a previous category tick while changing orientations.
  if (typeof value !== "number" || !Number.isFinite(value)) return "";
  const formatted = formatMetric(metric, value);
  if (kind === "value" || Math.abs(value) < 1_000 || formatted.endsWith("%")) return formatted;
  const compact = AXIS_NUMBER.format(value);
  return formatted.startsWith("$") ? `$${compact}` : compact;
}
