import { describe, expect, it } from "vitest";

import { buildGeographyExportRows, CSV_HEADERS, rowsToCsv } from "@/lib/csv-export";
import { getMetricDefinition } from "@/components/MetricTooltip";
import type { CmhcMetricValues, MetricValues, TransitSnapshot } from "@/types";

const metrics = {
  year: 2021,
  median_income: 90000,
  median_rent: 1500,
  rent_burden_pct: 31.2,
  population_growth_pct: 4.2,
  population: 1000,
  affordability_index: 150,
  transit_score: 0,
  transit_route_count: 0,
  data_quality: {
    median_income: "official",
    median_rent: "official",
    rent_burden_pct: "estimated",
    population_growth_pct: "derived",
    population: "official",
    affordability_index: "derived",
    transit_score: "derived",
    transit_route_count: "derived"
  }
} as MetricValues;

const cmhc = {
  year: 2023,
  vacancy_rate: 2.1,
  average_rent_total: 1900,
  housing_starts_total: 12,
  housing_completions: 9,
  units_under_construction: 4,
  unabsorbed_units: 1,
  rental_universe: 200,
  rms_surveyed: true,
  allocated: true,
  starts_source: "official",
  completions_source: "estimated_parent",
  survey_zone: "Toronto (Central)",
  vacancy_rate_source: "survey_zone",
  average_rent_total_source: "survey_zone",
  other_rms_source: "inherited_municipality"
} as CmhcMetricValues;

const transitSnapshot: TransitSnapshot = {
  schema_version: 1,
  packaged_at: "2026-06-24T11:48:17-04:00",
  coverage_status: "partial",
  included_agencies: [{ id: "ttc", name: "TTC" }],
  missing_agencies: [{ id: "brampton", name: "Brampton Transit" }]
};

