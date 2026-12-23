import { describe, expect, it } from "vitest";

import { applyMetricToMapData } from "@/lib/api";
import { buildGeographyExportRows } from "@/lib/csv-export";
import { buildDashboardUrl, parseDashboardUrl } from "@/lib/dashboard-url";
import { localTract, projectComparison, selectEstimate } from "@/lib/observation-scope";
import { metricCell, mapPeriod } from "@/lib/reporting";
import { selectionQuality } from "@/lib/selection-quality";
import { buildTooltipHtml } from "@/lib/tooltip";
import { buildTrendSeries, trendCsv } from "@/lib/trends";
import type { CmhcMetricValues, CompareResponse, MapData, MetricValues } from "@/types";

const cmhc = {
  year: 2025, rental_year: 2026, construction_year: 2025, rental_universe: 2659,
  rental_universe_source: "official", vacancy_rate: 0, vacancy_rate_source: "official",
  average_rent_total: 1502, average_rent_total_source: "official",
  average_rent_1br: 1515, average_rent_1br_source: "survey_zone", survey_zone: "Example zone",
  average_rent_3br_plus: 2343, average_rent_3br_plus_source: "inherited_municipality",
  other_rms_source: "inherited_municipality", rms_cautions: ["average_rent_1br"],
  rms_suppressed: ["average_rent_3br_plus"],
  rms_grades: { average_rent_total: "A", vacancy_rate: "C", average_rent_1br: "D", average_rent_3br_plus: "A" },
  housing_starts_total: 0, starts_source: "official", housing_completions: 14, completions_source: "estimated",
  units_under_construction: 0, units_under_construction_source: "official",
  unabsorbed_units: 2, unabsorbed_units_source: "official"
} as CmhcMetricValues;
const tract = { geoid: "5350004.00", type: "census_tract" as const, name: "Toronto", county: "Toronto",
  cmhc_metrics: cmhc, metrics: { year: 2021 } as MetricValues };
const comparison = { year: 2021, items: [tract] } as CompareResponse;
const layer = {
  metadata: { year: 2025, metric: "vacancy_rate", geography_type: "census_tract", cmhc_year: 2025 },
  features: [{ properties: tract }, { properties: { ...tract, geoid: "5350400.16",
    cmhc_metrics: { ...cmhc, vacancy_rate: 9, vacancy_rate_source: "survey_zone" } } }]
} as MapData;
const areas = [{ geoid: tract.geoid, name: tract.name }];
const view = { open: true, frequency: "annual", metric: "average_rent_total" } as const;

