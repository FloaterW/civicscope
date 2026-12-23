import type {
  CompareResponse,
  GeographiesResponse,
  GeographyLevel,
  MapData,
  MetricKey,
  Summary
} from "@/types";
import { reportClientError } from "@/lib/error-reporting";
import { apiErrorContext } from "@/lib/error-context";
import { usingDataCopy } from "@/lib/data-copy";
import { isRentalMetric, LATEST_ESTIMATE, localTract, selectEstimate } from "@/lib/observation-scope";
import {
  isTransitFeatureCollection,
  type TransitFeatureCollection
} from "@/lib/transit-map";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") ?? "http://localhost:8000";
// Bump when a packaged data/schema correction must bypass previously cached
// core payloads. Revalidate too: frontend and API deployments are not atomic.
export const CORE_DATA_REVISION = "official-observations-20261223";
const DEFAULT_API_TIMEOUT_MS = 60_000;

export function normalizeApiTimeout(value: number): number {
  return Number.isFinite(value) && value >= 1 && value <= 2_147_483_647 ? Math.floor(value) : DEFAULT_API_TIMEOUT_MS;
}

export const API_TIMEOUT_MS = normalizeApiTimeout(
  Number(process.env.NEXT_PUBLIC_API_TIMEOUT_MS ?? DEFAULT_API_TIMEOUT_MS)
);

export const metricOptions: Array<{ key: MetricKey; label: string; shortLabel: string; group: string }> = [
  { key: "rent_burden_pct", label: "Rent burden", shortLabel: "Burden", group: "Census Profile" },
  { key: "affordability_index", label: "Affordability index", shortLabel: "Index", group: "Census Profile" },
  { key: "median_income", label: "Median income", shortLabel: "Income", group: "Census Profile" },
  { key: "median_rent", label: "Median rent", shortLabel: "Rent", group: "Census Profile" },
  { key: "population", label: "Population", shortLabel: "Pop.", group: "Census Profile" },
  { key: "population_growth_pct", label: "Population growth", shortLabel: "Growth", group: "Census Profile" },
  { key: "population_estimate", label: "Population estimate", shortLabel: "Estimate", group: "Statistics Canada · July 1" },
  { key: "vacancy_rate", label: "Vacancy rate", shortLabel: "Vacancy", group: "CMHC Rental Market" },
  { key: "average_rent_total", label: "Average rent (CMHC)", shortLabel: "CMHC Rent", group: "CMHC Rental Market" },
  { key: "rental_universe", label: "Rental units", shortLabel: "Rental units", group: "CMHC Rental Market" },
  { key: "average_rent_bachelor", label: "Bachelor rent", shortLabel: "Bachelor", group: "CMHC Rent by Bedroom" },
  { key: "average_rent_1br", label: "1-bedroom rent", shortLabel: "1-bedroom", group: "CMHC Rent by Bedroom" },
  { key: "average_rent_2br", label: "2-bedroom rent", shortLabel: "2-bedroom", group: "CMHC Rent by Bedroom" },
  { key: "average_rent_3br_plus", label: "3-bedroom+ rent", shortLabel: "3-bedroom+", group: "CMHC Rent by Bedroom" },
  { key: "housing_starts_total", label: "Housing starts", shortLabel: "Starts", group: "CMHC Construction" },
  { key: "housing_completions", label: "Completions", shortLabel: "Compl.", group: "CMHC Construction" },
  { key: "units_under_construction", label: "Under construction", shortLabel: "In progress", group: "CMHC Construction" },
  { key: "unabsorbed_units", label: "Unabsorbed units", shortLabel: "Unabsorbed", group: "CMHC Construction" },
  { key: "housing_starts_single", label: "Single-detached starts", shortLabel: "Single", group: "CMHC Starts by Type" },
  { key: "housing_starts_semi", label: "Semi-detached starts", shortLabel: "Semi", group: "CMHC Starts by Type" },
  { key: "housing_starts_row", label: "Row house starts", shortLabel: "Row", group: "CMHC Starts by Type" },
  { key: "housing_starts_apartment", label: "Apartment and other starts", shortLabel: "Apt. and other", group: "CMHC Starts by Type" },
  { key: "transit_score", label: "Transit access score", shortLabel: "Transit", group: "Transit Access" },
  { key: "transit_route_count", label: "Transit routes nearby", shortLabel: "Routes", group: "Transit Access" },
];

