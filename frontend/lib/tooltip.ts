import { formatMetric, getMetricLabel } from "@/lib/api";
import { gradeText, isStartsBreakdown, isSurveyMeasure, rentSource } from "@/lib/observation-scope";
import type { CmhcMetricValues, MetricFieldStatus, MetricKey, MetricQuality, MetricValues } from "@/types";

export function safeJsonParse<T>(raw: unknown, fallback: T): T {
  if (typeof raw !== "string") return (raw as T) ?? fallback;
  try {
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

export function escapeHtml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/**
 * Build the hover-tooltip markup for a geography feature. Properties arrive
 * JSON-stringified from the vector source or directly from the map response.
 * Preserve field-level Census provenance and CMHC survey reliability flags.
 *
 * The markup can be tested independently of WebGL and pointer events.
 */
export function buildTooltipHtml(
  rawProperties: Record<string, unknown>,
  metric: MetricKey
): string | null {
  const name = typeof rawProperties.name === "string" ? rawProperties.name : null;
  if (!name) {
    return null;
  }

  const rawValue = rawProperties.value;
  const parsed =
    rawValue === null || rawValue === undefined || rawValue === "" ? null : Number(rawValue);
  const value = parsed !== null && Number.isFinite(parsed) ? parsed : null;

  const metrics = safeJsonParse<MetricValues | null>(rawProperties.metrics, null);
  const cmhc = safeJsonParse<CmhcMetricValues | null>(rawProperties.cmhc_metrics, null);
  const fieldStatus = metrics?.data_quality?.[metric as keyof MetricQuality] as
    | MetricFieldStatus
    | undefined;
  let provenance = "";
  let note =
    value !== null && Array.isArray(cmhc?.rms_cautions) && cmhc.rms_cautions.includes(metric)
      ? " (CMHC grade D · use with caution)"
    : fieldStatus === "estimated"
      ? " (estimated)"
      : fieldStatus === "derived"
        ? " (derived)"
      : fieldStatus === "low_confidence"
        ? " (low confidence)"
        : "";

  if (value !== null && cmhc && isSurveyMeasure(metric)) {
    const source = rentSource(cmhc, metric);
    const scope = source === "official" ? "This tract" : source === "survey_zone" ? "Survey zone"
      : source === "inherited_municipality" ? "Parent municipality" : "";
    const context = [scope, gradeText(cmhc, metric)].filter(Boolean).join(" · ");
    note = "";
    provenance = context;
  }
  if (value !== null && cmhc && (isStartsBreakdown(metric) || metric === "housing_starts_total" || metric === "housing_completions" ||
      metric === "units_under_construction" || metric === "unabsorbed_units" || metric === "rental_universe")) {
    const source = metric === "housing_starts_total" ? cmhc.starts_source :
      metric === "housing_completions" ? cmhc.completions_source : cmhc[`${metric}_source`];
    if (source === "estimated" || source === "estimated_parent") note = " (estimated)";
    if (source === "official" && metric !== "rental_universe" && cmhc.construction_boundary_match === false) {
      provenance = "2016 tract boundaries";
    }
  }
  if (value === null && cmhc?.rms_suppressed?.includes(metric)) {
    provenance = "Withheld by CMHC";
  }
  if (value !== null && metric === "population_estimate" && metrics?.population_estimate_year) {
    const year = metrics.population_estimate_year;
    note = ` (July ${year}${year === 2025 ? " · preliminary" : ""})`;
  }
  return [
    `<div class="civic-map-popup__name">${escapeHtml(name)}</div>`,
    `<div class="civic-map-popup__metric">${escapeHtml(getMetricLabel(metric))}</div>`,
    `<div class="civic-map-popup__value">${escapeHtml(formatMetric(metric, value))}${escapeHtml(note)}</div>`,
    provenance ? `<div class="civic-map-popup__scope">${escapeHtml(provenance)}</div>` : ""
  ].join("");
}
