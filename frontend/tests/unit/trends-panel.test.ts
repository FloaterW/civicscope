import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { HistoricalTrends } from "@/components/HistoricalTrends";
import { TrendResults } from "@/components/trends/TrendResults";
import { axisLabel, changeLabel, periodLabel, trendRows, valueLabel } from "@/components/trends/presentation";
import type { TrendPoint, TrendSeries, TrendView } from "@/lib/trend-model";
import { trrebReportHref } from "@/lib/trreb-links";

const point = (period: string, value: number | null): TrendPoint => ({
  period, value, yoy: null, source: "CMHC · estimated from parent tract"
});
const view: TrendView = { open: true, metric: "housing_starts_total", frequency: "annual" };
const sample: TrendSeries = { geoid: "001", name: "Example", points: [point("2024", 10), point("2025", 0)] };

describe("historical trend presentation", () => {
  it("aligns rows by reporting period even with missing observations and published zeros", () => {
    const rows = trendRows([
      { ...sample, points: [point("2025", 0), point("2023", 10)] },
      { ...sample, geoid: "002", points: [point("2024", 5), point("2025", null)] }
    ]);
    expect(rows.map(row => [row.period, ...row.values])).toEqual([
      ["2023", 10, null], ["2024", null, 5], ["2025", 0, null]
    ]);
  });

  it("uses unambiguous dates and distinguishes a rate difference from a percent change", () => {
    expect(periodLabel("2020-01")).toBe("Jan 2020");
    expect(periodLabel("2025-12")).toBe("Dec 2025");
    expect(periodLabel("2026-Q3")).toBe("Q3 2026");
    expect(periodLabel("2025")).toBe("2025");
    expect(valueLabel(1212345, "currency")).toBe("$1,212,345");
    expect(axisLabel(1_200_000, "currency")).toBe("$1.2M");
    expect(axisLabel(900_000, "currency")).toBe("$900K");
    expect(valueLabel(1, "days")).toBe("1 day");
    expect(valueLabel(12, "days")).toBe("12 days");
    expect(valueLabel(2, "percent")).toBe("2.0%");
    expect(changeLabel(0.5, "percent")).toBe("+0.5 pp");
    expect(changeLabel(-1.59, "currency")).toBe("-1.6%");
    expect(changeLabel(0, "count")).toBe("0.0%");
  });

  it("shows provenance and an explicit empty state instead of a fabricated line", () => {
    const data = [{ ...sample, points: [point("2025", null)] }];
    const html = renderToStaticMarkup(createElement(TrendResults, { data, view, onSelect() {} }));
    expect(html).toContain("No values were published");
    expect(html).toContain("Not available");
    expect(html).not.toContain('data-testid="trend-plot"');
    const withData = renderToStaticMarkup(createElement(TrendResults, { data: [sample], view, onSelect() {} }));
    expect(withData).toContain("estimated from parent tract");
    expect(withData).toContain("Calendar-year totals");
  });

  it("links only to valid TRREB PDFs and replaces old fragments without changing the query", () => {
    expect(trrebReportHref("https://public.trreb.ca/watch.PDF?version=1#page=3", 5))
      .toBe("https://public.trreb.ca/watch.PDF?version=1#page=5");
    expect(trrebReportHref("https://www.trreb.ca/watch.pdf")).toBe("https://www.trreb.ca/watch.pdf");
    for (const source of ["invalid", "http://trreb.ca/watch.pdf", "https://trreb.ca/watch?file=watch.pdf",
      "https://trreb.ca.example.org/watch.pdf", "https://other@trreb.ca/watch.pdf", "https://trreb.ca:8181/watch.pdf"]) {
      expect(trrebReportHref(source, 2)).toBeUndefined();
    }
    for (const page of [0, -1, 1.5, NaN]) expect(trrebReportHref("https://trreb.ca/watch.pdf", page)).toBeUndefined();
  });

  it("deduplicates source reports and quality notices for just the selected period", () => {
    const data = ["West", "East"].map(name => ({
      name, geoid: name, points: [
        { ...point("2023-Q3", 5), warning: "Previous warning" },
        { ...point("2024-Q3", 10), warning: "Selected warning", source: "TRREB · apartments · " + name,
          sourceUrl: "https://trreb.ca/rental.pdf", page: 2, yoy: 100 }
      ]
    }));
    const html = renderToStaticMarkup(createElement(TrendResults, { data, onSelect() {},
      view: { open: true, metric: "leased", frequency: "quarterly", period: "2024-Q3" }
    }));
    expect(html.match(/Selected warning/g)).toHaveLength(1);
    expect(html.match(/rental.pdf/g)).toHaveLength(1);
    expect(html).toContain('href="https://trreb.ca/rental.pdf#page=2"');
    expect(html).not.toContain("Previous warning");
    expect(html).toContain("Q3 2024 report, p. 2");
    expect(html).toContain("+100.0%");
  });

  it("withholds stale chart values and disables exports on failed or pending loads", () => {
    for (const error of [null, "History failed"]) {
      const html = renderToStaticMarkup(createElement(HistoricalTrends, {
        view, areas: [sample], data: [sample], level: "census_tract", trrebEnabled: false,
        loading: !error, error, onChange() {}, onRetry() {}
      }));
      expect(html).toContain(error ? "Retry historical trends" : "Loading historical trends");
      expect(html).toContain("disabled=\"\"");
      expect(html).not.toContain("TRREB");
      expect(html).not.toContain("Trend period");
    }
  });

  it("waits for comparison areas before offering empty-state guidance", () => {
    const html = renderToStaticMarkup(createElement(HistoricalTrends, {
      view, areas: [], data: null, level: "municipality", trrebEnabled: true,
      loading: true, error: null, onChange() {}, onRetry() {}
    }));
    expect(html).toContain("Loading historical trends");
    expect(html).not.toContain("Select an area on the map");
  });
});