describe("buildGeographyExportRows", () => {
  it("omits tract-only metrics and avoids publication claims for absent municipal observations", () => {
    const rows = buildGeographyExportRows("municipality", metrics, {
      ...cmhc, vacancy_rate: null, vacancy_rate_source: null,
      average_rent_2br: null, unabsorbed_units: null
    }, 2023, transitSnapshot);
    expect(rows.some(row => row[0].startsWith("Transit"))).toBe(false);
    for (const name of ["Vacancy rate", "2-bedroom rent", "Unabsorbed units"]) {
      const row = rows.find(item => item[0] === name);
      expect(row?.[1]).toBe("");
      expect(row?.slice(4)).toEqual(["Suppressed or unavailable", "unavailable"]);
    }
  });

  it("does not describe missing Census figures as calculated or published", () => {
    const rows = buildGeographyExportRows("census_tract", {
      ...metrics,
      population_growth_pct: null,
      affordability_index: null,
      median_income: null,
      data_quality: { ...metrics.data_quality, population_growth_pct: "unavailable" }
    });
    for (const label of ["Population growth", "Affordability index", "Median household income"]) {
      expect(rows.find(row => row[0] === label)?.slice(4)).toEqual(["Suppressed or unavailable", "unavailable"]);
    }
  });

  it.each(["municipality", "census_tract"] as const)("attributes %s unabsorbed inventory to MAS while preserving the period and allocation status", (level) => {
    const rows = buildGeographyExportRows(level, metrics, cmhc, 2023);
    expect(rows.find((row) => row[0] === "Unabsorbed units")).toEqual([
      "Unabsorbed units", "1", "December 2023",
      `CMHC Market Absorption Survey — ${level === "municipality" ? "municipality" : "parent municipality"}`,
      level === "municipality" ? "Published value" : "Allocated by renter-household share",
      level === "municipality" ? "official" : "estimated"
    ]);
    expect(rows.find((row) => row[0] === "Units under construction")?.[3]).toContain("CMHC Starts & Completions Survey");
    expect(rows.find((row) => row[0] === "Rental universe")?.[3]).toContain("CMHC Rental Market Survey");
  });

  it("explains historical boundaries and distinguishes published December inventory from legacy allocations", () => {
    const definition = getMetricDefinition("units_under_construction");
    expect(definition?.source).toBe("CMHC Starts and Completions Survey (SCSS)");
    expect(definition?.definition).toContain("end of December");
    expect(definition?.definition).toContain("earlier tract boundaries");
    expect(definition?.definition).not.toContain("renter households");
    const official = buildGeographyExportRows("census_tract", metrics, {
      ...cmhc, units_under_construction_source: "official", units_under_construction: 0
    }, 2023).find(row => row[0] === "Units under construction");
    expect(official?.slice(1)).toEqual(["0", "December 2023", "CMHC Starts & Completions Survey — census tract", "Published tract value", "official"]);
    const row = buildGeographyExportRows("census_tract", metrics, cmhc, 2023)
      .find(row => row[0] === "Units under construction");
    expect(row?.[2]).toBe("December 2023");
    expect(row?.slice(4)).toEqual(["Allocated by renter-household share", "estimated"]);
  });

  it("explains the same MAS inventory scope and December period in the UI", () => {
    const definition = getMetricDefinition("unabsorbed_units");
    expect(definition?.source).toBe("CMHC Market Absorption Survey (MAS)");
    expect(definition?.definition).toContain("not yet been sold");
    expect(definition?.definition).toContain("December inventory");
    expect(definition?.definition).toContain("earlier tract boundaries");
    expect(definition?.definition).not.toContain("allocated estimates");
  });

  it("exports explicit periods, methods, and statuses", () => {
    const rows = buildGeographyExportRows("census_tract", metrics, cmhc, 2023);

    expect(rows[0]).toEqual(CSV_HEADERS);
    expect(rows.find((row) => row[0] === "Rent burden")).toEqual([
      "Rent burden",
      "31.2",
      "2021 Census",
      "Statistics Canada Census Profile",
      "Estimated from median rent and household income",
      "estimated"
    ]);
    expect(rows.find((row) => row[0] === "Vacancy rate")?.slice(2)).toEqual([
      "October 2023 survey",
      "CMHC Rental Market Survey — survey zone (Toronto (Central))",
      "Published at survey-zone granularity",
      "official"
    ]);
    expect(rows.find((row) => row[0] === "Housing starts")?.slice(2)).toEqual([
      "Calendar year 2023",
      "CMHC Starts & Completions Survey — census tract",
      "Published tract value",
      "official"
    ]);
  });

  it("distinguishes direct tract stock, historical estimates and missing observations", () => {
    function stock(input: Partial<CmhcMetricValues>) {
      return buildGeographyExportRows("census_tract", metrics, { ...cmhc, ...input })
        .find(row => row[0] === "Rental universe")!;
    }
    const published = stock({ rental_universe: 770, rental_universe_source: "official", allocated: true });
    expect(published[1]).toBe("770");
    expect(published.slice(3)).toEqual(["CMHC Rental Market Survey — census tract", "Published tract value", "official"]);
    expect(stock({ rental_universe: 0, rental_universe_source: "estimated" })[5]).toBe("estimated");
    expect(stock({ rental_universe: 11, rental_universe_source: undefined })[5]).toBe("estimated");
    expect(stock({ rental_universe: null, rental_universe_source: null }).slice(4)).toEqual(["Suppressed or unavailable", "unavailable"]);
  });

  it("distinguishes a complete set of configured feeds from regional coverage", () => {
    const snapshot: TransitSnapshot = { ...transitSnapshot, coverage_status: "complete", missing_agencies: [] };
    const notes = () => buildGeographyExportRows("census_tract", metrics, undefined, undefined, snapshot)
      .find(row => row[0] === "Transit snapshot coverage")?.[4];
    expect(notes()).toContain("Burlington Transit is excluded");
    snapshot.included_agencies = [...snapshot.included_agencies, { id: "burlington", name: "Burlington Transit" }];
    expect(notes()).not.toContain("excluded");
  });

  it("preserves genuine transit zeros as derived values", () => {
    const rows = buildGeographyExportRows(
      "census_tract",
      metrics,
      undefined,
      undefined,
      transitSnapshot
    );
    expect(rows.find((row) => row[0] === "Transit routes nearby")?.[1]).toBe("0");
    expect(rows.find((row) => row[0] === "Transit routes nearby")?.[5]).toBe(
      "derived (partial coverage)"
    );
    expect(rows.find((row) => row[0] === "Transit snapshot coverage")).toEqual([
      "Transit snapshot coverage",
      "partial",
      "2026-06-24",
      "Included agencies: TTC",
      "Brampton Transit and Burlington Transit are excluded. A zero route count refers only to the listed agencies.",
      "partial"
    ]);
  });
});

describe("rowsToCsv", () => {
  it("quotes values and neutralizes spreadsheet formulas", () => {
    const csv = rowsToCsv([
      ["Area", "Value"],
      ["=HYPERLINK(\"https://example.test\")", "+1"],
      ["ordinary", "-42"],
    ]);

    expect(csv).toContain(`"'=HYPERLINK(""https://example.test"")"`);
    expect(csv).toContain(`"'+1"`);
    expect(csv).toContain(`"-42"`);
  });
  it("preserves negative decimals but escapes negative-looking formulas", () => {
    expect(rowsToCsv([["-3.4", "-1+2", "-1e2+3", "@SUM(A1)"]]))
      .toBe(`"-3.4","'-1+2","'-1e2+3","'@SUM(A1)"`);
  });
});
