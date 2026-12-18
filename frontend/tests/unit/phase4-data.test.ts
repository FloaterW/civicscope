import { afterEach, describe, expect, it, vi } from "vitest";
import { GET as history } from "@/app/api/trreb-archive/history/route";
import { GET as resale } from "@/app/api/trreb-archive/resale/[geoid]/route";
import { buildDashboardUrl, parseDashboardUrl } from "@/lib/dashboard-url";
import { TREND_METRICS, type TrendView } from "@/lib/trend-model";
import { buildTrendSeries, trendCsv, yearOverYear, type HistoryResponse } from "@/lib/trends";
import monthly from "@/data/trreb-resale-2026.json";
import quarterly from "@/data/trreb-rental-2020-2026.json";

afterEach(() => vi.unstubAllEnvs());

const url = "https://example.test/api/trreb-archive/";
const get = (query: string) => history(new Request(url + "history?" + query));
const toronto = { name: "Toronto", geoid: "3520005" };
const brock = { name: "Brock", geoid: "3518039" };

describe("historical dashboard state", () => {
  it("links directly to the opened panel and preserves unrelated anchors", () => {
    const state = parseDashboardUrl("?trend=leased&trend_period=2026-Q3");
    const path = buildDashboardUrl("https://example.test/", state);
    expect(path).toMatch(/#trends$/);
    expect(buildDashboardUrl("https://example.test/#map", state)).toMatch(/#map$/);
    expect(buildDashboardUrl("https://example.test" + path, {
      ...state, trend: { ...state.trend!, open: false }
    })).not.toContain("#trends");
  });

  it("preserves a report selection, comparison, trend and other URL state independently", () => {
    const query = "?resale_year=2026&resale_month=11&compare=3520005,3518039&trend=rent_one&trend_period=2025-Q2&campaign=abc";
    const initial = parseDashboardUrl(query);
    expect(initial.trend).toEqual({ open: true, metric: "rent_one", frequency: "quarterly", period: "2025-Q2" });
    expect(initial.resale).toEqual({ expanded: false, year: 2026, month: 11 });
    const href = new URL(buildDashboardUrl("https://example.test/" + query + "#here", {
      level: "municipality", metric: "population"
    }), url);
    expect(href.hash).toBe("#here");
    expect(href.searchParams.get("campaign")).toBe("abc");
    expect(parseDashboardUrl(href.search)).toMatchObject({ trend: initial.trend, resale: initial.resale, compareIds: initial.compareIds });
    const collapsed = buildDashboardUrl(href.href, { ...initial, trend: { ...initial.trend!, open: false } });
    expect(collapsed).not.toContain("trend");
    expect(buildDashboardUrl(href.href, { level: "census_tract", metric: "population" })).not.toContain("trend");
  });

  it("cannot convert a partial year to an annual result or invent report periods", () => {
    expect(parseDashboardUrl("?resale_year=2026&resale_month=12").resale).toBeUndefined();
    expect(parseDashboardUrl("?trend=__proto__").trend).toBeUndefined();
    expect(parseDashboardUrl("?trend=median_price&level=census_tract").trend).toBeUndefined();
    expect(parseDashboardUrl("?trend=sales&trend_frequency=monthly&trend_period=2026-12").trend?.period).toBeUndefined();
    expect(parseDashboardUrl("?trend=rent_two&trend_frequency=annual&trend_period=2026-Q4").trend)
      .toEqual({ metric: "rent_two", frequency: "quarterly", open: true });
  });
});

describe("reviewed TRREB series", () => {
  it.each(["", "frequency=annual", "ids=3520005&frequency=daily", "ids=3520005,3520005&frequency=annual",
    "ids=3520005&frequency=annual&frequency=monthly", "ids=3520005&ids=3518039&frequency=annual",
    "ids=5350400.16&frequency=quarterly", "ids=3518001,3518005,3518009,3518013,3520005,3524001,3524002&frequency=annual"])
  ("rejects invalid queries %s", async query => expect((await get(query)).status).toBe(422));

  it("rejects unknown areas without partial data and supports the emergency switch", async () => {
    expect((await get("ids=3520005,9999999&frequency=monthly")).status).toBe(404);
    vi.stubEnv("TRREB_ARCHIVE_DISABLED", "1");
    expect((await get("ids=3520005&frequency=quarterly")).status).toBe(404);
  });

  it("retains the approved values for all 275 new monthly and 661 quarterly observations", async () => {
    const ids = [...new Set(monthly.observations.map(row => row.geoid))];
    expect(ids).toHaveLength(25);
    for (const frequency of ["monthly", "quarterly"]) {
      const input = frequency === "monthly" ? monthly.observations : quarterly.observations;
      const output = [];
      for (let i = 0; i < ids.length; i += 6) {
        const batch = ids.slice(i, i + 6);
        const response = await get(`ids=${batch.join(",")}&frequency=${frequency}`);
        expect(response.headers.get("cache-control")).toBe("no-store");
        const { items, periods } = await response.json();
        expect(periods).toHaveLength(frequency === "monthly" ? 83 : 27);
        expect(items.map((item: { geoid: string }) => item.geoid)).toEqual(batch);
        for (const item of items) {
          for (const row of item.observations) {
            if (frequency === "monthly" && row.period < "2026") continue;
            output.push(row);
            const original = input.find(x => x.period === row.period && x.geoid === item.geoid)!;
            expect(row.source_area).toBe(original.source_area);
            expect(row.source_url).toBe(original.source_url);
            expect(Boolean(row.warning)).toBe(original.warnings.length > 0);
            if ("bedrooms" in original) {
              expect(row.leased).toBe(original.total_leased);
              for (const cell of original.bedrooms) expect(row["rent_" + cell.bedroom]).toBe(cell.average_rent);
            } else {
              expect(row).toMatchObject({ sales: original.sales, property_days: original.property_days, median_price: original.median_price });
            }
          }
        }
      }
      expect(output).toHaveLength(frequency === "monthly" ? 275 : 661);
    }
  });

  it("keeps the actual regional discrepancy on the affected rows and in trend exports", async () => {
    const ids = "3524002,3524015,3524009,3524001,3520005";
    const history = await (await get(`ids=${ids}&frequency=quarterly`)).json();
    const view: TrendView = { open: true, metric: "leased", frequency: "quarterly" };
    const areas = ids.split(",").map(geoid => ({ geoid, name: geoid }));
    const data = buildTrendSeries(history, areas, "municipality", view);
    const flagged = data.flatMap(area => area.points.filter(point => point.warning));
    expect(flagged.map(p => p.value)).toEqual([94, 1, 87, 281]);
    for (const point of flagged) {
      expect(point.period).toBe("2024-Q4");
      expect(point.warning).toContain("Halton Region");
      expect(point.warning).toContain("1,272 vs 1,172 listings");
      expect(point.warning).toContain("474 vs 463 leases");
    }
    expect(trendCsv(view, data)).toContain("474 vs 463 leases");
    const annual = await (await get("ids=3518039&frequency=annual")).json();
    const [series] = buildTrendSeries(annual, [brock], "municipality", { ...view, metric: "sales", frequency: "annual" });
    const note = series.points.find(p => p.period === "2023")?.warning;
    expect(note).toContain("Durham Region");
    expect(note).toContain("new listings");
  });

  it("uses revised annual sales, with no synthetic 2026 total", async () => {
    const annual = (await (await get("ids=3520005&frequency=annual")).json()).items[0].observations;
    expect(annual).toHaveLength(6);
    expect(annual.at(-1)).toMatchObject({ period: "2025", sales: 23196, median_price: 855000 });
    const read = (month: number) => resale(new Request(url + "resale/3520005?year=2026&month=" + month), { params: Promise.resolve({ geoid: "3520005" }) });
    expect(await (await read(11)).json()).toMatchObject({ period: "2026-11", sales: 1752, median_price: 812500, property_days: 50 });
    expect((await read(12)).status).toBe(422);
  });
});

describe("calendar comparisons and downloads", () => {
  it("uses the matching month, no sequential change, no divide-by-zero and vacancy in points", async () => {
    const history = await (await get("ids=3520005&frequency=monthly")).json();
    const [area] = buildTrendSeries(history, [toronto], "municipality", { open: true, metric: "sales", frequency: "monthly" });
    expect(area.points.at(-1)).toMatchObject({ value: 1752, yoy: -8.368201 });
    expect(area.points[11].yoy).toBeNull();
    expect(yearOverYear(0, 20, "leased")).toBe(-100);
    expect(yearOverYear(2, 0, "leased")).toBeNull();
    expect(yearOverYear(2, 0, "vacancy_rate")).toBe(2);
    expect(yearOverYear(2.3, 2.1, "vacancy_rate")).toBe(0.2);
  });

  it("separates omitted areas from zero leases and unavailable rents", async () => {
    const history = await (await get("ids=3518039,3520005&frequency=quarterly")).json();
    const view: TrendView = { open: true, metric: "leased", frequency: "quarterly" };
    const [local, city] = buildTrendSeries(history, [brock, toronto], "municipality", view);
    expect(local.points).toHaveLength(27);
    expect(local.points.at(-2)).toMatchObject({ period: "2026-Q2", value: null });
    expect(local.points.at(-1)).toMatchObject({ period: "2026-Q3", value: 0, yoy: null });
    expect(city.points.at(-1)?.value).toBe(15917);
    const [localRent, cityRent] = buildTrendSeries(history, [brock, toronto], "municipality", { ...view, metric: "rent_one" });
    expect(localRent.points.at(-1)?.value).toBeNull();
    expect(cityRent.points.at(-1)).toMatchObject({ value: 2382, yoy: -0.75 });
    const csv = trendCsv(view, [local, city]);
    expect(csv.split("\n")).toHaveLength(55);
    expect(csv).toContain('"2026-Q2","","count"');
    expect(csv).toContain('"2026-Q3","0","count","","percent"');
    expect(csv).toContain("rental_report_Q3-2026.pdf");
    expect(csv).not.toContain("CMHC");
  });

  it("preserves CMHC methods, empty periods, negatives and formula safety", () => {
    const history: HistoryResponse = { items: [{ geoid: "5350400.16", observations: [
      { year: 2020, housing_completions: 1, completions_source: "official" },
      { year: 2022, housing_completions: 5, completions_source: "estimated_parent" },
      { year: 2023, housing_completions: 4, completions_source: "estimated" }
    ] }] };
    const view: TrendView = { open: true, metric: "housing_completions", frequency: "annual" };
    const [area] = buildTrendSeries(history, [{ geoid: "5350400.16", name: "=1+1" }], "census_tract", view);
    expect(area.points[4].yoy).toBeNull();
    expect(area.points[4].warning).toBeUndefined();
    expect(area.points[5].yoy).toBe(-20);
    expect(area.points[5].warning).toContain("estimation method");
    const csv = trendCsv(view, [area]);
    expect(csv).toContain("'=1+1");
    expect(csv).toContain('"-20"');
    expect(csv).toContain("estimated from parent tract");
    expect(csv).toContain("estimated from municipality");
    expect(csv).toContain(TREND_METRICS[view.metric].label);
  });
});