export const CMHC_METRIC_KEYS: Set<MetricKey> = new Set([
  "vacancy_rate", "average_rent_total", "average_rent_bachelor", "average_rent_1br",
  "average_rent_2br", "average_rent_3br_plus", "turnover_rate", "availability_rate",
  "rental_universe", "housing_starts_total", "housing_starts_single", "housing_starts_semi",
  "housing_starts_row", "housing_starts_apartment", "housing_completions", "units_under_construction",
  "unabsorbed_units",
]);

export function isCmhcMetric(metric: MetricKey): boolean {
  return CMHC_METRIC_KEYS.has(metric);
}

export function hasCmhcMapData(data: MapData, year: number): boolean {
  const catalog = data.metadata.metric_catalog;
  return data.metadata.cmhc_year === year &&
    Boolean(data.metadata.available_years?.includes(year)) &&
    metricOptions.every(({ key }) => !isCmhcMetric(key) || Boolean(catalog?.[key]?.data_quality && catalog[key]?.source)) &&
    data.features.some(({ properties }) => properties.cmhc_metrics?.year === year) &&
    data.features.every(({ properties }) => !properties.cmhc_metrics || (
      properties.cmhc_metrics.year === year && (properties.cmhc_metrics.rental_year ?? year) === year
    ));
}

export function mapDataCacheKey(
  geographyLevel: GeographyLevel,
  metric: MetricKey,
  year?: number
): string {
  const family = isCmhcMetric(metric) ? `cmhc:${year ?? (isRentalMetric(metric) ? "october" : "latest")}` : "census";
  return `${geographyLevel}:${family}`;
}

let transitRoutesPromise: Promise<TransitFeatureCollection> | null = null;

export function getTransitRoutes(): Promise<TransitFeatureCollection> {
  if (!transitRoutesPromise) {
    transitRoutesPromise = fetchJson<unknown>(`/api/transit-routes?detail=display&data_revision=${CORE_DATA_REVISION}`)
      .then((payload) => {
        if (!isTransitFeatureCollection(payload)) {
          throw new Error("Transit route data is empty or malformed.");
        }
        return payload;
      })
      .catch((error) => {
        transitRoutesPromise = null;
        throw error;
      });
  }
  return transitRoutesPromise;
}

