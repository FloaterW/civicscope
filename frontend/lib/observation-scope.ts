import type { CmhcMetricValues, CmhcRmsSource, CompareResponse, MetricKey, MetricValues } from "@/types";

export const SURVEY_FIELDS = [
  "vacancy_rate", "average_rent_total", "average_rent_bachelor", "average_rent_1br",
  "average_rent_2br", "average_rent_3br_plus"
] as const;
export const RENTAL_FIELDS = [...SURVEY_FIELDS, "turnover_rate", "availability_rate"] as const;
export const START_TYPES = [
  "housing_starts_single", "housing_starts_semi", "housing_starts_row", "housing_starts_apartment"
] as const;
export const INVENTORY = ["units_under_construction", "unabsorbed_units"] as const;
export const POPULATION_YEARS = Array.from({ length: 8 }, (_, i) => 2018 + i);
export const LATEST_ESTIMATE = POPULATION_YEARS[POPULATION_YEARS.length - 1];

export function isSurveyMeasure(metric: string): metric is typeof SURVEY_FIELDS[number] {
  return SURVEY_FIELDS.some(key => key === metric);
}

export function isStartsBreakdown(metric: string): metric is typeof START_TYPES[number] {
  return START_TYPES.some(key => key === metric);
}

export function isInventory(metric: string): metric is typeof INVENTORY[number] {
  return INVENTORY.some(key => key === metric);
}

export function isConstruction(metric: string) {
  return metric === "housing_starts_total" || metric === "housing_completions" ||
    isStartsBreakdown(metric) || isInventory(metric);
}

export function isRentalMetric(metric: string) {
  return metric === "rental_universe" || RENTAL_FIELDS.some(field => field === metric);
}

export function rentSource(row: Partial<CmhcMetricValues>, field: MetricKey): CmhcRmsSource | null | undefined {
  switch (field) {
    case "vacancy_rate": return row.vacancy_rate_source;
    case "average_rent_total": return row.average_rent_total_source;
    case "average_rent_bachelor": case "average_rent_1br": case "average_rent_2br": case "average_rent_3br_plus":
      // Pre-release APIs exposed only one source for every bedroom type.
      return (`${field}_source` in row) ? row[`${field}_source`] : row.other_rms_source;
    default: return row.other_rms_source;
  }
}

export function gradeText(row: Partial<CmhcMetricValues>, field: MetricKey | "same_sample_rent_change_pct") {
  const grade = row.rms_grades?.[field] ?? (row.rms_cautions?.includes(field) ? "D" : undefined);
  return grade === "D" ? "CMHC grade D · use with caution" : grade ? `Grade ${grade}` : "";
}

/** A change of boundary is a change of geography even when the tract ID survived. */
export function localConstruction(row: Pick<CmhcMetricValues, "year" | "construction_boundary_match">) {
  return row.year >= 2023 || row.construction_boundary_match === true;
}

/** Project before formatting. Cards, comparisons, the scale and files must agree.
 * Never mutate the all-sources cache when the filter is toggled. */
export function localTract(row: CmhcMetricValues): CmhcMetricValues {
  const out = { ...row, local_only: true, allocated: false, rms_grades: { ...row.rms_grades } };
  for (const field of RENTAL_FIELDS) {
    if (rentSource(row, field) === "official") continue;
    out[field] = null;
    if (field !== "turnover_rate" && field !== "availability_rate") out[`${field}_source`] = null;
    delete out.rms_grades[field];
  }
  out.rms_cautions = row.rms_cautions?.filter(key => RENTAL_FIELDS.some(field => field === key && out[field] != null));
  delete out.other_rms_source;
  if (row.rental_universe_source !== "official") {
    out.rental_universe = null;
    out.rental_universe_source = null;
  }
  if (!localConstruction(row) || row.starts_source !== "official") {
    out.housing_starts_total = null;
    out.starts_source = null;
  }
  if (!localConstruction(row) || row.completions_source !== "official") {
    out.housing_completions = null;
    out.completions_source = null;
  }
  for (const field of [...START_TYPES, ...INVENTORY] as const) {
    if (!localConstruction(row) || row[`${field}_source`] !== "official") {
      out[field] = null;
      out[`${field}_source`] = null;
    }
  }
  return out;
}

export function inventoryNote(row: Pick<CmhcMetricValues, "inventory_discrepancies" | "year" | "construction_year" | "local_only"> | null | undefined, metric: MetricKey) {
  const difference = row?.inventory_discrepancies?.find(entry =>
    entry.metric === metric && entry.year === (row.construction_year ?? row.year) && entry.month === 12);
  if (!difference || !difference.difference) return "";
  const measure = metric === "units_under_construction" ? "homes under construction" : "unabsorbed homes";
  const scope = difference.level === "CSD" ? "municipal" : "metro";
  const detail = row?.local_only ? "" : ` (${difference.tract_sum.toLocaleString("en-CA")} combined vs. ${difference.published_total.toLocaleString("en-CA")} published)`;
  return `For ${measure} in December ${difference.year}, CMHC’s tract sum differs from its ${scope} total${detail}. Each figure is shown as published.`;
}

export function selectEstimate(metrics: MetricValues, year: number): MetricValues {
  if (!metrics.population_estimates) return metrics;
  return { ...metrics, population_estimate: metrics.population_estimates[year] ?? null,
    population_estimate_year: year };
}

export function projectComparison(data: CompareResponse | null, localOnly: boolean, estimateYear: number) {
  if (!data) return null;
  return { ...data, items: data.items.map(item => ({
    ...item, metrics: selectEstimate(item.metrics, estimateYear),
    cmhc_metrics: localOnly && item.type === "census_tract" && item.cmhc_metrics
      ? localTract(item.cmhc_metrics) : item.cmhc_metrics
  })) };
}
