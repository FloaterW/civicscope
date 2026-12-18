import { buildDashboardUrl, parseDashboardUrl } from "@/lib/dashboard-url";

export type SavedView = { name: string; href: string };
export const SAVED_VIEWS_KEY = "civicscope-views-v1";
export const MAX_VIEWS = 30;
export const MAX_NAME = 72;

// Store only validated dashboard settings. Never persist tracking parameters,
// arbitrary fragments, search text, or a destination supplied by storage.
export function viewHref(search: string): string {
  return buildDashboardUrl("https://civicscope.invalid/", parseDashboardUrl(search));
}

export function readViews(): SavedView[] {
  const raw = window.localStorage.getItem(SAVED_VIEWS_KEY);
  if (raw === null) return [];
  const entries: unknown = JSON.parse(raw);
  if (!Array.isArray(entries) || entries.length > MAX_VIEWS) throw new Error("Invalid view list");
  const names = new Set<string>();
  return entries.map(entry => {
    if (!entry || typeof entry.name !== "string" || !entry.name.trim() ||
        entry.name.length > MAX_NAME || names.has(entry.name) ||
        typeof entry.href !== "string" || !entry.href.startsWith("/?") ||
        entry.href.length > 1024) throw new Error("Invalid saved view");
    names.add(entry.name);
    return { name: entry.name, href: viewHref(new URL(entry.href, "https://civicscope.invalid").search) };
  });
}

export function changeViews(action: { save: SavedView } | { remove: SavedView }): SavedView[] {
  // Re-read for changes in another tab before mutating the list.
  const current = readViews();
  let next: SavedView[];
  if ("save" in action) {
    const { name, href } = action.save;
    if (!name.trim() || name.length > MAX_NAME || !href.startsWith("/?")) throw new Error("Invalid view");
    if (current.some(item => item.name.toLowerCase() === name.trim().toLowerCase())) {
      throw new RangeError("That name is already in use. Choose another name.");
    }
    if (current.length >= MAX_VIEWS) throw new RangeError("Remove a saved view to make room for a new one.");
    next = [{ name: name.trim(), href: viewHref(new URL(href, "https://civicscope.invalid").search) }, ...current];
  } else {
    const { name, href } = action.remove;
    next = current.filter(item => item.name !== name || item.href !== href);
  }
  window.localStorage.setItem(SAVED_VIEWS_KEY, JSON.stringify(next));
  return next;
}
