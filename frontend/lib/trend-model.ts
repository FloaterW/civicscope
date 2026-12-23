import { isConstruction } from "@/lib/observation-scope";
import type { ChangeStatus, GeographyLevel, RmsGrade } from "@/types";

export type TrendSource = "cmhc" | "resale" | "lease";
export type TrendFrequency = "annual" | "monthly" | "quarterly";
export type TrendUnit = "currency" | "count" | "percent" | "days";
const CMHC_TRENDS = {
  average_rent_total: { label: "Average rent", source: "cmhc", unit: "currency" },
  vacancy_rate: { label: "Vacancy rate", source: "cmhc", unit: "percent" },
  average_rent_bachelor: { label: "Bachelor rent", source: "cmhc", unit: "currency" },
  average_rent_1br: { label: "1-bedroom rent", source: "cmhc", unit: "currency" },
  average_rent_2br: { label: "2-bedroom rent", source: "cmhc", unit: "currency" },
  average_rent_3br_plus: { label: "3-bedroom+ rent", source: "cmhc", unit: "currency" },
  rental_universe: { label: "Rental units", source: "cmhc", unit: "count" },
  housing_starts_total: { label: "Housing starts", source: "cmhc", unit: "count" },
  housing_starts_single: { label: "Single-detached starts", source: "cmhc", unit: "count" },
  housing_starts_semi: { label: "Semi-detached starts", source: "cmhc", unit: "count" },
  housing_starts_row: { label: "Row house starts", source: "cmhc", unit: "count" },
  housing_starts_apartment: { label: "Apartment and other starts", source: "cmhc", unit: "count" },
  housing_completions: { label: "Housing completions", source: "cmhc", unit: "count" },
  units_under_construction: { label: "Units under construction", source: "cmhc", unit: "count" },
  unabsorbed_units: { label: "Unabsorbed units", source: "cmhc", unit: "count" }
} as const;
export type CmhcTrend = keyof typeof CMHC_TRENDS;

export function isCmhcTrend(metric: string): metric is CmhcTrend {
  return Object.hasOwn(CMHC_TRENDS, metric);
}

export const TREND_METRICS = {
  ...CMHC_TRENDS,
  median_price: { label: "Median resale price", source: "resale", unit: "currency" },
  sales: { label: "Sales", source: "resale", unit: "count" },
  property_days: { label: "Property days on market", source: "resale", unit: "days" },
  leased: { label: "Apartments leased", source: "lease", unit: "count" },
  rent_bachelor: { label: "Bachelor lease rent", source: "lease", unit: "currency" },
  rent_one: { label: "1-bedroom lease rent", source: "lease", unit: "currency" },
  rent_two: { label: "2-bedroom lease rent", source: "lease", unit: "currency" },
  rent_three: { label: "3-bedroom lease rent", source: "lease", unit: "currency" }
} as const satisfies Record<string, { label: string; source: TrendSource; unit: TrendUnit }>;
export type TrendMetric = keyof typeof TREND_METRICS;
export type TrendView = { open: boolean; metric: TrendMetric; frequency: TrendFrequency; period?: string };
export type TrendArea = { geoid: string; name: string };
export type TrendPoint = {
  period: string;
  value: number | null;
  /** Percentage change, except vacancy which is in percentage points. */
  yoy: number | null;
  sameSample?: { change: number | null; status: ChangeStatus | null; grade?: RmsGrade };
  source: string;
  sourceUrl?: string;
  page?: number;
  warning?: string;
  grade?: RmsGrade;
  caution?: boolean;
  /** Keep the plotted tract's own geography independent of the formatted source text. */
  cmhcMethod?: string | null;
  earlierBoundary?: boolean;
  inventoryWarnings?: { year: number; message: string }[];
};
export type TrendSeries = TrendArea & { points: TrendPoint[]; localOnly?: boolean };
export const TREND_SOURCES = { cmhc: "CMHC", resale: "TRREB resale", lease: "TRREB leases" };
export const TREND_FREQUENCIES: Record<TrendSource, TrendFrequency[]> = {
  cmhc: ["annual"], resale: ["annual", "monthly"], lease: ["quarterly"]
};

// Explicit release boundaries. A monthly report never implies a completed year.
export const LATEST_RESALE_MONTH = 11;
export const RESALE_YEARS = [2025, 2024, 2023, 2022, 2021, 2020];
export function validResalePeriod(year: string | null, month: string | null, archive: boolean) {
  if (!year || !/^202[0-6]$/.test(year) || (month !== null && !/^(?:[1-9]|1[0-2])$/.test(month))) return false;
  return year !== "2026" || (archive && month !== null && Number(month) <= LATEST_RESALE_MONTH);
}

export function trendPeriods(source: TrendSource, frequency: TrendFrequency, metric?: TrendMetric): string[] {
  if (!TREND_FREQUENCIES[source].includes(frequency)) return [];
  if (source === "cmhc") {
    const construction = metric !== undefined && isConstruction(metric);
    return Array.from({ length: construction ? 8 : 9 }, (_, i) => String(2018 + i));
  }
  if (frequency === "annual") return RESALE_YEARS.map(String).reverse();
  const quarterly = frequency === "quarterly";
  const perYear = quarterly ? 4 : 12;
  return Array.from({ length: 6 * perYear + (quarterly ? 3 : LATEST_RESALE_MONTH) }, (_, i) =>
    `${2020 + Math.floor(i / perYear)}-${quarterly ? "Q" : ""}${String(i % perYear + 1).padStart(quarterly ? 1 : 2, "0")}`
  );
}
export function defaultTrend(level: GeographyLevel, trrebEnabled: boolean): TrendView {
  return { open: false, metric: level === "municipality" && trrebEnabled ? "median_price" : "average_rent_total", frequency: "annual" };
}
