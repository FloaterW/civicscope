"use client";

import { AlertCircle, Bookmark, ChartLine, ChevronDown, FileText, Search } from "lucide-react";
import Link from "next/link";
import attribution from "@/data/transit-attribution.json";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  applyMetricToMapData,
  getComparison,
  getMapData,
  getMetricLabel,
  getSummary,
  hasCmhcMapData,
  isCmhcMetric,
  mapDataCacheKey,
  searchGeographies
} from "@/lib/api";
import {
  buildDashboardUrl,
  DEFAULT_DASHBOARD_LEVEL,
  DEFAULT_DASHBOARD_METRIC,
  DEFAULT_RESALE_VIEW,
  parseDashboardUrl,
  type ResaleViewState
} from "@/lib/dashboard-url";
import { isTransitMetric } from "@/lib/transit";
import {
  inventoryNote, isRentalMetric, isSurveyMeasure, LATEST_ESTIMATE, localConstruction, POPULATION_YEARS, projectComparison, selectEstimate
} from "@/lib/observation-scope";
import { dataCopyDate, dataCopyEnabled, dataCopyUrl, usingDataCopy } from "@/lib/data-copy";
import { defaultTrend, isCmhcTrend, TREND_METRICS, trendPeriods, type TrendView } from "@/lib/trend-model";
import { TRREB_MODE } from "@/lib/trreb-mode";
import type {
  CmhcMetricValues,
  CompareResponse,
  GeographyLevel,
  Geography,
  MapData,
  MapFeature,
  MetricKey,
  Summary
} from "@/types";

import dynamic from "next/dynamic";

import { BrandMark } from "./BrandMark";
import { DetailPanel } from "./DetailPanel";

const SavedViews = dynamic(() => import("./SavedViews").then(m => m.SavedViews), { ssr: false });
const Reports = dynamic(() => import("./Reports").then(m => m.Reports), { ssr: false });
// Leave room for both the system font and Public Sans. An auto-sized row
// can move a neighbouring button under the pointer halfway through a click.
const navAction = "inline-flex min-h-11 items-center justify-center gap-1 rounded-md text-xs font-medium text-civic-teal hover:bg-civic-subtle focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-civic-teal sm:gap-1.5 sm:px-1.5 sm:text-sm";
const twoWordAction = `${navAction} min-w-24 sm:min-w-32`;

// Render the initial panels with the page. A zero-height chart until the
// client bundle arrives moves the footer out from under an early click.
const ComparisonPanel = dynamic(
  () => import("./ComparisonPanel").then((m) => m.ComparisonPanel)
);
const TrendPanel = dynamic(
  () => import("./TrendPanel").then((m) => m.TrendPanel)
);

import { DataQualityBadge } from "./DataQualityBadge";
import { DataStatus } from "./DataStatus";
import { primaryAction, secondaryAction } from "./WorkspaceDialog";
import { GeographyLevelSelector } from "./GeographyLevelSelector";
import { MetricSelector } from "./MetricSelector";
import { CivicMap } from "./CivicMap";
import { SummaryCards } from "./SummaryCards";
import { ThemeToggle } from "./ThemeToggle";
import { TransitCoverageNotice } from "./TransitCoverageNotice";
import { YearSelector } from "./YearSelector";

const defaultCompareIds = ["3520005", "3521005", "3521010", "3519036", "3519028"];
const profileRevealMargin = 160;

const geographyLabels: Record<GeographyLevel, { singular: string; plural: string; search: string }> = {
  municipality: {
    singular: "municipality",
    plural: "municipalities",
    search: "Search municipality or ID"
  },
  census_tract: {
    singular: "census tract",
    plural: "census tracts",
    search: "Search tract, municipality, or ID"
  }
};

type RequestState<T> = {
  key: string;
  data: T | null;
  error: string | null;
};

type UrlHistoryMode = "push" | "replace";

function isPlausibleDataYear(value: unknown): value is number {
  return Number.isInteger(value) && Number(value) >= 1900 && Number(value) <= 2100;
}

function firstPlausibleDataYear(...values: unknown[]): number | undefined {
  for (const value of values) {
    if (isPlausibleDataYear(value)) {
      return value;
    }
  }
  return undefined;
}

function joinAnnouncements(current: string, next: string): string {
  return current ? `${current} ${next}` : next;
}

function commitDashboardUrl(
  state: {
    level: GeographyLevel;
    metric: MetricKey;
    year?: number;
    localOnly?: boolean;
    geoid?: string;
    compareIds?: string[];
    resale?: ResaleViewState;
    trend?: TrendView;
  },
  mode: UrlHistoryMode
) {
  if (typeof window === "undefined") {
    return;
  }

  const nextUrl = buildDashboardUrl(window.location.href, state);
  const currentUrl = `${window.location.pathname}${window.location.search}${window.location.hash}`;
  if (nextUrl === currentUrl) {
    return;
  }

  const historyState = { ...window.history.state, civicScopeDashboard: true };
  if (mode === "push") {
    window.history.pushState(historyState, "", nextUrl);
  } else {
    window.history.replaceState(historyState, "", nextUrl);
  }
}

// An anchor can resolve before the map, comparison and history chunks have
// taken up their space. Follow those layout changes only until user input.
function alignTrendAnchor(target: HTMLElement) {
  const events = new AbortController();
  const observer = new ResizeObserver(() => {
    if (events.signal.aborted) return;
    // Avoid restarting native scrolling on resizes that did not move the link.
    const inset = parseFloat(getComputedStyle(target).scrollMarginTop) || 0;
    const remaining = document.documentElement.scrollHeight - window.innerHeight - window.scrollY;
    const offset = target.getBoundingClientRect().top - inset;
    if (offset < -1 || (offset > 1 && remaining > 1)) target.scrollIntoView({ block: "start" });
  });
  const timer = window.setTimeout(stop, 60_000);
  function stop() {
    observer.disconnect();
    events.abort();
    window.clearTimeout(timer);
  }
  for (const type of ["wheel", "touchstart", "pointerdown", "keydown", "popstate", "hashchange"]) {
    window.addEventListener(type, stop, { signal: events.signal, passive: true, capture: true });
  }
  observer.observe(document.body);
  observer.observe(target);
  return stop;
}

function TractScope({ data, checked, onChange }: {
  data: MapData | null; checked: boolean; onChange: (active: boolean) => void;
}) {
  const metric = data?.metadata.metric;
  const visible = metric && isCmhcMetric(metric)
    ? data.features.filter(({ properties: p }) => p.value !== null).length : null;
  const direct = metric && data && (isSurveyMeasure(metric) || metric === "rental_universe")
    ? data.features.filter(({ properties: p }) => p.cmhc_metrics?.[`${metric}_source`] === "official").length : null;
  const total = data?.features.length.toLocaleString("en-CA");
  const historical = data && metric && isCmhcMetric(metric) && !isRentalMetric(metric)
    && (data.metadata.cmhc_year ?? 0) < 2023;
  const exact = historical ? data.features.filter(({ properties }) => {
    const row = properties.cmhc_metrics;
    return properties.value !== null && row && localConstruction(row);
  }).length : null;
  let note = checked
    ? "Wider-area figures and allocations are hidden in CMHC results and downloads."
    : "CMHC results can include survey zones, municipalities and allocations.";
  if (visible != null) {
    if (checked) note = visible === 0 ? "No direct values for this year. Clear the filter to see wider-area figures."
      : `${visible.toLocaleString("en-CA")} of ${total} tracts have direct CMHC data. Gaps stay blank.`;
    else if (direct != null) note = `${direct.toLocaleString("en-CA")} direct · ${(visible - direct).toLocaleString("en-CA")} ${metric === "rental_universe" ? "estimated" : "wider-area"} · ${((data?.features.length ?? 0) - visible).toLocaleString("en-CA")} unavailable`;
    else if (exact !== null) note = `2016 tract boundaries · ${exact.toLocaleString("en-CA")} published areas match the map exactly.`;
    else if (data?.metadata.data_quality.metric_status === "official") note = `${visible.toLocaleString("en-CA")} of ${total} tracts have published counts.`;
  }
  return (
    <div className="flex flex-wrap items-center gap-x-4 border-t border-civic-line px-4 py-1.5 text-xs leading-5">
      <label className="flex min-h-9 cursor-pointer items-center gap-2 font-medium text-civic-ink">
        <input type="checkbox" checked={checked} onChange={event => onChange(event.target.checked)}
          aria-describedby="tract-scope-note" className="size-4 shrink-0 accent-civic-teal focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-civic-teal" />
        Show selected geography only
      </label>
      <span className="min-w-0 flex-[1_1_240px] text-civic-muted sm:text-right" id="tract-scope-note" role="status">{note}</span>
    </div>
  );
}

