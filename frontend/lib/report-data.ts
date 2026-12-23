import { getMetricLabel } from "@/lib/api";
import { buildTrendSeries, fetchHistory, type HistoryResponse } from "@/lib/trends";
import { isCmhcTrend, TREND_METRICS, trendPeriods, type TrendMetric, type TrendView } from "@/lib/trend-model";
import type { ResaleViewState } from "@/lib/dashboard-url";
import { inventoryNote, INVENTORY, isConstruction, isStartsBreakdown } from "@/lib/observation-scope";
import { metricCell, type ReportContext } from "@/lib/reporting";
import { periodLabel, valueLabel } from "@/components/trends/presentation";
import { transitServicePeriod, transitSnapshotDate } from "@/lib/transit";
import { TRREB_MODE } from "@/lib/trreb-mode";
import type { MapData, MetricKey } from "@/types";

export type ReportOptions = { trend: TrendView; resale: ResaleViewState };
type Row = { name: string; values: string[]; active?: boolean };
type Group = { title: string; rows: Row[] };

export function reportPeriods(map: MapData, { trend, resale }: ReportOptions) {
  const archive = TRREB_MODE === "archive" && map.metadata.geography_type === "municipality";
  const source = trend.open && TREND_METRICS[trend.metric].source;
  const salePeriod = source === "resale"
    ? trend.period ?? trendPeriods("resale", trend.frequency).at(-1)!
    : String(resale.year) + (resale.month ? "-" + String(resale.month).padStart(2, "0") : "");
  const leasePeriod = (source === "lease" && trend.period) || trendPeriods("lease", "quarterly").at(-1)!;
  const { metric, cmhc_year } = map.metadata;
  const view: TrendView = trend.open ? trend : {
    open: true, frequency: "annual", period: (isConstruction(metric)
      ? cmhc_year : map.features[0]?.properties.cmhc_metrics?.rental_year ?? cmhc_year)?.toString(),
    metric: isCmhcTrend(metric) ? metric : "average_rent_total"
  };
  return { archive, salePeriod, leasePeriod, view };
}

const suffix: Record<string, string> = {
  "Estimated": " est.", "Estimated from parent tract": " split",
  "Parent municipality": " parent", "Survey-zone value": " zone",
  "low confidence": " !", "derived": " calc.", "2016 tract boundaries": " 2016"
};

