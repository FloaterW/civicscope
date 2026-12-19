"use client";

import { Gauge, Home, Percent, TrendingUp, Users, WalletCards } from "lucide-react";

import { formatMetric } from "@/lib/api";
import type { GeographyLevel, Summary } from "@/types";
import { MetricTooltip } from "./MetricTooltip";

type Props = {
  summary: Summary | null;
  geographyLevel: GeographyLevel;
  loading: boolean;
  slowConnection?: boolean;
};

const summaryNouns: Record<GeographyLevel, string> = {
  municipality: "GTA municipalities",
  census_tract: "GTA census tracts"
};

function Skeleton({ className }: { className?: string }) {
  return <div className={`skeleton ${className ?? ""}`} />;
}

export function SummaryCards({ summary, geographyLevel, loading, slowConnection }: Props) {
  if (!summary && !loading) {
    return (
      <section data-testid="summary-panel" className="rounded-lg border border-civic-line bg-civic-panel p-4 shadow-panel">
        <h2 className="text-base font-semibold tracking-tight text-civic-ink">Housing snapshot</h2>
        <p className="mt-1 text-sm text-civic-muted">GTA data unavailable</p>
      </section>
    );
  }
  const regionCount = new Intl.NumberFormat("en-CA").format(summary?.region_count ?? 0);
  // Only the regional overview requests a summary. Match its final label
  // wrapping, number line heights and methodology row during the request.
  const isRegionalSummary = loading || (summary?.region_count ?? 0) > 1;
  const primaryCards = [
    {
      label: "Rent burden",
      metricKey: "rent_burden_pct",
      value: formatMetric("rent_burden_pct", summary?.rent_burden_pct),
      icon: Percent
    },
    {
      label: "Affordability",
      metricKey: "affordability_index",
      value: formatMetric("affordability_index", summary?.affordability_index),
      icon: Gauge
    }
  ];
  const supportingCards = [
    {
      label: isRegionalSummary ? "Income (local medians)" : "Median income",
      metricKey: "median_income",
      value: formatMetric("median_income", summary?.median_income),
      icon: WalletCards
    },
    {
      label: isRegionalSummary ? "Rent (local medians)" : "Median rent",
      metricKey: "median_rent",
      value: formatMetric("median_rent", summary?.median_rent),
      icon: Home
    },
    {
      label: "Rent-to-income",
      metricKey: "rent_to_income_ratio",
      value: formatMetric("rent_to_income_ratio", summary?.rent_to_income_ratio),
      icon: TrendingUp
    },
    {
      label: "Population",
      metricKey: "population",
      value: formatMetric("population", summary?.population),
      icon: Users
    }
  ];

  return (
    <section
      data-testid="summary-panel"
      className="@container/summary animate-fade-in rounded-lg border border-civic-line bg-civic-panel p-4 shadow-panel xl:max-h-[calc(var(--workspace-panel-height)-128px)] xl:overflow-y-auto"
    >
      <div className="mb-3 flex items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold tracking-tight text-civic-ink">Housing snapshot</h2>
          <p className="mt-0.5 text-sm text-civic-muted">
            {!summary
              ? "Loading GTA data…"
              : summary.region_count === 1
              ? summary.selected_geographies[0]?.name
              : `${regionCount} ${summaryNouns[geographyLevel]}`}
          </p>
        </div>
        <span
          className="shrink-0 rounded-md border border-civic-line px-2 py-1 text-xs font-medium text-civic-muted"
          aria-label={summary ? `Census data year ${summary.year}` : "Census data year unavailable"}
        >
          {summary ? `Census ${summary.year}` : "Census —"}
        </span>
      </div>
      <div className="grid grid-cols-1 gap-2 @[18.375rem]/summary:grid-cols-2">
        {primaryCards.map((card) => {
          const Icon = card.icon;
          return (
            <div
              key={card.label}
              className="flex min-w-0 flex-col justify-between rounded-lg border border-civic-line border-t-[3px] border-t-civic-teal bg-[var(--civic-accent-subtle)] p-3 @max-[20rem]/summary:px-2.5"
            >
              <div className="flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-3 text-sm font-semibold text-civic-ink">
                <Icon className="hidden h-4 w-4 shrink-0 text-civic-teal @[22rem]/summary:block" aria-hidden="true" />
                <span className="max-w-fit grow basis-[min-content]">{card.label}</span>
                <MetricTooltip metricKey={card.metricKey} />
              </div>
              <div className="mt-1.5 min-h-7 text-xl font-semibold tabular-nums tracking-tight text-civic-ink sm:min-h-8 sm:text-2xl">
                {loading ? <Skeleton className="h-7 w-20" /> : card.value}
              </div>
            </div>
          );
        })}
      </div>
      <div className="mt-2 grid grid-cols-1 gap-2 @[18.375rem]/summary:grid-cols-2">
        {supportingCards.map((card) => {
          const Icon = card.icon;
          return (
            <div key={card.label} className="flex min-w-0 flex-col justify-between rounded-md border border-civic-line bg-civic-panel p-3 @max-[20rem]/summary:px-2.5">
              <div className="flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-3 text-sm font-medium text-civic-muted">
                <Icon className="hidden h-3.5 w-3.5 shrink-0 text-civic-teal @[22rem]/summary:block" aria-hidden="true" />
                <span className="max-w-fit grow basis-[min-content]">{card.label}</span>
                <MetricTooltip metricKey={card.metricKey} />
              </div>
              <div className="mt-1 min-h-7 text-lg font-semibold tabular-nums tracking-tight text-civic-ink">
                {loading ? <Skeleton className="h-6 w-16" /> : card.value}
              </div>
            </div>
          );
        })}
      </div>
      {isRegionalSummary && (
        <div data-testid="summary-methodology" className="mt-3 border-t border-civic-line pt-3 text-xs leading-5 text-civic-muted">
          <div className="grid">
            <p className={loading && slowConnection ? "invisible col-start-1 row-start-1" : ""}>
              {geographyLevel === "census_tract" && "These tracts cover 23 municipalities. Switch to Municipalities for Brock and Scugog. "}
              Income and rent are weighted averages of local medians, not official regional medians.
            </p>
            {loading && slowConnection && (
              <p className="col-start-1 row-start-1 font-medium text-civic-ink" data-testid="data-service-status" role="status">
                Still connecting to the CivicScope data service… Data will appear automatically.
              </p>
            )}
          </div>
          {loading || !summary ? (
            <Skeleton className="mt-1 h-5 w-48 max-w-full" />
          ) : (
            <details className="mt-1">
              <summary className="cursor-pointer rounded-xs font-medium focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-civic-teal">How this snapshot is calculated</summary>
              <ul className="mt-2 list-disc space-y-1 pl-4">
                {summary.notes.map(note => <li key={note}>{note}</li>)}
              </ul>
            </details>
          )}
        </div>
      )}
    </section>
  );
}
