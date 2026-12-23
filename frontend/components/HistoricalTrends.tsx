"use client";

import { CalendarRange, ChartLine, ChevronDown, Database, Download, SlidersHorizontal } from "lucide-react";
import dynamic from "next/dynamic";
import { useId, useState } from "react";
import { downloadFile } from "@/lib/reporting";
import { reportClientError } from "@/lib/error-reporting";

import {
  TREND_FREQUENCIES, TREND_METRICS, TREND_SOURCES, trendPeriods,
  type TrendArea, type TrendFrequency, type TrendMetric, type TrendSeries, type TrendSource, type TrendView
} from "@/lib/trend-model";
import { downloadTrendCsv } from "@/lib/trends";
import type { GeographyLevel } from "@/types";
import { SelectControl } from "./SelectControl";

type Props = {
  view: TrendView;
  onChange: (next: TrendView) => void;
  areas: TrendArea[];
  level: GeographyLevel;
  trrebEnabled: boolean;
  data: TrendSeries[] | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
};

function LoadingTrends() {
  return <p role="status" className="min-h-80 pt-4 text-sm text-civic-muted">Loading historical trends…</p>;
}

const TrendResults = dynamic(() => import("./trends/TrendResults").then(module => module.TrendResults), {
  loading: LoadingTrends
});

const metrics = Object.keys(TREND_METRICS) as TrendMetric[];
const action = "inline-flex min-h-11 items-center justify-center gap-2 rounded-md border border-civic-line px-3 text-sm font-medium text-civic-ink enabled:hover:bg-civic-subtle disabled:cursor-not-allowed disabled:text-civic-muted focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-civic-teal";

