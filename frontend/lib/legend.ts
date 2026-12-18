import { formatMetric } from "@/lib/api";
import type { ChoroplethClass } from "@/lib/colors";
import type { MetricKey } from "@/types";

const PRECISE_LEGEND_CURRENCY = new Intl.NumberFormat("en-CA", {
  style: "currency",
  currency: "CAD",
  maximumFractionDigits: 2
});
const PRECISE_LEGEND_NUMBER = new Intl.NumberFormat("en-CA", {
  maximumFractionDigits: 3
});

export function formatLegendClass(metric: MetricKey, colorClass: ChoroplethClass): string {
  let lower = formatMetric(metric, colorClass.lower);
  if (colorClass.upper === null) return `${lower} and above`;
  let upper = formatMetric(metric, colorClass.upper);
  if (lower === upper) {
    lower = formatPreciseLegendBoundary(metric, colorClass.lower);
    upper = formatPreciseLegendBoundary(metric, colorClass.upper);
  }
  return `${lower} to under ${upper}`;
}

function formatPreciseLegendBoundary(metric: MetricKey, value: number): string {
  const formatted = formatMetric(metric, value);
  if (formatted.startsWith("$")) {
    return PRECISE_LEGEND_CURRENCY.format(value);
  }
  if (formatted.endsWith("%")) {
    const percentage = metric === "rent_to_income_ratio" ? value * 100 : value;
    return `${PRECISE_LEGEND_NUMBER.format(percentage)}%`;
  }
  return PRECISE_LEGEND_NUMBER.format(value);
}
