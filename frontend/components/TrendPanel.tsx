"use client";

import { useEffect, useState } from "react";
import { buildTrendSeries, fetchHistory, type HistoryResponse } from "@/lib/trends";
import { TREND_METRICS, type TrendArea, type TrendView } from "@/lib/trend-model";
import { TRREB_MODE } from "@/lib/trreb-mode";
import type { GeographyLevel } from "@/types";
import { HistoricalTrends } from "./HistoricalTrends";

type Props = {
  areas: TrendArea[];
  comparisonLoading: boolean;
  retryComparison?: () => void;
  level: GeographyLevel;
  view: TrendView;
  onChange: (next: TrendView) => void;
};

export function TrendPanel({ areas, comparisonLoading, retryComparison, level, view, onChange }: Props) {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<{ key: string; history: HistoryResponse | null } | null>(null);
  const { open, frequency, metric } = view;
  const source = TREND_METRICS[metric].source;
  const ids = areas.map(area => area.geoid).join(",");
  const key = `${level}:${ids}:${source}:${frequency}:${attempt}`;
  const active = open && Boolean(ids);
  // Each response includes every metric for this source and interval. Moving
  // through time or changing metrics within a dataset needs no new request.
  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    fetchHistory(ids, level, source, frequency, controller.signal).then(history => {
      if (controller.signal.aborted) return;
      if (history.items.length !== ids.split(",").length ||
          history.items.map(item => item.geoid).join(",") !== ids ||
          history.items.some(item => !Array.isArray(item.observations))) {
        throw new Error("Unexpected historical coverage");
      }
      setResult({ key, history });
    }).catch(() => {
      if (!controller.signal.aborted) setResult({ key, history: null });
    });
    return () => controller.abort();
  }, [active, ids, key, level, frequency, source]);

  const current = active && result?.key === key ? result : null;
  return (
    <HistoricalTrends
      view={view} onChange={onChange} level={level} areas={areas}
      trrebEnabled={level === "municipality" && TRREB_MODE === "archive"}
      data={current?.history ? buildTrendSeries(current.history, areas, level, view) : null}
      loading={comparisonLoading || (active && !current)}
      error={retryComparison ? "Comparison areas could not be loaded." :
        current && !current.history ? "Historical data could not be loaded." : null}
      onRetry={retryComparison ?? (() => setAttempt(value => value + 1))}
    />
  );
}
