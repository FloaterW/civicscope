"use client";

import { Download, FileText, ImageDown, LoaderCircle } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { getMetricLabel } from "@/lib/api";
import { coherentComparison, downloadFile, mapPeriod } from "@/lib/reporting";
import { reportPeriods, type ReportOptions } from "@/lib/report-data";
import { TREND_METRICS } from "@/lib/trend-model";
import { reportClientError } from "@/lib/error-reporting";
import { periodLabel } from "./trends/presentation";
import type { CompareResponse, MapData } from "@/types";
import { WorkspaceDialog, primaryAction, secondaryAction } from "./WorkspaceDialog";

type Props = ReportOptions & {
  map: MapData | null; comparison: CompareResponse | null; selectedId?: string;
  mapError: boolean; comparisonError: boolean; onDismiss: () => void;
};
type FileKind = "pdf" | "map" | "comparison";

export function Reports({ map, comparison, selectedId, mapError, comparisonError, trend, resale, onDismiss }: Props) {
  const [scope, setScope] = useState(selectedId ? "area" : "comparison");
  const [busy, setBusy] = useState<FileKind | null>(null);
  const [status, setStatus] = useState("");
  const [error, setError] = useState(false);
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);
  const selected = map?.features.find(feature => feature.properties.geoid === selectedId)?.properties;
  const compared = map ? coherentComparison(map, comparison) : [];
  const areas = scope === "area" && selected ? [selected] : compared;
  const context = map && reportPeriods(map, { trend, resale });
  const ready = Boolean(map && areas.length && (scope !== "area" || selected));
  const chartReady = Boolean(compared.length);

  async function save(kind: FileKind) {
    if (busy || !map) return;
    const controller = new AbortController();
    request.current = controller;
    setBusy(kind);
    setStatus("");
    setError(false);
    try {
      await document.fonts.ready;
      const { metric } = map.metadata;
      let file: Blob;
      let name: string;
      if (kind === "pdf") {
        const { createReport } = await import("@/lib/report-pdf");
        controller.signal.throwIfAborted();
        file = await createReport({ map, areas }, { trend, resale }, controller.signal);
        name = `civicscope-${areas.length === 1 ? areas[0].geoid : "comparison"}-${metric}.pdf`;
      } else {
        const { png, comparisonArtwork, mapArtwork } = await import("@/lib/report-graphics");
        const artwork = kind === "map" ? mapArtwork({ map, areas }) : comparisonArtwork({ map, areas: compared });
        file = await png(artwork);
        name = `civicscope-${kind}-${metric}.png`;
      }
      if (controller.signal.aborted) return;
      downloadFile(file, name);
      setStatus("Your download is ready.");
    } catch {
      if (!controller.signal.aborted) {
        setError(true);
        reportClientError(kind === "pdf" ? "pdf_export" : "graphic_export");
      }
    } finally {
      // An interrupted effect can reconnect with its existing state. Allow a
      // retry without letting an older export clear a newer request.
      if (request.current === controller) {
        request.current = null;
        setBusy(null);
      }
    }
  }

  return (
    <WorkspaceDialog title="Reports and graphics" onDismiss={onDismiss}>
      {!map || !context ? (
        mapError ? <p role="alert">The map data is unavailable. Close this window and retry the map before exporting.</p>
          : <p role="status">Loading the selected map data…</p>
      ) : (
        <>
          <fieldset disabled={!!busy} className="min-w-0">
            <legend className="mb-2 font-semibold">Choose areas for the PDF and map</legend>
            {[
              { id: "area", title: "Area profile", description: selected?.name ?? "Select an area on the map or use search first.", enabled: !!selected },
              { id: "comparison", title: "Comparison", description: compared.length ? compared.map(a => a.name).join(" · ") :
                comparisonError || comparison ? "Comparison unavailable. Close this window and refresh the comparison." : "Loading comparison…", enabled: chartReady }
            ].map(item => (
              <label key={item.id} className={`mb-2 flex min-h-11 items-start gap-3 rounded-md border p-3 ${scope === item.id ? "border-civic-teal bg-[var(--civic-accent-subtle)]" : "border-civic-line"} ${item.enabled ? "cursor-pointer" : "text-civic-muted"}`}>
                <input type="radio" name="scope" value={item.id} checked={scope === item.id} disabled={!item.enabled}
                  onChange={() => { setScope(item.id); setError(false); setStatus(""); }}
                  className="mt-0.5 size-4 shrink-0 accent-[var(--civic-teal)] focus-visible:outline-civic-teal" />
                <span><span className="block font-medium">{item.title}</span>
                  <span className="mt-0.5 block text-xs leading-5 text-civic-muted">{item.description}</span>
                </span>
              </label>
            ))}
          </fieldset>
          <div className="space-y-2">
            <h3 className="flex items-center gap-2 font-semibold"><FileText className="size-4 text-civic-teal" aria-hidden="true" />Housing report</h3>
            <p className="text-civic-muted">Key figures, a regional map and a chart showing {TREND_METRICS[context.view.metric].label.toLowerCase()} over time.</p>
            <p className="text-xs leading-5 text-civic-muted">2021 Census
              {map.features[0]?.properties.metrics.population_estimate_year && ` · July ${map.features[0].properties.metrics.population_estimate_year} population estimate`}
              {` · CMHC rentals Oct ${map.features[0]?.properties.cmhc_metrics?.rental_year ?? map.metadata.cmhc_year}`}
              {map.features[0]?.properties.cmhc_metrics?.construction_year !== null && ` · Construction ${map.metadata.cmhc_year}`}
              {map.metadata.local_only && " · Selected geography only"}
              {context.archive && ` · TRREB resales ${periodLabel(context.salePeriod)} · Apartment leases ${periodLabel(context.leasePeriod)}`}</p>
            <button type="button" className={primaryAction} disabled={!!busy || !ready} onClick={() => save("pdf")}>
              <Download className="size-4" aria-hidden="true" />Download PDF
            </button>
          </div>
          <div className="space-y-2 border-t border-civic-line pt-4">
            <h3 className="flex items-center gap-2 font-semibold"><ImageDown className="size-4 text-civic-teal" aria-hidden="true" />Presentation graphics</h3>
            <p className="text-civic-muted">{getMetricLabel(map.metadata.metric)} · {mapPeriod(map)}</p>
            <div className="flex flex-wrap gap-2">
              <button type="button" className={secondaryAction} disabled={!!busy} onClick={() => save("map")}>Map PNG</button>
              <button type="button" className={secondaryAction} disabled={!!busy || !chartReady} onClick={() => save("comparison")}>Comparison PNG</button>
            </div>
            <p className="text-xs leading-5 text-civic-muted">The map covers the GTA without street or transit overlays. The chart uses your comparison list. Export trend charts from Historical trends.</p>
          </div>
          <div role="status" className="flex items-center gap-2 text-civic-teal empty:hidden">
            {busy ? <><LoaderCircle aria-hidden="true" className="size-4 motion-safe:animate-spin" />Preparing {busy === "pdf" ? "PDF" : "image"}…</> : status}
          </div>
          {error && <p role="alert" className="text-red-800 dark:text-red-300">The file couldn’t be prepared. Check your connection and try again.</p>}
          <Link className="inline-block font-medium text-civic-teal underline underline-offset-2" href="/methodology">How to interpret the figures</Link>
        </>
      )}
    </WorkspaceDialog>
  );
}
