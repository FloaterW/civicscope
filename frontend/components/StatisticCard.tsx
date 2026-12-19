import type { ReactNode } from "react";
import { MetricTooltip } from "./MetricTooltip";

/** Shared geometry and typography for Census, CMHC and resale statistics. */
export function StatisticCard({ label, value, metricKey, selected = false, sourceLabel, definition = false, className = "" }: {
  label: string;
  value: ReactNode;
  metricKey?: string;
  selected?: boolean;
  sourceLabel?: ReactNode;
  definition?: boolean;
  className?: string;
}) {
  const Label = definition ? "dt" : "div";
  const Value = definition ? "dd" : "div";
  return (
    <div data-metric={metricKey} data-selected-metric={selected || undefined} className={`statistic-card min-w-0 rounded-md border px-3 ${selected ? "border-civic-teal bg-[var(--civic-accent-subtle)]" : "border-civic-line bg-civic-panel"} ${className}`}>
      {/* Reserve two label lines so independent statistic grids share geometry.
          Longer labels can still grow naturally at narrow widths or text zoom. */}
      <Label className="statistic-label flex items-center gap-1 text-xs text-civic-muted">
        {metricKey ? (
          <>
            <span>{label}</span>
            <MetricTooltip metricKey={metricKey} />
          </>
        ) : label}
        {selected && <span className="sr-only">Selected map metric</span>}
      </Label>
      <Value className="statistic-value">
        <span className="block text-lg font-semibold tabular-nums text-civic-ink">{value}</span>
        <span aria-hidden={sourceLabel ? undefined : true} className="block min-h-4 text-[11px] leading-4 text-civic-muted">{sourceLabel}</span>
      </Value>
    </div>
  );
}
