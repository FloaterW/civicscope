"use client";

import { useCallback, useEffect, useState } from "react";
import { TRREB_MODE } from "@/lib/trreb-mode";
import { fetchJson } from "@/lib/api";
import { dataCopyDate, usingDataCopy } from "@/lib/data-copy";

type Source = {
  source: keyof typeof names;
  observation_year: number | null;
  last_checked_at: string | null;
  check_status: string;
  packaged_at: string | null;
  coverage: string | null;
};

const names = {
  census: "Census", population: "July population estimates", transit: "Transit",
  cmhc: "CMHC annual series", construction: "CMHC dwelling types & inventory",
  rental_survey: "CMHC October rental survey"
};
const validDate = (value: unknown) => typeof value === "string" &&
  /^\d{4}-\d{2}-\d{2}(?:T|$)/.test(value) && Number.isFinite(Date.parse(value));

function parseSources(rows: unknown): Source[] {
  if (!Array.isArray(rows) || !rows.length) throw new Error("Missing source status");
  const result = new Map<Source["source"], Source>();
  for (const row of rows) {
    if (!row || typeof row.source !== "string" || !Object.hasOwn(names, row.source) ||
        result.has(row.source) || !["checked", "overdue", "unknown"].includes(row.check_status) ||
        (row.observation_year != null && (!Number.isInteger(row.observation_year) || row.observation_year < 1900 || row.observation_year > 2100)) ||
        (row.coverage != null && !["complete", "partial", "unknown"].includes(row.coverage)) ||
        (row.packaged_at != null && !validDate(row.packaged_at)) ||
        ((row.last_checked_at != null || row.check_status !== "unknown") && !validDate(row.last_checked_at))) {
      throw new Error("Invalid source status");
    }
    result.set(row.source, row);
  }
  // Never let a partial response imply that every source has been checked.
  return (Object.keys(names) as Source["source"][]).map(source => result.get(source) ?? {
    source, observation_year: null, check_status: "unknown", last_checked_at: null, coverage: null, packaged_at: null
  });
}
const date = (iso: string) => new Date(iso).toLocaleDateString("en-CA", {
  year: "numeric", month: "short", day: "numeric", timeZone: "UTC"
});

export function DataStatus() {
  const [open, setOpen] = useState(false);
  // A native disclosure can open before React attaches its toggle listener.
  const readInitialOpen = useCallback((node: HTMLDetailsElement | null) => {
    if (node?.open) setOpen(true);
  }, []);
  const copy = open && usingDataCopy();
  const [sources, setSources] = useState<Source[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!open || sources) return;
    const controller = new AbortController();
    fetchJson<{ sources: unknown }>("/api/data-status?detail=extended", controller.signal)
      .then(data => {
        if (!controller.signal.aborted) setSources(parseSources(data.sources));
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true);
      });
    return () => controller.abort();
  }, [open, sources, attempt]);

  return (
    // Only this element's native open attribute may already differ at hydration.
    <details ref={readInitialOpen} suppressHydrationWarning onToggle={event => {
      setOpen(event.currentTarget.open);
      setFailed(false);
    }}>
      <summary className="cursor-pointer text-civic-teal">Data dates and update status</summary>
      {sources ? (
        <ul className="my-3 grid gap-2 sm:grid-cols-3">
          {sources.map(source => (
            <li className="rounded-md border border-civic-line p-3" key={source.source}>
              <p className="font-semibold text-civic-ink">{names[source.source]}</p>
              <p>{source.observation_year ? `Latest observation year ${source.observation_year}` :
                source.source === "transit" ? "Scheduled service" : "Observation year unavailable"}</p>
              {source.last_checked_at && <p>Source checked {date(source.last_checked_at)}</p>}
              {!copy && source.check_status === "unknown" && <p className="font-semibold text-amber-800 dark:text-amber-300">Source check unavailable</p>}
              {source.check_status === "overdue" && <p className="font-semibold text-amber-800 dark:text-amber-300">Check overdue</p>}
              {source.packaged_at && <p>Packaged {date(source.packaged_at)}</p>}
              {source.coverage && <p className="capitalize">{source.coverage} coverage of configured agencies</p>}
            </li>
          ))}
        </ul>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <p role="status">{failed ? "Update status is currently unavailable." : "Loading update status…"}</p>
          {failed && <button type="button" className="min-h-11 px-2 font-medium text-civic-teal underline underline-offset-2"
            onClick={() => { setFailed(false); setAttempt(value => value + 1); }}>Retry update status</button>}
        </div>
      )}
      {copy
        ? <p>This copy was prepared on {dataCopyDate}. Observation years describe the figures. Reconnect for current source checks.</p>
        : <p>Observation years describe the figures. A source check verifies the files. Packaging records when CivicScope prepared a snapshot.</p>}
      <p>CMHC checks cover municipal, tract and survey-zone files. Construction uses complete calendar years. The October survey can be newer. {TRREB_MODE === "archive" && "TRREB resale covers 2020–2025 full years and months through November 2026. Apartment leases cover Q1 2020 through Q3 2026, with some local gaps."}</p>
    </details>
  );
}
