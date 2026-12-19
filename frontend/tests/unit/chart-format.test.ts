import { describe, expect, it } from "vitest";

import { formatChartLabel } from "@/lib/chart-format";

describe("comparison chart labels", () => {
  it.each([undefined, null, "100", [100], Number.NaN, Number.POSITIVE_INFINITY])(
    "does not invent a numeric label for %s",
    (value) => {
      expect(formatChartLabel("population", value)).toBe("");
      expect(formatChartLabel("population", value, "axis")).toBe("");
    }
  );

  it("only abbreviates numeric axis ticks and retains their units", () => {
    expect(formatChartLabel("population", 2_794_356)).toBe("2,794,356");
    expect(formatChartLabel("population", 2_794_356, "axis")).toBe("2.8M");
    expect(formatChartLabel("population", 338_503, "axis")).toBe("338.5K");
    expect(formatChartLabel("median_income", 107_000, "axis")).toBe("$107K");
    expect(formatChartLabel("population", 0)).toBe("0");
  });

  it("distinguishes average rents that formerly rounded to the same thousand", () => {
    expect(formatChartLabel("average_rent_total", 1916)).toBe("$1,916");
    expect(formatChartLabel("average_rent_total", 2192)).toBe("$2,192");
  });

  it("preserves signed percentages and small values", () => {
    expect(formatChartLabel("population_growth_pct", -20, "axis")).toBe("-20.0%");
    expect(formatChartLabel("rent_to_income_ratio", 0.22)).toBe("22%");
    expect(formatChartLabel("affordability_index", 133.7, "axis")).toBe("133.7");
    expect(formatChartLabel("median_rent", 900, "axis")).toBe("$900");
  });
});