export function HistoricalTrends({ view, onChange, areas, level, trrebEnabled, data, loading, error, onRetry }: Props) {
  const [image, setImage] = useState<"idle" | "busy" | "failed">("idle");
  async function downloadChart() {
    if (!data || image === "busy") return;
    setImage("busy");
    try {
      const { png, trendArtwork } = await import("@/lib/report-graphics");
      await document.fonts.ready;
      const blob = await png(trendArtwork(view, data));
      downloadFile(blob, `civicscope-${view.metric}-${view.frequency}.png`);
      setImage("idle");
    } catch {
      setImage("failed");
      reportClientError("graphic_export");
    }
  }
  const id = useId();
  const showMarkets = level === "municipality" && trrebEnabled;
  const source = TREND_METRICS[view.metric].source;
  const frequencies = TREND_FREQUENCIES[source];
  const showFrequency = frequencies.length > 1;
  const ready = !loading && !error && areas.length > 0 && data?.some(area => area.points.length);
  const areaLabel = areas.length === 1 ? areas[0].name : `${areas.length} areas`;

  function selectSource(value: string) {
    const next = value as TrendSource;
    const metric = metrics.find(key => TREND_METRICS[key].source === next);
    if (metric) onChange({ open: true, metric, frequency: TREND_FREQUENCIES[next][0] });
  }

  return (
    <div className="min-w-0 p-4" data-testid="historical-trends">
      <h2>
        <button type="button" aria-expanded={view.open} aria-controls={id}
          onClick={() => onChange({ ...view, open: !view.open })}
          className="flex min-h-11 w-full items-center justify-between gap-3 rounded-md text-left focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-civic-teal focus-visible:ring-offset-2 focus-visible:ring-offset-civic-panel">
          <span className="block">
            <span className="flex items-center gap-2 text-sm font-semibold text-civic-ink">
              <ChartLine aria-hidden="true" className="h-4 w-4 text-civic-teal" />
              Historical trends
            </span>
            <span className="mt-1 block text-xs leading-5 text-civic-muted">
              {view.open && areas.length ? `Year-over-year changes · ${areaLabel}`
                : showMarkets ? "Explore rents, construction, resales and leases over time" : "Explore rents, vacancy and construction over time"}
            </span>
          </span>
          <span className="inline-flex shrink-0 items-center gap-1 text-sm font-medium text-civic-teal">
            {view.open ? "Hide" : "Show"}
            <ChevronDown aria-hidden="true" className={`h-4 w-4 ${view.open ? "rotate-180" : ""}`} />
          </span>
        </button>
      </h2>
      <div id={id} hidden={!view.open}>
        {view.open && (
          <div className="mt-3 space-y-4 border-t border-civic-line pt-4">
            <div className={`grid grid-cols-1 gap-3 sm:items-end lg:flex ${showFrequency
              ? "sm:grid-cols-[minmax(0,1fr)_minmax(0,1.35fr)]"
              : "sm:flex sm:flex-wrap"}`}>
              {showMarkets && <div className="min-w-0 sm:basis-48">
                <label htmlFor={`${id}-source`} className="mb-1 block text-xs text-civic-muted">Trend source</label>
                <SelectControl id={`${id}-source`} label="Trend source" value={source} onChange={selectSource}
                  icon={Database}>
                  {Object.entries(TREND_SOURCES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                </SelectControl>
              </div>}
              <div className="min-w-0 sm:basis-72">
                <label htmlFor={`${id}-metric`} className="mb-1 block text-xs text-civic-muted">Trend metric</label>
                <SelectControl id={`${id}-metric`} label="Trend metric" value={view.metric}
                  onChange={value => {
                    const metric = value as TrendMetric;
                    const period = view.period && trendPeriods(source, view.frequency, metric).includes(view.period)
                      ? view.period : undefined;
                    onChange({ ...view, metric, period });
                  }}
                  icon={SlidersHorizontal}>
                  {metrics.filter(key => TREND_METRICS[key].source === source).map(key =>
                    <option key={key} value={key}>{TREND_METRICS[key].label}</option>)}
                </SelectControl>
              </div>
              {showFrequency && <div className="min-w-0 lg:w-44">
                <label htmlFor={`${id}-frequency`} className="mb-1 block text-xs text-civic-muted">Trend frequency</label>
                <SelectControl id={`${id}-frequency`} label="Trend frequency" value={view.frequency}
                  onChange={value => onChange({ open: true, metric: view.metric, frequency: value as TrendFrequency })}
                  icon={CalendarRange}>
                  {frequencies.map(key => <option key={key} value={key}>{key === "annual" ? "Annual" : "Monthly"}</option>)}
                </SelectControl>
              </div>}
              <div className={`flex flex-wrap gap-2 ${showFrequency ? "lg:ml-auto" : "sm:ml-auto"}`}>
                <button type="button" disabled={!ready} onClick={() => data && downloadTrendCsv(view, data)}
                  className={action} title="Download all periods for this metric">
                  <Download aria-hidden="true" className="h-4 w-4" />Download trend CSV
                </button>
                <button type="button" disabled={!ready || image === "busy"} onClick={downloadChart}
                  className={action}>
                  {image === "busy" ? "Preparing…" : "Download chart PNG"}
                </button>
              </div>
            </div>
            {image === "failed" && <p role="alert" className="text-sm">The chart couldn’t be saved. Try again.</p>}
            {loading ? <LoadingTrends />
              : error ? <div role="alert" className="flex min-h-80 flex-col items-start gap-3 text-sm">
                  <p>{error}</p>
                  <button type="button" className={action} onClick={onRetry}>Retry historical trends</button>
                </div>
              : !areas.length ? <p className="text-sm text-civic-muted">Select an area on the map or add areas to Comparison to see trends.</p>
              : !data ? <LoadingTrends />
              : !ready ? <p className="text-sm text-civic-muted">No reports are available for these areas.</p>
              : <TrendResults key={view.metric} view={view} data={data} onSelect={period => onChange({ ...view, period })} />}
          </div>
        )}
      </div>
    </div>
  );
}
