"use client";

import { Download, Link as LinkIcon, Plus, X } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useId, useRef, useState } from "react";
import {
  Bar,
  BarChart,
  type BarShapeProps,
  CartesianGrid,
  LabelList,
  Rectangle,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis
} from "recharts";

import { formatMetric, getMetricLabel } from "@/lib/api";
import { comparisonAreaLabels, formatChartLabel } from "@/lib/chart-format";
import { COMPARISON_BAR_COLOR } from "@/lib/colors";
import { buildGeographyExportRows, rowsToCsv } from "@/lib/csv-export";
import { isTransitMetric, transitAgencyNames, transitCoverageNote, transitSnapshotDate } from "@/lib/transit";
import attribution from "@/data/transit-attribution.json";
import type { CompareResponse, Geography, GeographyLevel, MetricKey, TransitSnapshot } from "@/types";
import { MetricTooltip } from "./MetricTooltip";

import { inventoryNote } from "@/lib/observation-scope";
import { exportMetricLabel, provenanceLabel } from "@/lib/reporting";

type Props = {
  comparison: CompareResponse | null;
  metric: MetricKey;
  geographyLevel: GeographyLevel;
  loading: boolean;
  loadingNotice?: ReactNode;
  pendingRowCount?: number;
  displayYear?: number;
  isUserSelection?: boolean;
  transitSnapshot?: TransitSnapshot;
  pendingGeoid?: string | null;
  selectedGeography?: Geography | null;
  pinnedIds?: string[];
  onPinnedIdsChange?: (ids: string[]) => void;
};

const defaultComparisonNouns: Record<GeographyLevel, string> = {
  municipality: "the default GTA municipalities",
  census_tract: "the most populous census tracts"
};

const actionClass = "inline-flex min-h-9 items-center gap-1.5 rounded-md border border-civic-line px-2.5 py-1.5 text-xs font-medium text-civic-muted transition enabled:hover:bg-civic-subtle enabled:hover:text-civic-ink disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-civic-teal focus-visible:ring-offset-2 focus-visible:ring-offset-civic-panel";

function comparisonAction(area: Pick<Geography, "geoid" | "name"> | undefined, ids: readonly string[], level: GeographyLevel) {
  if (ids.length >= 6) return { disabled: true, hint: "6 areas added. Remove one to add another." };
  if (!area) return { disabled: true, hint: "Select an area on the map or in search. Compare up to 6." };
  if (ids.includes(area.geoid)) return { disabled: true, hint: `${area.name} is already in your list. Choose another area.` };
  if (ids.length) return { disabled: false, hint: `Add ${area.name} as area ${ids.length + 1} of 6.` };
  return {
    disabled: false,
    hint: level === "municipality"
      ? `Start with ${area.name} only. This replaces the suggested group.`
      : `Keep ${area.name} while you choose up to 5 more tracts.`
  };
}

function zeroInclusiveDomain([minimum, maximum]: readonly [number, number]): [number, number] {
  // Bar length must represent distance from zero, even for negative-only data.
  // A cohort of reported zeros still needs a non-degenerate numeric scale.
  return [Math.min(0, minimum), minimum === 0 && maximum === 0 ? 1 : Math.max(0, maximum)];
}

// Recharts drops category names on narrow screens, even when adjacent
// values collide. In rows there is room above each bar for both labels.
function comparisonBarRow(
  { x, y, width, height, background, fill }: BarShapeProps,
  name: string,
  value: string,
  showOrigin: boolean
) {
  if (background?.x == null) return null;
  const left = background.x;
  const right = left + background.width;
  return (
    <g fontSize={12} fill="var(--chart-label)">
      {/* A single pointer target includes the gap between the labels and the bar. */}
      <rect x={left} y={y - 20} width={background.width} height={height + 24} fill="transparent" />
      <text data-comparison-name="" x={left} y={y - 6}>{name}</text>
      <text data-comparison-value="" x={right} y={y - 6} textAnchor="end" className="tabular-nums font-semibold">{value}</text>
      <rect data-comparison-track="" x={left} y={y} width={background.width} height={height} fill="var(--chart-grid)" />
      <rect data-comparison-bar="" x={Math.min(x, x + width)} y={y} width={Math.abs(width)} height={height} fill={fill} />
      {showOrigin && <line x1={x} x2={x} y1={y - 2} y2={y + height + 2} stroke="var(--chart-label)" />}
    </g>
  );
}