describe("Geographic coverage", () => {
  it("filters each field independently and leaves raw cached values intact", () => {
    const original = structuredClone(cmhc);
    const projected = localTract(cmhc);
    expect(projected).toMatchObject({ vacancy_rate: 0, average_rent_total: 1502, average_rent_1br: null,
      average_rent_1br_source: null, average_rent_3br_plus: null, rental_universe: 2659,
      housing_starts_total: 0, housing_completions: null, unabsorbed_units: 2, units_under_construction: 0 });
    expect(projected.rms_grades).toEqual({ average_rent_total: "A", vacancy_rate: "C" });
    expect(projected.rms_cautions).toEqual([]);
    expect(projectComparison(comparison, true, 2025)?.items[0].cmhc_metrics).toEqual(projected);
    expect(projectComparison(comparison, false, 2025)?.items[0].cmhc_metrics).toEqual(cmhc);
    expect(cmhc).toEqual(original);
  });

  it("preserves a direct zero, excludes wider-area observations from the scale and restores them", () => {
    const filtered = applyMetricToMapData(layer, "vacancy_rate", true)!;
    expect(filtered.metadata.domain).toEqual({ min: 0, max: 0 });
    expect(filtered.features.map(f => f.properties.value)).toEqual([0, null]);
    expect(applyMetricToMapData(layer, "vacancy_rate")?.metadata.domain).toEqual({ min: 0, max: 9 });
    const noDirect = applyMetricToMapData(layer, "average_rent_1br", true)!;
    expect(noDirect.metadata.domain).toEqual({ min: null, max: null });
    expect(noDirect.metadata.data_quality.metric_status).toBe("unavailable");
  });

  it("requires verified footprints before including historical values", () => {
    const earlier = { ...cmhc, year: 2022, construction_year: 2022 };
    expect(localTract(earlier).housing_starts_total).toBeNull();
    expect(localTract({ ...earlier, construction_boundary_match: false }).units_under_construction).toBeNull();
    expect(localTract({ ...earlier, construction_boundary_match: true }).units_under_construction).toBe(0);
    expect(localTract({ ...earlier, construction_boundary_match: true }).housing_completions).toBeNull();
    expect(localTract({ ...earlier, construction_boundary_match: false }).average_rent_total).toBe(1502);
  });

  it("keeps the filter on tract links only and validates independent period choices", () => {
    const link = buildDashboardUrl("https://example.org/?data=copy", { metric: "average_rent_total",
      level: "census_tract", localOnly: true, geoid: tract.geoid, year: 2026 });
    expect(link).toContain("data=copy");
    expect(parseDashboardUrl(link.split("?")[1])).toMatchObject({ localOnly: true, year: 2026, geoid: tract.geoid });
    const invalid = parseDashboardUrl("?level=census_tract&scope=local&metric=population_estimate&year=2026&geoid=5350004.00");
    expect(invalid).toMatchObject({ level: "municipality", year: 2025 });
    expect(invalid.localOnly).toBeUndefined();
    expect(invalid.geoid).toBeUndefined();
    expect(parseDashboardUrl("?trend=housing_starts_total&trend_period=2026").trend?.period).toBeUndefined();
    expect(parseDashboardUrl("?trend=average_rent_total&trend_period=2026").trend?.period).toBe("2026");
  });
});

