import { formatMetric, getMetricLabel, isCmhcMetric } from "@/lib/api";
import { buildGeographyExportRows } from "@/lib/csv-export";
import { isTransitMetric, transitServicePeriod, transitSnapshotDate } from "@/lib/transit";
import type { CompareResponse, MapData, MetricKey } from "@/types";

export type ReportArea = CompareResponse["items"][number];
export type ReportContext = { map: MapData; areas: ReportArea[] };

export function exportMetricLabel(metric: MetricKey): string {
  if (metric === "housing_starts_single") return "Starts, single-detached";
  if (metric === "housing_starts_semi") return "Starts, semi-detached";
  if (metric === "housing_starts_row") return "Starts, row";
  if (metric === "housing_starts_apartment") return "Starts, apartment and other";
  if (metric === "rental_universe") return "Rental universe";
  if (metric === "units_under_construction") return "Units under construction";
  if (metric === "unabsorbed_units") return "Unabsorbed units";
  return metric === "median_income" ? "Median household income" : metric === "average_rent_total" ? "Average rent" : metric === "housing_starts_total" ? "Housing starts" : metric === "housing_completions" ? "Housing completions" : getMetricLabel(metric);
}

function sourceName(row?: string[]): string {
  if (row?.[4].startsWith("Withheld by CMHC")) return "Withheld by CMHC";
  if (row?.[4].startsWith("No direct tract value")) return "No direct tract value";
  if (!row || row[5] === "unavailable") return "Unavailable";
  if (row[5] === "estimated_parent") return "Estimated from parent tract";
  if (row[5] === "estimated") return "Estimated";
  if (row[5] === "low_confidence") return "low confidence";
  if (row[4].includes("2016 tract boundaries")) return "2016 tract boundaries";
  if (row[4].includes("Published tract")) return "CMHC tract";
  if (row[4].includes("preliminary")) return "Preliminary estimate";
  if (row[4].includes("Inherited")) return "Parent municipality";
  if (row[4].includes("survey-zone")) return "Survey-zone value";
  return row[5].replaceAll("_", " ");
}

export function provenanceLabel(row?: string[]): string {
  const grade = row?.[4].match(/grade ([A-D])\b/i)?.[1];
  return sourceName(row) + (grade === "D" ? " · use with caution" : grade ? ` · Grade ${grade}` : "");
}

export function mapPeriod({ metadata }: MapData) {
  if (isTransitMetric(metadata.metric)) {
    return transitServicePeriod(metadata.transit_snapshot) ?? `Snapshot ${transitSnapshotDate(metadata.transit_snapshot)}`;
  }
  if (metadata.metric === "population_estimate") return `July 1, ${metadata.year}${metadata.year === 2025 ? " (preliminary)" : ""}`;
  if (metadata.metric === "units_under_construction" || metadata.metric === "unabsorbed_units") {
    return `December ${metadata.cmhc_year ?? metadata.year}`;
  }
  if (isCmhcMetric(metadata.metric)) {
    return `${metadata.metric.startsWith("housing_") ? "Calendar year" : "October"} ${metadata.cmhc_year ?? metadata.year}`;
  }
  return metadata.metric === "population_growth_pct" ? "2016–2021 Census" : "2021 Census";
}

export function metricCell(area: ReportArea, map: MapData, metric: MetricKey) {
  const { geography_type, transit_snapshot } = map.metadata;
  const fields = (isCmhcMetric(metric) ? area.cmhc_metrics : area.metrics) as Partial<Record<MetricKey, number | null>> | null;
  const raw = fields?.[metric];
  const value = typeof raw === "number" && Number.isFinite(raw) ? raw : null;
  const rows = buildGeographyExportRows(geography_type, area.metrics, area.cmhc_metrics, area.cmhc_metrics?.year, transit_snapshot);
  const row = rows.find(r => r[0] === exportMetricLabel(metric));
  const status = value === null ? "Unavailable" : sourceName(row);
  const caution = value !== null && area.cmhc_metrics?.rms_cautions?.includes(metric) === true;
  return { value, display: value == null ? "—" : formatMetric(metric, value), status, caution };
}

// Protect reports during a year switch or a staggered frontend/API rollout.
// All printed comparisons must match the map's vintage and selected values.
export function coherentComparison(map: MapData, comparison: CompareResponse | null): ReportArea[] {
  if (!comparison?.items.length || comparison.items.length > 6) return [];
  if (new Set(comparison.items.map(area => area.geoid)).size !== comparison.items.length) return [];
  const features = new Map(map.features.map(f => [f.properties.geoid, f.properties]));
  return comparison.items.every(item => {
    const match = features.get(item.geoid);
    return match && match.type === item.type && match.metrics.year === item.metrics.year &&
      match.cmhc_metrics?.year === item.cmhc_metrics?.year &&
      match.cmhc_metrics?.rental_year === item.cmhc_metrics?.rental_year &&
      match.metrics.population_estimate_year === item.metrics.population_estimate_year &&
      match.value === metricCell(item, map, map.metadata.metric).value;
  // Use a single map snapshot for every indicator in the file. A cached
  // comparison response may predate a correction to a non-selected metric.
  }) ? comparison.items.map(item => features.get(item.geoid)!) : [];
}

export function downloadFile(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
}
