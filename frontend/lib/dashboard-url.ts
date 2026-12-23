import { isCmhcMetric, metricOptions } from "@/lib/api";
import { isTransitMetric } from "@/lib/transit";
import { LATEST_ESTIMATE, POPULATION_YEARS } from "@/lib/observation-scope";
import { TREND_FREQUENCIES, TREND_METRICS, trendPeriods, validResalePeriod, type TrendMetric, type TrendView } from "@/lib/trend-model";
import { TRREB_MODE } from "@/lib/trreb-mode";
import type { GeographyLevel, MetricKey } from "@/types";

export const DEFAULT_DASHBOARD_LEVEL: GeographyLevel = "municipality";
export const DEFAULT_DASHBOARD_METRIC: MetricKey = "rent_burden_pct";

export type ResaleViewState = { year: number; month?: number; expanded: boolean };
export const DEFAULT_RESALE_VIEW: ResaleViewState = { year: 2025, expanded: false };

function parseResaleView(params: URLSearchParams): ResaleViewState | undefined {
  const year = params.get("resale_year");
  const month = params.get("resale_month");
  if (!validResalePeriod(year, month, TRREB_MODE === "archive")) return undefined;
  return { year: Number(year), ...(month === null ? {} : { month: Number(month) }), expanded: params.get("resale_open") === "1" };
}

function parseTrend(params: URLSearchParams, level: GeographyLevel): TrendView | undefined {
  const metric = params.get("trend") as TrendMetric | null;
  if (!metric || !Object.hasOwn(TREND_METRICS, metric)) return;
  const source = TREND_METRICS[metric].source;
  if (source !== "cmhc" && (level !== "municipality" || TRREB_MODE !== "archive")) return;
  const allowed = TREND_FREQUENCIES[source];
  const frequency = allowed.find(f => f === params.get("trend_frequency")) ?? allowed[0];
  const period = params.get("trend_period");
  return { open: true, metric, frequency, ...(period && trendPeriods(source, frequency, metric).includes(period) ? { period } : {}) };
}

export type DashboardUrlState = {
  level: GeographyLevel;
  metric: MetricKey;
  year?: number;
  geoid?: string;
  compareIds?: string[];
  resale?: ResaleViewState;
  trend?: TrendView;
  localOnly?: boolean;
  adjustedForTransit: boolean;
};

const geographyLevels = new Set<GeographyLevel>(["municipality", "census_tract"]);
const metricKeys = new Set<MetricKey>(metricOptions.map((option) => option.key));

function isGeographyLevel(value: string | null): value is GeographyLevel {
  return value !== null && geographyLevels.has(value as GeographyLevel);
}

function isMetricKey(value: string | null): value is MetricKey {
  return value !== null && metricKeys.has(value as MetricKey);
}

function parseYear(value: string | null): number | undefined {
  if (!value || !/^\d{4}$/.test(value)) {
    return undefined;
  }
  const year = Number(value);
  return year >= 1900 && year <= 2100 ? year : undefined;
}

function isGeoidForLevel(value: string, level: GeographyLevel): boolean {
  return level === "municipality" ? /^\d{7}$/.test(value) : /^\d{7}\.\d{2}$/.test(value);
}

export function normalizeCompareIds(ids: string[], level: GeographyLevel): string[] {
  return [...new Set(ids.map((id) => id.trim()).filter((id) => isGeoidForLevel(id, level)))].slice(0, 6);
}

/** Parse and validate CivicScope-owned query parameters. */
export function parseDashboardUrl(search: string): DashboardUrlState {
  const params = new URLSearchParams(search);
  const metric = isMetricKey(params.get("metric"))
    ? (params.get("metric") as MetricKey)
    : DEFAULT_DASHBOARD_METRIC;
  const requestedLevel = isGeographyLevel(params.get("level"))
    ? (params.get("level") as GeographyLevel)
    : DEFAULT_DASHBOARD_LEVEL;
  const adjustedForTransit = isTransitMetric(metric) && requestedLevel !== "census_tract";
  const level: GeographyLevel = metric === "population_estimate" ? "municipality" : adjustedForTransit ? "census_tract" : requestedLevel;
  const estimateYear = parseYear(params.get("year"));
  const requestedGeoid = params.get("geoid")?.trim();
  const compareIds = normalizeCompareIds((params.get("compare") ?? "").split(","), level);
  const resale = parseResaleView(params);
  const trend = parseTrend(params, level);

  return {
    level,
    metric,
    ...(level === "census_tract" && params.get("scope") === "local" ? { localOnly: true } : {}),
    year: metric === "population_estimate" ? (estimateYear && POPULATION_YEARS.includes(estimateYear) ? estimateYear : LATEST_ESTIMATE)
      : isCmhcMetric(metric) ? parseYear(params.get("year")) : undefined,
    geoid:
      requestedGeoid && isGeoidForLevel(requestedGeoid, level) ? requestedGeoid : undefined,
    adjustedForTransit,
    ...(trend ? { trend } : {}),
    ...(compareIds.length ? { compareIds } : {}),
    ...(resale ? { resale } : {})
  };
}

/** Build a same-page URL while retaining query parameters and the hash owned by other features. */
export function buildDashboardUrl(
  currentHref: string,
  state: Omit<DashboardUrlState, "adjustedForTransit">
): string {
  const url = new URL(currentHref);
  const trend = state.trend ?? parseTrend(url.searchParams, state.level);
  for (const key of ["trend", "trend_frequency", "trend_period"]) url.searchParams.delete(key);
  if (state.trend?.open && !url.hash) url.hash = "trends";
  if (!trend?.open && url.hash === "#trends") url.hash = "";
  if (trend?.open) {
    url.searchParams.set("trend", trend.metric);
    url.searchParams.set("trend_frequency", trend.frequency);
    if (trend.period) url.searchParams.set("trend_period", trend.period);
  }
  // Contextual map changes retain the independent resale research period.
  const resale = state.resale ?? parseResaleView(url.searchParams);
  for (const key of ["resale_year", "resale_month", "resale_open"]) url.searchParams.delete(key);
  if (resale) {
    url.searchParams.set("resale_year", String(resale.year));
    if (resale.month !== undefined) url.searchParams.set("resale_month", String(resale.month));
    if (resale.expanded) url.searchParams.set("resale_open", "1");
  }
  url.searchParams.set("level", state.level);
  url.searchParams.set("metric", state.metric);
  const compareIds = normalizeCompareIds(state.compareIds ?? (url.searchParams.get("compare") ?? "").split(","), state.level);
  if (compareIds.length) url.searchParams.set("compare", compareIds.join(","));
  else url.searchParams.delete("compare");

  if (state.level === "census_tract" && (state.localOnly ?? (url.searchParams.get("scope") === "local"))) {
    url.searchParams.set("scope", "local");
  } else url.searchParams.delete("scope");

  if ((isCmhcMetric(state.metric) || state.metric === "population_estimate") && state.year !== undefined) {
    url.searchParams.set("year", String(state.year));
  } else {
    url.searchParams.delete("year");
  }

  if (state.geoid) {
    url.searchParams.set("geoid", state.geoid);
  } else {
    url.searchParams.delete("geoid");
  }

  return `${url.pathname}${url.search}${url.hash}`;
}
