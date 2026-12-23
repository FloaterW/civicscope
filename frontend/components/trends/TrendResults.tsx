import { CalendarRange, ChevronLeft, ChevronRight } from "lucide-react";
import { useState } from "react";

import { TREND_METRICS, type TrendPoint, type TrendSeries, type TrendView } from "@/lib/trend-model";
import { isRentalMetric } from "@/lib/observation-scope";
import { trrebReportHref } from "@/lib/trreb-links";
import { SelectControl } from "../SelectControl";
import { changeLabel, periodLabel, periodWarnings, trendRows, valueLabel } from "./presentation";
import { SeriesKey, TrendPlot } from "./TrendPlot";

type Props = {
  view: TrendView;
  data: TrendSeries[];
  onSelect: (period: string) => void;
};

const step = "inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-md border border-civic-line text-civic-ink hover:bg-civic-subtle aria-disabled:cursor-not-allowed aria-disabled:opacity-40 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-civic-teal";
const missing = <span className="font-normal text-civic-muted"><span aria-hidden="true">—</span><span className="sr-only">Not available</span></span>;

function sourceNote({ metric, frequency }: TrendView) {
  const { source } = TREND_METRICS[metric];
  if (source === "cmhc") {
    if (metric === "units_under_construction") return "CMHC Starts and Completions Survey · Housing units under construction at the end of December.";
    if (metric === "unabsorbed_units") return "CMHC Market Absorption Survey · Completed units still unabsorbed at the end of December.";
    return isRentalMetric(metric)
      ? "CMHC October Rental Market Survey · Purpose-built rentals, including existing tenants."
      : "CMHC Starts and Completions Survey · Calendar-year totals in housing units.";
  }
  if (source === "lease") {
    return "TRREB Rental Market · MLS® apartment leases by quarter. Rents are monthly averages for new leases, separate from CMHC survey rents.";
  }
  return "TRREB Market Watch · All home types. " + (frequency === "annual"
    ? "Annual values come from December’s year-end tables."
    : "Each month reflects the report published for that period.");
}

function SourceLinks({ points }: { points: (TrendPoint | undefined)[] }) {
  const reports = new Map<string, TrendPoint>();
  for (const point of points) {
    if (!point?.sourceUrl) continue;
    const href = trrebReportHref(point.sourceUrl, point.page);
    if (href) reports.set(href, point);
  }
  return [...reports].map(([href, point]) => (
    <a key={href} href={href} target="_blank" rel="noreferrer"
      className="ml-1 inline-block rounded-xs font-medium text-civic-blue underline focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-civic-teal">
      {periodLabel(point.period)} report{point.page ? `, p. ${point.page}` : ""}
      <span className="sr-only"> (opens in a new tab)</span>
    </a>
  ));
}

