import { exportMetricLabel } from "@/lib/reporting";
import { isStartsBreakdown, isSurveyMeasure, rentSource } from "@/lib/observation-scope";
import { isTransitMetric } from "@/lib/transit";
import type { CmhcMetricValues, GeographyLevel, MapMetricStatus, MetricKey, MetricValues } from "@/types";

export type BadgeStatus = MapMetricStatus | "caution";

/** The map describes a whole layer. The selection describes one observation. */
export function selectionQuality(
  metric: MetricKey,
  level: GeographyLevel,
  census?: Partial<MetricValues>,
  cmhc?: Partial<CmhcMetricValues> | null
) {
  const badge = (metricStatus: BadgeStatus, label: string) => ({
    metricStatus,
    dataQualityLabel: `${exportMetricLabel(metric)} · ${label}`
  });
  const missing = () => badge("unavailable", "Unavailable");
  const unknown = () => badge("unavailable", "Source unconfirmed");

  if (metric === "population_estimate") {
    if (!Number.isFinite(census?.population_estimate) || !census?.population_estimate_year) return missing();
    const year = census.population_estimate_year;
    return badge("official", `Statistics Canada · July ${year}${year === 2025 ? " · preliminary" : ""}`);
  }

  if (isStartsBreakdown(metric) || metric === "housing_starts_total" || metric === "housing_completions" || metric === "rental_universe" ||
      metric === "units_under_construction" || metric === "unabsorbed_units") {
    if (!Number.isFinite(cmhc?.[metric])) return missing();
    if (level === "municipality") return badge("official", "CMHC municipal count");
    const source = metric === "housing_starts_total" ? cmhc?.starts_source
      : metric === "housing_completions" ? cmhc?.completions_source : cmhc?.[`${metric}_source`];
    if (source === "official") return metric !== "rental_universe" && cmhc?.construction_boundary_match === false
      ? badge("caution", "CMHC · 2016 tract boundaries") : badge("official", "CMHC tract count");
    if (source === "estimated_parent") return badge("estimated", "Estimated from parent tract");
    if (source === "estimated") return badge("estimated", "Estimated from municipality");
    return unknown();
  }

  if (isSurveyMeasure(metric)) {
    if (!Number.isFinite(cmhc?.[metric])) return missing();
    const source = cmhc && rentSource(cmhc, metric);
    const caution = cmhc?.rms_cautions?.includes(metric);
    if (source === "survey_zone" || source === "inherited_municipality") {
      const scope = source === "survey_zone" ? "CMHC survey zone" : "Parent municipality";
      return caution ? badge("caution", scope + " · Grade D") : badge("zone", scope);
    }
    if (source === "official" && level === "census_tract") {
      return caution ? badge("caution", "CMHC tract survey · Grade D") : badge("official", "CMHC tract survey");
    }
    if (source === "municipality" && level === "municipality") {
      return caution ? badge("caution", "CMHC grade D") : badge("official", "CMHC municipal survey");
    }
    return unknown();
  }

  const value = census?.[metric as keyof MetricValues];
  if (!Number.isFinite(value)) return missing();
  const status = census?.data_quality?.[metric as keyof NonNullable<MetricValues["data_quality"]>];
  if (status === "unavailable") return missing();
  if (status === "low_confidence") return badge("caution", "Small 2016 population");
  if (status === "estimated") return badge("estimated", "Estimated");
  if (isTransitMetric(metric)) return badge("derived", "Derived from schedules");
  if (status === "derived") return badge("derived", "Derived from Census data");
  if (status === "official") return badge("official", "2021 Census");
  return unknown();
}