export async function fetchJson<T>(
  path: string,
  signal?: AbortSignal,
  timeoutMs: number = API_TIMEOUT_MS,
  origin: "api" | "same-origin" = "api"
): Promise<T> {
  const startedAt = Date.now();
  const effectiveTimeoutMs = normalizeApiTimeout(timeoutMs);
  const requestController = new AbortController();
  let timedOut = false;
  const abortFromCaller = () => requestController.abort(signal?.reason);
  if (signal?.aborted) {
    abortFromCaller();
  } else {
    signal?.addEventListener("abort", abortFromCaller, { once: true });
  }
  const page = typeof window === "undefined" ? undefined : window;
  // Firefox and WebKit can interrupt reads as soon as navigation starts.
  // A user can still cancel the navigation, so keep the read alive until
  // the browser actually discards this document.
  let departure: BeforeUnloadEvent | undefined;
  const noteDeparture = (event: BeforeUnloadEvent) => { departure = event; };
  const cancelOnDeparture = (event: PageTransitionEvent) => {
    if (event.persisted) departure = undefined;
    else requestController.abort();
  };
  page?.addEventListener?.("beforeunload", noteDeparture);
  page?.addEventListener?.("pagehide", cancelOnDeparture);
  const timeout = globalThis.setTimeout(() => {
    if (requestController.signal.aborted) return;
    timedOut = true;
    requestController.abort();
  }, effectiveTimeoutMs);
  let response: Response | undefined;
  const copy = origin === "api" && usingDataCopy();
  try {
    if (copy) {
      const { readPublished } = await import("@/lib/published-data");
      return await readPublished(path, requestController.signal) as T;
    }
    const core = /^\/api\/(?:map-data|summary|compare|history|transit-routes|data-status)(?:\?|$)/.test(path);
    const read = () => fetch(`${origin === "same-origin" ? "" : API_BASE}${path}`, {
      signal: requestController.signal,
      cache: core ? "no-cache" : "default",
    });
    response = await read();
    // A slow gateway error may be the free backend waking up. Retry a core
    // read once within the original deadline. Respect explicit backoff and
    // leave fast failures, rate limits and user cancellations alone.
    const elapsed = Date.now() - startedAt;
    if (core && origin === "api" && [502, 503, 504].includes(response.status) &&
        elapsed >= 5000 && elapsed + 3000 < effectiveTimeoutMs &&
        !response.headers.has("Retry-After") && !requestController.signal.aborted) {
      void response.body?.cancel().catch(() => undefined);
      response = undefined;
      response = await read();
    }
    if (!response.ok) {
      reportClientError("api_response", apiErrorContext(path, startedAt, "http", response.status));
      const text = await response.text();
      const fallback = `The data service is temporarily unavailable (${response.status}). Please try again.`;
      let message = text;
      try {
        const body = JSON.parse(text);
        const detail = body?.detail ?? body?.message ?? body;
        message = typeof detail === "string" ? detail : fallback;
      } catch {
        // The body is consumed once; plain-text proxy errors remain readable.
      }
      if (!message.trim() || message.length > 240 || /[<>]/.test(message)) message = fallback;
      throw new Error(message);
    }
    return (await response.json()) as T;
  } catch (error) {
    // Chromium may reject a fetch or response body *between* pagehide
    // listeners. Let the current event finish before classifying the error.
    // A completed failure can no longer turn into a timeout.
    if (page && !requestController.signal.aborted && (!response || response.ok)) {
      globalThis.clearTimeout(timeout);
      await new Promise<void>(resolve => globalThis.setTimeout(resolve, 0));
    }
    if (!response && !requestController.signal.aborted && departure && !departure.defaultPrevented &&
        (error instanceof TypeError || (error instanceof Error && error.name === "AbortError"))) {
      throw new Error("The request was interrupted during navigation. Please try again.");
    }
    if (copy) {
      if (!timedOut && requestController.signal.aborted) throw error;
      reportClientError("copy_unavailable");
      throw new Error("The data copy could not be loaded or verified. Retry or reconnect to the data service.");
    }
    if (requestController.signal.aborted) {
      if (timedOut) {
        reportClientError("api_timeout", apiErrorContext(path, startedAt, "timeout"));
        const seconds = Math.ceil(effectiveTimeoutMs / 1000);
        throw new Error(`The CivicScope API did not respond within ${seconds} second${seconds === 1 ? "" : "s"}. Try again.`);
      }
      throw error;
    }
    if (!response) {
      const failure = error instanceof Error && error.name === "AbortError" ? "browser_abort" : "network";
      reportClientError("api_network", apiErrorContext(path, startedAt, failure));
      throw new Error("We couldn’t connect to the data service. Check your connection and try again.");
    }
    if (response.ok) {
      reportClientError("api_decode", apiErrorContext(path, startedAt, "decode"));
      throw new Error("The data service returned unreadable data. Please try again.");
    }
    throw error;
  } finally {
    globalThis.clearTimeout(timeout);
    page?.removeEventListener?.("beforeunload", noteDeparture);
    page?.removeEventListener?.("pagehide", cancelOnDeparture);
    signal?.removeEventListener("abort", abortFromCaller);
  }
}

export function getMapData(metric: MetricKey, geographyLevel: GeographyLevel, signal?: AbortSignal, year?: number) {
  const params = new URLSearchParams({
    metric,
    detail: "display",
    type: geographyLevel,
    data_revision: CORE_DATA_REVISION,
  });
  if (year !== undefined) {
    params.set("year", String(year));
  }
  if (!isCmhcMetric(metric)) params.set("latest_rentals", "true");
  return fetchJson<MapData>(`/api/map-data?${params.toString()}`, signal);
}

export function getSummary(geoid: string | undefined, geographyLevel: GeographyLevel, signal?: AbortSignal, year?: number) {
  const params = new URLSearchParams({ type: geographyLevel, data_revision: CORE_DATA_REVISION });
  if (geoid) {
    params.set("ids", geoid);
  }
  if (year !== undefined) {
    params.set("year", String(year));
  }
  return fetchJson<Summary>(`/api/summary?${params.toString()}`, signal);
}

