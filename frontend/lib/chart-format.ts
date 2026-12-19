import { formatMetric } from "@/lib/api";
import type { Geography, MetricKey } from "@/types";

type Area = Pick<Geography, "name" | "geoid" | "type">;

/** Tract numbers are local to a metropolitan area. Compare the entire list,
 * including unavailable observations, so changing metrics cannot rename a bar. */
export function comparisonAreaLabels(areas: readonly Area[]): string[] {
  const tracts = areas.map(area => area.type === "census_tract"
    ? area.name.match(/^(.+) census tract (\d{4}\.\d{2})$/i)
    : null);
  return areas.map(({ name, type, geoid }, index) => {
    if (type !== "census_tract") return name.replace(" County", "");
    const match = tracts[index];
    if (!match) return `CT ${geoid}`;
    const [, municipality, number] = match;
    const peers = tracts.filter((other, i) => i !== index && other?.[2] === number);
    if (!peers.length) return `CT ${number}`;
    if (peers.some(other => other?.[1] === municipality)) return `CT ${geoid}`;
    return `${municipality} ${number}`;
  });
}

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
