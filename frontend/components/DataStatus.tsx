"use client";

import { useEffect, useState } from "react";
import { TRREB_MODE } from "@/lib/trreb-mode";
import { fetchJson } from "@/lib/api";

type Source = {
  source: "census" | "cmhc" | "transit";
  observation_year: number | null;
  last_checked_at: string | null;
  check_status: string;
  packaged_at: string | null;
  coverage: string | null;
};

const names = { census: "Census", cmhc: "CMHC", transit: "Transit" };
const date = (iso: string) => new Date(iso).toLocaleDateString("en-CA", {
  year: "numeric", month: "short", day: "numeric", timeZone: "UTC"
});

export function DataStatus() {
  const [open, setOpen] = useState(false);
  const [sources, setSources] = useState<Source[] | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!open || sources) return;
    const controller = new AbortController();
    fetchJson<{ sources: Source[] }>("/api/data-status", controller.signal)
      .then(data => {
        if (!data.sources?.length) throw new Error("Missing source status");
        if (!controller.signal.aborted) setSources(data.sources);
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true);
      });
    return () => controller.abort();
  }, [open, sources]);

  return (
    <details onToggle={event => {
      setOpen(event.currentTarget.open);
      setFailed(false);
    }}>
      <summary className="cursor-pointer text-civic-teal">Data dates and update status</summary>
      {sources ? (
        <ul className="my-3 grid gap-2 sm:grid-cols-3">
          {sources.map(source => (
            <li className="rounded-md border border-civic-line p-3" key={source.source}>
              <p className="font-semibold text-civic-ink">{names[source.source]}</p>
              <p>{source.observation_year ? `Latest observation year ${source.observation_year}` : "Scheduled service"}</p>
              <p>Source checked {source.last_checked_at ? date(source.last_checked_at) : "— date unavailable"}</p>
              {source.check_status === "overdue" && <p className="font-semibold text-amber-800 dark:text-amber-300">Check overdue</p>}
              {source.packaged_at && <p>Packaged {date(source.packaged_at)}</p>}
              {source.coverage && <p className="capitalize">{source.coverage} coverage of configured agencies</p>}
            </li>
          ))}
        </ul>
      ) : (
        <p role="status">{failed ? "Update status is currently unavailable." : "Loading update status…"}</p>
      )}
      <p>Observation years describe the figures. A source check verifies the files. Packaging records when CivicScope prepared a snapshot.</p>
      <p>CMHC checks cover municipal and tract files. Survey zones are maintained separately. {TRREB_MODE === "archive" && "TRREB resale covers 2020–2025 full years and months through November 2026. Apartment leases cover Q1 2020 through Q3 2026, with some local gaps."}</p>
    </details>
  );
}
