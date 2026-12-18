import { describe, expect, it } from "vitest";

import { selectionQuality } from "@/lib/selection-quality";

describe("selected indicator provenance", () => {
  it("distinguishes a published zero from a parent estimate on the same map", () => {
    const cmhc = {
      housing_starts_total: 0, starts_source: "official",
      housing_completions: 179, completions_source: "estimated_parent"
    } as const;
    expect(selectionQuality("housing_starts_total", "census_tract", undefined, cmhc)).toEqual({
      dataQualityLabel: "Housing starts · CMHC tract count", metricStatus: "official"
    });
    expect(selectionQuality("housing_completions", "census_tract", undefined, cmhc)).toEqual({
      dataQualityLabel: "Housing completions · Estimated from parent tract", metricStatus: "estimated"
    });
    expect(selectionQuality("housing_starts_total", "census_tract", undefined, {
      ...cmhc, starts_source: "estimated"
    }).dataQualityLabel).toContain("Estimated from municipality");
  });

  it("does not confer official status on missing counts or an unknown source", () => {
    for (const value of [null, undefined, NaN]) {
      expect(selectionQuality("housing_starts_total", "municipality", undefined, {
        housing_starts_total: value, starts_source: "official"
      }).metricStatus).toBe("unavailable");
    }
    expect(selectionQuality("housing_completions", "census_tract", undefined, {
      housing_completions: 16
    }).dataQualityLabel).toContain("Source unconfirmed");
  });

  it("follows each field's survey scope, zero and caution independently", () => {
    const cmhc = {
      vacancy_rate: 0, vacancy_rate_source: "survey_zone" as const,
      average_rent_total: 1800, average_rent_total_source: "inherited_municipality" as const,
      rms_cautions: ["vacancy_rate" as const]
    };
    expect(selectionQuality("vacancy_rate", "census_tract", undefined, cmhc)).toEqual({
      dataQualityLabel: "Vacancy rate · CMHC survey zone · Grade D", metricStatus: "caution"
    });
    expect(selectionQuality("average_rent_total", "census_tract", undefined, cmhc)).toEqual({
      dataQualityLabel: "Average rent · Parent municipality", metricStatus: "zone"
    });
    expect(selectionQuality("vacancy_rate", "census_tract", undefined, {
      ...cmhc, vacancy_rate: null
    }).dataQualityLabel).toBe("Vacancy rate · Unavailable");
  });

  it("keeps Census quality flags and transit calculations distinct", () => {
    const values = {
      population: 0, population_growth_pct: 500, affordability_index: 110, rent_burden_pct: null, transit_score: 0,
      data_quality: {
        population: "official", population_growth_pct: "low_confidence", affordability_index: "derived",
        rent_burden_pct: "official", transit_score: "derived"
      }
    } as const;
    expect(selectionQuality("population", "census_tract", values).metricStatus).toBe("official");
    expect(selectionQuality("population_growth_pct", "census_tract", values).metricStatus).toBe("caution");
    expect(selectionQuality("rent_burden_pct", "census_tract", values).metricStatus).toBe("unavailable");
    expect(selectionQuality("affordability_index", "census_tract", values).dataQualityLabel).toContain("Derived from Census");
    expect(selectionQuality("transit_score", "census_tract", values).dataQualityLabel).toContain("schedules");
  });
});