describe("Sources, dates and downloads", () => {
  it("keeps inventory in December and rents in October of their actual observation years", () => {
    const rows = buildGeographyExportRows("census_tract", tract.metrics, cmhc);
    const find = (name: string) => rows.find(row => row[0] === name)!;
    expect(find("Vacancy rate").slice(1)).toEqual(["0", "October 2026 survey", "CMHC Rental Market Survey — census tract",
      "Published tract value · Grade C", "official"]);
    expect(find("3-bedroom+ rent")[4]).toContain("Local figure withheld");
    expect(find("1-bedroom rent")[4]).toContain("CMHC grade D");
    expect(find("Units under construction").slice(1, 3)).toEqual(["0", "December 2025"]);
    expect(find("Housing starts")[2]).toBe("Calendar year 2025");
    expect(selectionQuality("vacancy_rate", "census_tract", tract.metrics, cmhc).metricStatus).toBe("official");
    expect(buildTooltipHtml({ ...tract, value: 0 }, "vacancy_rate")).toContain("This tract · Grade C");
    expect(metricCell(tract, layer, "average_rent_2br").status).toBe("Unavailable");
    const strict = buildGeographyExportRows("census_tract", tract.metrics, localTract(cmhc));
    expect(strict.find(row => row[0] === "3-bedroom+ rent")?.[1]).toBe("");
    expect(strict.find(row => row[0] === "1-bedroom rent")?.[5]).toBe("unavailable");
    expect(strict.find(row => row[0] === "1-bedroom rent")?.[4]).toBe("No direct tract value · Selected geography only");
    expect(strict.find(row => row[0] === "Vacancy rate")?.[4]).toContain("Grade C · Selected geography only");
    expect(JSON.stringify(strict)).not.toContain("Example zone");
    const rentalOnly = buildGeographyExportRows("census_tract", tract.metrics, {
      ...cmhc, year: 2026, construction_year: null
    });
    expect(rentalOnly.find(row => row[0] === "Housing starts")).toBeUndefined();
    expect(mapPeriod({ ...layer, metadata: { ...layer.metadata, metric: "unabsorbed_units" } })).toBe("December 2025");
  });

  it("keeps census counts independent of July estimates and labels the preliminary period", () => {
    const metrics = { ...tract.metrics, year: 2021, population: 2794356, population_estimates: { 2024: 3280417, 2025: 3271830 } };
    const values = selectEstimate(metrics, 2025);
    expect(values).toMatchObject({ population: 2794356, population_estimate: 3271830, year: 2021, population_estimate_year: 2025 });
    expect(selectEstimate(metrics, 2024).population_estimate).toBe(3280417);
    expect(selectEstimate(metrics, 2017).population_estimate).toBeNull();
    const row = buildGeographyExportRows("municipality", values).find(row => row[0] === "Population estimate");
    expect(row?.[2]).toBe("July 1, 2025");
    expect(row?.[4]).toContain("preliminary");
  });

  it("prevents a hidden previous observation from leaking through a growth calculation", () => {
    const data = { items: [{ geoid: tract.geoid, observations: [
      { year: 2025, average_rent_total: 2500, average_rent_total_source: "survey_zone" },
      { year: 2026, average_rent_total: 1502, average_rent_total_source: "official" }
    ] }] };
    const normal = buildTrendSeries(data, areas, "census_tract", view);
    expect(normal[0].points.at(-1)?.warning).toContain("geographic coverage");
    const strict = buildTrendSeries(data, areas, "census_tract", view, true);
    expect(strict[0].points.at(-2)?.value).toBeNull();
    expect(strict[0].points.at(-1)).toMatchObject({ value: 1502, yoy: null });
    expect(trendCsv(view, strict)).not.toContain("2500");
    expect(trendCsv(view, strict)).not.toContain("same-building");
    const starts = buildTrendSeries(data, areas, "census_tract", { ...view, metric: "housing_starts_total" }, true);
    expect(starts[0].points.at(-1)?.period).toBe("2025");
  });

  it("preserves the published inventory and records differences in the correct year and metric only", () => {
    const adjusted = { ...cmhc, year: 2023, construction_year: 2023,
      units_under_construction: 66141, inventory_discrepancies: [
        { level: "CSD" as const, geoid: "3520005", metric: "units_under_construction" as const,
          year: 2023, month: 12, difference: 10, tract_sum: 66151, published_total: 66141 }
      ] };
    const rows = buildGeographyExportRows("municipality", tract.metrics, adjusted);
    const inventory = rows.find(row => row[0] === "Units under construction")!;
    expect(inventory[1]).toBe("66141");
    expect(inventory[4]).toContain("66,151 combined vs. 66,141 published");
    expect(rows.find(row => row[0] === "Unabsorbed units")?.[4]).not.toContain("differs");
    expect(buildGeographyExportRows("municipality", tract.metrics, { ...adjusted, construction_year: 2025 })
      .flat().join(" ")).not.toContain("differs");
    const observations = [
      adjusted, { ...cmhc, year: 2024, construction_year: 2024, units_under_construction: 60467 }
    ];
    const series = buildTrendSeries({ items: [{ geoid: tract.geoid, observations }] }, areas,
      "census_tract", { ...view, metric: "units_under_construction" }, true)[0];
    const baseline = series.points.find(row => row.period === "2024")!;
    expect(baseline.warning).toContain("Prior year used for this change");
    expect(baseline.warning).toContain("December 2023");
    expect(baseline.warning).not.toContain("66,151");
    expect(series.points.at(-1)?.warning).toBeUndefined();
  });

  it("keeps the CMHC change independent of raw YoY and treats a non-significant change separately", () => {
    const toronto = [{ geoid: "3520005", name: "Toronto" }];
    const series = buildTrendSeries({ items: [{ geoid: "3520005", observations: [
      { year: 2025, average_rent_total: 1916, average_rent_total_source: "municipality",
        same_sample_rent_change_status: "not_significant" },
      { year: 2026, average_rent_total: 1906, average_rent_total_source: "municipality",
        same_sample_rent_change_pct: 1, same_sample_rent_change_status: "published",
        rms_grades: { same_sample_rent_change_pct: "A" } }
    ] }] }, toronto, "municipality", view);
    expect(series[0].points.at(-1)?.yoy).toBeCloseTo(-0.522);
    expect(series[0].points.at(-1)?.sameSample).toEqual({ change: 1, status: "published", grade: "A" });
    expect(series[0].points.at(-2)?.sameSample?.change).toBeNull();
    expect(trendCsv(view, series)).toContain('"","not_significant",""');
    expect(trendCsv(view, series)).toContain('"1","published","A"');
  });
});