function AreaLoading() {
  return (
    <div className="area-loading min-h-[26rem] rounded-lg border border-civic-line bg-civic-panel p-4 shadow-panel xl:h-full">
      <p role="status" className="text-sm font-medium text-civic-muted">Loading selected area…</p>
      <div aria-hidden="true" className="mt-3 space-y-3">
        <div className="skeleton h-5 w-3/4" />
        <div className="skeleton h-3 w-1/2" />
        <div className="grid grid-cols-2 gap-2 pt-5">
          {[0, 1, 2, 3].map(index => <div key={index} className="skeleton h-24" />)}
        </div>
      </div>
    </div>
  );
}

function DataModeButton({ copy }: { copy: boolean }) {
  return (
    <button
      type="button"
      className={copy ? secondaryAction : primaryAction}
      onClick={() => {
        // A reload keeps live and copied data in separate map caches.
        window.location.replace(dataCopyUrl(window.location.href, !copy));
      }}
    >
      {copy ? "Reconnect to data service" : (
        <span>
          Open data copy{" "}
          <span className="max-[400px]:block max-[400px]:text-xs max-[400px]:font-medium">
            <span aria-hidden="true" className="max-[400px]:hidden">· </span>{dataCopyDate}
          </span>
        </span>
      )}
    </button>
  );
}