export function getComparison(ids: string[], geographyLevel: GeographyLevel, signal?: AbortSignal, year?: number) {
  const params = new URLSearchParams({ type: geographyLevel, data_revision: CORE_DATA_REVISION });
  if (ids.length) {
    params.set("ids", ids.join(","));
  }
  if (year !== undefined) {
    params.set("year", String(year));
  }
  if (year === undefined) params.set("latest_rentals", "true");
  return fetchJson<CompareResponse>(`/api/compare?${params.toString()}`, signal);
}

export function searchGeographies(search: string, geographyLevel: GeographyLevel, signal?: AbortSignal) {
  const params = new URLSearchParams({ type: geographyLevel });
  if (search.trim()) {
    params.set("search", search.trim());
  }
  return fetchJson<GeographiesResponse>(`/api/geographies?${params.toString()}`, signal);
}

export function formatMetric(metric: MetricKey, value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return "Not available";
  }
  if (metric === "median_income" || metric === "median_rent" || metric.startsWith("average_rent")) {
    return new Intl.NumberFormat("en-CA", {
      style: "currency",
      currency: "CAD",
      maximumFractionDigits: 0
    }).format(value);
  }
  if (
    metric === "population" || metric === "population_estimate" ||
    metric === "rental_universe" ||
    metric.startsWith("housing_starts") ||
    metric === "housing_completions" ||
    metric === "units_under_construction" ||
    metric === "unabsorbed_units"
  ) {
    return new Intl.NumberFormat("en-CA", { maximumFractionDigits: 0 }).format(value);
  }
  if (metric === "rent_to_income_ratio") {
    return `${Math.round(value * 100)}%`;
  }
  if (metric === "affordability_index" || metric === "transit_score") {
    return value.toFixed(1);
  }
  if (metric === "transit_route_count") {
    return new Intl.NumberFormat("en-CA", { maximumFractionDigits: 0 }).format(value);
  }
  return `${value.toFixed(1)}%`;
}

export function getMetricLabel(metric: MetricKey): string {
  return metricOptions.find((option) => option.key === metric)?.label ?? metric;
}

export function applyMetricToMapData(
  data: MapData | null, metric: MetricKey, localOnly = false, estimateYear = LATEST_ESTIMATE
): MapData | null {
  if (!data) {
    return null;
  }

  const cmhc = isCmhcMetric(metric);
  let min = Infinity;
  let max = -Infinity;
  const features = data.features.map(feature => {
    const props = feature.properties;
    const metrics = selectEstimate(props.metrics, estimateYear);
    const cmhc_metrics = localOnly && props.type === "census_tract" && props.cmhc_metrics
      ? localTract(props.cmhc_metrics) : props.cmhc_metrics;
    const fields = (cmhc ? cmhc_metrics : metrics) as Partial<Record<MetricKey, unknown>> | null;
    const raw = fields?.[metric];
    const value = typeof raw === "number" && Number.isFinite(raw) ? raw : null;
    const lowConfidence = metric === "population_growth_pct" && metrics.data_quality?.population_growth_pct === "low_confidence";
    if (value !== null && !lowConfidence) {
      min = Math.min(min, value);
      max = Math.max(max, value);
    }
    return { ...feature, properties: { ...props, metrics, cmhc_metrics, metric, value } };
  });

  const catalogEntry = data.metadata.metric_catalog?.[metric];
  const local = localOnly && data.metadata.geography_type === "census_tract";
  const quality: MapData["metadata"]["data_quality"] = local && cmhc
    ? Number.isFinite(min)
      ? { metric_status: "official", label: "CMHC tract data only",
          description: "Only CMHC observations for these tracts are shown." }
      : { metric_status: "unavailable", label: "No direct tract data",
          description: "No direct observations are available for this measure and year." }
    : catalogEntry?.data_quality ?? data.metadata.data_quality;
  return {
    ...data,
    metadata: {
      ...data.metadata,
      metric,
      data_quality: quality,
      ...(local ? { local_only: true } : {}),
      source: catalogEntry?.source ?? data.metadata.source,
      year: cmhc ? data.metadata.cmhc_year ?? data.metadata.year : metric === "population_estimate" ? estimateYear : data.features[0]?.properties.metrics.year ?? data.metadata.year,
      domain: { min: Number.isFinite(min) ? min : null, max: Number.isFinite(max) ? max : null }
    },
    features
  };
}
