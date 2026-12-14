import { fetchJson } from "@/lib/api";
import { rowsToCsv } from "@/lib/csv-export";
import {
  TREND_METRICS, TREND_SOURCES, trendPeriods,
  type TrendArea, type TrendFrequency, type TrendMetric, type TrendPoint,
  type TrendSeries, type TrendSource, type TrendView
} from "@/lib/trend-model";
import type { GeographyLevel } from "@/types";

type HistoryRow = Partial<Record<TrendMetric, number | null>> & {
  year?: number;
  period?: string;
  starts_source?: string | null;
  completions_source?: string | null;
  vacancy_rate_source?: string | null;
  average_rent_total_source?: string | null;
  survey_zone?: string | null;
  source_area?: string;
  source_url?: string;
  source_page?: number;
  warning?: string;
};
export type HistoryResponse = {
  items: { geoid: string; observations: HistoryRow[] }[];
};

export function fetchHistory(
  ids: string, level: GeographyLevel, source: TrendSource, frequency: TrendFrequency, signal: AbortSignal
) {
  const params = new URLSearchParams({ ids });
  if (source === "cmhc") {
    params.set("type", level);
    return fetchJson<HistoryResponse>(`/api/history?${params}`, signal);
  }
  params.set("frequency", frequency);
  return fetchJson<HistoryResponse>(`/api/trreb-archive/history?${params}`, signal, 15000, "same-origin");
}

function cmhcSource(row: HistoryRow, metric: TrendMetric, level: GeographyLevel) {
  const construction = metric === "housing_starts_total" || metric === "housing_completions";
  const survey = construction ? "CMHC Starts and Completions" : "CMHC October Rental Market Survey";
  const method = metric === "housing_starts_total" ? row.starts_source :
    metric === "housing_completions" ? row.completions_source :
    metric === "vacancy_rate" ? row.vacancy_rate_source : row.average_rent_total_source;
  switch (method) {
    case "official": return survey + (level === "municipality" ? " · municipality" : " · official tract value");
    case "estimated_parent": return survey + " · estimated from parent tract";
    case "estimated": return survey + " · estimated from municipality";
    case "survey_zone": return survey + " · survey zone" + (row.survey_zone ? ` (${row.survey_zone})` : "");
    case "inherited_municipality": return survey + " · parent municipality";
    case "municipality": return survey + " · municipality";
    default: return survey + " · unavailable";
  }
}

export function yearOverYear(value: number | null, prior: number | null, metric: TrendMetric) {
  if (value === null || prior === null) return null;
  if (metric === "vacancy_rate") return Number((value - prior).toFixed(6));
  return prior === 0 ? null : Number(((value - prior) / prior * 100).toFixed(6));
}

export function buildTrendSeries(
  history: HistoryResponse, areas: TrendArea[], level: GeographyLevel,
  { metric, frequency }: TrendView
): TrendSeries[] {
  const source = TREND_METRICS[metric].source;
  const periods = trendPeriods(source, frequency);
  const items = new Map(history.items.map(item => [item.geoid, item.observations]));
  return areas.map(({ geoid, name }) => {
    const rows = new Map(items.get(geoid)?.map(row => [row.period ?? String(row.year), row]));
    const points = periods.map((period): TrendPoint => {
      const row = rows.get(period);
      const priorKey = String(Number(period.slice(0, 4)) - 1) + period.slice(4);
      const current = row?.[metric];
      const priorRow = rows.get(priorKey);
      const prior = priorRow?.[metric];
      const value = typeof current === "number" && Number.isFinite(current) ? current : null;
      const yoy = yearOverYear(value, typeof prior === "number" && Number.isFinite(prior) ? prior : null, metric);
      if (!row) return { period, value, yoy, source: TREND_SOURCES[source] + " · no published row" };
      if (source === "cmhc") {
        const method = cmhcSource(row, metric, level);
        const changed = yoy !== null && priorRow && cmhcSource(priorRow, metric, level) !== method;
        return { period, value, yoy, source: method,
          warning: changed ? "Some year-over-year comparisons span a change in geographic coverage or estimation method. Check each year’s source before interpreting the change." : undefined };
      }
      const report = source === "lease" ? "TRREB Rental Market · apartments" : "TRREB Market Watch · all home types";
      return { period, value, yoy, source: `${report} · ${row.source_area}`, sourceUrl: row.source_url,
        page: row.source_page, warning: row.warning };
    });
    return { geoid, name, points };
  });
}

export function trendCsv(view: TrendView, data: TrendSeries[]) {
  const { label, unit, source } = TREND_METRICS[view.metric];
  const notes = source === "cmhc" ? "" : "Toronto Regional Real Estate Board (TRREB) reporting area. Census boundary equivalence is unverified.";
  return rowsToCsv([
    ["Area ID", "Area", "Metric", "Frequency", "Period", "Value", "Unit", "Year-over-year change",
      "Change unit", "Source", "Report", "Page", "Notes"],
    ...data.flatMap(area => area.points.map(point => [
      area.geoid, area.name, label, view.frequency, point.period, String(point.value ?? ""),
      unit === "currency" ? "CAD" : unit, String(point.yoy ?? ""),
      unit === "percent" ? "percentage points" : "percent", point.source,
      point.sourceUrl ?? "", String(point.page ?? ""), [notes, point.warning].filter(Boolean).join(" ")
    ]))
  ]);
}

export function downloadTrendCsv(view: TrendView, data: TrendSeries[]) {
  const url = URL.createObjectURL(new Blob(["\ufeff", trendCsv(view, data)], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `civicscope-${view.metric}-${view.frequency}.csv`;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