export function CivicDashboard() {
  const [dialog, setDialog] = useState<"views" | "reports" | null>(null);
  const [metric, setMetric] = useState<MetricKey>(DEFAULT_DASHBOARD_METRIC);
  const [geographyLevel, setGeographyLevel] = useState<GeographyLevel>(
    DEFAULT_DASHBOARD_LEVEL
  );
  const [mapDataByKey, setMapDataByKey] = useState<Record<string, MapData>>({});
  const [summaryState, setSummaryState] = useState<RequestState<Summary> | null>(null);
  const [comparisonState, setComparisonState] = useState<RequestState<CompareResponse> | null>(null);
  const [selected, setSelected] = useState<Geography | null>(null);
  const [pinnedCompareIds, setPinnedCompareIds] = useState<string[]>([]);
  const [comparisonNotice, setComparisonNotice] = useState("");
  const [resaleView, setResaleView] = useState<ResaleViewState>(DEFAULT_RESALE_VIEW);
  const [trendView, setTrendView] = useState<TrendView>(() => defaultTrend(DEFAULT_DASHBOARD_LEVEL, TRREB_MODE === "archive"));
  const [search, setSearch] = useState("");
  const [searchResults, setSearchResults] = useState<Geography[]>([]);
  const [searchLoading, setSearchLoading] = useState(false);
  const [selectedYear, setSelectedYear] = useState<number | undefined>(undefined);
  const [availableYears, setAvailableYears] = useState<number[]>([]);
  const [rentalYears, setRentalYears] = useState<number[]>([]);
  const [localOnly, setLocalOnly] = useState(false);
  const [estimateYear, setEstimateYear] = useState(LATEST_ESTIMATE);
  const [mapFailure, setMapFailure] = useState<{ key: string; error: string } | null>(null);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [retryKey, setRetryKey] = useState(0);
  const [detailsPanelOpen, setDetailsPanelOpen] = useState(false);
  const [highlightedId, setHighlightedId] = useState<string | null>(null);
  const [searchExpanded, setSearchExpanded] = useState(false);
  const [slowConnectionKey, setSlowConnectionKey] = useState<string | null>(null);
  const [delayedRequest, setDelayedRequest] = useState<string | null>(null);
  const [contextAnnouncement, setContextAnnouncement] = useState("");
  const [urlStateReady, setUrlStateReady] = useState(false);
  const [pendingUrlYear, setPendingUrlYear] = useState<number | null>(null);
  const [pendingUrlGeoid, setPendingUrlGeoid] = useState<string | null>(null);
  const profileRef = useRef<HTMLElement>(null);
  const [reservedProfile, setReservedProfile] = useState<Geography | null>(null);
  const keepProfileSpace = detailsPanelOpen && selected !== null && selected === reservedProfile;
  const searchInputRef = useRef<HTMLInputElement>(null);
  const trendsRef = useRef<HTMLDivElement>(null);
  const cancelTrendJump = useRef<(() => void) | undefined>(undefined);
  const searchContainerRef = useRef<HTMLDivElement>(null);
  const searchRequestRef = useRef(0);
  const searchEditedRef = useRef(false);
  const requestedEdge = useRef<"first" | "last" | null>(null);
  const availableYearsRef = useRef<number[]>([]);
  const rentalYearsRef = useRef<number[]>([]);
  const cmhcYearsResolvedRef = useRef(false);
  const selectedGeoid = selected?.geoid;
  // A shared selection is already valid URL context while its map feature loads.
  // Unrelated controls must not erase it before selection resolution completes.
  const shareableGeoid = selectedGeoid ?? pendingUrlGeoid ?? undefined;
  const geographyLabel = geographyLabels[geographyLevel];
  const isCmhc = isCmhcMetric(metric);
  const estimate = metric === "population_estimate";
  const isRental = isRentalMetric(metric);
  const activeYears = isRental && rentalYears.length ? rentalYears : availableYears;
  const populationYear = estimate ? estimateYear : LATEST_ESTIMATE;
  const isTransit = isTransitMetric(metric);
  const requestedMapYear = isCmhc ? selectedYear : undefined;
  const activeMapKey = mapDataCacheKey(geographyLevel, metric, requestedMapYear);
  const mapData = mapDataByKey[activeMapKey] ?? null;
  const hasCachedMapData = Boolean(mapData);
  const displayYear = estimate ? populationYear : isCmhc
    ? (selectedYear ?? pendingUrlYear ?? activeYears.at(-1))
    : 2021;
  const displayedYearOptions =
    isCmhc && pendingUrlYear !== null && !activeYears.includes(pendingUrlYear)
      ? [...activeYears, pendingUrlYear].sort((a, b) => a - b)
      : activeYears;

  const comparisonIds = useMemo(() => {
    if (pinnedCompareIds.length) return pinnedCompareIds;
    if (geographyLevel === "census_tract") {
      return shareableGeoid ? [shareableGeoid] : [];
    }
    if (!shareableGeoid) {
      return defaultCompareIds;
    }
    return [shareableGeoid, ...defaultCompareIds.filter((geoid) => geoid !== shareableGeoid)];
  }, [geographyLevel, shareableGeoid, pinnedCompareIds]);

  const mapRequestKey = `${activeMapKey}:${retryKey}`;
  const summaryRequestKey = `${geographyLevel}:${isCmhc ? selectedYear ?? "latest" : "census"}:${retryKey}`;
  // Clearing Toronto can produce a new array with the same default areas.
  // Preserve both completed and pending reads when the ordered IDs match.
  const comparisonList = comparisonIds.join(",");
  const comparisonRequestKey = `${geographyLevel}:${comparisonList}:${isCmhc ? selectedYear ?? "latest" : "census"}:${retryKey}`;
  const dataRequestKey = `${mapRequestKey}|${summaryRequestKey}|${comparisonRequestKey}`;
  // A later successful read (including a cached year alias) supersedes an
  // earlier failure when the user leaves this map and then comes back.
  const mapError = !hasCachedMapData && mapFailure?.key === mapRequestKey ? mapFailure.error : null;
  const mapLoading = !hasCachedMapData && !mapError;
  const summary = summaryState?.key === summaryRequestKey ? summaryState.data : null;
  const summaryError = !shareableGeoid && summaryState?.key === summaryRequestKey ? summaryState.error : null;
  const summaryLoading = !shareableGeoid && summaryState?.key !== summaryRequestKey;
  const rawComparison = comparisonState?.key === comparisonRequestKey ? comparisonState.data : null;
  const comparison = useMemo(() => projectComparison(rawComparison, localOnly, populationYear),
    [rawComparison, localOnly, populationYear]);
  const visibleMapData = useMemo(() => applyMetricToMapData(mapData, metric, localOnly, populationYear),
    [mapData, metric, localOnly, populationYear]);
  const comparisonError = comparisonState?.key === comparisonRequestKey ? comparisonState.error : null;
  const comparisonLoading = comparisonState?.key !== comparisonRequestKey;
  // Shared CMHC years are resolved by the map before comparison can start.
  // A failed map must present a retry here as well, not an endless spinner.
  const comparisonBlocked = Boolean(mapError && isCmhc && (pendingUrlYear !== null || requestedMapYear === undefined) && comparisonLoading);
  const dataLoading = mapLoading || summaryLoading || comparisonLoading;
  const error = summaryError ?? comparisonError ?? mapError;
  const copy = urlStateReady && usingDataCopy();
  const showCopyBanner = copy || (!urlStateReady && dataCopyEnabled);
  const loadingArea = Boolean(pendingUrlGeoid && !mapError);
  const slowConnection = !copy && slowConnectionKey === dataRequestKey && dataLoading && !error;
  const offerCopy = dataCopyEnabled && !copy && (Boolean(error) || (slowConnection && delayedRequest === dataRequestKey));
  const selectedFeature = selected
    ? visibleMapData?.features.find((feature) => feature.properties.geoid === selected.geoid)
    : undefined;
  // Search can resolve before the map. Show the selected July estimate even
  // during a slow or failed map request instead of the search API's latest.
  const selectedProfile = selectedFeature?.properties ?? (selected?.metrics
    ? { ...selected, metrics: selectEstimate(selected.metrics, populationYear) }
    : selected);
  const selectedCmhcMetrics: CmhcMetricValues | null =
    selectedFeature?.properties.cmhc_metrics ?? null;
  const selectedCmhcYear = selectedFeature?.properties.cmhc_year;
  const hasInventoryNote = (metric === "units_under_construction" || metric === "unabsorbed_units")
    && visibleMapData?.features.some(({ properties }) => inventoryNote(properties.cmhc_metrics, metric));

  const applyUrlState = useCallback(() => {
    const parsed = parseDashboardUrl(window.location.search);
    const forEstimate = parsed.metric === "population_estimate";
    const knownCmhcYears = forEstimate ? POPULATION_YEARS
      : isRentalMetric(parsed.metric) && rentalYearsRef.current.length ? rentalYearsRef.current : availableYearsRef.current;
    const hasResolvedCmhcYears = cmhcYearsResolvedRef.current || forEstimate;
    const yearIsAvailable =
      parsed.year !== undefined &&
      hasResolvedCmhcYears &&
      knownCmhcYears.includes(parsed.year);
    const canonicalYear = hasResolvedCmhcYears
      ? yearIsAvailable
        ? parsed.year
        : knownCmhcYears.at(-1)
      : parsed.year;

    setMetric(parsed.metric);
    setLocalOnly(Boolean(parsed.localOnly));
    setEstimateYear(forEstimate && parsed.year ? parsed.year : LATEST_ESTIMATE);
    setResaleView(parsed.resale ?? DEFAULT_RESALE_VIEW);
    setTrendView(parsed.trend ?? defaultTrend(parsed.level, TRREB_MODE === "archive"));
    setPinnedCompareIds(parsed.compareIds ?? []);
    setComparisonNotice("");
    setGeographyLevel(parsed.level);
    setSelectedYear(isCmhcMetric(parsed.metric) && hasResolvedCmhcYears ? canonicalYear : undefined);
    setPendingUrlYear(hasResolvedCmhcYears ? null : (parsed.year ?? null));
    setPendingUrlGeoid(parsed.geoid ?? null);
    setSelected(null);
    searchEditedRef.current = false;
    requestedEdge.current = null;
    setSearch("");
    setSearchResults([]);
    setSearchLoading(false);
    setSearchError(null);
    setHighlightedId(null);
    setSearchExpanded(false);
    // Reserve the profile from the first render. Respect an early collapse
    // even when the selected feature arrives several seconds later.
    setDetailsPanelOpen(Boolean(parsed.geoid));
    setContextAnnouncement(
      parsed.adjustedForTransit
        ? "Transit metrics are available by census tract, so this shared view was opened at the census tract level."
        : parsed.year !== undefined && hasResolvedCmhcYears && !yearIsAvailable
          ? `${isRentalMetric(parsed.metric) ? "October rental survey" : "Full-year construction"} data for ${parsed.year} is unavailable. Showing ${canonicalYear}, the latest available year.`
          : ""
    );
    setUrlStateReady(true);

    commitDashboardUrl(
      {
        level: parsed.level,
        metric: parsed.metric,
        year: canonicalYear,
        geoid: parsed.geoid
      },
      "replace"
    );
  }, []);

  useEffect(() => {
    if (window.location.hash === "#trends" && trendsRef.current && parseDashboardUrl(window.location.search).trend) {
      cancelTrendJump.current = alignTrendAnchor(trendsRef.current);
    }
    const initializationTimer = window.setTimeout(applyUrlState, 0);
    window.addEventListener("popstate", applyUrlState);
    return () => {
      cancelTrendJump.current?.();
      window.clearTimeout(initializationTimer);
      window.removeEventListener("popstate", applyUrlState);
    };
  }, [applyUrlState]);

  function currentShareableYear(): number | undefined {
    if (estimate) return populationYear;
    return (
      selectedYear ??
      pendingUrlYear ??
      (cmhcYearsResolvedRef.current ? activeYears.at(-1) : undefined)
    );
  }

  function updateDashboardUrl(
    overrides: Partial<{
      level: GeographyLevel;
      metric: MetricKey;
      year: number | undefined;
      localOnly: boolean;
      geoid: string | undefined;
      compareIds: string[];
      resale: ResaleViewState;
      trend: TrendView;
    }>,
    mode: UrlHistoryMode = "push"
  ) {
    commitDashboardUrl(
      {
        level: overrides.level ?? geographyLevel,
        metric: overrides.metric ?? metric,
        year: "year" in overrides ? overrides.year : currentShareableYear(),
        localOnly: overrides.localOnly ?? localOnly,
        geoid: "geoid" in overrides ? overrides.geoid : shareableGeoid,
        compareIds: overrides.compareIds ?? pinnedCompareIds,
        resale: overrides.resale,
        trend: overrides.trend
      },
      mode
    );
  }

  useEffect(() => {
    if (!urlStateReady || !dataLoading || copy) return;
    const timer = window.setTimeout(() => setSlowConnectionKey(dataRequestKey), 1_500);
    const delay = window.setTimeout(() => setDelayedRequest(dataRequestKey), 10_000);
    return () => {
      window.clearTimeout(timer);
      window.clearTimeout(delay);
    };
  }, [copy, dataLoading, dataRequestKey, urlStateReady]);

  function changeTrend(request: TrendView) {
    // Never pin the Census year while waiting for the CMHC catalog. With no
    // dated request the chart chooses the latest period for that measure.
    const requested = currentShareableYear()?.toString();
    const trend: TrendView = request.open && !trendView.open && isCmhcTrend(metric)
      ? { metric, frequency: "annual", open: true,
          period: requested && trendPeriods("cmhc", "annual", metric).includes(requested) ? requested : undefined }
      : request;
    setTrendView(trend);
    updateDashboardUrl({ trend });
  }

  function openWorkspace(trigger: HTMLButtonElement, panel: "views" | "reports") {
    // WebKit does not always give a clicked button focus. Remember the
    // opener before the dialog loads so Escape can return to it.
    trigger.focus({ preventScroll: true });
    setDialog(panel);
  }

  function showTrends() {
    if (!trendView.open) changeTrend({ ...trendView, open: true });
    if (trendsRef.current) {
      cancelTrendJump.current?.();
      trendsRef.current.focus({ preventScroll: true });
      cancelTrendJump.current = alignTrendAnchor(trendsRef.current);
    }
  }

  function resetUnsupportedTrend(level: GeographyLevel) {
    if (level === "census_tract" && TREND_METRICS[trendView.metric].source !== "cmhc") {
      setTrendView(defaultTrend(level, false));
    }
  }

  function handleGeographyLevelChange(level: GeographyLevel) {
    if (level === geographyLevel) {
      return;
    }
    if (isTransit && level !== "census_tract") {
      setContextAnnouncement(
        "Transit metrics are only available by census tract. Choose a non-transit metric before switching to municipalities."
      );
      return;
    }
    const nextMetric = estimate && level === "census_tract" ? "population" : metric;
    setMetric(nextMetric);
    setLocalOnly(false);
    setGeographyLevel(level);
    resetUnsupportedTrend(level);
    setPinnedCompareIds([]);
    setComparisonNotice("");
    setContextAnnouncement(`Showing ${geographyLabels[level].plural}. Selection and custom comparison cleared.`);
    setSelected(null);
    setPendingUrlGeoid(null);
    setSearch("");
    setSearchResults([]);
    setSearchLoading(false);
    setSearchError(null);
    setSearchExpanded(false);
    setDetailsPanelOpen(false);
    updateDashboardUrl({ level, metric: nextMetric, localOnly: false, geoid: undefined, compareIds: [] });
  }

  function handleMetricChange(nextMetric: MetricKey) {
    const requiresTracts = isTransitMetric(nextMetric);
    const nextLevel = requiresTracts ? "census_tract" : nextMetric === "population_estimate" ? "municipality" : geographyLevel;
    const changesGeography = nextLevel !== geographyLevel;

    setMetric(nextMetric);
    const options = isRentalMetric(nextMetric) && rentalYears.length ? rentalYears : availableYears;
    const keepYear = isCmhc && selectedYear !== undefined && options.includes(selectedYear)
      && (isRental === isRentalMetric(nextMetric) || selectedYear !== activeYears.at(-1));
    const nextYear = nextMetric === "population_estimate" ? estimateYear
      : !isCmhcMetric(nextMetric) || !cmhcYearsResolvedRef.current ? undefined
      : keepYear ? selectedYear : options.at(-1);
    // A shared year is unverified until the first map response. A second
    // CMHC metric chosen during that window should validate the same request.
    const pendingYear = isCmhcMetric(nextMetric) && !cmhcYearsResolvedRef.current ? pendingUrlYear : null;
    setSelectedYear(isCmhcMetric(nextMetric) ? nextYear : undefined);
    setPendingUrlYear(pendingYear);
    setContextAnnouncement("");
    if (changesGeography) {
      setLocalOnly(false);
      setGeographyLevel(nextLevel);
      resetUnsupportedTrend(nextLevel);
      setPinnedCompareIds([]);
      setComparisonNotice("");
      setSelected(null);
      setPendingUrlGeoid(null);
      setSearch("");
      setSearchResults([]);
      setSearchLoading(false);
      setSearchError(null);
      setSearchExpanded(false);
      setDetailsPanelOpen(false);
      setContextAnnouncement(
        nextLevel === "municipality" ? "Annual population estimates cover municipalities. The tract selection has been cleared." :
        selected
          ? "Transit data is available by census tract, so the view changed to census tracts and the previous selection was cleared."
          : "Transit data is available by census tract, so the view changed to census tracts."
      );
    }
    updateDashboardUrl({ metric: nextMetric, level: nextLevel, year: pendingYear ?? nextYear, localOnly: changesGeography ? false : localOnly, geoid: changesGeography ? undefined : shareableGeoid, compareIds: changesGeography ? [] : pinnedCompareIds });
  }

  function retryRequests() {
    setRetryKey((current) => current + 1);
  }

  useEffect(() => {
    if (!urlStateReady || hasCachedMapData) {
      return;
    }
    const controller = new AbortController();

    getMapData(metric, geographyLevel, controller.signal, requestedMapYear)
      .then((mapPayload) => {
        if (controller.signal.aborted) return;
        // Vercel and the API can switch releases at different times. The
        // previous catalog would otherwise silently rewrite a 2026 link to
        // 2025 and label older allocations as direct observations. Switch
        // the entire page to one dated snapshot, never individual fields.
        const metadata = mapPayload.metadata;
        if (dataCopyEnabled && !usingDataCopy() && metadata.metric_catalog?.housing_starts_total &&
            !metadata.metric_catalog.population_estimate && !metadata.rental_years && !metadata.population_years) {
          window.location.replace(dataCopyUrl(window.location.href, true));
          return;
        }
        const catalogYears = [
          ...new Set((mapPayload.metadata.available_years ?? []).filter(isPlausibleDataYear))
        ].sort((a, b) => a - b);
        const knownYears = cmhcYearsResolvedRef.current ? availableYearsRef.current : [];
        const fullYears = catalogYears.length ? catalogYears : knownYears;
        const surveys = [...new Set((mapPayload.metadata.rental_years ?? []).filter(isPlausibleDataYear))].sort((a, b) => a - b);
        const reviewedRentals = surveys.length ? surveys : fullYears;
        const years = isRentalMetric(metric) ? reviewedRentals : fullYears;
        const payloadCmhcYear = firstPlausibleDataYear(
          mapPayload.metadata.cmhc_year,
          isCmhc ? mapPayload.metadata.year : undefined
        );
        let resolvedUrlYear: number | undefined;

        if (years.length) {
          const latestYear = years.at(-1);
          const requestedYearIsAvailable =
            pendingUrlYear !== null && years.includes(pendingUrlYear);
          const selectedYearIsAvailable =
            selectedYear !== undefined && years.includes(selectedYear);

          resolvedUrlYear =
            pendingUrlYear !== null
              ? requestedYearIsAvailable
                ? pendingUrlYear
                : latestYear
              : selectedYearIsAvailable
                ? selectedYear
                : latestYear;

          availableYearsRef.current = fullYears;
          rentalYearsRef.current = reviewedRentals;
          cmhcYearsResolvedRef.current = true;
          setAvailableYears(fullYears);
          setRentalYears(reviewedRentals);

          if (isCmhc && resolvedUrlYear !== undefined) {
            setSelectedYear(resolvedUrlYear);
          }

          if (pendingUrlYear !== null) {
            setPendingUrlYear(null);
            if (!requestedYearIsAvailable && latestYear !== undefined) {
              setContextAnnouncement(
                `${isRentalMetric(metric) ? "October rental survey" : "Full-year construction"} data for ${pendingUrlYear} is unavailable. Showing ${latestYear}, the latest available year.`
              );
            }
          }
        } else if (isCmhc) {
          const fallbackYear = firstPlausibleDataYear(payloadCmhcYear, selectedYear);
          resolvedUrlYear = fallbackYear;

          if (fallbackYear !== undefined) {
            availableYearsRef.current = [fallbackYear];
            cmhcYearsResolvedRef.current = true;
            setAvailableYears([fallbackYear]);
            setSelectedYear(fallbackYear);
          }

          if (pendingUrlYear !== null) {
            setPendingUrlYear(null);
            setContextAnnouncement(
              fallbackYear === undefined
                ? `CMHC year options could not be loaded, so ${pendingUrlYear} could not be verified. Showing the data service's default year.`
                : fallbackYear === pendingUrlYear
                  ? `CMHC year options could not be loaded. Showing ${fallbackYear}, the year reported by the data service.`
                  : `CMHC year options could not be loaded, so ${pendingUrlYear} could not be verified. Showing ${fallbackYear}, the year reported by the data service.`
            );
          }
        }

        if (isCmhc) {
          const currentUrlState = parseDashboardUrl(window.location.search);
          commitDashboardUrl(
            {
              level: currentUrlState.level,
              metric: currentUrlState.metric,
              year: resolvedUrlYear,
              geoid: currentUrlState.geoid
            },
            "replace"
          );
        }

        setMapDataByKey((current) => {
          let next = current[activeMapKey]
            ? current
            : {
                ...current,
                [activeMapKey]: mapPayload
              };
          // Census payloads also contain the latest CMHC observations and
          // per-metric provenance. Only alias a verified, explicitly dated key.
          if (resolvedUrlYear !== undefined && payloadCmhcYear === resolvedUrlYear &&
              (isCmhc || hasCmhcMapData(mapPayload, resolvedUrlYear))) {
            const resolvedMapKey = mapDataCacheKey(
              geographyLevel,
              "average_rent_total",
              resolvedUrlYear
            );
            if (!next[resolvedMapKey]) {
              next = { ...next, [resolvedMapKey]: mapPayload };
            }
          }
          return next;
        });
      })
      .catch((requestError: Error) => {
        if (controller.signal.aborted) return;
        if (dataCopyEnabled && !usingDataCopy() && metric === "population_estimate" &&
            requestError.message === "Unsupported metric: population_estimate") {
          window.location.replace(dataCopyUrl(window.location.href, true));
          return;
        }
        setMapFailure({ key: mapRequestKey, error: requestError.message });
      });

    return () => controller.abort();
  }, [activeMapKey, geographyLevel, hasCachedMapData, isCmhc, mapRequestKey, metric, pendingUrlYear, requestedMapYear, selectedYear, urlStateReady]);

  useEffect(() => {
    // Only the regional overview displays the summary. Selected areas already
    // have their complete profile in the map or search response.
    if (!urlStateReady || shareableGeoid || (isCmhc && (pendingUrlYear !== null || selectedYear === undefined))) {
      return;
    }
    const controller = new AbortController();

    getSummary(undefined, geographyLevel, controller.signal, isCmhc ? selectedYear : undefined)
      .then((summaryPayload) => {
        if (!controller.signal.aborted) {
          setSummaryState({ key: summaryRequestKey, data: summaryPayload, error: null });
        }
      })
      .catch((requestError: Error) => {
        if (controller.signal.aborted) {
          return;
        }
        setSummaryState({ key: summaryRequestKey, data: null, error: requestError.message });
      });

    return () => controller.abort();
  }, [geographyLevel, isCmhc, pendingUrlYear, shareableGeoid, selectedYear, summaryRequestKey, urlStateReady]);

  useEffect(() => {
    if (!urlStateReady || (isCmhc && (pendingUrlYear !== null || requestedMapYear === undefined))) {
      return;
    }
    const controller = new AbortController();

    const requestedIds = comparisonList ? comparisonList.split(",") : [];
    getComparison(requestedIds, geographyLevel, controller.signal, requestedMapYear)
      .then((comparisonPayload) => {
        if (controller.signal.aborted) return;
        // Only repair shared IDs after a successful response for those same
        // pins. A transient API error must never erase a user's comparison.
        const valid = requestedIds.filter(id => comparisonPayload.items.some(item => item.geoid === id));
        if (valid.length !== requestedIds.length) {
          const current = parseDashboardUrl(window.location.search);
          if (current.level === geographyLevel && current.compareIds?.join(",") === comparisonList) {
            setPinnedCompareIds(valid);
            commitDashboardUrl({ ...current, compareIds: valid }, "replace");
            setComparisonNotice(valid.length
              ? "Unavailable areas were removed from the shared comparison."
              : "No shared areas were found. Default comparison restored.");
            return;
          }
        }
        setComparisonState({ key: comparisonRequestKey, data: comparisonPayload, error: null });
      })
      .catch((requestError: Error) => {
        if (controller.signal.aborted) {
          return;
        }
        setComparisonState({ key: comparisonRequestKey, data: null, error: requestError.message });
      });

    return () => controller.abort();
  }, [comparisonList, comparisonRequestKey, geographyLevel, isCmhc, pendingUrlYear, requestedMapYear, urlStateReady]);


  // WebKit can hit-test against the old scroll position for one frame when
  // an earlier panel grows. Let readers finish interacting with the charts.
  // Restore the full profile before it comes back into view or gets focus.
  useEffect(() => {
    const panel = profileRef.current;
    if (!keepProfileSpace || !panel) return;
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting || entry.boundingClientRect.top >= 0) setReservedProfile(null);
    }, { rootMargin: `${profileRevealMargin}px 0px 0px` });
    observer.observe(panel);
    return () => observer.disconnect();
  }, [keepProfileSpace]);

  useEffect(() => {
    if (!urlStateReady || !pendingUrlGeoid || !visibleMapData) {
      return;
    }

    const resolutionTimer = window.setTimeout(() => {
      const matchingFeature = visibleMapData.features.find(
        (feature) => feature.properties.geoid === pendingUrlGeoid
      );
      if (matchingFeature) {
        const area = geographyFromFeature(matchingFeature.properties);
        const profile = profileRef.current?.getBoundingClientRect();
        const aboveReader = profile && profile.height > 0 && profile.bottom < -profileRevealMargin
          && window.matchMedia("(width < 80rem)").matches && "IntersectionObserver" in window;
        setReservedProfile(aboveReader ? area : null);
        setSelected(area);
        if (!searchEditedRef.current) setSearch(matchingFeature.properties.name);
        setPendingUrlGeoid(null);
        setContextAnnouncement((current) =>
          joinAnnouncements(
            current,
            `Loaded the shared view for ${matchingFeature.properties.name}.`
          )
        );
        return;
      }

      setPendingUrlGeoid(null);
      setDetailsPanelOpen(false);
      setContextAnnouncement((current) =>
        joinAnnouncements(
          current,
          `The geography ${pendingUrlGeoid} is not available in this view. Showing the regional overview.`
        )
      );
      const currentUrlState = parseDashboardUrl(window.location.search);
      commitDashboardUrl(
        {
          level: currentUrlState.level,
          metric: currentUrlState.metric,
          year: currentUrlState.year,
          geoid: undefined
        },
        "replace"
      );
    }, 0);

    return () => window.clearTimeout(resolutionTimer);
  }, [pendingUrlGeoid, urlStateReady, visibleMapData]);

  const activeQuery = searchExpanded && !searchError && search.trim() && search !== selected?.name ? search : "";
  useEffect(() => {
    if (!activeQuery) {
      return;
    }
    const controller = new AbortController();
    const requestId = searchRequestRef.current + 1;
    searchRequestRef.current = requestId;
    const timer = window.setTimeout(() => {
      searchGeographies(activeQuery, geographyLevel, controller.signal)
        .then((payload) => {
          if (controller.signal.aborted || searchRequestRef.current !== requestId) {
            return;
          }
          setSearchResults(payload.items);
          // Retain the same area when a refresh reorders the suggestions.
          const options = payload.items.slice(0, 8);
          const edge = requestedEdge.current;
          requestedEdge.current = null;
          setHighlightedId(current => edge
            ? options.at(edge === "first" ? 0 : -1)?.geoid ?? null
            : options.some(option => option.geoid === current) ? current : null);
          setSearchLoading(false);
          setSearchError(null);
        })
        .catch((err: unknown) => {
          if (
            controller.signal.aborted ||
            searchRequestRef.current !== requestId ||
            (err instanceof DOMException && err.name === "AbortError")
          ) {
            return;
          }
          setSearchResults([]);
          setSearchLoading(false);
          setSearchError("Search is temporarily unavailable. Check the API connection and try again.");
        });
    }, 180);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
      if (searchRequestRef.current === requestId) {
        searchRequestRef.current += 1;
      }
    };
  }, [activeQuery, geographyLevel]);

  useEffect(() => {
    function dismissSearchOnOutsidePointer(event: PointerEvent) {
      if (
        searchContainerRef.current &&
        event.target instanceof Node &&
        !searchContainerRef.current.contains(event.target)
      ) {
        setSearchExpanded(false);
        requestedEdge.current = null;
        setHighlightedId(null);
      }
    }

    document.addEventListener("pointerdown", dismissSearchOnOutsidePointer);
    return () => document.removeEventListener("pointerdown", dismissSearchOnOutsidePointer);
  }, []);

  function handleFeatureSelect(feature: MapFeature["properties"]) {
    requestedEdge.current = null;
    setHighlightedId(null);
    setContextAnnouncement(`Selected ${feature.name}.`);
    setSelected(geographyFromFeature(feature));
    setPendingUrlGeoid(null);
    setSearch(feature.name);
    setSearchResults([]);
    setSearchExpanded(false);
    setDetailsPanelOpen(true);
    updateDashboardUrl({ geoid: feature.geoid });
  }

  function selectSearchResult(geography: Geography) {
    setContextAnnouncement(`Selected ${geography.name}.`);
    setSelected(geography);
    setPendingUrlGeoid(null);
    setSearch(geography.name);
    setSearchResults([]);
    setHighlightedId(null);
    setSearchExpanded(false);
    setDetailsPanelOpen(true);
    updateDashboardUrl({ geoid: geography.geoid });
    searchInputRef.current?.focus({ preventScroll: true });
  }

  const visibleResults = searchResults.slice(0, 8);
  const searchHighlight = visibleResults.findIndex(result => result.geoid === highlightedId);
  const hasSearchResults =
    visibleResults.length > 0 &&
    Boolean(search.trim()) &&
    search !== selected?.name;
  const searchOpen = searchExpanded && hasSearchResults;
  const highlightedSearchGeoid =
    searchOpen && searchHighlight >= 0
      ? visibleResults[searchHighlight]?.geoid
      : undefined;

  useEffect(() => {
    if (!highlightedSearchGeoid) {
      return;
    }
    document
      .getElementById(`search-option-${highlightedSearchGeoid}`)
      ?.scrollIntoView({ block: "nearest" });
  }, [highlightedSearchGeoid]);

  function handleSearchKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Escape" && searchExpanded) {
      event.preventDefault();
      setSearchExpanded(false);
      requestedEdge.current = null;
      setHighlightedId(null);
      return;
    }
    if (!hasSearchResults) {
      if ((event.key === "ArrowUp" || event.key === "ArrowDown") &&
          search.trim() && search !== selected?.name && (searchLoading || searchError)) {
        event.preventDefault();
        requestedEdge.current = event.key === "ArrowUp" ? "last" : "first";
        setSearchError(null);
        setSearchLoading(true);
        setSearchExpanded(true);
      }
      return;
    }
    switch (event.key) {
      case "ArrowDown":
        event.preventDefault();
        setSearchExpanded(true);
        setHighlightedId(visibleResults[(searchHighlight + 1) % visibleResults.length].geoid);
        break;
      case "ArrowUp":
        event.preventDefault();
        setSearchExpanded(true);
        setHighlightedId(visibleResults[searchHighlight > 0 ? searchHighlight - 1 : visibleResults.length - 1].geoid);
        break;
      case "Enter":
        if (!searchOpen) return;
        event.preventDefault();
        if (searchHighlight >= 0 && searchHighlight < visibleResults.length) {
          selectSearchResult(visibleResults[searchHighlight]);
        }
        break;
    }
  }

  // A late banner above a shared chart can interrupt an in-progress scroll.
  // Keep a pending map or comparison in its existing, fixed-height slot.
  const waitingNotice = slowConnection && !summaryLoading ? (
    <div className="grid justify-items-center gap-3 text-center text-sm text-civic-ink" data-testid={offerCopy ? "data-copy" : undefined}>
      <p role="status" data-testid="data-service-status">
        Still loading the {mapLoading ? "map" : "comparison"}…
        <span className="mt-1 block text-xs text-civic-muted">Results will appear automatically.</span>
      </p>
      {offerCopy && <DataModeButton copy={false} />}
    </div>
  ) : null;

  return (
    <main
      data-testid="dashboard-root"
      data-selected-year={estimate ? populationYear : selectedYear ?? ""}
      data-pending-year={pendingUrlYear ?? ""}
      data-url-state-ready={urlStateReady ? "true" : "false"}
      className="min-h-screen bg-civic-surface"
    >
      <header className="border-b border-civic-line bg-civic-panel">
        <div className="@container/controls mx-auto flex max-w-[1600px] flex-col gap-4 px-4 py-4 lg:px-6">
          <div className="grid grid-cols-1 gap-y-1 sm:grid-cols-[auto_1fr] sm:items-center">
            <div className="flex items-center gap-2">
              <BrandMark className="h-7 w-7 shrink-0" />
              <span className="text-sm font-bold tracking-tight text-civic-ink">CivicScope</span>
              <Link href="/methodology" className="ml-auto min-w-20 text-right text-xs font-medium text-civic-teal underline underline-offset-2 sm:hidden">Methodology</Link>
            </div>
            <nav aria-label="Dashboard tools" className="order-last -mb-2 flex flex-wrap items-center justify-between gap-x-1 sm:order-none sm:-my-2 sm:justify-end">
              <span className="hidden sm:block"><Link href="/methodology" className={`${navAction} sm:min-w-28`}>Methodology</Link></span>
              <button type="button" onClick={showTrends} aria-controls="trends" disabled={!urlStateReady} className={twoWordAction}>
                <ChartLine aria-hidden="true" className="size-4" />View trends
              </button>
              <button type="button" aria-haspopup="dialog" disabled={!urlStateReady} className={twoWordAction} onClick={event => openWorkspace(event.currentTarget, "views")}>
                <Bookmark className="size-4" aria-hidden="true" />Saved views
              </button>
              <button type="button" aria-haspopup="dialog" disabled={!urlStateReady} className={`${navAction} min-w-18 sm:min-w-26`} onClick={event => openWorkspace(event.currentTarget, "reports")}>
                <FileText className="size-4" aria-hidden="true" />Reports
              </button>
            </nav>
            {/* Allow for wider fallback fonts until Public Sans is ready. */}
            <h1 className="col-span-full text-xl font-semibold leading-tight text-civic-ink lg:text-2xl lg:leading-8">
              Greater Toronto Housing{" "}
              <span className="block @[34rem]/controls:inline">Affordability Explorer</span>
            </h1>
            <p className="col-span-full text-xs text-civic-muted lg:text-sm">
              Explore housing costs, construction and transit{" "}
              <span className="block @[36rem]/controls:inline">in 25 municipalities and 1,338 census tracts.</span>
            </p>
          </div>
          {/* Firefox restores dynamic disabled states on reload unless autocomplete is off.
              Let the validated URL state, not native form restoration, own these controls. */}
          <form autoComplete="off" aria-label="Dashboard controls" onSubmit={event => event.preventDefault()} data-testid="dashboard-toolbar" className="grid grid-cols-[minmax(0,1fr)_2.75rem] items-end gap-3 @[38rem]/controls:grid-cols-[repeat(2,minmax(0,1fr))_2.75rem] @[76rem]/controls:grid-cols-[minmax(0,1fr)_17.5rem_minmax(0,1fr)_7.5rem_2.75rem]">
            <div className="col-span-2 min-w-0 @[38rem]/controls:col-span-1">
              <div className="mb-1 flex items-center justify-between gap-2 text-xs font-medium">
                <label htmlFor="geography-search" className="text-civic-muted">Find an area</label>
                {selected && (
                  <button type="button" aria-controls="selected-geography-details"
                    className="-my-1 min-h-6 rounded-xs text-civic-teal underline underline-offset-2 focus-visible:outline-2 xl:hidden"
                    onClick={() => {
                      setDetailsPanelOpen(true);
                      setReservedProfile(null);
                      requestAnimationFrame(() => {
                        profileRef.current?.focus({ preventScroll: true });
                        profileRef.current?.scrollIntoView({ block: "start" });
                      });
                    }}>
                    View details
                  </button>
                )}
              </div>
            <div
              ref={searchContainerRef}
              className="relative w-full"
              onBlurCapture={() => {
                // Wait for keyboard focus to settle before checking whether
                // it left the search input and results.
                window.requestAnimationFrame(() => {
                  const container = searchContainerRef.current;
                  if (container && !container.contains(document.activeElement)) {
                    setSearchExpanded(false);
                    requestedEdge.current = null;
                    setHighlightedId(null);
                  }
                });
              }}
            >
              <Search
                className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-civic-muted"
                aria-hidden="true"
              />
              <input
                id="geography-search"
                ref={searchInputRef}
                value={search}
                onChange={(event) => {
                  const next = event.target.value;
                  setSearch(next);
                  searchEditedRef.current = true;
                  requestedEdge.current = null;
                  setHighlightedId(null);
                  setSearchError(null);
                  if (next.trim()) {
                    setSearchResults([]);
                    setSearchLoading(true);
                    setSearchExpanded(true);
                  } else {
                    setSearchResults([]);
                    setSearchLoading(false);
                    setSearchExpanded(false);
                  }
                }}
                onFocus={() => {
                  if (search.trim() && search !== selected?.name) {
                    if (!searchResults.length) {
                      setSearchError(null);
                      setSearchLoading(true);
                    }
                    setSearchExpanded(true);
                  }
                }}
                onKeyDown={handleSearchKeyDown}
                disabled={!urlStateReady}
                placeholder={geographyLabel.search}
                data-testid="geography-search"
                role="combobox"
                aria-label="Find an area — Search geographies"
                aria-expanded={searchOpen}
                aria-controls="geography-search-results"
                aria-autocomplete="list"
                aria-activedescendant={
                  searchOpen && searchHighlight >= 0
                    ? `search-option-${visibleResults[searchHighlight]?.geoid}`
                    : undefined
                }
                className="h-11 w-full rounded-md border border-civic-line bg-civic-panel pl-9 pr-3 text-sm text-civic-ink outline-hidden ring-civic-teal focus:ring-2 disabled:cursor-wait disabled:text-civic-muted disabled:opacity-60"
              />
              {searchOpen && (
                <div id="geography-search-results" role="listbox" className="absolute right-0 z-20 mt-2 max-h-72 w-full overflow-auto rounded-md border border-civic-line bg-civic-panel shadow-panel">
                  {visibleResults.map((geography, index) => (
                    <button
                      key={geography.geoid}
                      id={`search-option-${geography.geoid}`}
                      type="button"
                      role="option"
                      aria-selected={index === searchHighlight}
                      onMouseDown={(event) => {
                        // Safari does not focus buttons on mouse press. Keep
                        // input focus so blur cannot remove the pending click
                        // target. Select on click, so dragging stays cancellable.
                        if (event.button === 0) event.preventDefault();
                      }}
                      onClick={() => selectSearchResult(geography)}
                      onMouseEnter={() => setHighlightedId(geography.geoid)}
                      className={`flex w-full flex-col gap-0.5 px-3 py-2 text-left text-sm transition focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-civic-teal ${
                        index === searchHighlight
                          ? "bg-civic-teal/10 dark:bg-civic-teal/20"
                          : "hover:bg-civic-subtle"
                      }`}
                    >
                      <span className="font-medium text-civic-ink">{geography.name}</span>
                      <span className="text-xs text-civic-muted">{geography.geoid}</span>
                    </button>
                  ))}
                </div>
              )}
              {searchExpanded &&
                !searchError &&
                searchResults.length === 0 &&
                search.trim() &&
                search !== selected?.name && (
                <div
                  data-testid="search-empty"
                  role="status"
                  className="pointer-events-none absolute right-0 z-20 mt-2 w-full rounded-md border border-civic-line bg-civic-panel px-3 py-2 text-sm text-civic-muted shadow-panel [overflow-wrap:anywhere]"
                >
                  {searchLoading
                    ? "Searching…"
                    : `No ${geographyLabel.plural} match "${search.trim()}".`}
                </div>
                )}
              {searchExpanded && searchError && search.trim() && (
                <div
                  data-testid="search-error"
                  role="alert"
                  className="absolute right-0 z-20 mt-2 w-full rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-900 shadow-panel dark:border-red-800 dark:bg-red-950 dark:text-red-300"
                >
                  {searchError}
                </div>
              )}
              <div className="sr-only" aria-live="polite" aria-atomic="true">
                {searchOpen
                  ? `${visibleResults.length} result${visibleResults.length === 1 ? "" : "s"} available. Use arrow keys to navigate.`
                  : ""}
              </div>
            </div>
            </div>
            <div className="col-span-2 min-w-0 @[38rem]/controls:col-span-1">
              <span className="mb-1 block text-xs font-medium text-civic-muted">Geography level</span>
            <GeographyLevelSelector
              value={geographyLevel}
              onChange={handleGeographyLevelChange}
              disabled={!urlStateReady}
              municipalityDisabled={isTransit}
            />
            </div>
            <div className="col-span-2 min-w-0 @[38rem]/controls:col-span-1 @[38rem]/controls:row-start-2 @[76rem]/controls:row-start-auto">
              <span className="mb-1 block text-xs font-medium text-civic-muted">Map metric</span>
            <MetricSelector
              value={metric}
              onChange={handleMetricChange}
              disabled={!urlStateReady}
            />
            </div>
            <div className="flex min-w-0 flex-col gap-1 @[38rem]/controls:col-start-2 @[38rem]/controls:row-start-2 @[76rem]/controls:col-start-auto @[76rem]/controls:row-start-auto">
              <span className="text-xs font-medium text-civic-muted">
                {isTransit ? "Transit period" : estimate ? "Estimate year" : isRental ? "Survey year" : isCmhc ? "CMHC year" : "Census year"}
              </span>
              {isTransit ? (
                <div className="flex h-11 items-center rounded-md border border-civic-line bg-civic-subtle px-3 text-sm text-civic-muted">GTFS snapshot</div>
              ) : (
              <YearSelector
                value={displayYear}
                availableYears={estimate ? POPULATION_YEARS : isCmhc ? displayedYearOptions : [2021]}
                disabled={!urlStateReady || (!estimate && !isCmhc) || pendingUrlYear !== null}
                label={estimate ? "Population estimate year" : isCmhc ? "CMHC data year" : "Census data year"}
                onChange={(year) => {
                  setPendingUrlYear(null);
                  if (estimate) setEstimateYear(year);
                  else setSelectedYear(year);
                  updateDashboardUrl({ year });
                }}
              />
              )}
            </div>
            <div className="@[38rem]/controls:col-start-3 @[38rem]/controls:row-start-2 @[76rem]/controls:col-start-auto @[76rem]/controls:row-start-auto"><ThemeToggle /></div>
          </form>
        </div>
      </header>

      {dialog === "views" && <SavedViews onDismiss={() => setDialog(null)} />}
      {dialog === "reports" && (
        <Reports key={dataRequestKey} onDismiss={() => setDialog(null)}
          map={pendingUrlYear === null ? visibleMapData : null}
          selectedId={shareableGeoid} comparison={comparison}
          mapError={Boolean(mapError)} comparisonError={Boolean(comparisonError)}
          trend={trendView} resale={resaleView} />
      )}

      <div className="sr-only" role="status" aria-live="polite" aria-atomic="true">
        {contextAnnouncement}
      </div>

      {(showCopyBanner || error || (offerCopy && summaryLoading)) && (
        <div className="dashboard-copy mx-auto mt-4 max-w-[1600px] px-4 lg:px-6" inert={!urlStateReady}
          data-testid={copy || offerCopy ? "data-copy" : undefined}>
          <div
            data-testid={error ? "api-error" : showCopyBanner ? undefined : "data-service-status"}
            className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-civic-line bg-civic-panel px-4 py-3 text-sm text-civic-ink shadow-panel"
          >
            <div className="min-w-0" role={error ? "alert" : "status"}>
              {error ? (
                <>
                  <p className="flex items-center gap-2 font-semibold">
                    <AlertCircle className="size-4 shrink-0 text-amber-700 dark:text-amber-300" aria-hidden="true" />
                    {copy ? "Data copy unavailable" : "Data could not be loaded"}
                  </p>
                  <p className="mt-1 text-xs text-civic-muted [overflow-wrap:anywhere]">{error}</p>
                </>
              ) : showCopyBanner ? (
                <p>Viewing the <strong>{dataCopyDate} data copy</strong>. Live update checks are off.</p>
              ) : (
                <>
                  <p className="font-semibold">Still connecting to the CivicScope data service…</p>
                  <p className="mt-1 text-xs text-civic-muted">The first visit can take longer while the service starts. Data will appear automatically.</p>
                </>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {error && <button type="button" onClick={retryRequests} className={secondaryAction}>Retry</button>}
              {(showCopyBanner || offerCopy) && <DataModeButton copy={showCopyBanner} />}
            </div>
          </div>
        </div>
      )}

      <div className="mx-auto grid max-w-[1600px] gap-4 px-4 py-4 [--workspace-panel-height:clamp(608px,72dvh,760px)] xl:grid-cols-[minmax(0,1.45fr)_430px] xl:grid-rows-[max-content_1fr] lg:px-6">
        {!shareableGeoid && <div className="dashboard-overview order-1 xl:col-start-2 xl:row-start-1">
          <SummaryCards
            summary={summary}
            geographyLevel={geographyLevel}
            loading={summaryLoading && !summary}
            slowConnection={slowConnection && !offerCopy}
          />
        </div>}

        <section
          data-testid="map-panel"
          className="order-2 flex min-h-[400px] flex-col overflow-hidden rounded-lg border border-civic-line bg-civic-panel shadow-panel xl:col-start-1 xl:row-span-2 xl:row-start-1 xl:h-[var(--workspace-panel-height)] xl:self-start"
        >
          <div className="flex flex-col gap-2 border-b border-civic-line px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h2 className="text-sm font-semibold text-civic-ink">GTA housing data map</h2>
              <p className="text-xs text-civic-muted">
                {getMetricLabel(metric)} by {geographyLabel.singular}
              </p>
            </div>
            <div className="flex items-center justify-between gap-2 max-[400px]:min-h-[2.625rem] sm:justify-end">
              {visibleMapData && (
                <DataQualityBadge
                  geographyLevel={geographyLevel}
                  dataQualityLabel={visibleMapData.metadata.data_quality?.label}
                  metricStatus={visibleMapData.metadata.data_quality?.metric_status}
                />
              )}
              <div className="ml-auto rounded-md border border-civic-line px-2 py-1 text-xs text-civic-muted">
                {isCmhc
                  ? `CMHC ${isRental ? "Oct " : metric === "units_under_construction" || metric === "unabsorbed_units" ? "Dec " : ""}${visibleMapData?.metadata.cmhc_year ?? displayYear ?? "—"}`
                  : estimate ? `July ${populationYear}` : isTransit
                    ? "Transit snapshot"
                    : `Census ${visibleMapData?.metadata.year ?? 2021}`}
              </div>
            </div>
          </div>
          <div className="relative min-h-[360px] flex-1 xl:min-h-0">
            <CivicMap
              key={geographyLevel}
              data={visibleMapData}
              loading={mapLoading}
              metric={metric}
              geographyLevel={geographyLevel}
              selectedGeoid={selectedGeoid}
              onSelect={handleFeatureSelect}
              error={mapError}
              onRetry={retryRequests}
            />
            {mapLoading && waitingNotice && (
              <div className="absolute inset-0 z-10 grid place-items-center bg-civic-panel p-3">{waitingNotice}</div>
            )}
          </div>
          {hasInventoryNote && (
            <p role="note" className="border-t border-civic-line px-4 py-2 text-xs text-amber-800 dark:text-amber-300">
              In some municipalities, CMHC’s tract counts differ from the published total. Select an area for details.
            </p>
          )}
          {/* Keep the map and its controls above longer source notes. */}
          {isTransit && !mapError && (
            <div className="px-4 pb-3">
              <TransitCoverageNotice loading={!visibleMapData && mapLoading} snapshot={visibleMapData?.metadata.transit_snapshot} />
            </div>
          )}
          {geographyLevel === "census_tract" && !mapError && (
            <TractScope data={visibleMapData} checked={localOnly} onChange={active => {
              setLocalOnly(active);
              updateDashboardUrl({ localOnly: active });
              setContextAnnouncement(active
                ? "Showing only direct tract observations for CMHC measures, including trends and downloads."
                : "Wider-area figures and allocations restored.");
            }} />
          )}
        </section>

        <button
          type="button"
          data-testid="details-toggle"
          disabled={!urlStateReady}
          onClick={() => setDetailsPanelOpen(!detailsPanelOpen)}
          className="order-3 flex min-h-11 items-center justify-center gap-2 rounded-lg border border-civic-line bg-civic-panel px-4 py-3 text-sm font-medium text-civic-ink shadow-panel transition hover:bg-civic-subtle focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-civic-teal focus-visible:ring-offset-2 xl:hidden"
          aria-expanded={detailsPanelOpen}
          aria-controls="selected-geography-details"
        >
          <ChevronDown
            className={`h-4 w-4 transition-transform ${detailsPanelOpen ? "rotate-180" : ""}`}
            aria-hidden="true"
          />
          {detailsPanelOpen ? "Hide" : "Show"}{" "}
          {selected && !detailsPanelOpen ? `details for ${selected.name}` : selected || loadingArea ? "area details" : "map guidance"}
        </button>

        <aside
          ref={profileRef}
          tabIndex={-1}
          data-reserve-space={keepProfileSpace || undefined}
          onFocusCapture={(event) => {
            if (!keepProfileSpace) return;
            setReservedProfile(null);
            // WebKit may attempt to scroll before the profile regains its
            // full height. Only follow focus if it is still on this control.
            const control = event.target;
            requestAnimationFrame(() => {
              if (document.activeElement === control) control.scrollIntoView({ block: "nearest" });
            });
          }}
          id="selected-geography-details"
          aria-label={selected ? `Details for ${selected.name}` : loadingArea ? "Selected area" : "Map guidance"}
          className={`${detailsPanelOpen ? "block" : "hidden xl:block"} order-3 min-w-0 xl:col-start-2 ${selected || loadingArea ? "min-h-[26rem] xl:row-span-2 xl:row-start-1 xl:h-[var(--workspace-panel-height)] xl:min-h-0" : "xl:row-start-2"}`}
        >
          {!urlStateReady || loadingArea ? <AreaLoading /> : (
            <DetailPanel
              onFindArea={() => searchInputRef.current?.focus()}
              resaleView={resaleView}
              onResaleViewChange={(view) => {
                setResaleView(view);
                updateDashboardUrl({ resale: view });
              }}
              geography={selectedProfile}
              metric={metric}
              geographyLevel={geographyLevel}
              cmhcMetrics={selectedCmhcMetrics}
              cmhcLoading={mapLoading}
              cmhcError={Boolean(mapError)}
              onRetryCmhc={retryRequests}
              cmhcYear={selectedCmhcYear ?? (isCmhc ? displayYear : undefined)}
              transitSnapshot={visibleMapData?.metadata.transit_snapshot}
              onClear={() => {
                setSelected(null);
                setContextAnnouncement("Selection cleared. Showing the regional overview.");
                setPendingUrlGeoid(null);
                setSearch("");
                setSearchResults([]);
                setSearchExpanded(false);
                setDetailsPanelOpen(false);
                updateDashboardUrl({ geoid: undefined });
              }}
            />
          )}
        </aside>

        <section className="order-4 rounded-lg border border-civic-line bg-civic-panel shadow-panel xl:col-span-2 xl:row-start-3">
          {comparisonNotice && <p role="status" className="px-4 pt-4 text-sm text-civic-muted">{comparisonNotice}</p>}
          <ComparisonPanel
            comparison={comparison}
            metric={metric}
            geographyLevel={geographyLevel}
            loading={comparisonLoading && !comparison}
            pendingRowCount={comparisonIds.length || 6}
            loadingNotice={mapLoading ? null : waitingNotice}
            displayYear={isCmhc || estimate ? displayYear : undefined}
            isUserSelection={pinnedCompareIds.length > 0}
            pendingGeoid={pendingUrlGeoid}
            selectedGeography={selected}
            pinnedIds={pinnedCompareIds}
            onPinnedIdsChange={(ids) => {
              setPinnedCompareIds(ids);
              setComparisonNotice("");
              updateDashboardUrl({ compareIds: ids });
              setContextAnnouncement(ids.length ? `${ids.length} areas in your comparison.` : "Default comparison restored.");
            }}
            transitSnapshot={visibleMapData?.metadata.transit_snapshot}
          />
        </section>
        <div id="trends" ref={trendsRef} tabIndex={-1} role="region" aria-label="Historical trends"
          className="order-5 min-w-0 scroll-mt-4 rounded-lg border border-civic-line bg-civic-panel shadow-panel focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-civic-teal xl:col-span-2 xl:row-start-4">
          <TrendPanel
            level={geographyLevel}
            areas={comparison?.items ?? []}
            comparisonLoading={comparisonLoading && !comparisonBlocked}
            retryComparison={comparisonError || comparisonBlocked ? retryRequests : undefined}
            view={trendView}
            localOnly={localOnly}
            onChange={changeTrend}
          />
        </div>
      </div>

      <footer className="border-t border-civic-line bg-civic-panel">
        <div className="mx-auto max-w-[1600px] space-y-2 px-4 py-4 text-xs leading-5 text-civic-muted lg:px-6">
          <p>
            Boundaries and census metrics:{" "}
            <ExternalFooterLink href="https://www12.statcan.gc.ca/census-recensement/2021/dp-pd/prof/index.cfm?Lang=E">
              Statistics Canada 2021 Census Profile
            </ExternalFooterLink>
            . Rental and housing-supply metrics:{" "}
            <ExternalFooterLink href="https://www03.cmhc-schl.gc.ca/hmip-pimh/en">
              CMHC Housing Market Information Portal
            </ExternalFooterLink>
            .
          </p>
          <p>
            CMHC values use direct tract observations where available. Each wider-area figure identifies its source.
            {" "}Municipal population estimates come from{" "}
            <ExternalFooterLink href="https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid=1710015501">
              Statistics Canada table 17-10-0155-01
            </ExternalFooterLink>.
          </p>
          <p>{attribution.metrolinx}</p>
          <p><ExternalFooterLink href={attribution.oakvilleLicense}>{attribution.oakville}</ExternalFooterLink></p>
          <p><ExternalFooterLink href={attribution.yrtLicense}>{attribution.yrt}</ExternalFooterLink></p>
          <p><ExternalFooterLink href={attribution.miltonLicense}>{attribution.milton}</ExternalFooterLink></p>
          <DataStatus />
          <nav aria-label="Project documentation" className="flex flex-wrap gap-x-4 gap-y-1">
            <Link className="font-medium text-civic-teal underline underline-offset-2" href="/methodology">Data methodology</Link>
            <ExternalFooterLink href="https://github.com/FloaterW/civicscope/blob/main/docs/data-dictionary.md">
              Data dictionary
            </ExternalFooterLink>
            <ExternalFooterLink href="https://github.com/FloaterW/civicscope/issues/new">
              Report an accessibility or data issue
            </ExternalFooterLink>
          </nav>
        </div>
      </footer>
    </main>
  );
}

function ExternalFooterLink({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="font-medium text-civic-teal underline decoration-civic-teal/40 underline-offset-2 hover:decoration-civic-teal focus-visible:rounded-xs focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-civic-teal focus-visible:ring-offset-2"
    >
      {children}
      <span className="sr-only"> (opens in a new tab)</span>
    </a>
  );
}

function geographyFromFeature(feature: MapFeature["properties"]): Geography {
  return {
    id: feature.id,
    geoid: feature.geoid,
    name: feature.name,
    type: feature.type,
    county: feature.county,
    state: feature.state,
    bbox: feature.bbox,
    geometry: feature.geometry,
    geometry_source: feature.geometry_source,
    metrics: feature.metrics
  };
}
