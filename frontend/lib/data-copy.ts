import manifest from "@/data/published.json";
import { TRREB_MODE } from "@/lib/trreb-mode";

// Legacy TRREB database deployments rely on the API for resale statistics.
// Only offer the independent copy when that service is not required.
export const dataCopyEnabled = TRREB_MODE === "archive" || TRREB_MODE === "disabled";

export function usingDataCopy() {
  return dataCopyEnabled && typeof window !== "undefined" &&
    new URLSearchParams(window.location?.search).get("data") === "copy";
}

export function dataCopyUrl(href: string, enabled: boolean) {
  const url = new URL(href, "https://civicscope.invalid");
  if (enabled) url.searchParams.set("data", "copy");
  else url.searchParams.delete("data");
  return "/" + url.search + url.hash;
}

export const dataCopyDate = new Date(manifest.published).toLocaleDateString("en-CA", {
  year: "numeric", month: "short", day: "numeric", timeZone: "UTC"
});
