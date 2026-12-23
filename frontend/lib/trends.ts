import { CORE_DATA_REVISION, fetchJson } from "@/lib/api";
import { rowsToCsv } from "@/lib/csv-export";
import {
  isCmhcTrend, TREND_METRICS, TREND_SOURCES, trendPeriods, type CmhcTrend,
  type TrendArea, type TrendFrequency, type TrendMetric, type TrendPoint,
  type TrendSeries, type TrendSource, type TrendView
} from "@/lib/trend-model";
import type { ChangeStatus, GeographyLevel, InventoryDiscrepancy, RmsGrade } from "@/types";
import { inventoryNote, isConstruction, isInventory, localConstruction } from "@/lib/observation-scope";

type HistoryRow = Partial<Record<TrendMetric, number | null>> &
  Partial<Record<`${CmhcTrend}_source`, string | null>> & {
  inventory_discrepancies?: InventoryDiscrepancy[];
  year?: number;
  period?: string;
  starts_source?: string | null;
  completions_source?: string | null;
  survey_zone?: string | null;
  rms_cautions?: string[];
  rms_grades?: Record<string, RmsGrade>;
  rms_suppressed?: string[];
  construction_boundary_match?: boolean | null;
  same_sample_rent_change_pct?: number | null;
  same_sample_rent_change_status?: ChangeStatus | null;
  source_area?: string;
  source_url?: string;
  source_page?: number;
  warning?: string;
};
export type HistoryResponse = {
  items: { geoid: string; observations: HistoryRow[] }[];
};

export async function fetchHistory(
  ids: string, level: GeographyLevel, source: TrendSource, frequency: TrendFrequency, signal: AbortSignal
) {
  const params = new URLSearchParams({ ids });
  let history: HistoryResponse;
  if (source === "cmhc") {
    params.set("type", level);
    params.set("detail", "extended");
    params.set("data_revision", CORE_DATA_REVISION);
    history = await fetchJson<HistoryResponse>(`/api/history?${params}`, signal);
  } else {
    params.set("frequency", frequency);
    history = await fetchJson<HistoryResponse>(`/api/trreb-archive/history?${params}`, signal, 15000, "same-origin");
  }
  const expected = ids.split(",");
  const periods = new Set(trendPeriods(source, frequency));
  if (!Array.isArray(history?.items) || history.items.length !== expected.length ||
      new Set(expected).size !== expected.length ||
      history.items.some((item, index) => item?.geoid !== expected[index] || !Array.isArray(item.observations))) {
    throw new Error("Unexpected historical coverage");
  }
  for (const { observations } of history.items) {
    const seen = new Set<string>();
    for (const row of observations) {
      const period = source === "cmhc" ? String(row?.year) : row?.period;
      if (!period || !periods.has(period) || seen.has(period) ||
          (row.period !== undefined && row.period !== period)) {
        throw new Error("Unexpected historical period");
      }
      seen.add(period);
    }
  }
  return history;
}

export function cmhcMethod(row: HistoryRow, metric: TrendMetric) {
  if (!isCmhcTrend(metric)) return null;
  if (metric === "housing_starts_total") return row.starts_source;
  if (metric === "housing_completions") return row.completions_source;
  return row[`${metric}_source`];
}

