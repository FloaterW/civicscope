"use client";

import { Download, MapPin, MousePointerClick, X } from "lucide-react";
import { Children, createContext, isValidElement, useCallback, useContext, type ReactNode } from "react";

import { formatMetric, getMetricLabel, isCmhcMetric } from "@/lib/api";
import { buildGeographyExportRows, rowsToCsv } from "@/lib/csv-export";
import type { ResaleViewState } from "@/lib/dashboard-url";
import { gradeText, inventoryNote, INVENTORY, isStartsBreakdown, rentSource, START_TYPES } from "@/lib/observation-scope";
import { selectionQuality } from "@/lib/selection-quality";
import {
  transitAgencyNames,
  transitCoverageLabel,
  transitServicePeriod,
  transitSnapshotDate
} from "@/lib/transit";
import type {
  CmhcCountSource,
  CmhcMetricValues,
  Geography,
  GeographyLevel,
  MetricFieldStatus,
  MetricKey,
  MetricValues,
  TransitSnapshot
} from "@/types";

import { DataQualityBadge } from "./DataQualityBadge";
import { StatisticCard } from "./StatisticCard";
import { TrrebResaleSection } from "./TrrebResaleSection";
import { TRREB_MODE } from "@/lib/trreb-mode";

type Props = {
  resaleView: ResaleViewState;
  onResaleViewChange: (view: ResaleViewState) => void;
  geography: Geography | null;
  metric: MetricKey;
  geographyLevel: GeographyLevel;
  cmhcMetrics?: CmhcMetricValues | null;
  cmhcLoading?: boolean;
  cmhcError?: boolean;
  onRetryCmhc?: () => void;
  cmhcYear?: number;
  transitSnapshot?: TransitSnapshot;
  onFindArea: () => void;
  onClear: () => void;
};

const emptyCopy: Record<GeographyLevel, string> = {
  municipality: "Find a municipality",
  census_tract: "Find a census tract"
};

const censusCopy: Record<GeographyLevel, string> = {
  municipality:
    "Explore household income, rent and affordability from the 2021 Census Profile.",
  census_tract:
    "Explore 2021 Census Profile metrics. Estimated and unavailable tract values are labeled."
};

const cmhcCopy: Record<GeographyLevel, string> = {
  municipality:
    "Explore CMHC rental-market and construction data. Each topic shows its own reference period.",
  census_tract:
    "Check whether each figure covers this tract, a survey zone or its parent municipality."
};

const transitCopy: Record<GeographyLevel, string> = {
  municipality:
    "Transit scores are available at the census tract level. Switch to tract view to see transit accessibility.",
  census_tract:
    "The map shows GTA census tracts scored by transit accessibility using the disclosed packaged GTFS snapshot."
};

const TRANSIT_METRIC_KEYS = new Set(["transit_score", "transit_route_count"]);
const SelectedMetric = createContext<MetricKey>("rent_burden_pct");

function metricTopic(metric: MetricKey): string {
  if (metric === "population" || metric === "population_estimate" || metric === "population_growth_pct") return "population";
  if (TRANSIT_METRIC_KEYS.has(metric)) return "transit";
  if (metric.startsWith("housing_") || metric === "units_under_construction" || metric === "unabsorbed_units") return "construction";
  return isCmhcMetric(metric) ? "rental" : "census";
}

// Sort the actual DOM, not just the visual order, so keyboard navigation follows the page.
function TopicSections({ children }: { children: ReactNode }) {
  const activeTopic = metricTopic(useContext(SelectedMetric));
  const priority = (child: ReactNode) => isValidElement<{ topic: string }>(child) && child.props.topic === activeTopic ? 0 : 1;
  return <div className="mt-4 space-y-3">{Children.toArray(children).sort((a, b) => priority(a) - priority(b))}</div>;
}

function ConstructionNotes({ values }: { values: CmhcMetricValues }) {
  const sources = [values.starts_source, values.completions_source,
    values.units_under_construction_source, values.unabsorbed_units_source];
  const notes = [];
  if (values.construction_boundary_match === false) {
    notes.push(values.local_only
      ? "The 2016 tract boundary differs or could not be verified. Historical counts are hidden."
      : "Earlier counts use 2016 tract boundaries. They may cover a different area from the map.");
  }
  if (sources.includes("estimated_parent")) notes.push("Parent-tract estimates split a published count across tracts created in 2021.");
  if (sources.includes("estimated")) notes.push("Estimates from municipal totals use each tract’s share of renter households.");
  if (values.local_only && values.year < 2023) notes.push("Allocated counts are hidden.");
  return notes.length ? <p className="mt-2 text-xs leading-5 text-civic-muted">{notes.join(" ")}</p> : null;
}

