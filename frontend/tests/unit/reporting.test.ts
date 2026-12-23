import { afterEach, expect, it, vi } from "vitest";
import { coherentComparison, mapPeriod, metricCell } from "@/lib/reporting";
import { reportData, reportPeriods } from "@/lib/report-data";
import { publicOrigin } from "@/lib/site";
import { buildTooltipHtml } from "@/lib/tooltip";
import { buildGeographyExportRows } from "@/lib/csv-export";
import { buildTrendSeries } from "@/lib/trends";
import { areaPolygons } from "@/lib/report-graphics";
import type { CompareResponse, MapData } from "@/types";

const compare = { year: 2021, items: [{
  name: "Example", geoid: "5350017.01", type: "census_tract", county: "Toronto",
  metrics: { year: 2021, population: 125, population_growth_pct: 150,
    data_quality: { population: "official", population_growth_pct: "low_confidence" } },
  cmhc_metrics: {
    year: 2025, vacancy_rate: null, average_rent_total: 1500, average_rent_total_source: "survey_zone",
    average_rent_2br: 2100, other_rms_source: "inherited_municipality", survey_zone: "Example",
    housing_starts_total: 0, starts_source: "official", housing_completions: 10, completions_source: "estimated_parent"
  }
}] } as CompareResponse;
const area = compare.items[0];
const map = {
  metadata: { metric: "housing_starts_total", geography_type: "census_tract", cmhc_year: 2025 },
  features: [{ properties: { ...area, value: 0 } }]
} as MapData;
const options = { trend: { open: false, metric: "average_rent_total", frequency: "annual" }, resale: { year: 2024, month: 3, expanded: false } } as const;
afterEach(() => vi.unstubAllGlobals());

it("uses the active map year and preserves the difference between missing, published zero and estimated counts", () => {
  expect(mapPeriod(map)).toBe("Calendar year 2025");
  expect(metricCell(area, map, "housing_starts_total")).toMatchObject({ value: 0, status: "CMHC tract", display: "0" });
  expect(metricCell(area, map, "housing_completions").status).toBe("Estimated from parent tract");
  expect(metricCell(area, map, "average_rent_total").status).toBe("Survey-zone value");
  expect(metricCell(area, map, "average_rent_2br").status).toBe("Parent municipality");
  expect(metricCell(area, map, "population_growth_pct").status).toBe("low confidence");
  expect(metricCell(area, map, "vacancy_rate")).toMatchObject({ display: "—", status: "Unavailable" });
  expect(coherentComparison(map, compare)).toEqual([map.features[0].properties]);
  expect(coherentComparison(map, { ...compare, items: [area, area] })).toEqual([]);
  const stale = { ...area, cmhc_metrics: { ...area.cmhc_metrics!, average_rent_2br: 50 } };
  expect(coherentComparison(map, { ...compare, items: [stale] })[0].cmhc_metrics?.average_rent_2br).toBe(2100);
  expect(coherentComparison(map, { ...compare, items: [{ ...area, cmhc_metrics: { ...area.cmhc_metrics!, year: 2023 } }] })).toEqual([]);
  expect(coherentComparison(map, { ...compare, items: [{ ...area, geoid: "5350017.02" }] })).toEqual([]);
});

it("exports valid parts of earlier PostGIS collections without filling holes or drawing stray lines", () => {
  const shell = [[0, 0], [5, 0], [5, 5], [0, 5], [0, 0]];
  const hole = [[1, 1], [1, 2], [2, 2], [1, 1]];
  const island = [[6, 6], [8, 6], [7, 8], [6, 6]];
  const prior = { type: "GeometryCollection", geometries: [
    { type: "LineString", coordinates: [[5, 0], [6, 6]] },
    { type: "Polygon", coordinates: [shell, hole] },
    { type: "GeometryCollection", geometries: [
      { type: "Point", coordinates: [5, 0] },
      { type: "MultiPolygon", coordinates: [[island]] }
    ] }
  ] };
  expect(areaPolygons(prior)).toEqual([[shell, hole], [island]]);
  expect(areaPolygons({ type: "MultiPolygon", coordinates: [] })).toEqual([]);
});