export function ComparisonPanel({ comparison, metric, geographyLevel, loading, loadingNotice, pendingRowCount = 0, displayYear, isUserSelection = false, transitSnapshot, pendingGeoid, selectedGeography, pinnedIds = [], onPinnedIdsChange }: Props) {
  // Let Recharts manage pointer and keyboard activation. Only override it when
  // dismissing a tooltip; Recharts 3 no longer sends keyboard input to onMouseMove.
  const [chartTooltipDismissed, setChartTooltipDismissed] = useState(false);
  const [chartTooltipKeyboard, setChartTooltipKeyboard] = useState(false);
  const forwardedKey = useRef<KeyboardEvent | null>(null);
  const selectedContext = selectedGeography?.geoid ?? null;
  const hintId = useId();
  // A shared area's comparison can arrive before its map. Describe the
  // returned row immediately, while leaving Add disabled until validation.
  const namedArea = selectedGeography ?? comparison?.items.find(item => item.geoid === pendingGeoid);
  const addArea = comparisonAction(namedArea, pinnedIds, geographyLevel);
  const [previousSelection, setPreviousSelection] = useState(selectedContext);
  // Hydration can move/remove the hovered bar without a native mouseout.
  // Invalidate every selection transition, including a return to an earlier area,
  // before rendering children while preserving the chart DOM and keyboard focus.
  if (previousSelection !== selectedContext) {
    setPreviousSelection(selectedContext);
    setChartTooltipDismissed(true);
  }
  const activateChartTooltip = (keyboard: boolean) => {
    setChartTooltipDismissed(false);
    setChartTooltipKeyboard(keyboard);
  };
  const [chartWidth, setChartWidth] = useState(0);
  const [shareNotice, setShareNotice] = useState<{ href: string; message: string } | null>(null);
  if (shareNotice && shareNotice.href !== window.location.href) setShareNotice(null);
  useEffect(() => {
    if (!shareNotice) return;
    const timer = window.setTimeout(() => setShareNotice(null), 5000);
    return () => window.clearTimeout(timer);
  }, [shareNotice]);

  async function copyViewLink() {
    const href = window.location.href;
    try {
      await navigator.clipboard.writeText(href);
      if (href === window.location.href) setShareNotice({ href, message: "View link copied." });
    } catch {
      if (href === window.location.href) setShareNotice({ href, message: "Copy the address from your browser to share this view." });
    }
  }
  const isTransit = isTransitMetric(metric);
  const showsRentRatio = ["rent_burden_pct", "affordability_index", "median_income", "median_rent"].includes(metric);
  const snapshotDate = transitSnapshotDate(transitSnapshot);
  const transitPeriodLabel =
    snapshotDate === "Unknown"
      ? "Transit snapshot date unavailable"
      : `Transit snapshot ${snapshotDate}`;
  const labels = comparisonAreaLabels(comparison?.items ?? []);
  const comparisonRows =
    comparison?.items
      .map((item, index) => {
        const allMetrics = { ...item.metrics, ...item.cmhc_metrics } as Record<string, unknown>;
        const raw = allMetrics[metric];
        const rawValue = typeof raw === "number" ? raw : null;
        const lowConfidence =
          metric === "population_growth_pct" &&
          item.metrics.data_quality?.population_growth_pct === "low_confidence";
        const provenance = buildGeographyExportRows(geographyLevel, item.metrics, item.cmhc_metrics, comparison.cmhc_year, transitSnapshot)
          .find((row) => row[0] === exportMetricLabel(metric));
        return {
          geoid: item.geoid,
          name: labels[index],
          fullName: item.name,
          value: lowConfidence ? null : rawValue,
          rawValue,
          lowConfidence,
          provenance: provenanceLabel(provenance),
        };
      }) ?? [];
  const chartData = comparisonRows.filter(
    (item): item is typeof item & { value: number; rawValue: number } => item.value !== null
  );
  const hasChartData = chartData.length > 0;
  // The numeric axis and margins take 82px. Keep the chart height and
  // keyboard focus stable when the available space calls for rows.
  const columnSpace = Math.max(80, ...chartData.map(row => 8 + row.name.length * 6));
  const useRows = chartData.length > 1 && chartWidth < 82 + chartData.length * columnSpace;
  const values = chartData.map(row => row.value);
  const rowScale = useRows ? zeroInclusiveDomain([Math.min(...values), Math.max(...values)]) : undefined;
  const hasRows = comparisonRows.length > 0;
  const missingCount = comparisonRows.filter((item) => item.rawValue === null).length;
  const lowConfidenceCount = comparisonRows.filter((item) => item.lowConfidence).length;
  const cohortDescription = isUserSelection
    ? `selected ${geographyLevel === "municipality" ? "municipalities" : "census tracts"}`
    : selectedGeography || pendingGeoid
      ? geographyLevel === "municipality" ? "the inspected municipality and default GTA peers" : "the inspected census tract"
      : defaultComparisonNouns[geographyLevel];
  const comparisonYear = displayYear ?? comparison?.year ?? 2021;
  const inventoryNotes = [...new Set(comparison?.items.map(item => {
    const note = inventoryNote(item.cmhc_metrics, metric);
    return note ? `${item.type === "census_tract" ? item.county : item.name} · ${note}` : "";
  }).filter(Boolean))];

  const handleExportCsv = useCallback(() => {
    if (!comparison || (isTransit && !transitSnapshot)) return;
    const metricLabel = getMetricLabel(metric);
    const transitHeaders = isTransit
      ? ["Transit coverage", "Included agencies", "Coverage notes", "Snapshot date", "Transit attribution"]
      : [];
    const rows = [[
      "Area",
      "Geoid",
      metricLabel,
      "Status",
      "Period", "Source", "Method",
      ...transitHeaders,
      ...(showsRentRatio ? ["Rent-to-income ratio"] : [])
    ]];
    for (const item of comparison.items) {
      const allMetrics = { ...item.metrics, ...item.cmhc_metrics } as Record<string, unknown>;
      const val = allMetrics[metric];
      const lowConfidence =
        metric === "population_growth_pct" &&
        item.metrics.data_quality?.population_growth_pct === "low_confidence";
      const exportLabel = exportMetricLabel(metric);
      const provenance = buildGeographyExportRows(geographyLevel, item.metrics, item.cmhc_metrics, comparison.cmhc_year, transitSnapshot)
        .find((row) => row[0] === exportLabel);
      const row = [
        item.name,
        item.geoid,
        val != null ? String(val) : "",
        val == null ? "unavailable" : lowConfidence ? "low_confidence" : provenance?.[5] ?? "available",
        provenance?.[2] ?? String(comparisonYear), provenance?.[3] ?? "", provenance?.[4] ?? "",
        ...(isTransit
          ? [
              transitSnapshot?.coverage_status ?? "unknown",
              transitAgencyNames(transitSnapshot?.included_agencies),
              transitCoverageNote(transitSnapshot),
              transitSnapshotDate(transitSnapshot),
              [attribution.metrolinx, attribution.oakville, attribution.oakvilleLicense,
                attribution.yrt, attribution.yrtLicense, attribution.milton, attribution.miltonLicense].join(" ")
            ]
          : []),
        ...(showsRentRatio ? [item.metrics.rent_to_income_ratio != null ? String(item.metrics.rent_to_income_ratio) : ""] : [])
      ];
      rows.push(row);
    }
    const csv = rowsToCsv(rows);
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `civicscope-${metric}-${geographyLevel}-${isTransit ? "snapshot" : comparisonYear}.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    window.setTimeout(() => URL.revokeObjectURL(url), 100);
  }, [comparison, metric, geographyLevel, isTransit, showsRentRatio, transitSnapshot, comparisonYear]);

  return (
    <div data-testid="comparison-panel" className="p-4">
      <div className="mb-3 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-sm font-semibold text-civic-ink">Comparison</h2>
          <p className="text-xs text-civic-muted">
            {getMetricLabel(metric)} across {cohortDescription}
          </p>
          {isTransit && transitSnapshot && (
            <p className="mt-1 text-xs text-civic-muted">{transitCoverageNote(transitSnapshot)}</p>
          )}
          {missingCount > 0 && (
            <p className="mt-1 text-xs text-civic-muted">
              {missingCount} {missingCount === 1 ? "area is" : "areas are"} listed as Not available.
            </p>
          )}
          {lowConfidenceCount > 0 && (
            <p className="mt-1 text-xs text-amber-700 dark:text-amber-300">
              {lowConfidenceCount} low-confidence growth {lowConfidenceCount === 1 ? "value is" : "values are"} shown in the table but excluded from the chart scale.
            </p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className={actionClass} onClick={copyViewLink}>
            <LinkIcon className="h-3.5 w-3.5" aria-hidden="true" />Copy view link
          </button>
          {(hasRows || loading) && (
            <button
              type="button"
              disabled={!hasRows || (isTransit && !transitSnapshot)}
              aria-describedby={isTransit && !transitSnapshot ? "transit-export-note" : undefined}
              onClick={handleExportCsv}
              className={actionClass}
              aria-label="Export CSV for comparison"
            >
              <Download className="h-3.5 w-3.5" aria-hidden="true" />
              Export CSV
            </button>
          )}
          {isTransit && !transitSnapshot && hasRows && (
            <span className="text-xs text-civic-muted" id="transit-export-note">CSV requires transit dates and sources from the map.</span>
          )}
          <span className="rounded-md border border-civic-line px-2 py-1 text-xs text-civic-muted">
            {isTransit ? transitPeriodLabel : comparisonYear}
          </span>
        </div>
      </div>

      {inventoryNotes.map(note => (
        <p key={note} role="note" className="mb-2 text-xs text-amber-800 dark:text-amber-300">{note}</p>
      ))}
      {onPinnedIdsChange && <div className="mb-4 space-y-2 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" disabled={!selectedGeography || addArea.disabled} aria-describedby={hintId}
            className={actionClass}
            onClick={() => selectedGeography && onPinnedIdsChange([...pinnedIds, selectedGeography.geoid])}>
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />Add selected area to comparison
          </button>
          <span id={hintId} className="min-w-0 wrap-anywhere text-civic-muted">{addArea.hint}</span>
          {pinnedIds.length > 0 && <button type="button" className="underline text-civic-teal" onClick={() => onPinnedIdsChange([])}>Reset comparison</button>}
        </div>
        <div className="flex flex-wrap gap-2">
          {pinnedIds.map((id) => {
            const name = comparison?.items.find((item) => item.geoid === id)?.name ?? id;
            return <button key={id} type="button" className="inline-flex items-center gap-1 rounded-md border border-civic-line bg-civic-subtle px-2 py-1 text-civic-ink" aria-label={`Remove ${name} from comparison`} onClick={() => onPinnedIdsChange(pinnedIds.filter((value) => value !== id))}>{name}<X className="h-3 w-3" aria-hidden="true" /></button>;
          })}
        </div>
      </div>}
      <p role="status" className="text-xs text-civic-muted">{shareNotice?.message}</p>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_420px]">
        <div
          className="relative h-72 overflow-hidden rounded-md border border-civic-line bg-civic-subtle p-3"
          role={hasChartData ? "group" : undefined}
          aria-label={
            hasChartData
              ? `${getMetricLabel(metric)} bar chart for ${cohortDescription}. ${
                  isTransit
                    ? snapshotDate === "Unknown"
                      ? "Transit snapshot date unavailable."
                      : `Transit snapshot packaged ${snapshotDate}.`
                    : `Data year ${comparisonYear}.`
                } Exact values are available in the adjacent table.`
              : undefined
          }
          onFocusCapture={(event) => {
            activateChartTooltip(event.target.matches(":focus-visible"));
          }}
          onBlurCapture={() => setChartTooltipDismissed(true)}
          onMouseMoveCapture={() => {
            activateChartTooltip(false);
          }}
          onTouchStartCapture={() => {
            activateChartTooltip(false);
          }}
          onKeyDownCapture={(event) => {
            if (event.altKey || event.ctrlKey || event.metaKey) return;
            // Recharts 3.11 treats the left arrow as "next" for a vertical
            // category axis. Keep the same selection and reading order on
            // resize, and support down/up in the row layout as well.
            if (useRows && event.target instanceof SVGSVGElement && event.nativeEvent !== forwardedKey.current &&
                ["ArrowDown", "ArrowRight", "ArrowUp", "ArrowLeft"].includes(event.key)) {
              event.preventDefault();
              event.stopPropagation();
              const key = event.key === "ArrowDown" || event.key === "ArrowRight" ? "ArrowLeft" : "ArrowRight";
              forwardedKey.current = new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true });
              event.target.dispatchEvent(forwardedKey.current);
              forwardedKey.current = null;
              return;
            }
            if (event.key === "Escape") setChartTooltipDismissed(true);
            if (["ArrowLeft", "ArrowRight", "Enter"].includes(event.key)) {
              activateChartTooltip(true);
            }
          }}
        >
          {loading && !hasChartData ? (
            <div className="flex h-full flex-col items-center justify-center gap-2">
              {loadingNotice ?? (
                <>
                  <div className="skeleton h-4 w-48" />
                  <div className="flex w-full items-end justify-center gap-3 pt-4">
                    {[0.6, 0.85, 0.45, 0.7, 0.55].map((h, i) => (
                      <div key={i} className="skeleton w-10" style={{ height: `${h * 140}px` }} />
                    ))}
                  </div>
                </>
              )}
            </div>
          ) : !hasChartData ? (
            <div className="grid h-full place-items-center text-sm text-civic-muted">
              {lowConfidenceCount > 0
                ? "Chart omitted because the available growth values are low confidence. Exact values remain in the table."
                : "No comparison data available."}
            </div>
          ) : (
            <ResponsiveContainer
              width="100%"
              height="100%"
              onResize={(width) => {
                setChartTooltipDismissed(true);
                setChartWidth(Math.round(width));
              }}
            >
              <BarChart
                data={chartData}
                layout={useRows ? "vertical" : "horizontal"}
                accessibilityLayer
                // A queued mousemove can otherwise reactivate the tooltip after
                // mouseleave. Keep pointer hover updates in event order.
                throttledEvents={["touchmove", "pointermove", "scroll", "wheel"]}
                aria-label={`${getMetricLabel(metric)} comparison chart. Use ${useRows ? "up and down or " : ""}left and right arrow keys to explore values, Enter to toggle the tooltip, and Escape to dismiss it.`}
                // Leave room for the value label above the tallest bar.
                margin={useRows ? { top: 14, right: 2, bottom: 0, left: 2 } : { top: 24, right: 8, bottom: 8, left: 12 }}
              >
                {!useRows && <CartesianGrid stroke="var(--chart-grid)" strokeDasharray="3 3" vertical={false} />}
                <XAxis
                  type={useRows ? "number" : "category"}
                  domain={rowScale}
                  dataKey={useRows ? undefined : "name"}
                  ticks={rowScale}
                  interval={0}
                  tick={useRows ? ({ x, y, index, payload }) => (
                    <text data-comparison-scale="" x={x} y={y} dy={11} textAnchor={index === 0 ? "start" : "end"}
                      fill="var(--chart-label)" fontSize={11}>
                      {formatChartLabel(metric, payload.value)}
                    </text>
                  ) : { fontSize: 12, fill: "var(--chart-label)" }}
                  tickLine={false}
                  // Negative bar labels sit below the bar. Keep area names clear.
                  height={useRows ? 24 : 40}
                  tickMargin={useRows ? 5 : 16}
                />
                <YAxis
                  type={useRows ? "category" : "number"}
                  domain={useRows ? undefined : zeroInclusiveDomain}
                  dataKey={useRows ? "name" : undefined}
                  hide={useRows}
                  tick={{ fontSize: 12, fill: "var(--chart-label)" }}
                  tickFormatter={useRows ? undefined : (value) => formatChartLabel(metric, value, "axis")}
                  tickLine={false}
                  width={62}
                />
                <Tooltip
                  active={chartTooltipDismissed ? false : undefined}
                  content={(tooltipProps) => (
                    <ComparisonChartTooltip
                      active={tooltipProps.active}
                      payload={tooltipProps.payload}
                      metric={metric}
                      announce={chartTooltipKeyboard}
                    />
                  )}
                  isAnimationActive={false}
                  position={{ x: 8, y: 8 }}
                  wrapperStyle={{
                    maxWidth: "calc(100% - 16px)",
                    pointerEvents: "none"
                  }}
                />
                <Bar
                  dataKey="value"
                  // Keep each hit target aligned with its category during a resize.
                  isAnimationActive={false}
                  fill={COMPARISON_BAR_COLOR}
                  radius={[4, 4, 0, 0]}
                  maxBarSize={useRows ? 10 : 64}
                  // An explicit shape preserves the labels for zero-size bars.
                  shape={rowScale ? (bar: BarShapeProps) => {
                    const item = chartData[bar.originalDataIndex];
                    return item && comparisonBarRow(bar, item.name, formatMetric(metric, item.value), rowScale[0] < 0);
                  } : <Rectangle />}
                >
                  {!useRows && <LabelList
                    dataKey="value"
                    position="top"
                    formatter={(value) => formatChartLabel(metric, value)}
                    style={{ fontSize: 11, fill: "var(--chart-label)" }}
                  />}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          )}
        </div>

        <div className="overflow-x-auto rounded-md border border-civic-line">
          {/* Keep each divider on the cells. WebKit can round a shared row
              border differently on relayout, moving the Retry button below. */}
          <table className="w-full border-separate border-spacing-0 text-sm max-sm:table-fixed max-sm:wrap-anywhere max-sm:text-xs max-sm:[&_td]:px-2 max-sm:[&_th]:px-2">
            <caption className="sr-only">
              {isTransit
                ? `${getMetricLabel(metric)} values for ${cohortDescription} from the transit snapshot${
                    snapshotDate === "Unknown"
                      ? " (date unavailable)"
                      : ` packaged ${snapshotDate}`
                  }`
                : `${getMetricLabel(metric)} values for ${cohortDescription} in ${comparisonYear}`}
              {missingCount > 0
                ? `. ${missingCount} ${missingCount === 1 ? "area has" : "areas have"} no available value.`
                : "."}
              {lowConfidenceCount > 0
                ? ` ${lowConfidenceCount} low-confidence growth ${lowConfidenceCount === 1 ? "value is" : "values are"} excluded from the chart scale.`
                : ""}
            </caption>
            <thead className="bg-civic-subtle text-left text-xs text-civic-muted sm:uppercase sm:tracking-wide">
              <tr>
                <th scope="col" className={`px-3 py-2 font-semibold ${showsRentRatio ? "max-sm:w-[36%]" : "max-sm:w-[46%]"}`}>Area</th>
                <th scope="col" className="px-3 py-2 text-right font-semibold sm:whitespace-nowrap">{getMetricLabel(metric)}</th>
                {showsRentRatio && <th scope="col" className="px-3 py-2 text-right font-semibold max-sm:w-[27%]">Rent-to-income <MetricTooltip metricKey="rent_to_income_ratio" /></th>}
              </tr>
            </thead>
            <tbody>
              {comparisonRows.map((item) => {
                const source = comparison?.items.find((i) => i.geoid === item.geoid);
                return (
                  <tr key={item.geoid} className="h-12 *:border-t *:border-civic-line sm:h-13">
                    <td className="px-3 py-2 font-medium text-civic-ink">{source?.name}</td>
                    <td className="px-3 py-2 text-right tabular-nums text-civic-ink sm:whitespace-nowrap">
                      {formatMetric(metric, item.rawValue)}
                      {item.rawValue !== null && !item.lowConfidence && (
                        <span className="block whitespace-normal text-xs font-normal text-civic-muted">{item.provenance}</span>
                      )}
                      {item.lowConfidence && (
                        <span className="ml-2 inline-block whitespace-normal rounded-sm bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900 dark:bg-amber-950 dark:text-amber-200">
                          Low confidence — very small 2016 base
                        </span>
                      )}
                    </td>
                    {showsRentRatio && (
                      <td className="px-3 py-2 text-right tabular-nums text-civic-muted sm:whitespace-nowrap">
                        {formatMetric("rent_to_income_ratio", source?.metrics.rent_to_income_ratio)}
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
          {loading && !hasRows && (
            // Match the cell padding, value and source line without exposing
            // placeholder rows to screen readers or downloads.
            <div aria-hidden="true">
              {Array.from({ length: pendingRowCount }, (_, index) => (
                <div key={index} className="flex items-center justify-between border-t border-civic-line px-3 py-2">
                  <div className="h-3 w-1/3 rounded-sm bg-civic-subtle" />
                  <div className="flex h-8 w-1/4 flex-col items-end justify-center gap-1 sm:h-9">
                    <div className="h-3 w-full rounded-sm bg-civic-subtle" />
                    <div className="h-2 w-2/3 rounded-sm bg-civic-subtle" />
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function ComparisonChartTooltip({
  active,
  payload,
  metric,
  announce
}: {
  active?: boolean;
  payload?: ReadonlyArray<{
    payload?: { fullName?: string; rawValue?: number };
  }>;
  metric: MetricKey;
  announce: boolean;
}) {
  const datum = payload?.[0]?.payload;
  if (!active || !datum || typeof datum.rawValue !== "number") return null;

  return (
    <div
      role={announce ? "status" : undefined}
      aria-live={announce ? "polite" : undefined}
      aria-atomic={announce ? true : undefined}
      className="w-max whitespace-normal rounded-md border border-civic-line bg-civic-panel px-3 py-2 text-xs text-civic-ink shadow-panel"
      style={{ maxWidth: "min(16rem, calc(100vw - 4rem))" }}
    >
      <p className="break-words font-semibold leading-5">{datum.fullName}</p>
      <p className="mt-0.5 leading-5 text-civic-muted">
        {getMetricLabel(metric)}: <span className="tabular-nums text-civic-ink">{formatMetric(metric, datum.rawValue)}</span>
      </p>
    </div>
  );
}