function cmhcSource(row: HistoryRow, metric: TrendMetric, level: GeographyLevel) {
  const construction = isConstruction(metric);
  const survey = metric === "unabsorbed_units" ? "CMHC Market Absorption Survey (December)"
    : metric === "units_under_construction" ? "CMHC Starts and Completions (December)"
    : construction ? "CMHC Starts and Completions" : "CMHC October Rental Market Survey";
  const method = cmhcMethod(row, metric);
  switch (method) {
    case "official":
      if (construction && row.construction_boundary_match === false) return survey + " · 2016 tract geography";
      return survey + (level === "municipality" ? " · municipality" : " · official tract value");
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

function isDirect(row: HistoryRow, metric: TrendMetric): boolean {
  return cmhcMethod(row, metric) === "official" && (!isConstruction(metric) || (row.year != null &&
    localConstruction({ year: row.year, construction_boundary_match: row.construction_boundary_match })));
}

export function buildTrendSeries(
  history: HistoryResponse, areas: TrendArea[], level: GeographyLevel,
  { metric, frequency }: TrendView, localOnly = false
): TrendSeries[] {
  const source = TREND_METRICS[metric].source;
  const periods = trendPeriods(source, frequency, metric);
  const strict = localOnly && level === "census_tract" && source === "cmhc";
  const items = new Map(history.items.map(item => [item.geoid, item.observations]));
  return areas.map(({ geoid, name }) => {
    const rows = new Map(items.get(geoid)?.map(row => [row.period ?? String(row.year), row]));
    const points = periods.map((period): TrendPoint => {
      const row = rows.get(period);
      const priorKey = String(Number(period.slice(0, 4)) - 1) + period.slice(4);
      if (strict && row && !isDirect(row, metric)) {
        return { period, value: null, yoy: null, source: row.rms_suppressed?.includes(metric)
          ? "CMHC · withheld for this tract" : "CMHC · no direct tract observation",
          warning: "Only direct tract observations are shown. Wider-area figures and allocations are hidden." };
      }
      const current = row?.[metric];
      const priorRow = rows.get(priorKey);
      const prior = strict && priorRow && !isDirect(priorRow, metric) ? null : priorRow?.[metric];
      const value = typeof current === "number" && Number.isFinite(current) ? current : null;
      const yoy = yearOverYear(value, typeof prior === "number" && Number.isFinite(prior) ? prior : null, metric);
      if (!row) return { period, value, yoy, source: TREND_SOURCES[source] + " · no published row" };
      if (source === "cmhc") {
        const method = value === null && row.rms_suppressed?.includes(metric)
          ? "CMHC October Rental Market Survey · withheld by CMHC"
          : cmhcSource(row, metric, level);
        const changed = yoy !== null && priorRow && cmhcSource(priorRow, metric, level) !== method;
        const grade = row.rms_grades?.[metric];
        const caution = grade === "D" || row.rms_cautions?.includes(metric);
        const sameSample = metric === "average_rent_total" && level === "municipality" ? {
          change: row.same_sample_rent_change_status === "published" && Number.isFinite(row.same_sample_rent_change_pct)
            ? row.same_sample_rent_change_pct ?? null : null,
          status: row.same_sample_rent_change_status ?? null,
          grade: row.rms_grades?.same_sample_rent_change_pct
        } : undefined;
        const notes = [];
        const sourceCode = cmhcMethod(row, metric);
        const earlierBoundary = isConstruction(metric) && row.construction_boundary_match === false;
        const inventoryWarnings: NonNullable<TrendPoint["inventoryWarnings"]> = [];
        if (row.year != null && isInventory(metric)) {
          const warning = inventoryNote({ year: row.year, inventory_discrepancies: row.inventory_discrepancies, local_only: strict }, metric);
          if (warning) inventoryWarnings.push({ year: row.year, message: warning });
          if (yoy !== null && priorRow?.year != null) {
            const priorWarning = inventoryNote({
              year: priorRow.year, inventory_discrepancies: priorRow.inventory_discrepancies, local_only: strict
            }, metric);
            if (priorWarning) inventoryWarnings.push({
              year: priorRow.year, message: "Prior year used for this change. " + priorWarning
            });
          }
          for (const { message } of inventoryWarnings) notes.push(message);
        }
        if (sameSample?.grade === "D") notes.push("CMHC grades the same-building change D. Use it with caution.");
        if (row.rms_suppressed?.includes(metric) && value !== null) notes.push("CMHC withheld the local figure. This value covers a wider area.");
        if (earlierBoundary && sourceCode === "official") notes.push("The historical count covers the 2016 tract. Its footprint may differ from the current map.");
        if (caution) notes.push("CMHC grades the flagged survey estimates D. Use them with caution.");
        if (yoy !== null && (priorRow?.rms_cautions?.includes(metric) || priorRow?.rms_grades?.[metric] === "D")) {
          notes.push("The prior year includes a grade D estimate. Interpret the change with caution.");
        }
        if (changed) notes.push("Some year-over-year comparisons span a change in geographic coverage or estimation method. Check each year’s source before interpreting the change.");
        return { period, value, yoy, sameSample, grade: grade ?? (caution ? "D" : undefined), caution, source: method + (grade ? ` (grade ${grade})` : caution ? " (grade D)" : ""),
          ...(level === "census_tract" ? { cmhcMethod: sourceCode, earlierBoundary } : {}),
          ...(inventoryWarnings.length ? { inventoryWarnings } : {}),
          warning: notes.join("\n") || undefined };
      }
      const report = source === "lease" ? "TRREB Rental Market · apartments" : "TRREB Market Watch · all home types";
      return { period, value, yoy, source: `${report} · ${row.source_area}`, sourceUrl: row.source_url,
        page: row.source_page, warning: row.warning };
    });
    return { geoid, name, points, ...(strict ? { localOnly: true } : {}) };
  });
}

export function trendCsv(view: TrendView, data: TrendSeries[]) {
  const { label, unit, source } = TREND_METRICS[view.metric];
  const includeChange = data.some(area => area.points.some(point => point.sameSample));
  const notes = source === "cmhc" ? "" : "Toronto Regional Real Estate Board (TRREB) reporting area. Census boundary equivalence is unverified.";
  return rowsToCsv([
    ["Area ID", "Area", "Metric", "Frequency", "Period", "Value", "Unit", "Year-over-year change",
      "Change unit", "Source", "Report", "Page", "Notes",
      ...(includeChange ? ["CMHC same-building change (%)", "Change status", "Change grade"] : [])],
    ...data.flatMap(area => area.points.map(point => [
      area.geoid, area.name, label, view.frequency, point.period, String(point.value ?? ""),
      unit === "currency" ? "CAD" : unit, String(point.yoy ?? ""),
      unit === "percent" ? "percentage points" : "percent", point.source,
      point.sourceUrl ?? "", String(point.page ?? ""), [notes, area.localOnly ? "Selected geography only." : "", point.warning?.replaceAll("\n", " ")].filter(Boolean).join(" "),
      ...(includeChange ? [String(point.sameSample?.change ?? ""), point.sameSample?.status ?? "", point.sameSample?.grade ?? ""] : [])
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