export async function reportData({ map, areas }: ReportContext, options: ReportOptions, signal: AbortSignal) {
  const level = map.metadata.geography_type;
  const ids = areas.map(a => a.geoid).join(",");
  const { archive, salePeriod, leasePeriod, view } = reportPeriods(map, options);
  const source = TREND_METRICS[view.metric].source;
  if (!archive && source !== "cmhc") throw new Error("TRREB unavailable for this geography");
  const requests = new Map<string, Promise<HistoryResponse>>();
  function history({ metric, frequency }: TrendView) {
    const source = TREND_METRICS[metric].source;
    const key = source + frequency;
    if (!requests.has(key)) requests.set(key, fetchHistory(ids, level, source, frequency, signal));
    return requests.get(key)!;
  }
  const resale: TrendView = { open: true, metric: "sales", frequency: salePeriod.includes("-") ? "monthly" : "annual", period: salePeriod };
  const leases: TrendView = { open: true, metric: "leased", frequency: "quarterly", period: leasePeriod };
  // The chart explicitly requested by the reader is required. A temporary
  // outage of either supplementary archive should not hide other figures.
  const optional = (selection: TrendView) => archive ? history(selection).catch(() => null) : null;
  const [historical, sales, rents] = await Promise.all([history(view), optional(resale), optional(leases)]);
  signal.throwIfAborted();
  const series = buildTrendSeries(historical, areas, level, view, map.metadata.local_only);
  const groups: Group[] = [];
  function row(name: string, metric: MetricKey): Row {
    return { name, active: metric === map.metadata.metric, values: areas.map(area => {
      const { display, status, caution } = metricCell(area, map, metric);
      return display + (suffix[status] ?? "") + (caution ? "*" : "");
    }) };
  }
  const cmhcYear = map.metadata.cmhc_year ?? areas[0].cmhc_metrics?.year;
  const rentalYear = areas[0].cmhc_metrics?.rental_year ?? cmhcYear;
  const populationYear = areas[0].metrics.population_estimate_year;
  const snapshot = map.metadata.transit_snapshot;
  groups.push({
    title: "Households and affordability   /   Statistics Canada · 2021 Census",
    rows: [
      row("Population", "population"), row("Growth, 2016–2021", "population_growth_pct"),
      row("Median household income", "median_income"), row("Median rent", "median_rent"),
      row("Rent burden", "rent_burden_pct"), row("Affordability index", "affordability_index")
    ]
  });
  if (level === "municipality" && populationYear) {
    groups.push({
      title: `Population   /   Statistics Canada · July 1, ${populationYear}${populationYear === 2025 ? " · preliminary" : ""}`,
      rows: [row("Population estimate", "population_estimate")]
    });
  }
  if (rentalYear) {
    groups.push({
      title: `Rental market   /   CMHC · October ${rentalYear} survey`,
      rows: [
        row("Average rent", "average_rent_total"),
        row("Two-bedroom rent", "average_rent_2br"),
        ...(map.metadata.metric.startsWith("average_rent_") &&
          !["average_rent_total", "average_rent_2br"].includes(map.metadata.metric)
          ? [row(getMetricLabel(map.metadata.metric), map.metadata.metric)] : []),
        row("Vacancy rate", "vacancy_rate"), row("Rental universe", "rental_universe")
      ]
    });
  }
  if (cmhcYear && areas[0].cmhc_metrics?.construction_year !== null) {
    groups.push({
      title: `Construction   /   CMHC · ${cmhcYear} calendar year`,
      rows: [
        row("Housing starts", "housing_starts_total"),
        ...(isStartsBreakdown(map.metadata.metric) ? [row(getMetricLabel(map.metadata.metric), map.metadata.metric)] : []),
        row("Completions", "housing_completions"),
        row("Under construction, Dec", "units_under_construction"), row("Unabsorbed, Dec", "unabsorbed_units")
      ]
    });
  }
  const notices = new Set<string>();
  for (const area of areas) {
    for (const field of INVENTORY) {
      const note = inventoryNote(area.cmhc_metrics, field);
      if (note) notices.add(`${level === "census_tract" ? area.county : area.name} · ${note}`);
    }
  }
  if (areas[0].cmhc_metrics?.construction_year === null) {
    notices.add("Construction is omitted because this survey year has no complete annual construction totals.");
  }
  if (level === "census_tract") {
    if (map.metadata.local_only) notices.add("Only direct observations for the mapped tracts are shown. Wider-area and allocated CMHC figures are hidden.");
    else if (areas.some(area => area.cmhc_metrics?.construction_boundary_match === false)) {
      notices.add("2016 = previous tract boundaries. These historical construction counts can cover a different area.");
    }
    groups.push({
      title: `Transit access   /   GTFS · ${transitServicePeriod(snapshot) ?? transitSnapshotDate(snapshot)} · calculated`,
      rows: [row("Nearby routes", "transit_route_count"), row("Access score", "transit_score")]
    });
  }
  if (archive) {
    function marketGroup(title: string, history: HistoryResponse, selection: TrendView, metrics: TrendMetric[]) {
      const references = new Set<string>();
      const rows = metrics.map(metric => ({
        name: TREND_METRICS[metric].label,
        values: buildTrendSeries(history, areas, level, { ...selection, metric }).map(area => {
          const point = area.points.find(p => p.period === selection.period);
          if (point?.warning) notices.add(`${periodLabel(point.period)} · ${point.warning}`);
          if (point?.page) references.add(String(point.page));
          return point?.value == null ? "—" : valueLabel(point.value, TREND_METRICS[metric].unit);
        })
      }));
      const pages = references.size ? ` · p. ${[...references].join(", ")}` : "";
      groups.push({ title: `${title}   /   ${periodLabel(selection.period!)}${pages}`, rows });
    }
    const leaseMetric = source === "lease" && view.metric !== "leased" ? view.metric : "rent_one";
    if (sales) marketGroup("Resale   /   TRREB Market Watch", sales, resale, ["median_price", "sales", "property_days"]);
    else notices.add(`TRREB resale figures for ${periodLabel(salePeriod)} could not be loaded. Download again later to include them.`);
    if (rents) marketGroup("Apartment leases   /   TRREB Rental Market Report", rents, leases, ["leased", leaseMetric]);
    else notices.add(`TRREB apartment leases for ${periodLabel(leasePeriod)} could not be loaded. Download again later to include them.`);
  }
  return { groups, series, view, notices: [...notices], archive };
}