function StartsBreakdown({ values, level }: { values: CmhcMetricValues; level: GeographyLevel }) {
  const labels = ["Single-detached", "Semi-detached", "Row", "Apartment and other"];
  const selected = useContext(SelectedMetric);
  const complete = START_TYPES.every(field => values[field] != null && values[`${field}_source`] === "official") &&
    START_TYPES.reduce((total, field) => total + (values[field] ?? 0), 0) === values.housing_starts_total;
  if (isStartsBreakdown(selected)) {
    if (!complete) return (
      <div className="mb-3">
        <MetricLine label={getMetricLabel(selected)} value="Not available" metricKey={selected}
          sourceLabel={values.local_only ? "No direct count for the mapped tract" : "No verified breakdown for this area and year"} />
      </div>
    );
    return (
      <div className="mb-3">
        <p className="mb-2 text-xs font-medium text-civic-muted">Starts by dwelling type</p>
        <div className="statistic-grid text-sm">
          {START_TYPES.map((field, index) => (
            <MetricLine key={field} label={labels[index]} metricKey={field}
              cmhcSource={cmhcSourceFor(values[`${field}_source`], level)} value={formatMetric(field, values[field])} />
          ))}
        </div>
      </div>
    );
  }
  if (!complete) return null;
  return (
    <details className="mt-3 text-sm">
      <summary className="cursor-pointer rounded-xs font-medium text-civic-teal focus-visible:outline-2">Starts by dwelling type</summary>
      <dl className="mt-2 divide-y divide-civic-line">
        {START_TYPES.map((field, index) => (
          <div className="flex justify-between gap-4 py-1" key={field}>
            <dt className="text-civic-muted">{labels[index]}</dt>
            <dd className="font-medium tabular-nums">{formatMetric(field, values[field])}</dd>
          </div>
        ))}
      </dl>
    </details>
  );
}

function PopulationEstimate({ metrics }: { metrics: MetricValues }) {
  const year = metrics.population_estimate_year;
  if (!year || metrics.population_estimate == null) return null;
  const previous = metrics.population_estimates?.[year - 1];
  const growth = previous ? (metrics.population_estimate / previous - 1) * 100 : null;
  return (
    <>
      <div className="mb-2 statistic-grid text-sm [&>*:only-child]:col-span-full">
        <MetricLine label="Population estimate" metricKey="population_estimate"
          value={formatMetric("population_estimate", metrics.population_estimate)}
          sourceLabel={`July 1, ${year}${year === 2025 ? " · preliminary" : ""}`} />
        {growth != null && <MetricLine label="Annual change" value={`${growth > 0 ? "+" : ""}${growth.toFixed(1)}%`}
          sourceLabel={`July ${year - 1} to July ${year}`} />}
      </div>
      <p className="mb-3 text-xs leading-5 text-civic-muted">Statistics Canada adjusts July estimates for census coverage and population changes. Compare them with other July estimates.</p>
      <p className="mb-2 text-xs font-medium text-civic-ink">2021 Census</p>
    </>
  );
}

function TopicSection({ topic, title, period, children }: { topic: string; title: string; period?: string; children: ReactNode }) {
  const active = metricTopic(useContext(SelectedMetric)) === topic;
  return (
    <details open={active} data-topic={topic} data-active-topic={active || undefined} className="group border-t border-civic-line pt-3">
      <summary className="cursor-pointer rounded-xs text-sm font-semibold text-civic-ink focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-civic-teal">
        {title}
        {period && <span className="ml-4 block text-xs font-normal text-civic-muted min-[400px]:ml-2 min-[400px]:inline-block"> {period}</span>}
      </summary>
      <div className="mt-3">{children}</div>
    </details>
  );
}