export function TrendResults({ view, data, onSelect }: Props) {
  const [highlighted, setHighlighted] = useState<string | null>(null);
  const { source, label, unit } = TREND_METRICS[view.metric];
  const rows = trendRows(data);
  const index = rows.findIndex(row => row.period === view.period);
  const selectedIndex = index === -1 ? rows.length - 1 : index;
  const selected = rows[selectedIndex];
  const sameBuildings = data.some(area => area.points.some(point => point.sameSample));
  const warnings = periodWarnings(selected.points);
  const plotted = data.filter(area => area.points.some(point => point.value !== null));
  const previous = rows[selectedIndex - 1];
  const next = rows[selectedIndex + 1];
  const range = `${periodLabel(rows[0].period)} – ${periodLabel(rows[rows.length - 1].period)}`;

  return (
    <div className="space-y-3 [--trend-purple:#6d28d9] [--trend-rose:#be123c] dark:[--trend-purple:#c4b5fd] dark:[--trend-rose:#fda4af]">
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1.5fr)_minmax(370px,1fr)] lg:gap-6">
        <div className="min-w-0">
          <h3 className="mb-3 flex flex-wrap items-baseline gap-x-2 gap-y-1 text-sm font-semibold text-civic-ink">
            {label}{unit === "currency" && " (CAD)"}
            <span className="text-xs font-normal text-civic-muted">{range}</span>
          </h3>
          {plotted.length > 0 ? (
            <>
              <TrendPlot areas={data} rows={rows} unit={unit} selectedIndex={selectedIndex} onSelect={onSelect}
                highlighted={highlighted} />
              <p className="mt-2 text-xs leading-5 text-civic-muted">
                Choose a point or period for exact values.{plotted.length > 1 && " Select an area name to highlight its line."}
              </p>
            </>
          ) : (
            <p role="status" className="rounded-md bg-civic-subtle p-4 text-sm text-civic-muted">
              {data.some(area => area.localOnly)
                ? "No direct tract observations for this range. Clear “Show selected geography only” to see available wider-area figures."
                : "No values were published for these areas in this range. Try a different metric or change the areas in Comparison."}
            </p>
          )}
        </div>
        <div className="min-w-0 @container/trend-values">
          <div className="flex items-center gap-2">
            <button type="button" aria-label="Previous trend period" className={step}
              aria-disabled={!previous} onClick={() => previous && onSelect(previous.period)}>
              <ChevronLeft className="h-4 w-4" aria-hidden="true" />
            </button>
            <div className="min-w-0 flex-1">
              <SelectControl label="Trend period" value={selected.period} onChange={onSelect}
                icon={CalendarRange} compactIcon>
                {rows.map(({ period }) => <option key={period} value={period}>{periodLabel(period)}</option>)}
              </SelectControl>
            </div>
            <button type="button" aria-label="Next trend period" className={step}
              aria-disabled={!next} onClick={() => next && onSelect(next.period)}>
              <ChevronRight className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
          <table className={`mt-2 w-full text-left text-xs text-civic-ink sm:text-sm ${sameBuildings ? "trend-change-table" : ""}`}>
            <caption className="sr-only">{label} in {periodLabel(selected.period)} and change from the same period a year earlier</caption>
            <thead className="text-xs text-civic-muted">
              <tr>
                <th scope="col" className="py-2 font-medium">Area</th>
                <th scope="col" className="pl-2 text-right font-medium">Value</th>
                <th scope="col" className="pl-2 text-right font-medium"><abbr title="Year over year" className="no-underline">{sameBuildings ? "Raw YoY" : "YoY"}</abbr></th>
                {sameBuildings && <th scope="col" className="max-w-20 pl-2 text-right font-medium">Same buildings</th>}
              </tr>
            </thead>
            <tbody className="tabular-nums">
              {data.map((area, i) => {
                const { geoid, name } = area;
                const point = selected.points[i];
                const provenance = point?.source.split(" · ").at(-1)?.replace(/^municipality \(grade ([A-D])\)$/, "Grade $1");
                const canHighlight = plotted.length > 1 && plotted.includes(area);
                return (
                  <tr key={geoid} className={`border-t border-civic-line ${highlighted === geoid ? "bg-[var(--civic-accent-subtle)]" : ""}`}>
                    <th scope="row" className="py-2 font-medium">
                      <span className="flex gap-2">
                        <SeriesKey index={i} />
                        <span className="min-w-0 [overflow-wrap:anywhere]">
                          {canHighlight ? (
                            <button type="button" aria-pressed={highlighted === geoid}
                              className="-my-1 block min-h-7 rounded-xs py-1 text-left underline decoration-dotted underline-offset-4 hover:text-civic-teal focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-civic-teal"
                              onClick={() => setHighlighted(highlighted === geoid ? null : geoid)}>
                              {name}<span className="sr-only"> · Highlight trend</span>
                            </button>
                          ) : name}
                          {provenance && provenance !== name && provenance !== `City of ${name}` && provenance !== "municipality" && (
                            <span className="block text-xs font-normal text-civic-muted">{provenance}</span>
                          )}
                        </span>
                      </span>
                    </th>
                    <td className="whitespace-nowrap pl-2 text-right font-semibold">
                      {point?.value == null ? missing : valueLabel(point.value, unit)}
                    </td>
                    <td className="whitespace-nowrap pl-2 text-right">
                      {point?.yoy == null ? missing : changeLabel(point.yoy, unit)}
                    </td>
                    {sameBuildings && <td className="max-w-20 pl-2 text-right text-xs">
                      {point?.sameSample?.change != null ? (
                        <><span className="whitespace-nowrap font-medium">{changeLabel(point.sameSample.change, "currency")}</span>
                          {point.sameSample.grade && <span className="block text-civic-muted">Grade {point.sameSample.grade}</span>}</>
                      ) : point?.sameSample?.status === "not_significant" ? "Not significant"
                        : point?.sameSample?.status === "suppressed" ? "Withheld" : missing}
                    </td>}
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="mt-1 text-xs leading-5 text-civic-muted">
            YoY compares the same period one year earlier{unit === "percent" && " in percentage points (pp)"}. A dash means the value or change is unavailable.
          </p>
          {sameBuildings && <p className="mt-1 text-xs leading-5 text-civic-muted">
            Raw YoY compares all surveyed rentals. CMHC’s same-building change compares buildings surveyed in both Octobers.
            A change can be too small to confirm statistically.
          </p>}
        </div>
      </div>
      <div className="space-y-1 border-t border-civic-line pt-3 text-xs leading-5 text-civic-muted">
        <p>{sourceNote(view)}<SourceLinks points={selected.points} /></p>
        {source !== "cmhc" && <p>Toronto Regional Real Estate Board reporting areas may differ from census boundaries.</p>}
        {warnings.map(warning => <p role="note" key={warning} className="text-amber-700 dark:text-amber-300">{warning}</p>)}
      </div>
    </div>
  );
}
