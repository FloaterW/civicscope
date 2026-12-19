import { readFile } from "node:fs/promises";
import { gunzipSync } from "node:zlib";
import { describe, expect, it } from "vitest";

import { comparisonAreaLabels, formatChartLabel } from "@/lib/chart-format";
import type { MapFeature } from "@/types";

describe("comparison chart labels", () => {
  it("distinguishes every group of published tracts sharing a local number", async () => {
    const file = await readFile("public/published/census_tract.json.gz");
    const { base } = JSON.parse(gunzipSync(file).toString()) as { base: { features: MapFeature[] } };
    const tracts = base.features.map(feature => feature.properties);
    const groups = Object.groupBy(tracts, tract => tract.geoid.slice(3));
    expect(groups["0204.00"]).toHaveLength(3);
    for (const group of Object.values(groups)) {
      if (!group || group.length < 2) continue;
      const labels = comparisonAreaLabels(group);
      expect(new Set(labels).size).toBe(group.length);
      expect(labels).toEqual(group.map(tract => tract.name.replace(" census tract ", " ")));
    }
  });

  it("keeps a single tract compact and uses its full identifier if the name is ambiguous", () => {
    const area = { name: "Oshawa census tract 0001.00", type: "census_tract", geoid: "5320001.00" };
    expect(comparisonAreaLabels([area])).toEqual(["CT 0001.00"]);
    expect(comparisonAreaLabels([{ ...area, name: "Name pending" }])).toEqual(["CT 5320001.00"]);
    expect(comparisonAreaLabels([area, { ...area, geoid: "5350001.00" }]))
      .toEqual(["CT 5320001.00", "CT 5350001.00"]);
  });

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