export function DetailPanel({ resaleView, onResaleViewChange, geography, metric, geographyLevel, cmhcMetrics, cmhcLoading = false, cmhcError = false, onRetryCmhc, cmhcYear, transitSnapshot, onFindArea, onClear }: Props) {
  const metrics = geography?.metrics;
  const quality = metrics?.data_quality;
  const rentalYear = cmhcMetrics?.rental_year ?? cmhcYear;
  const estimate = geographyLevel === "municipality" && metrics?.population_estimate != null && metrics.population_estimate_year;
  const selectedQuality = cmhcLoading && isCmhcMetric(metric)
    ? null
    : selectionQuality(metric, geographyLevel, metrics, cmhcError ? null : cmhcMetrics);
  const exportUnavailable = cmhcLoading || cmhcError || !metrics;

  const handleExportCsv = useCallback(() => {
    if (!geography || !metrics || exportUnavailable) return;
    const csv = rowsToCsv(
      buildGeographyExportRows(geographyLevel, metrics, cmhcMetrics, cmhcYear, transitSnapshot)
    );
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `civicscope-${geography.geoid}.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 100);
  }, [geography, geographyLevel, metrics, cmhcMetrics, cmhcYear, transitSnapshot, exportUnavailable]);
  if (!geography) {
    const description = TRANSIT_METRIC_KEYS.has(metric) ? transitCopy[geographyLevel]
      : isCmhcMetric(metric) ? cmhcCopy[geographyLevel] : metric === "population_estimate"
        ? "Explore July 1 population estimates for each municipality." : censusCopy[geographyLevel];
    return (
      <section data-testid="detail-panel" className="flex items-center gap-3 rounded-lg border border-civic-line bg-civic-panel px-4 py-3 shadow-panel xl:h-full">
        <div className="hidden size-10 shrink-0 place-items-center rounded-full bg-civic-surface text-civic-teal sm:grid">
          <MousePointerClick className="size-5" aria-hidden="true" />
        </div>
        <div>
          <h2 className="text-sm font-medium text-civic-ink">
            <button type="button" onClick={onFindArea} className="rounded-xs py-1 font-semibold text-civic-teal underline underline-offset-2 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-civic-teal">
              {emptyCopy[geographyLevel]}
            </button>{!cmhcError && " or select one on the map."}
          </h2>
          <p className="mt-1 text-xs leading-5 text-civic-muted">{description}</p>
        </div>
      </section>
    );
  }

  return (
    <SelectedMetric.Provider value={metric}>
      <section
        data-testid="detail-panel"
        className="rounded-lg border border-civic-line bg-civic-panel p-4 shadow-panel xl:flex xl:h-full xl:min-h-0 xl:flex-col xl:overflow-hidden"
      >
        <div data-testid="detail-panel-header" className="grid shrink-0 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-2 sm:items-start sm:gap-x-3">
          <div className="contents sm:block sm:min-w-0">
            <div className="flex items-center gap-1 text-xs font-semibold uppercase text-civic-teal min-[380px]:gap-2 min-[380px]:tracking-wide">
              <MapPin className="h-4 w-4" aria-hidden="true" />
              Selected Geography
            </div>
            <h2 className="col-span-2 mt-1 text-lg font-semibold text-civic-ink">
              {geography.name}
            </h2>
            <p className="col-span-2 text-xs text-civic-muted">
              {`${geography.type === "census_tract" ? "Census tract" : "Municipality"} - ${geography.geoid}`}
            </p>
          </div>
          <div className="col-start-2 row-start-1 flex shrink-0 items-center gap-1.5">
            <button
              type="button"
              onClick={handleExportCsv}
              disabled={exportUnavailable}
              aria-describedby={cmhcLoading || cmhcError ? "geography-export-status" : undefined}
              className="inline-flex h-9 items-center gap-1.5 rounded-md border border-civic-line px-2.5 text-xs font-medium text-civic-muted transition hover:bg-civic-subtle hover:text-civic-ink disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-civic-teal"
              aria-label="Export geography data as CSV"
              title="Export geography data as CSV"
            >
              <Download className="h-3.5 w-3.5" aria-hidden="true" />
              <span className="sr-only min-[380px]:not-sr-only">CSV</span>
            </button>
            <button
              type="button"
              onClick={onClear}
              className="grid h-9 w-9 place-items-center rounded-md border border-civic-line text-civic-muted transition hover:bg-civic-subtle hover:text-civic-ink"
              aria-label="Clear selected geography"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
          {selectedQuality && (
            <div className="col-span-2 mt-2 min-w-0">
              <DataQualityBadge geographyLevel={geographyLevel} {...selectedQuality} />
            </div>
          )}
        </div>
        {(cmhcLoading || cmhcError) && (
          <div className="mt-2 shrink-0 text-xs leading-5 text-civic-muted">
            <p id="geography-export-status" role="status">
              {cmhcLoading ? "CSV export will be available when the selected year's data finishes loading." : "CSV export is unavailable because rental and construction data could not be loaded."}
            </p>
            {cmhcError && !cmhcLoading && onRetryCmhc && (
              <button type="button" onClick={onRetryCmhc} className="mt-1 min-h-9 rounded-md border border-civic-line px-2.5 font-semibold text-civic-ink hover:bg-civic-subtle focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-civic-teal">
                Retry rental and construction data
              </button>
            )}
          </div>
        )}

        <div
          key={`${geography.geoid}:${metric}`}
          data-testid="detail-panel-scroll"
          role="region"
          aria-label="Selected geography statistics"
          tabIndex={0}
          className="@container/profile mt-1 rounded-xs focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-civic-teal xl:min-h-0 xl:flex-1 xl:overflow-y-auto xl:overscroll-contain xl:[scrollbar-gutter:stable]"
        >
        <TopicSections key={`${geography.geoid}:${metric}`}>
          {/* Census Profile */}
          <TopicSection topic="census" title="Household & housing profile" period="2021 Census">
            <div data-section="census" className="statistic-grid text-sm">
              <MetricLine label="Median household income" value={formatMetric("median_income", metrics?.median_income)} status={quality?.median_income} metricKey="median_income" />
              <MetricLine label="Median rent" value={formatMetric("median_rent", metrics?.median_rent)} status={quality?.median_rent} metricKey="median_rent" />
              <MetricLine label="Rent burden" value={formatMetric("rent_burden_pct", metrics?.rent_burden_pct)} status={quality?.rent_burden_pct} metricKey="rent_burden_pct" />
              <MetricLine label="Affordability index" value={formatMetric("affordability_index", metrics?.affordability_index)} status={quality?.affordability_index} metricKey="affordability_index" />
            </div>
            {quality?.rent_burden_pct === "estimated" && (
              <p className="mt-2 text-xs leading-5 text-amber-700 dark:text-amber-400">
                Rent burden estimated from median rent and income (Statistics Canada value suppressed for this tract).
              </p>
            )}
          </TopicSection>
          <TopicSection topic="population" title="Population & growth" period={estimate ? `July ${estimate} · 2021 Census` : "2021 Census"}>
            {estimate && metrics ? <PopulationEstimate metrics={metrics} /> : null}
            <div className="statistic-grid text-sm">
              <MetricLine label="Population" value={formatMetric("population", metrics?.population)} status={quality?.population} metricKey="population" />
              <MetricLine label="Population growth" value={formatMetric("population_growth_pct", metrics?.population_growth_pct)} status={quality?.population_growth_pct} metricKey="population_growth_pct" />
            </div>
            <p className="mt-2 text-xs leading-5 text-civic-muted">Population growth compares the 2016 and 2021 Census counts over five years.</p>
            {quality?.population_growth_pct === "low_confidence" && (
              <p className="mt-2 text-xs leading-5 text-amber-700 dark:text-amber-400">
                Fewer than 100 residents were counted in 2016. Treat the growth percentage with caution.
              </p>
            )}
          </TopicSection>

          {/* Dwelling Type & Tenure */}
          {metrics?.dwellings_total != null && (
            <TopicSection topic="stock" title="Dwelling types & tenure" period="2021 Census"><HousingStockSection metrics={metrics} /></TopicSection>
          )}

          {/* CMHC Rental Market */}
          {TRREB_MODE !== "disabled" && geographyLevel === "municipality" && (
            <TrrebResaleSection geoid={geography.geoid} view={resaleView} onViewChange={onResaleViewChange} />
          )}
          <TopicSection topic="rental" title="Rental market" period={rentalYear ? `Oct ${rentalYear} · CMHC` : "CMHC"}>
              {cmhcLoading || cmhcError ? (
                <p role="status" className="text-sm text-civic-muted">{cmhcLoading ? "Loading rental data…" : "Rental data could not be loaded."}</p>
              ) : cmhcMetrics ? (
                <CmhcRentalSection cmhcMetrics={cmhcMetrics} cmhcYear={rentalYear} geographyLevel={geographyLevel} />
              ) : metricTopic(metric) === "rental" ? (
                <MetricLine label={getMetricLabel(metric)} value="Not available" metricKey={metric} sourceLabel="No rental value for this area/year" />
              ) : (
                <div className="mt-4 rounded-md border border-dashed border-civic-line bg-civic-subtle p-3 text-xs leading-5 text-civic-muted">
                  No CMHC rental value is available for this area and year.
                </div>
              )}
          </TopicSection>
          <TopicSection topic="construction" title="Housing construction" period={cmhcMetrics?.construction_year === null
            ? "Full year unavailable" : cmhcYear ? String(cmhcYear) : "CMHC"}>
              {cmhcLoading || cmhcError ? (
                <p role="status" className="text-sm text-civic-muted">{cmhcLoading ? "Loading construction data…" : "Construction data could not be loaded."}</p>
              ) : cmhcMetrics?.construction_year === null ? (
                <p className="text-sm text-civic-muted">The {rentalYear} release covers October rentals. Choose a construction measure on the map for the latest complete year.</p>
              ) : cmhcMetrics ? (
                <div>
                  {isStartsBreakdown(metric) && <StartsBreakdown values={cmhcMetrics} level={geographyLevel} />}
                  <div className="statistic-grid text-sm">
                    <MetricLine
                      label="Starts"
                      value={formatMetric("housing_starts_total", cmhcMetrics.housing_starts_total)}
                      cmhcSource={cmhcSourceFor(cmhcMetrics.starts_source, geographyLevel)}
                      metricKey="housing_starts_total"
                    />
                    <MetricLine
                      label="Completions"
                      value={formatMetric("housing_completions", cmhcMetrics.housing_completions)}
                      cmhcSource={cmhcSourceFor(cmhcMetrics.completions_source, geographyLevel)}
                      metricKey="housing_completions"
                    />
                    <MetricLine label="Under construction" value={formatMetric("units_under_construction", cmhcMetrics.units_under_construction)} cmhcSource={cmhcSourceFor(cmhcMetrics.units_under_construction_source, geographyLevel)} metricKey="units_under_construction" />
                    <MetricLine label="Unabsorbed" value={formatMetric("unabsorbed_units", cmhcMetrics.unabsorbed_units)} cmhcSource={cmhcSourceFor(cmhcMetrics.unabsorbed_units_source, geographyLevel)} metricKey="unabsorbed_units" />
                  </div>
                  <p className="mt-2 text-xs leading-5 text-civic-muted">Starts and completions are calendar-year totals. Under construction and unabsorbed are December snapshots.</p>
                  {INVENTORY.map(field => {
                    const note = inventoryNote(cmhcMetrics, field);
                    return note ? <p key={field} role="note" className="mt-2 text-xs leading-5 text-amber-800 dark:text-amber-300">{note}</p> : null;
                  })}
                  {!isStartsBreakdown(metric) && <StartsBreakdown values={cmhcMetrics} level={geographyLevel} />}
                  {geographyLevel === "census_tract" && <ConstructionNotes values={cmhcMetrics} />}
                </div>
              ) : metricTopic(metric) === "construction" ? (
                <MetricLine label={getMetricLabel(metric)} value="Not available" metricKey={metric} sourceLabel="No construction value for this area/year" />
              ) : (
            <div className="mt-4 rounded-md border border-dashed border-civic-line bg-civic-subtle p-3 text-xs leading-5 text-civic-muted">
              {geographyLevel === "census_tract"
                ? "No CMHC value is available for this tract and year."
                : "No CMHC survey coverage for this municipality."}
            </div>
              )}
          </TopicSection>

          {/* Transit Accessibility */}
          {geographyLevel === "census_tract" && metrics && (
            <TopicSection topic="transit" title="Transit accessibility" period="GTFS snapshot">
              <div className="statistic-grid text-sm">
                <MetricLine
                  label="Access score"
                  value={formatMetric("transit_score", metrics.transit_score)}
                  status={quality?.transit_score}
                  metricKey="transit_score"
                />
                <MetricLine
                  label="Routes nearby"
                  value={formatMetric("transit_route_count", metrics.transit_route_count)}
                  status={quality?.transit_route_count}
                  metricKey="transit_route_count"
                />
              </div>
              <p className="mt-2 text-xs leading-5 text-civic-muted">
                Routes with a stop in this tract or within 800 m. The score compares route counts across GTA tracts on a 0–100 scale. Even a tract with some routes can score zero.
                {transitServicePeriod(transitSnapshot) && ` Service dates from ${transitServicePeriod(transitSnapshot)}.`}
              </p>
              <p data-testid="transit-detail-coverage" className="mt-2 text-xs leading-5 text-civic-ink">
                {transitCoverageLabel(transitSnapshot)}. Included: {transitAgencyNames(transitSnapshot?.included_agencies)}.
                {transitSnapshot?.missing_agencies.length
                  ? ` Not included: ${transitAgencyNames(transitSnapshot.missing_agencies)}.`
                  : ""} Snapshot date: {transitSnapshotDate(transitSnapshot)}.
              </p>
            </TopicSection>
          )}

          <TopicSection topic="sources" title="Boundary & source details">
            <p className="text-xs leading-5 text-civic-muted">{geography.geometry_source}</p>
            <p className="mt-2 text-xs leading-5 text-civic-muted">Census and CMHC cover different periods and housing samples. Each topic shows its reference period. CSV exports include the core Census, rental and construction figures{geographyLevel === "census_tract" ? " and transit metrics" : ""} even when a topic is closed. Dwelling types and tenure are excluded.</p>
          </TopicSection>
        </TopicSections>
        </div>
      </section>
    </SelectedMetric.Provider>
  );
}

const rentalMarketMetrics: Array<{ key: keyof CmhcMetricValues; metricKey: MetricKey; label: string }> = [
  { key: "vacancy_rate", metricKey: "vacancy_rate", label: "Vacancy rate" },
  { key: "availability_rate", metricKey: "availability_rate", label: "Availability rate" },
  { key: "average_rent_total", metricKey: "average_rent_total", label: "Average rent" },
  { key: "turnover_rate", metricKey: "turnover_rate", label: "Turnover rate" },
];

const rentByUnitMetrics: Array<{ key: keyof CmhcMetricValues; metricKey: MetricKey; label: string }> = [
  { key: "average_rent_bachelor", metricKey: "average_rent_bachelor", label: "Bachelor" },
  { key: "average_rent_1br", metricKey: "average_rent_1br", label: "1-bedroom" },
  { key: "average_rent_2br", metricKey: "average_rent_2br", label: "2-bedroom" },
  { key: "average_rent_3br_plus", metricKey: "average_rent_3br_plus", label: "3-bedroom+" },
];

function CmhcRentalSection({ cmhcMetrics, cmhcYear, geographyLevel }: { cmhcMetrics: CmhcMetricValues; cmhcYear?: number; geographyLevel: GeographyLevel }) {
  const selectedMetric = useContext(SelectedMetric);
  const marketFields = rentalMarketMetrics.filter((m) => cmhcMetrics[m.key] != null || m.metricKey === selectedMetric);
  const unitFields = rentByUnitMetrics.filter(m => cmhcMetrics[m.key] != null || m.metricKey === selectedMetric);
  const showingBedroom = unitFields.some(m => m.metricKey === selectedMetric);
  const hasUniverse = cmhcMetrics.rental_universe != null;
  const hasRatesOrRents = [...unitFields, ...marketFields].some(m => cmhcMetrics[m.key] != null);
  const tract = geographyLevel === "census_tract";
  const zoneRate = [...marketFields, ...unitFields].some(({ metricKey }) => rentSource(cmhcMetrics, metricKey) === "survey_zone");
  const withheld = cmhcMetrics.rms_suppressed ?? [];
  function rentalSource(field: MetricKey) {
    if (cmhcMetrics[field as keyof CmhcMetricValues] == null) return withheld.includes(field)
      ? "Withheld by CMHC" : cmhcMetrics.local_only ? "No direct tract figure" : "Unavailable for this area/year";
    const source = rentSource(cmhcMetrics, field);
    const scope = !tract ? "" : source === "official" ? "This tract"
      : source === "survey_zone" ? "Survey zone" : source === "inherited_municipality" ? "Parent municipality" : "Source unconfirmed";
    const grade = gradeText(cmhcMetrics, field);
    if (!grade) return scope || undefined;
    return <>{scope && `${scope} · `}<span className="inline-block">{grade}</span></>;
  }

  const bedrooms = unitFields.length > 0 && (
    <div className="statistic-grid my-2 text-sm [&>*:last-child:nth-child(odd)]:col-span-full">
      {unitFields.map(m => (
        <MetricLine key={m.key} label={m.label} metricKey={m.metricKey}
          value={cmhcMetrics[m.key] == null ? "Not published" : formatMetric(m.metricKey, cmhcMetrics[m.key] as number)}
          sourceLabel={rentalSource(m.metricKey)} />
      ))}
    </div>
  );
  return (
    <div className="mt-4">
      <p className="mb-2 text-xs leading-5 text-civic-muted">
        {cmhcYear ? `October ${cmhcYear} Rental Market Survey. ` : "Rental Market Survey. "}
        CMHC surveys purpose-built rentals, including existing tenants.
        {tract && (cmhcMetrics.local_only ? " Only direct tract figures are shown." : " Check the area beside each figure.")}
      </p>
      {showingBedroom && bedrooms}
      {marketFields.length > 0 || hasUniverse || selectedMetric === "rental_universe" ? (
        <div className="statistic-grid text-sm [&>*:last-child:nth-child(odd)]:col-span-full">
          {marketFields.map((m) => (
            <MetricLine key={m.key} label={m.label} value={cmhcMetrics[m.key] == null ? "Not published" : formatMetric(m.metricKey, cmhcMetrics[m.key] as number)} metricKey={m.metricKey}
              sourceLabel={rentalSource(m.metricKey)} />
          ))}
          {(hasUniverse || selectedMetric === "rental_universe") && (
            <MetricLine
              label="Rental universe"
              value={hasUniverse ? formatMetric("rental_universe", cmhcMetrics.rental_universe) : "Not published"}
              metricKey="rental_universe"
              sourceLabel={!hasUniverse ? "No unit count for this area" : tract ? cmhcMetrics.rental_universe_source === "official" ? "Published tract count" : "Estimated from municipality" : undefined}
            />
          )}
        </div>
      ) : showingBedroom ? null : (
        <p className="text-xs text-civic-muted">{cmhcMetrics.local_only ? "No direct figures were published for this tract. Clear the geography filter to see available wider-area data." : cmhcMetrics.rms_surveyed ? "Rental figures are suppressed or not published for this area and year." : "CMHC has no published municipal rental figures for this area and year."}</p>
      )}
      {!showingBedroom && bedrooms}
      {hasRatesOrRents && Object.keys(cmhcMetrics.rms_grades ?? {}).length > 0 && (
        <p className="mt-2 text-xs leading-5 text-civic-muted">CMHC reliability ranges from A (excellent) to D (use with caution).</p>
      )}
      {!tract && cmhcMetrics.same_sample_rent_change_status && (
        <p className="mt-2 text-xs leading-5 text-civic-muted">
          Rent change in buildings surveyed both years{" · "}
          <strong className="text-civic-ink">{cmhcMetrics.same_sample_rent_change_status === "not_significant"
            ? "Not statistically significant" : cmhcMetrics.same_sample_rent_change_pct == null
              ? "Withheld" : `${cmhcMetrics.same_sample_rent_change_pct > 0 ? "+" : ""}${cmhcMetrics.same_sample_rent_change_pct.toFixed(1)}%`}</strong>
          {cmhcMetrics.same_sample_rent_change_pct != null && ` · ${gradeText(cmhcMetrics, "same_sample_rent_change_pct")}`}
        </p>
      )}
      {tract && !cmhcMetrics.local_only && withheld.some(key => cmhcMetrics[key as keyof CmhcMetricValues] != null) && (
        <p className="mt-2 text-xs leading-5 text-civic-muted">CMHC withheld some tract figures. Where available, the cards identify a wider area for those values.</p>
      )}
      {tract && zoneRate && cmhcMetrics.survey_zone && hasRatesOrRents && (
        <p data-testid="survey-zone-note" className="mt-2 text-xs leading-5 text-civic-muted">
          The <strong>{cmhcMetrics.survey_zone}</strong> CMHC survey zone covers several tracts.
          Only figures marked “Survey zone” cover that area.
        </p>
      )}
      {tract && !hasUniverse && hasRatesOrRents && selectedMetric !== "rental_universe" && (
        <p className="mt-2 text-xs leading-5 text-civic-muted">No rental unit count is available for this tract and survey year.</p>
      )}
    </div>
  );
}

function pct(part: number | null | undefined, total: number | null | undefined): string {
  if (part == null || total == null || total === 0) return "--";
  return `${((part / total) * 100).toFixed(1)}%`;
}

function completeTotal(...values: Array<number | null | undefined>): number | null {
  // A suppressed component is unknown, not zero; do not manufacture a percentage.
  return values.some((value) => value == null) ? null : values.reduce<number>((sum, value) => sum + (value ?? 0), 0);
}

function HousingStockSection({ metrics }: { metrics: MetricValues }) {
  const total = metrics.dwellings_total;
  if (total == null) return null;

  const groundOriented = completeTotal(metrics.dwellings_single_detached, metrics.dwellings_semi_detached, metrics.dwellings_row_house);
  const apartment = completeTotal(metrics.dwellings_apt_high_rise, metrics.dwellings_apt_low_rise, metrics.dwellings_apt_duplex);

  const occupied = completeTotal(metrics.owner_households, metrics.tenure_renter_households);
  const ownerPct = pct(metrics.owner_households, occupied || null);
  const renterPct = pct(metrics.tenure_renter_households ?? null, occupied || null);

  return (
    <div className="mt-4">
      <div className="statistic-grid text-sm [&>*:first-child]:col-span-full">
        <MetricLine label="Occupied private dwellings" value={total.toLocaleString("en-CA")} />
        <MetricLine label="Owner" value={ownerPct} />
        <MetricLine label="Renter" value={renterPct} />
      </div>
      <p className="mt-2 text-xs leading-relaxed text-civic-muted">Owner and renter shares use tenure counts (25% Census sample), not the tenant shelter-cost subset. Counts are rounded and may differ from occupied dwelling totals (100% Census data).</p>
      <div className="mt-2 statistic-grid text-sm">
        <MetricLine label="Single-detached" value={pct(metrics.dwellings_single_detached, total)} />
        <MetricLine label="Semi-detached" value={pct(metrics.dwellings_semi_detached, total)} />
        <MetricLine label="Row house" value={pct(metrics.dwellings_row_house, total)} />
        <MetricLine label="Apt. 5+ storeys" value={pct(metrics.dwellings_apt_high_rise, total)} />
        <MetricLine label="Apt. <5 storeys" value={pct(metrics.dwellings_apt_low_rise, total)} />
        <MetricLine label="Apt. in duplex" value={pct(metrics.dwellings_apt_duplex, total)} />
      </div>
      <div className="mt-2 statistic-grid text-sm">
        <MetricLine label="Ground-oriented" value={groundOriented == null ? "Not available" : `${pct(groundOriented, total)} (${groundOriented.toLocaleString("en-CA")})`} />
        <MetricLine label="Apartment" value={apartment == null ? "Not available" : `${pct(apartment, total)} (${apartment.toLocaleString("en-CA")})`} />
      </div>
    </div>
  );
}

const cautionStyle = "font-medium text-amber-800 dark:text-amber-400";

function observationNote(status?: MetricFieldStatus, source?: CmhcCountSource) {
  switch (source) {
    case "official":
      return <span data-testid="official-flag" className="font-medium text-emerald-800 dark:text-emerald-400">CMHC tract data</span>;
    case "estimated_parent":
      return <span data-testid="parent-est-flag" className={cautionStyle}>Parent tract estimate</span>;
    case "estimated":
      return <span data-testid="cmhc-estimated-flag" className={cautionStyle}>Est. from municipality</span>;
  }
  switch (status) {
    case "estimated":
      return <span data-testid="estimated-flag" className={cautionStyle}>Estimated</span>;
    case "derived":
      return <span data-testid="derived-flag" className="font-medium text-indigo-700 dark:text-indigo-300">Derived</span>;
    case "low_confidence":
      return <span data-testid="low-confidence-flag" className={cautionStyle}>Low confidence</span>;
  }
}

function MetricLine({
  label,
  value,
  status,
  cmhcSource,
  sourceLabel,
  metricKey
}: {
  label: string;
  value: string;
  status?: MetricFieldStatus;
  cmhcSource?: CmhcCountSource;
  sourceLabel?: ReactNode;
  metricKey?: string;
}) {
  const selected = useContext(SelectedMetric) === metricKey;
  return (
    <StatisticCard
      label={label}
      metricKey={metricKey}
      selected={selected}
      sourceLabel={sourceLabel ?? observationNote(status, cmhcSource)}
      value={value}
    />
  );
}

function cmhcSourceFor(
  source: CmhcCountSource | null | undefined,
  geographyLevel: GeographyLevel
): CmhcCountSource | undefined {
  return geographyLevel === "census_tract" ? source ?? undefined : undefined;
}