it("keeps a survey caution on the exact observation, including a published zero", async () => {
  const flagged = { ...area, cmhc_metrics: { ...area.cmhc_metrics!, vacancy_rate: 0,
    vacancy_rate_source: "survey_zone" as const, rms_cautions: ["vacancy_rate" as const, "average_rent_2br" as const] } };
  const props = { ...flagged, value: 0 };
  expect(buildTooltipHtml(props, "vacancy_rate")).toContain("CMHC grade D");
  expect(buildTooltipHtml({ ...props, cmhc_metrics: JSON.stringify(flagged.cmhc_metrics) }, "vacancy_rate")).toContain("use with caution");
  expect(buildTooltipHtml(props, "average_rent_total")).not.toContain("grade D");
  expect(buildTooltipHtml({ ...props, value: null }, "vacancy_rate")).not.toContain("grade D");
  const rows = buildGeographyExportRows("census_tract", area.metrics, flagged.cmhc_metrics, 2025);
  expect(rows.filter(row => row[4].includes("grade D")).map(row => row[0])).toEqual(["Vacancy rate", "2-bedroom rent"]);
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ items: [{ geoid: area.geoid, observations: [flagged.cmhc_metrics] }] })));
  const result = await reportData({ map, areas: [flagged] }, options, new AbortController().signal);
  const cells = result.groups.flatMap(group => group.rows.map(row => row.values[0]));
  expect(cells).toEqual(expect.arrayContaining(["$1,500 zone", "$2,100 parent*", "0.0% zone*"]));
  const points = buildTrendSeries({ items: [{ geoid: area.geoid, observations: [
    { year: 2024, vacancy_rate: 0, vacancy_rate_source: "municipality", rms_cautions: ["vacancy_rate"] },
    { year: 2025, vacancy_rate: 1.2, vacancy_rate_source: "municipality" }
  ] }] }, [area], "municipality", { metric: "vacancy_rate", open: true, frequency: "annual" })[0].points;
  expect(points.find(point => point.period === "2024")?.warning).toContain("with caution");
  expect(points.find(point => point.period === "2025")?.warning).toContain("prior year");
  expect(points.find(point => point.period === "2025")?.source).not.toContain("grade D");
  expect(points.at(-1)).toMatchObject({ period: "2026", value: null, yoy: null });
});

it("reports one source per field and never requests TRREB data for tracts", async () => {
  const fetch = vi.fn(async () => Response.json({ items: [{ geoid: area.geoid, observations: [{ year: 2025, housing_starts_total: 0, starts_source: "official" }] }] }));
  vi.stubGlobal("fetch", fetch);
  const result = await reportData({ map, areas: [area] }, options, new AbortController().signal);
  expect(result.archive).toBe(false);
  expect(result.view).toMatchObject({ metric: "housing_starts_total", period: "2025" });
  expect(result.series[0].points.at(-1)?.value).toBe(0);
  const cells = result.groups.flatMap(group => group.rows.map(row => row.values[0]));
  expect(cells).toEqual(expect.arrayContaining(["10 split", "$1,500 zone", "$2,100 parent", "0", "—"]));
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(fetch).toHaveBeenCalledWith(expect.stringContaining("/api/history?"), expect.anything());
});

it("keeps a monthly resale selection separate from the open lease quarter and dashboard year", () => {
  const municipal = { ...map, metadata: { ...map.metadata, geography_type: "municipality" as const } };
  const config = reportPeriods(municipal, { ...options, trend: { open: true, frequency: "quarterly", metric: "rent_one", period: "2024-Q4" } });
  expect(config.salePeriod).toBe("2024-03");
  expect(config.leasePeriod).toBe("2024-Q4");
  expect(config.view.metric).toBe("rent_one");
});

it("refuses historical values if the returned areas do not match the requested order", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ items: [{ geoid: "other", observations: [] }] })));
  await expect(reportData({ map, areas: [area] }, options, new AbortController().signal)).rejects.toThrow(/coverage/);
});

it.each([[2025, 2025], [2027], [2017]])("rejects repeated or out-of-range dates, including %s", async (...years) => {
  const observations = years.map(year => ({ year, housing_starts_total: 3 }));
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ items: [{ geoid: area.geoid, observations }] })));
  await expect(reportData({ map, areas: [area] }, options, new AbortController().signal)).rejects.toThrow(/period/);
});

it("keeps the selected lease rent and identifies an unavailable supplementary resale report", async () => {
  const municipal = { ...map, metadata: { ...map.metadata, geography_type: "municipality" as const } };
  const city = { ...area, geoid: "3524001", type: "municipality" };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.includes("frequency=quarterly")
    ? Response.json({ items: [{ geoid: city.geoid, observations: [
        { period: "2024-Q4", leased: 281, rent_two: 2915, source_area: "Oakville", warning: "Check totals" }
      ] }] })
    : new Response(null, { status: 503 })));
  const result = await reportData({ map: municipal, areas: [city] }, {
    ...options, trend: { open: true, metric: "rent_two", frequency: "quarterly", period: "2024-Q4" }
  }, new AbortController().signal);
  expect(result.groups.at(-1)?.rows.at(-1)).toEqual({ name: "2-bedroom lease rent", values: ["$2,915"] });
  expect(result.notices).toEqual([expect.stringContaining("TRREB resale figures for Mar 2024"), "Q4 2024 · Check totals"]);
});

it("uses only the public HTTPS origin in share cards, sitemaps and reports", () => {
  expect(publicOrigin()).toBe("https://civicscope-gold.vercel.app");
  expect(publicOrigin("https://example.org/")).toBe("https://example.org");
  for (const bad of ["http://example.org", "https://example.org/foo", "https://user@example.org", "data:text/plain,x", "https://example.org/?q=abc"]) {
    expect(() => publicOrigin(bad)).toThrow();
  }
});
