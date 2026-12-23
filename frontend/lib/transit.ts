import type { MetricFieldStatus, MetricKey, TransitSnapshot } from "@/types";

const TRANSIT_METRICS = new Set<MetricKey>(["transit_score", "transit_route_count"]);

export function isTransitMetric(metric: MetricKey): boolean {
  return TRANSIT_METRICS.has(metric);
}

export function transitCoverageLabel(snapshot?: TransitSnapshot): string {
  if (snapshot?.coverage_status === "complete") {
    const count = snapshot.included_agencies.length;
    return `Schedules from ${count} ${count === 1 ? "agency" : "agencies"}`;
  }
  if (snapshot?.coverage_status === "partial") return "Partial transit snapshot";
  return "Transit coverage not verified";
}

export function transitCoverageNote(snapshot?: TransitSnapshot): string {
  if (!snapshot || snapshot.coverage_status === "unknown") return "Agency coverage is unknown.";
  // A complete snapshot only verifies configured feeds. Burlington Transit
  // is outside that set and therefore won't appear in missing_agencies.
  const excluded = new Set(snapshot.missing_agencies.map(agency => agency.name));
  if (!snapshot.included_agencies.some(agency => agency.name === "Burlington Transit" || agency.id === "burlington")) {
    excluded.add("Burlington Transit");
  }
  const names = new Intl.ListFormat("en-CA").format([...excluded]);
  const limit = names ? `${names} ${excluded.size === 1 ? "is" : "are"} excluded. ` : "";
  return `${limit}A zero route count refers only to the listed agencies.`;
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
