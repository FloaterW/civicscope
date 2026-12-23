"use client";

import { BookmarkPlus, Trash2 } from "lucide-react";
import { useLayoutEffect, useRef, useState } from "react";
import { getMetricLabel } from "@/lib/api";
import { parseDashboardUrl } from "@/lib/dashboard-url";
import { dataCopyUrl, usingDataCopy } from "@/lib/data-copy";
import { MAX_NAME, changeViews, readViews, viewHref, type SavedView } from "@/lib/saved-views";
import { TREND_METRICS } from "@/lib/trend-model";
import { TRREB_MODE } from "@/lib/trreb-mode";
import { periodLabel } from "./trends/presentation";
import { WorkspaceDialog, primaryAction, secondaryAction } from "./WorkspaceDialog";

function loadViews() {
  try { return readViews(); } catch { return null; }
}

function description(href: string) {
  const { level, metric, year, geoid, compareIds, trend, resale, localOnly } = parseDashboardUrl(href.slice(1).split("#")[0]);
  const labels = [
    year ? `${getMetricLabel(metric)} (${year})` : getMetricLabel(metric),
    level === "municipality" ? "Municipalities" : "Census tracts"
  ];
  if (localOnly) labels.push("Selected geography only");
  if (geoid) labels.push(geoid);
  if (compareIds?.length) labels.push(`${compareIds.length} pinned`);
  if (trend) {
    const period = trend.period ? periodLabel(trend.period) : "latest";
    labels.push(`${TREND_METRICS[trend.metric].label} trend (${period})`);
  }
  if (level === "municipality" && geoid && resale?.expanded && TRREB_MODE !== "disabled") {
    const period = resale.month ? periodLabel(`${resale.year}-${resale.month}`) : resale.year;
    labels.push(`TRREB resale (${period})`);
  }
  return labels.join(" · ");
}

export function SavedViews({ onDismiss }: { onDismiss: () => void }) {
  const [views, setViews] = useState(loadViews);
  const [name, setName] = useState("");
  const [confirm, setConfirm] = useState<SavedView | null>(null);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const nameInput = useRef<HTMLInputElement>(null);
  const nextFocus = useRef<HTMLElement | null>(null);

  // A long name can move confirmation actions below the dialog's visible area.
  // Wait for the row to reflow before revealing the focused control.
  useLayoutEffect(() => {
    const target = nextFocus.current;
    if (!target) return;
    nextFocus.current = null;
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: "nearest" });
  }, [confirm, views]);

  function update(action: Parameters<typeof changeViews>[0]) {
    setStatus("");
    setError("");
    try {
      setViews(changeViews(action));
      setConfirm(null);
      if ("save" in action) {
        setName("");
        setStatus(`Saved “${action.save.name}”.`);
      } else {
        nextFocus.current = nameInput.current;
        setStatus(`Removed “${action.remove.name}”.`);
      }
    } catch (reason) {
      setError(reason instanceof RangeError ? reason.message : "Couldn’t update saved views. Check this browser’s storage settings or bookmark the dashboard link.");
    }
  }
  return (
    <WorkspaceDialog title="Saved views" onDismiss={onDismiss}>
      <p className="text-civic-muted">Keep the current area, map metric, year, pinned comparisons and open trends in this browser. Reopening a view uses the latest available data.</p>
      {views === null ? (
        <p role="alert">Saved views couldn’t be read. Bookmark the dashboard link to keep this view.</p>
      ) : (
        <>
          <form onSubmit={event => {
            event.preventDefault();
            if (name.trim()) update({ save: { name: name.trim(), href: viewHref(window.location.search) } });
          }}>
            <label htmlFor="saved-view-name" className="mb-1.5 block font-semibold">View name</label>
            <div className="flex flex-wrap gap-2">
              <input ref={nameInput} id="saved-view-name" required autoComplete="off" maxLength={MAX_NAME}
                value={name} onChange={e => { setName(e.target.value); setError(""); setStatus(""); }}
                placeholder="e.g. York Region rents"
                className="h-11 min-w-0 flex-[1_1_12rem] rounded-md border border-civic-line bg-civic-panel px-3 placeholder:text-civic-muted focus:outline-hidden focus:ring-2 focus:ring-civic-teal" />
              <button className={primaryAction} disabled={!name.trim()}>
                <BookmarkPlus className="size-4" aria-hidden="true" />Save view
              </button>
            </div>
            {error && <p role="alert" className="mt-2 text-red-800 dark:text-red-300">{error}</p>}
            <p className="mt-2 text-civic-teal empty:mt-0 [overflow-wrap:anywhere]" role="status">{status}</p>
          </form>
          {views.length ? (
            <ul className="divide-y divide-civic-line border-t border-civic-line">
              {views.map(view => (
                <li className="flex flex-wrap items-center gap-2 py-2" key={view.name}>
                  <a className="min-h-11 min-w-0 flex-1 rounded-xs py-1 [overflow-wrap:anywhere] focus-visible:outline-civic-teal"
                    href={usingDataCopy() ? dataCopyUrl(view.href, true) : view.href} onClick={onDismiss}>
                    <span className="block font-semibold text-civic-teal underline underline-offset-2">{view.name}</span>
                    <span className="mt-1 block text-xs text-civic-muted">{description(view.href)}</span>
                  </a>
                  <div className={confirm === view ? "flex basis-full justify-end gap-2 sm:basis-auto" : "shrink-0"}
                    role={confirm === view ? "group" : undefined}
                    aria-label={confirm === view ? `Remove ${view.name}?` : undefined}>
                    <button type="button" aria-label={confirm === view ? undefined : `Remove ${view.name}`}
                      onClick={event => {
                        nextFocus.current = event.currentTarget;
                        setConfirm(confirm === view ? null : view);
                      }}
                      className={confirm === view ? secondaryAction : "grid size-11 place-items-center rounded-md text-civic-muted hover:bg-civic-subtle focus-visible:outline-civic-teal"}>
                      {confirm === view ? "Cancel" : <Trash2 aria-hidden="true" className="size-4" />}
                    </button>
                    {confirm === view && (
                      <button type="button" className={secondaryAction} onClick={() => update({ remove: view })}>Remove</button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          ) : <p className="text-civic-muted">Your saved views will appear here.</p>}
        </>
      )}
    </WorkspaceDialog>
  );
}
