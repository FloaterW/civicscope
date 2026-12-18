import type { MetricFieldStatus, MetricKey, TransitSnapshot } from "@/types";

const TRANSIT_METRICS = new Set<MetricKey>(["transit_score", "transit_route_count"]);

export function isTransitMetric(metric: MetricKey): boolean {
  return TRANSIT_METRICS.has(metric);
}

export function transitCoverageLabel(snapshot?: TransitSnapshot): string {
  if (snapshot?.coverage_status === "complete") {
    return `All ${snapshot.included_agencies.length} configured agencies included`;
  }
  if (snapshot?.coverage_status === "partial") return "Partial transit snapshot";
  return "Transit coverage not verified";
}

export function transitAgencyNames(
  agencies: Array<{ name: string }> | undefined
): string {
  return agencies?.map((agency) => agency.name).join(", ") || "None identified";
}

export function transitSnapshotDate(snapshot?: TransitSnapshot): string {
  return snapshot?.packaged_at?.slice(0, 10) || "Unknown";
}

export function transitServicePeriod(snapshot?: TransitSnapshot): string | undefined {
  const calendar = snapshot?.service_calendar_policy;
  return calendar?.calendar_filtering && calendar.service_reference_date && calendar.service_end_date
    ? `${calendar.service_reference_date} to ${calendar.service_end_date}`
    : undefined;
}

export function transitMetricStatus(
  status: MetricFieldStatus | undefined,
  snapshot?: TransitSnapshot
): string {
  const baseStatus = status ?? "unavailable";
  if (baseStatus === "unavailable") return baseStatus;
  if (snapshot?.coverage_status === "complete") {
    const count = snapshot.included_agencies.length;
    return `${baseStatus} (${count} ${count === 1 ? "operator" : "operators"})`;
  }
  return `${baseStatus} (${snapshot?.coverage_status ?? "unknown"} coverage)`;
}
