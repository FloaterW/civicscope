import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { SavedViews } from "@/components/SavedViews";
import { changeViews, MAX_VIEWS, readViews, viewHref } from "@/lib/saved-views";

let raw: string | null;
const href = viewHref("?level=municipality&metric=population&geoid=3520005");
beforeEach(() => {
  raw = null;
  vi.stubGlobal("window", { localStorage: {
    getItem: () => raw, setItem: (_: string, text: string) => { raw = text; }
  } });
});
afterEach(() => vi.unstubAllGlobals());

function renderView(search: string) {
  changeViews({ save: { name: "Research", href: viewHref(search) } });
  return renderToStaticMarkup(createElement(SavedViews, { onDismiss: () => {} }));
}

it("identifies the map year, lease trend and independent resale month in a saved view", () => {
  const html = renderView("?level=municipality&metric=housing_starts_total&year=2019&geoid=3524001&compare=3524001,3518039&trend=rent_two&trend_frequency=quarterly&trend_period=2024-Q4&resale_year=2020&resale_month=2&resale_open=1");
  expect(html).toContain("Housing starts (2019) · Municipalities · 3524001 · 2 pinned");
  expect(html).toContain("2-bedroom lease rent trend (Q4 2024) · TRREB resale (Feb 2020)");
});

it("shows a live trend's latest period without exposing dormant resale settings on tracts", () => {
  const html = renderView("?level=census_tract&metric=population&geoid=5350430.03&trend=vacancy_rate&resale_year=2025&resale_open=1");
  expect(html).toContain("Population · Census tracts · 5350430.03 · Vacancy rate trend (latest)");
  expect(html).not.toContain("TRREB resale");
});

it("saves only validated CivicScope parameters, preserving the complete comparison and research dates", () => {
  const link = viewHref("?geoid=3520005&level=municipality&metric=vacancy_rate&year=2024&compare=3520005,3524001,3524001&resale_year=2025&resale_month=10&resale_open=1&trend=vacancy_rate&trend_frequency=annual&trend_period=2022&email=private&other=anything");
  changeViews({ save: { name: "  Toronto  ", href: link } });
  const [view] = readViews();
  expect(view).toEqual({ name: "Toronto", href: link });
  expect(link).toContain("compare=3520005%2C3524001");
  expect(link).toContain("resale_month=10");
  expect(link).toContain("trend_period=2022");
  expect(link).toContain("year=2024");
  expect(link).toMatch(/#trends$/);
  expect(raw).not.toMatch(/private|email|other|anything/);
  expect(changeViews({ remove: view })).toEqual([]);
});

it("preserves another tab's changes and rejects duplicate names or unbounded storage", () => {
  changeViews({ save: { name: "A", href } });
  expect(() => changeViews({ save: { name: "a", href } })).toThrow(RangeError);
  raw = JSON.stringify(Array.from({ length: MAX_VIEWS }, (_, i) => ({ name: String(i), href })));
  expect(() => changeViews({ save: { name: "new", href } })).toThrow(RangeError);
  expect(readViews()).toHaveLength(MAX_VIEWS);
});

it.each(["not-json", "{}", "[{}]", '[{"name":"remote","href":"//example.org"}]', '[{"name":"script","href":"javascript:void(0)"}]'])("never navigates to or silently overwrites invalid storage %s", bad => {
  raw = bad;
  expect(() => readViews()).toThrow();
  expect(() => changeViews({ save: { name: "Safe", href } })).toThrow();
  expect(raw).toBe(bad);
});
