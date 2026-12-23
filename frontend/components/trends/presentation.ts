import type { TrendPoint, TrendSeries, TrendUnit } from "@/lib/trend-model";

const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// Deduplicate complete, independent notices across the selected areas.
export function periodWarnings(points: (TrendPoint | undefined)[]) {
  return [...new Set(points.flatMap(point => point?.warning?.split("\n") ?? []))];
}

export function periodLabel(period: string): string {
  const [year, part] = period.split("-");
  if (!part) return year;
  return `${part.startsWith("Q") ? part : months[Number(part) - 1]} ${year}`;
}

const number = new Intl.NumberFormat("en-CA", { maximumFractionDigits: 2 });
const compact = new Intl.NumberFormat("en-CA", { notation: "compact", maximumFractionDigits: 3 });
const rate = new Intl.NumberFormat("en-CA", { minimumFractionDigits: 1, maximumFractionDigits: 2 });
const change = new Intl.NumberFormat("en-CA", { signDisplay: "exceptZero", minimumFractionDigits: 1, maximumFractionDigits: 1 });

export function valueLabel(value: number, unit: TrendUnit): string {
  if (unit === "currency") return `$${number.format(value)}`;
  if (unit === "percent") return `${rate.format(value)}%`;
  if (unit === "days") return `${number.format(value)} ${value === 1 ? "day" : "days"}`;
  return number.format(value);
}

export function axisLabel(value: number, unit: TrendUnit): string {
  if (unit === "currency" && value >= 100_000 && value % 1_000 === 0) {
    return `$${compact.format(value)}`;
  }
  return valueLabel(value, unit);
}

export function changeLabel(value: number, unit: TrendUnit): string {
  return `${change.format(value)}${unit === "percent" ? " pp" : "%"}`;
}

// Join on the actual reporting period. A suppressed or absent observation
// must leave a gap, even when another area has a published value.
export function trendRows(data: TrendSeries[]) {
  const periods = new Set(data.flatMap(area => area.points.map(point => point.period)));
  const series = data.map(area => new Map(area.points.map(point => [point.period, point])));
  return [...periods].sort().map(period => {
    const points = series.map(index => index.get(period));
    return { period, points, values: points.map(point => point?.value ?? null) };
  });
}
