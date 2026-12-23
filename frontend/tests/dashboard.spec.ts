import { readFile } from "node:fs/promises";

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const API_BASE = (process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");

type MapFeaturePayload = {
  geometry: {
    type: string;
    coordinates: unknown;
  };
  properties: {
    geoid: string;
    name: string;
    bbox: number[];
    metrics: {
      median_income: number | null;
      median_rent: number | null;
      rent_burden_pct: number | null;
      affordability_index: number | null;
      data_quality?: Record<string, string>;
    };
  };
};

type MapPayload = {
  type: "FeatureCollection";
  metadata: {
    domain: {
      min: number | null;
      max: number | null;
    };
    geography_type: "municipality" | "census_tract";
    data_quality: {
      metric_status: "official" | "derived" | "estimated" | "mixed" | "zone" | "unavailable";
      label: string;
    };
  };
  features: MapFeaturePayload[];
};

test.describe("CivicScope dashboard regressions", () => {
  test("Toronto tenure uses the official owner and renter universe on cold load and reload", async ({ page }, testInfo) => {
    await blockExternalMapAssets(page);
    await page.goto("/?level=municipality&metric=population&geoid=3520005");
    for (const load of ["cold", "reload"]) {
      if (load === "reload") await page.reload();
      const panel = page.getByTestId("detail-panel");
      await expect(panel).toContainText("Toronto");
      const stock = panel.locator('[data-topic="stock"]');
      await stock.locator("summary").click();
      await expect(stock.getByText("Owner", { exact: true }).locator("..")).toContainText("51.9%");
      await expect(stock.getByText("Renter", { exact: true }).locator("..")).toContainText("48.1%");
      await stock.screenshot({ path: testInfo.outputPath(`toronto-tenure-${load}.png`) });
    }
  });

  test("metric changes preserve a shared geography while map data is still loading", async ({ page }) => {
    await blockExternalMapAssets(page);
    let releaseMap!: () => void;
    const mapGate = new Promise<void>(resolve => { releaseMap = resolve; });
    await page.route(`${API_BASE}/api/map-data?**`, async route => {
      await mapGate;
      await route.continue();
    });
    try {
      await page.goto("/?level=municipality&metric=population&geoid=3520005");
      const metric = page.getByRole("combobox", { name: "Map metric", exact: true });
      await expect(metric).toBeEnabled();
      await expect(page.getByTestId("civic-map")).toHaveAttribute("aria-busy", "true");
      await metric.selectOption("rent_burden_pct");
      await expect(page).toHaveURL(/geoid=3520005/);
    } finally {
      releaseMap();
    }
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-selected-geoid", "3520005");
    await expect(page.getByTestId("detail-panel")).toContainText("Toronto");
    await page.reload();
    await expect(page.getByRole("combobox", { name: "Map metric", exact: true })).toHaveValue("rent_burden_pct");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-selected-geoid", "3520005");
    await expect(page).toHaveURL(/geoid=3520005/);
  });

  test("geography changes clear a shared geography while map data is still loading", async ({ page }) => {
    await blockExternalMapAssets(page);
    let releaseMap!: () => void;
    const mapGate = new Promise<void>(resolve => { releaseMap = resolve; });
    await page.route(`${API_BASE}/api/map-data?**`, async route => {
      await mapGate;
      await route.continue();
    });
    try {
      await page.goto("/?level=municipality&metric=population&geoid=3520005");
      const tracts = page.getByRole("button", { name: "Census tracts", exact: true });
      await expect(tracts).toBeEnabled();
      await expect(page.getByTestId("civic-map")).toHaveAttribute("aria-busy", "true");
      await tracts.click();
      await expect(page).toHaveURL(/level=census_tract/);
      await expect(page).not.toHaveURL(/geoid=/);
    } finally {
      releaseMap();
    }
    const map = page.getByTestId("civic-map");
    await expect(map).toHaveAttribute("data-geography-type", "census_tract");
    await expect(map).toHaveAttribute("aria-busy", "false");
    await expect(map).toHaveAttribute("data-selected-geoid", "");
    await page.reload();
    await expect(map).toHaveAttribute("data-geography-type", "census_tract");
    await expect(map).toHaveAttribute("aria-busy", "false");
    await expect(map).toHaveAttribute("data-selected-geoid", "");
    await expect(page).not.toHaveURL(/geoid=/);
  });

  test("map data API returns usable GTA municipality polygons with official metrics", async ({ request }) => {
    const response = await request.get(`${API_BASE}/api/map-data?metric=rent_burden&detail=display`);
    expect(response.ok(), await response.text()).toBeTruthy();

    const payload = (await response.json()) as MapPayload;
    expect(payload.type).toBe("FeatureCollection");
    expect(payload.metadata.geography_type).toBe("municipality");
    expect(payload.metadata.data_quality.metric_status).toBe("official");
    expect(payload.features).toHaveLength(25);
    expect(payload.metadata.domain.min).toBeGreaterThan(20);
    expect(payload.metadata.domain.max).toBeLessThan(60);

    for (const feature of payload.features) {
      expect(["Polygon", "MultiPolygon"]).toContain(feature.geometry.type);
      expect(feature.properties.bbox).toHaveLength(4);
      expect(feature.properties.bbox.every(Number.isFinite)).toBe(true);
      expect(countCoordinatePairs(feature.geometry.coordinates)).toBeGreaterThan(8);
      expect(feature.properties.metrics.median_income).toBeGreaterThan(0);
      expect(feature.properties.metrics.median_rent).toBeGreaterThan(0);
      expect(feature.properties.metrics.rent_burden_pct).toBeGreaterThan(0);
      expect(feature.properties.metrics.affordability_index).toBeGreaterThan(0);
    }
  });

  test("geography level selector loads census tract map data and tract search", async ({ page }) => {
    await blockExternalMapAssets(page);

    await page.goto("/");
    await page.getByRole("button", { name: "Census tracts" }).click();

    const map = page.getByTestId("civic-map");
    await expect(page.getByText("Rent burden by census tract")).toBeVisible();
    await expect(page.getByTestId("summary-panel")).toContainText("1,338 GTA census tracts");
    // The refreshed Census archive supplies published values wherever reported;
    // unavailable values stay unavailable, without claiming estimates exist.
    await expect(
      page.getByTestId("data-quality-badge").filter({ hasText: "Official tract metrics" })
    ).toHaveCount(1);
    await expect(map).toHaveAttribute("data-geography-type", "census_tract", { timeout: 30000 });
    await expect(map).toHaveAttribute("data-feature-count", "1338", { timeout: 30000 });
    await expect(page.getByTestId("detail-panel")).toContainText("Estimated and unavailable tract values are labeled");

    await page.getByTestId("geography-search").fill("5350001.00");
    const tractResult = page.getByRole("option").filter({ hasText: "5350001.00" });
    await expect(tractResult).toHaveCount(1);
    await tractResult.click();

    await expect(page.getByTestId("detail-panel")).toContainText("Toronto census tract 0001.00");
    await expect(page.getByTestId("detail-panel")).not.toContainText("No data");
    await expect(map).toHaveAttribute("data-selected-geoid", "5350001.00");
  });

  test("overview renders summary values, map canvas, legend, and comparison chart", async ({ page }) => {
    const consoleErrors: string[] = [];
    page.on("console", (message) => {
      if (message.type() === "error") {
        consoleErrors.push(message.text());
      }
    });
    await blockExternalMapAssets(page);

    await page.goto("/");
    await expect(
      page.getByRole("heading", { name: "Greater Toronto Housing Affordability Explorer" })
    ).toBeVisible();

    const summary = page.getByTestId("summary-panel");
    await expect(summary).toContainText("25 GTA municipalities");
    await expect(summary).toContainText("$1,554");
    await expect(summary).toContainText("40.7%");
    await expect(summary).toContainText("6,711,985");

    const map = page.getByTestId("civic-map");
    await expect(map).toHaveAttribute("data-feature-count", "25");
    // Legend is titled with the active metric and split into quantile classes.
    const legend = page.getByTestId("map-legend");
    await expect(legend).toContainText("Rent burden");
    await expect(legend.locator("[data-legend-class]").first()).toBeVisible();
    await expect(legend.locator("[data-legend-no-data]")).toContainText("No data");

    const canvas = map.locator("canvas");
    await expect(canvas).toHaveCount(1);
    const canvasBox = await canvas.boundingBox();
    expect(canvasBox).not.toBeNull();
    expect(canvasBox?.width).toBeGreaterThan(320);
    expect(canvasBox?.height).toBeGreaterThan(320);

    const comparison = page.getByTestId("comparison-panel");
    await expect(page.getByText("Loading comparison...")).toHaveCount(0);
    await expect(comparison).toContainText("Toronto");
    await expect(comparison).toContainText("Mississauga");
    await expect(comparison.locator(".recharts-bar-rectangle")).toHaveCount(5);
    await expect(page.getByTestId("detail-panel")).not.toContainText("No data");

    expect(consoleErrors.filter((message) => !message.includes("Failed to load resource"))).toEqual([]);
  });

  test("slow API startup shows an honest loading state instead of zero regions", async ({ page }) => {
    await blockExternalMapAssets(page);
    // Keep every initial read pending until the regional loading message
    // has appeared. A fixed delay can expire between two browser checks.
    const pending = Promise.withResolvers<void>();
    await page.route(`${API_BASE}/api/**`, async route => {
      await pending.promise;
      await route.continue();
    });
    const summary = page.getByTestId("summary-panel");
    const map = page.getByTestId("civic-map");
    try {
      await page.goto("/");
      await expect(map).toHaveAttribute("aria-busy", "true");
      await expect(summary).toContainText("Loading GTA data");
      await expect(summary).not.toContainText("0 GTA municipalities");
      await expect(summary.getByTestId("data-service-status")).toContainText(
        "Still connecting to the CivicScope data service"
      );
    } finally {
      pending.resolve();
    }
    await expect(summary).toContainText("25 GTA municipalities", { timeout: 15_000 });
    await expect(map).toHaveAttribute("aria-busy", "false");
    await expect(page.getByTestId("data-service-status")).toHaveCount(0);
  });

  test("comparison tooltip is dismissed when the viewport changes", async ({ page }) => {
    await blockExternalMapAssets(page);
    // The chart can arrive before the regional snapshot. Keep the pointer
    // over the first bar while that response fills in the cards above it.
    let releaseSummary!: () => void;
    const gate = new Promise<void>(resolve => { releaseSummary = resolve; });
    await page.route(`${API_BASE}/api/summary**`, async route => {
      const response = await route.fetch();
      await gate;
      await route.fulfill({ response });
    });
    await page.goto("/");
    const chart = page.getByTestId("comparison-panel");
    const bar = chart.locator(".recharts-bar-rectangle").first();
    const tooltip = chart.locator(".recharts-tooltip-wrapper");
    const summary = page.getByTestId("summary-panel");
    // Recharts can replace SVG groups during a hover. Look up and measure
    // the current bar in one browser task so a detached group can't report
    // a zero rectangle between the locator lookup and the measurement.
    const top = () => page.evaluate(() => {
      const current = document.querySelector('[data-testid="comparison-panel"] .recharts-bar-rectangle');
      const rect = current?.getBoundingClientRect();
      if (!rect || !rect.width || !rect.height) throw new Error("Comparison bar is missing or collapsed");
      return rect.top + window.scrollY;
    });
    let initial!: number;
    try {
      await expect(summary).toContainText("Loading GTA data");
      await expect(bar).toBeVisible();
      await bar.hover();
      await expect(tooltip).toContainText("Toronto");
      await expect(tooltip).toBeVisible();
      initial = await top();
      await expect(page.getByTestId("data-service-status")).toBeVisible();
      await expect(page.getByTestId("civic-map")).toHaveAttribute("aria-busy", "false");
      expect(Math.abs(await top() - initial)).toBeLessThan(1);
    } finally {
      releaseSummary();
    }
    await expect(summary).toContainText("25 GTA municipalities");
    expect(Math.abs(await top() - initial)).toBeLessThan(1);
    await expect(tooltip).toBeVisible();
    await expect(tooltip).toContainText("Toronto");

    await page.setViewportSize({ width: 390, height: 844 });
    await expect(tooltip).toBeHidden();
    const dimensions = await page.evaluate(() => ({
      clientWidth: document.documentElement.clientWidth,
      scrollWidth: document.documentElement.scrollWidth
    }));
    expect(dimensions.scrollWidth).toBeLessThanOrEqual(dimensions.clientWidth);
  });

  test("metric information stays inside a phone viewport and dismisses cleanly", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await blockExternalMapAssets(page);
    await page.goto("/");
    await expect(page.getByTestId("summary-panel")).toContainText("25 GTA municipalities");

    const trigger = page
      .getByRole("button", { name: "What is Affordability index?" })
      .first();
    await trigger.click();
    const tooltip = page.getByRole("tooltip");
    await expect(tooltip).toBeVisible();

    const bounds = await tooltip.boundingBox();
    const viewport = await page.evaluate(() => ({
      clientWidth: document.documentElement.clientWidth,
      scrollWidth: document.documentElement.scrollWidth
    }));
    expect(bounds).not.toBeNull();
    expect(bounds?.x).toBeGreaterThanOrEqual(0);
    expect((bounds?.x ?? 0) + (bounds?.width ?? 0)).toBeLessThanOrEqual(
      viewport.clientWidth
    );
    expect(viewport.scrollWidth).toBeLessThanOrEqual(viewport.clientWidth);

    await page.keyboard.press("Escape");
    await expect(tooltip).toBeHidden();
    await trigger.click();
    await expect(tooltip).toBeVisible();
    await page.getByRole("heading", { name: "GTA housing data map" }).click();
    await expect(tooltip).toBeHidden();
  });

  test("municipality search selects Toronto without losing local metrics", async ({ page }) => {
    await blockExternalMapAssets(page);

    await page.goto("/");
    await expect(page.getByTestId("summary-panel")).toContainText("25 GTA municipalities");

    await page.getByTestId("geography-search").fill("Toronto");
    const torontoResult = page.getByRole("option").filter({ hasText: "3520005" });
    await expect(torontoResult).toHaveCount(1);
    await torontoResult.click();

    await expect(page.getByTestId("summary-panel")).toHaveCount(0);
    await expect(page.getByTestId("detail-panel")).toContainText("Toronto");
    await expect(page.getByTestId("detail-panel")).not.toContainText("No data");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-selected-geoid", "3520005");
  });

  test("search results dismiss outside and Escape preserves the user's query", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/");
    await expect(page.getByTestId("dashboard-root")).toHaveAttribute("data-url-state-ready", "true");
    const search = page.getByTestId("geography-search");

    await search.fill("Toronto");
    await expect(page.getByRole("option").filter({ hasText: "3520005" })).toBeVisible();
    // The full-width toolbar's dropdown legitimately overlays the map heading.
    // Exercise an actual outside click, not a click through the open dropdown.
    await page.getByRole("heading", { level: 1 }).click();
    await expect(page.getByRole("listbox")).toHaveCount(0);
    await expect(search).toHaveValue("Toronto");

    await search.focus();
    await expect(page.getByRole("option").filter({ hasText: "3520005" })).toBeVisible();
    await search.press("Escape");
    await expect(page.getByRole("listbox")).toHaveCount(0);
    await expect(search).toHaveValue("Toronto");
    await expect(search).toBeFocused();
  });

  test("a slower stale search response cannot replace newer results", async ({ page }) => {
    await page.addInitScript(() => {
      const nativeFetch = window.fetch.bind(window);
      window.fetch = async (input, init) => {
        const requestUrl =
          typeof input === "string"
            ? input
            : input instanceof Request
              ? input.url
              : input.toString();
        if (!requestUrl.includes("/api/geographies?")) {
          return nativeFetch(input, init);
        }

        const query = new URL(requestUrl).searchParams.get("search") ?? "";
        const isOldQuery = query === "old";
        return {
          ok: true,
          status: 200,
          json: () =>
            new Promise((resolve) => {
              window.setTimeout(
                () =>
                  resolve({
                    items: [
                      {
                        id: isOldQuery ? 1 : 2,
                        geoid: isOldQuery ? "old-id" : "new-id",
                        name: isOldQuery ? "Old result" : "New result",
                        type: "municipality",
                        county: null,
                        state: "ON",
                        bbox: [-79.5, 43.5, -79.4, 43.6],
                        geometry_source: "Test fixture"
                      }
                    ]
                  }),
                isOldQuery ? 650 : 40
              );
            })
        } as Response;
      };
    });
    await blockExternalMapAssets(page);
    await page.goto("/");

    const search = page.getByTestId("geography-search");
    await search.fill("old");
    await page.waitForTimeout(230);
    await search.fill("new");
    await expect(page.getByRole("option").filter({ hasText: "New result" })).toBeVisible();
    await page.waitForTimeout(700);
    await expect(page.getByRole("option").filter({ hasText: "New result" })).toBeVisible();
    await expect(page.getByRole("option").filter({ hasText: "Old result" })).toHaveCount(0);
  });

  test("switching between municipalities and census tracts does not produce API errors", async ({ page }) => {
    const apiErrors: string[] = [];
    page.on("response", (response) => {
      if (response.url().includes("/api/") && response.status() >= 400) {
        apiErrors.push(`${response.status()} ${response.url()}`);
      }
    });
    await blockExternalMapAssets(page);

    await page.goto("/");
    const map = page.getByTestId("civic-map");
    await expect(page.getByTestId("summary-panel")).toContainText("25 GTA municipalities");
    await expect(map).toHaveAttribute("data-feature-count", "25");

    await page.getByRole("button", { name: "Census tracts" }).click();
    await expect(map).toHaveAttribute("data-feature-count", "1338", { timeout: 30000 });
    await expect(map).toHaveAttribute("data-geography-type", "census_tract");

    await page.getByRole("button", { name: "Municipalities" }).click();
    await expect(map).toHaveAttribute("data-geography-type", "municipality");
    await expect(map).toHaveAttribute("data-feature-count", "25");

    await page.getByRole("button", { name: "Census tracts" }).click();
    await expect(map).toHaveAttribute("data-geography-type", "census_tract");
    await expect(map).toHaveAttribute("data-feature-count", "1338");

    expect(apiErrors).toEqual([]);
  });

  test("switching geography level with a selection active fires no stale cross-type requests", async ({ page }) => {
    const apiErrors: string[] = [];
    page.on("response", (response) => {
      if (response.url().includes("/api/") && response.status() >= 400) {
        apiErrors.push(`${response.status()} ${response.url()}`);
      }
    });
    await blockExternalMapAssets(page);

    await page.goto("/");
    await page.getByRole("button", { name: "Census tracts" }).click();
    const map = page.getByTestId("civic-map");
    await expect(map).toHaveAttribute("data-geography-type", "census_tract", { timeout: 30000 });

    // Select a census tract, then switch back to municipalities. The stale
    // tract geoid must not be requested under type=municipality (would 404).
    await page.getByTestId("geography-search").fill("5350001.00");
    const result = page.getByRole("option").filter({ hasText: "5350001.00" });
    await expect(result).toHaveCount(1);
    await result.click();
    await expect(map).toHaveAttribute("data-selected-geoid", "5350001.00");

    await page.getByRole("button", { name: "Municipalities" }).click();
    await expect(map).toHaveAttribute("data-geography-type", "municipality", { timeout: 30000 });
    await expect(page.getByTestId("summary-panel")).toContainText("25 GTA municipalities");

    expect(apiErrors).toEqual([]);
  });

  test("metric selector repaints map state and polygon clicks select a municipality", async ({ page }) => {
    await blockExternalMapAssets(page);

    await page.goto("/");
    await expect(page.getByTestId("summary-panel")).toContainText("25 GTA municipalities");

    const map = page.getByTestId("civic-map");
    await expect(map).toHaveAttribute("data-metric", "rent_burden_pct");
    const initialDomainMax = await map.getAttribute("data-domain-max");

    await page.getByLabel("Map metric").selectOption("median_income");
    await expect(page.getByText("Median income by municipality")).toBeVisible();
    await expect(map).toHaveAttribute("data-metric", "median_income");
    await expect(map).not.toHaveAttribute("data-domain-max", initialDomainMax ?? "");
    // Legend retitles to the active metric (quantile classes shown below it).
    await expect(page.getByTestId("map-legend")).toContainText("Median income");

    await page.getByLabel("Map metric").selectOption("population_growth_pct");
    await expect(page.getByText("Population growth by municipality")).toBeVisible();
    await expect(map).toHaveAttribute("data-metric", "population_growth_pct");
    await expect(map).toHaveAttribute("data-domain-max", "44.4");
    await expect(page.getByTestId("map-legend")).toContainText("Population growth");
    await expect(page.getByText("Updating map...")).toHaveCount(0);

    const canvasBox = await map.locator("canvas").boundingBox();
    expect(canvasBox).not.toBeNull();
    await page.mouse.click(
      canvasBox!.x + canvasBox!.width * 0.47,
      canvasBox!.y + canvasBox!.height * 0.67
    );

    await expect(page.getByTestId("detail-panel")).toContainText("Toronto");
    await expect(map).toHaveAttribute("data-selected-geoid", "3520005");
  });

  test("grouped metric selector renders optgroup tags and CMHC metrics", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/");
    await expect(page.getByTestId("summary-panel")).toContainText("25 GTA municipalities");

    const select = page.getByLabel("Map metric");
    const optgroups = select.locator("optgroup");
    await expect(optgroups).toHaveCount(7);
    await expect(optgroups.nth(0)).toHaveAttribute("label", "Census Profile");
    await expect(optgroups.nth(1)).toHaveAttribute("label", "Statistics Canada · July 1");
    await expect(optgroups.nth(2)).toHaveAttribute("label", "CMHC Rental Market");
    await expect(optgroups.nth(3)).toHaveAttribute("label", "CMHC Rent by Bedroom");
    await expect(optgroups.nth(4)).toHaveAttribute("label", "CMHC Construction");
    await expect(optgroups.nth(5)).toHaveAttribute("label", "CMHC Starts by Type");
    await expect(optgroups.nth(6)).toHaveAttribute("label", "Transit Access");

    await select.selectOption("vacancy_rate");
    await expect(page.getByText("Vacancy rate by municipality")).toBeVisible();
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-metric", "vacancy_rate");

    await select.selectOption("transit_score");
    await expect(page.getByText("Transit access score by census tract")).toBeVisible();
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-metric", "transit_score");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-geography-type", "census_tract");
    await expect(page.getByRole("button", { name: "Municipalities" })).toBeDisabled();
    await expect(page.getByRole("button", { name: "Municipalities" })).toHaveAttribute("aria-describedby", "transit-geography-note");
    await expect(page.getByLabel("Census data year", { exact: true })).toHaveCount(0);
    await expect(page.getByTestId("dashboard-toolbar")).toContainText("GTFS snapshot");
    const coverage = page.getByTestId("transit-coverage-notice");
    await expect(coverage).toContainText("Schedules from 9 agencies");
    await expect(coverage).toContainText("TTC");
    await expect(coverage).toContainText("Brampton Transit");
    await expect(coverage).toContainText("UP Express");
    await expect(coverage).toContainText("Oakville Transit");
    await expect(coverage).toContainText("Milton Transit");
    await expect(coverage).toContainText("York Region Transit");
    await expect(coverage).toContainText("2026-12-13 to 2026-12-19");
    await expect(coverage).toContainText("Burlington Transit is excluded");
    await expect(page.getByText(/all GTA transit agencies/i)).toHaveCount(0);
    const comparisonPanel = page.getByTestId("comparison-panel");
    await expect(comparisonPanel.getByText(/^Transit snapshot \d{4}-\d{2}-\d{2}$/)).toBeVisible();
    await expect(comparisonPanel.locator("caption")).toContainText(
      /from the transit snapshot packaged \d{4}-\d{2}-\d{2}/
    );
    await expect(comparisonPanel.getByRole("columnheader")).toHaveCount(2);
    await expect(comparisonPanel.getByRole("columnheader", { name: "Ratio" })).toHaveCount(0);
  });

  test("a zero route count in Burlington qualifies the limits of scheduled service", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/?level=census_tract&metric=transit_route_count&geoid=5370223.18");
    const panel = page.getByTestId("detail-panel");
    await expect(panel).toContainText("Burlington census tract");
    await expect(panel.locator('[data-metric="transit_route_count"] .tabular-nums')).toHaveText(/^0(?:derived)?$/);
    for (const id of ["transit-coverage-notice", "transit-detail-coverage", "comparison-panel"]) {
      await expect(page.getByTestId(id)).toContainText("Burlington Transit is excluded. A zero route count refers only to the listed agencies.");
    }
  });

  test("Brampton shows the calendar-filtered routes and score from the audited release", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/?level=census_tract&metric=transit_route_count&geoid=5350528.31");
    const panel = page.getByTestId("detail-panel");
    await expect(panel).toContainText("Brampton census tract");
    await expect(panel.locator('[data-metric="transit_route_count"] .tabular-nums')).toContainText("15");
    await expect(panel.locator('[data-metric="transit_score"] .tabular-nums')).toHaveText(/^57\.9(?:derived)?$/);
    const response = page.waitForResponse(r => new URL(r.url()).pathname === "/api/transit-routes");
    const transit = page.getByRole("button", { name: "Transit", exact: true });
    await transit.focus();
    await transit.press("Enter");
    expect(new URL((await response).url()).searchParams.get("detail")).toBe("display");
    for (const name of ["Brampton Transit", "Milton Transit", "York Region Transit"]) {
      await expect(page.getByRole("checkbox", { name, exact: true })).toBeEnabled();
    }
    await page.keyboard.press("Tab");
    const clear = page.getByRole("button", { name: "Clear all", exact: true });
    await expect(clear).toBeFocused();
    await clear.press("Enter");
    await expect(page.getByRole("button", { name: "Browse route details (0)" })).toBeDisabled();
    const oakville = page.getByRole("checkbox", { name: "Oakville Transit" });
    await oakville.focus();
    await oakville.press("Space");
    const browse = page.getByRole("button", { name: "Browse route details (35)" });
    await browse.press("Enter");
    const routes = page.getByRole("list", { name: "Visible transit routes" });
    await expect(routes.getByRole("listitem").first()).toBeInViewport();
    await page.keyboard.press("Tab");
    await expect(routes).toBeFocused();
    await expect(routes.getByRole("listitem")).toHaveCount(35);
    await expect(routes.getByRole("listitem").filter({ hasText: /^Oakville Transit — / })).toHaveCount(35);
    await page.keyboard.press("Escape");
    await expect(transit).toBeFocused();
    await expect(transit).toHaveAttribute("aria-expanded", "false");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-transit-visible", "false");
  });

  test("transit overlay is lazy, retries failures, and enables only published route categories", async ({ page }, testInfo) => {
    await blockExternalMapAssets(page);
    let transitRequests = 0;
    let failTransit = true;
    await page.route(`${API_BASE}/api/transit-routes?**`, async (route) => {
      transitRequests += 1;
      if (failTransit) {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ type: "FeatureCollection", features: [] })
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          type: "FeatureCollection",
          features: [
            {
              type: "Feature",
              geometry: {
                type: "LineString",
                coordinates: [[-79.4, 43.7], [-79.3, 43.8]]
              },
              properties: {
                agency: "TTC",
                route_name: "1",
                route_long_name: "Yonge–University",
                route_type: "Subway",
                color: "#C23030",
                transit_category: "ttc_subway"
              }
            }
          ]
        })
      });
    });

    await page.goto("/");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-feature-count", "25");
    expect(transitRequests).toBe(0);

    const transitButton = page.getByRole("button", { name: "Transit", exact: true });
    await transitButton.click();
    await expect(transitButton).toHaveAttribute("aria-expanded", "true");
    await expect(transitButton).not.toHaveAttribute("aria-pressed", /.*/);
    await expect(
      page.getByRole("alert").filter({ hasText: "Transit lines could not be loaded" }),
    ).toBeVisible();
    await expect(page.getByText("Not in snapshot", { exact: true })).toHaveCount(0);
    expect(transitRequests).toBe(1);

    failTransit = false;
    await page.getByRole("button", { name: "Retry transit lines" }).click();
    const subway = page.getByRole("checkbox", { name: "Subway", exact: true });
    const brampton = page.getByRole("checkbox", { name: /Brampton Transit/ });
    await expect(subway).toBeChecked();
    await expect(subway).toBeEnabled();
    for (const name of [/GO Transit/, /Brampton Transit/]) {
      const unavailable = page.getByRole("checkbox", { name });
      await expect(unavailable).toBeDisabled();
      await expect(unavailable).not.toBeChecked();
      await expect(unavailable.locator("..")).toContainText("Not in snapshot");
    }
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-transit-status", "loaded");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-transit-feature-count", "1");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-transit-visible", "true");
    await page.getByRole("button", { name: "Browse route details (1)" }).click();
    await expect(page.locator("#transit-route-details")).toContainText(
      "TTC — Route 1 — Yonge–University"
    );
    expect(transitRequests).toBe(2);

    await page.getByRole("button", { name: "Clear all", exact: true }).click();
    await expect(subway).not.toBeChecked();
    await expect(page.locator("#transit-route-details")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Browse route details (0)" })).toBeDisabled();
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-transit-visible", "false");
    await page.getByRole("button", { name: "Select all", exact: true }).click();
    await expect(subway).toBeChecked();
    await expect(brampton).not.toBeChecked();
    // A deliberate individual choice must survive style and data-year changes.
    await subway.focus();
    await subway.press("Space");
    await page.getByRole("button", { name: "Dark theme" }).click();
    await expect(page.locator("html")).toHaveClass(/dark/);
    await expect(page.getByTestId("map-canvas-host")).toHaveAttribute("data-map-theme", "dark");
    await expect(subway).not.toBeChecked();
    await page.getByLabel("Map metric", { exact: true }).selectOption("average_rent_total");
    await page.getByLabel("CMHC data year", { exact: true }).selectOption("2018");
    await expect(page.getByTestId("map-panel")).toContainText("CMHC Oct 2018");
    await expect(subway).not.toBeChecked();
    await expect(brampton).toBeDisabled();
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-transit-visible", "false");
    // Closing and reopening uses the cached snapshot, without enabling absent routes.
    await transitButton.click();
    await transitButton.click();
    await expect(subway).toBeChecked();
    await expect(brampton).not.toBeChecked();
    await expect(brampton).toBeDisabled();
    await expect(page.getByRole("button", { name: "Clear all", exact: true })).toBeVisible();
    expect(transitRequests).toBe(2);
    await page.locator("#transit-layer-panel").screenshot({ path: testInfo.outputPath("published-transit-categories.png") });
  });

  test("expanded mobile attribution never overlaps the legend or transit control", async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await blockExternalMapAssets(page);
    await page.goto("/?level=municipality&metric=population");
    const map = page.getByTestId("civic-map");
    const attribution = map.locator(".maplibregl-ctrl-attrib");
    const legend = page.getByTestId("map-legend");
    await expect(attribution).toContainText("OpenStreetMap");
    if (!(await attribution.getAttribute("class"))?.includes("maplibregl-compact-show")) {
      await attribution.locator(".maplibregl-ctrl-attrib-button").click();
    }
    await expect(attribution).toHaveClass(/maplibregl-compact-show/);
    for (const width of [390, 320]) {
      await page.setViewportSize({ width, height: 844 });
      await expect.poll(async () => {
        const creditBox = (await attribution.boundingBox())!;
        const legendBox = (await legend.boundingBox())!;
        const transitBox = (await map.getByRole("button", { name: "Transit", exact: true }).boundingBox())!;
        return Math.min(creditBox.y - legendBox.y - legendBox.height, creditBox.y - transitBox.y - transitBox.height);
      }).toBeGreaterThanOrEqual(8);
      const legendBox = (await legend.boundingBox())!;
      const transitBox = (await map.getByRole("button", { name: "Transit", exact: true }).boundingBox())!;
      expect(transitBox.x - legendBox.x - legendBox.width).toBeGreaterThanOrEqual(8);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
      await map.screenshot({ path: testInfo.outputPath(`map-attribution-${width}.png`) });
    }
    // MapLibre controls sit inside the canvas host excluded by broader page
    // scans. Verify their text and links against both actual theme backgrounds.
    for (const dark of [false, true]) {
      if (dark) {
        await page.getByRole("button", { name: "Dark theme" }).click();
        await expect(page.locator("html")).toHaveClass(/dark/);
      }
      await expect(attribution.locator("a").first()).toHaveCSS("text-decoration-line", "underline");
      expect((await new AxeBuilder({ page }).include('[data-testid="civic-map"]').analyze()).violations).toEqual([]);
    }
  });

  test("basemap attribution remains visible", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/");

    const attribution = page.locator(".maplibregl-ctrl-attrib");
    await expect(attribution).toBeVisible({ timeout: 30000 });
    await expect(attribution).toContainText("OpenStreetMap");
    await expect(attribution).toContainText("OpenFreeMap");
    expect(
      await page.locator("canvas.maplibregl-canvas").getAttribute("aria-label")
    ).toBeTruthy();
  });

  test("theme switching keeps civic layers above every basemap fill and line", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/");

    const mapHost = page.getByTestId("map-canvas-host");
    await expect(mapHost).toHaveAttribute("data-civic-layer-order", "valid");
    await expect(mapHost).toHaveAttribute("data-map-theme", "light");

    const themeToggle = page.getByRole("button", { name: "Dark theme" });
    await themeToggle.click();
    await expect(page.locator("html")).toHaveClass(/dark/);
    await expect(themeToggle).toHaveAttribute("aria-pressed", "true");
    await expect(mapHost).toHaveAttribute("data-map-theme", "dark");
    await expect(mapHost).toHaveAttribute("data-civic-layer-order", "valid");

    await page.reload();
    await expect(page.locator("html")).toHaveClass(/dark/);
    await expect(themeToggle).toBeVisible();
    await expect(mapHost).toHaveAttribute("data-map-theme", "dark");
    await expect(mapHost).toHaveAttribute("data-civic-layer-order", "valid");
  });

  test("theme switching still completes when browser storage is unavailable", async ({ page }) => {
    await page.addInitScript(() => {
      Object.defineProperty(Storage.prototype, "setItem", {
        configurable: true,
        value: () => {
          throw new DOMException("Storage blocked", "SecurityError");
        }
      });
    });
    await blockExternalMapAssets(page);
    await page.goto("/");

    const themeToggle = page.getByRole("button", { name: "Dark theme" });
    await themeToggle.click();
    await expect(page.locator("html")).toHaveClass(/dark/);
    await expect(themeToggle).toHaveAttribute("aria-pressed", "true");
    await expect.poll(() => page.locator("html").getAttribute("class")).not.toContain(
      "theme-changing"
    );
  });

  test("year selector is disabled for Census metrics and enabled for CMHC metrics", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/");
    await expect(page.getByTestId("summary-panel")).toContainText("25 GTA municipalities");

    const censusYearSelect = page.getByLabel("Census data year", { exact: true });
    await expect(censusYearSelect).toBeDisabled();

    await page.getByLabel("Map metric").selectOption("vacancy_rate");
    const yearSelect = page.getByLabel("CMHC data year", { exact: true });
    await expect(yearSelect).toBeEnabled();
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-metric", "vacancy_rate");
    await expect
      .poll(() => yearSelect.locator("option").count())
      .toBeGreaterThan(1);

    const yearOptions = await yearSelect.locator("option").evaluateAll((options) =>
      options.map((option) => (option as HTMLOptionElement).value)
    );
    expect(yearOptions.length).toBeGreaterThan(1);
    const earliestYear = yearOptions[0];
    const latestYear = yearOptions.at(-1)!;

    await yearSelect.selectOption(earliestYear);
    await expect.poll(() => new URL(page.url()).searchParams.get("year")).toBe(earliestYear);
    await yearSelect.selectOption(latestYear);
    await expect.poll(() => new URL(page.url()).searchParams.get("year")).toBe(latestYear);

    await page.goBack();
    await expect(yearSelect).toHaveValue(earliestYear);
    await expect(page.getByTestId("map-panel")).toContainText(`CMHC Oct ${earliestYear}`);
    await page.goForward();
    await expect(yearSelect).toHaveValue(latestYear);
    await expect(page.getByTestId("map-panel")).toContainText(`CMHC Oct ${latestYear}`);

    await page.getByLabel("Map metric").selectOption("rent_burden_pct");
    await expect(page.getByLabel("Census data year", { exact: true })).toBeDisabled();
  });

  test("a shared URL restores state, preserves unrelated parts, and supports Back", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto(
      "/?campaign=civic&level=census_tract&metric=population&geoid=5350001.00#comparison"
    );

    const map = page.getByTestId("civic-map");
    await expect(map).toHaveAttribute("data-geography-type", "census_tract", { timeout: 30_000 });
    await expect(map).toHaveAttribute("data-metric", "population");
    await expect(map).toHaveAttribute("data-selected-geoid", "5350001.00");
    await expect(page.getByTestId("detail-panel")).toContainText("Toronto census tract 0001.00");
    await expect(page.getByTestId("geography-search")).toHaveValue(
      "Toronto census tract 0001.00"
    );

    let current = new URL(page.url());
    expect(current.searchParams.get("campaign")).toBe("civic");
    expect(current.searchParams.get("level")).toBe("census_tract");
    expect(current.searchParams.get("metric")).toBe("population");
    expect(current.searchParams.get("geoid")).toBe("5350001.00");
    expect(current.searchParams.has("year")).toBe(false);
    expect(current.hash).toBe("#comparison");

    await page.getByLabel("Map metric").selectOption("median_income");
    await expect(map).toHaveAttribute("data-metric", "median_income");
    expect(new URL(page.url()).searchParams.get("metric")).toBe("median_income");

    await page.goBack();
    await expect(map).toHaveAttribute("data-metric", "population");
    await expect(map).toHaveAttribute("data-selected-geoid", "5350001.00");
    current = new URL(page.url());
    expect(current.searchParams.get("campaign")).toBe("civic");
    expect(current.hash).toBe("#comparison");

    await page.goForward();
    await expect(map).toHaveAttribute("data-metric", "median_income");
    await expect(map).toHaveAttribute("data-selected-geoid", "5350001.00");

    await page.getByRole("button", { name: "Clear selected geography" }).click();
    await expect(map).toHaveAttribute("data-selected-geoid", "");
    await expect.poll(() => new URL(page.url()).searchParams.has("geoid")).toBe(false);

    await page.goBack();
    await expect(map).toHaveAttribute("data-selected-geoid", "5350001.00");
    await page.goForward();
    await expect(map).toHaveAttribute("data-selected-geoid", "");
  });

  test("invalid shared parameters are sanitized without losing unrelated state", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/?keep=yes&level=ward&metric=unknown&year=9999&geoid=bad#map");
    await expect(page.getByTestId("civic-map")).toHaveAttribute(
      "data-geography-type",
      "municipality"
    );

    await expect
      .poll(() => {
        const url = new URL(page.url());
        return [
          url.searchParams.get("keep"),
          url.searchParams.get("level"),
          url.searchParams.get("metric"),
          url.searchParams.has("year"),
          url.searchParams.has("geoid"),
          url.hash
        ].join("|");
      })
      .toBe("yes|municipality|rent_burden_pct|false|false|#map");
    const current = new URL(page.url());
    expect(current.searchParams.get("keep")).toBe("yes");
    expect(current.searchParams.get("level")).toBe("municipality");
    expect(current.searchParams.get("metric")).toBe("rent_burden_pct");
    expect(current.searchParams.has("year")).toBe(false);
    expect(current.searchParams.has("geoid")).toBe(false);
    expect(current.hash).toBe("#map");
  });

  test("a CMHC deep link recovers when year catalog metadata is missing", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.route(`${API_BASE}/api/map-data**`, async (route) => {
      const url = new URL(route.request().url());
      if (url.searchParams.get("metric") !== "housing_starts_total") {
        await route.continue();
        return;
      }

      const response = await route.fetch();
      const payload = (await response.json()) as {
        metadata: { available_years?: number[]; cmhc_year?: number };
      };
      delete payload.metadata.available_years;
      await route.fulfill({ response, json: payload });
    });

    await page.goto(
      "/?level=census_tract&metric=housing_starts_total&year=1901&geoid=5350017.01"
    );
    const year = page.getByLabel("CMHC data year", { exact: true });
    await expect(year).toBeEnabled({ timeout: 30_000 });
    await expect(year).toHaveValue("2025");
    await expect(page.getByTestId("civic-map")).toHaveAttribute(
      "data-selected-geoid",
      "5350017.01"
    );
    await expect(page.getByTestId("detail-panel")).toContainText("Toronto census tract 0017.01");
    await expect(page.getByTestId("comparison-panel")).toContainText(
      "Toronto census tract 0017.01"
    );
    expect(new URL(page.url()).searchParams.get("year")).toBe("2025");
  });

  test("CMHC catalog drift keeps the selector, map, and URL on one valid year", async ({ page }) => {
    await blockExternalMapAssets(page);
    let catalogShrunk = false;
    await page.route(`${API_BASE}/api/map-data**`, async (route) => {
      const url = new URL(route.request().url());
      if (url.searchParams.get("metric") !== "vacancy_rate") {
        await route.continue();
        return;
      }

      const response = await route.fetch();
      const payload = (await response.json()) as {
        metadata: { rental_years?: number[]; cmhc_year?: number };
      };
      payload.metadata.rental_years = catalogShrunk ? [2023] : [2018, 2023];
      payload.metadata.cmhc_year = 2023;
      await route.fulfill({ response, json: payload });
    });

    await page.goto("/?level=municipality&metric=vacancy_rate&year=2023");
    const year = page.getByLabel("CMHC data year", { exact: true });
    await expect(year).toHaveValue("2023", { timeout: 30_000 });
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-metric", "vacancy_rate");
    await expect(year).toBeEnabled();
    await expect(year.locator("option")).toHaveCount(2);

    catalogShrunk = true;
    await year.selectOption("2018");

    await expect(year).toHaveValue("2023");
    await expect(page.getByTestId("map-panel")).toContainText("CMHC Oct 2023");
    await expect.poll(() => new URL(page.url()).searchParams.get("year")).toBe("2023");
  });

  test("navigation away from a pending CMHC deep link cannot be overwritten", async ({ page }) => {
    await blockExternalMapAssets(page);
    let signalRequestStarted!: () => void;
    const requestStarted = new Promise<void>((resolve) => {
      signalRequestStarted = resolve;
    });
    await page.route(`${API_BASE}/api/map-data**`, async (route) => {
      const url = new URL(route.request().url());
      if (url.searchParams.get("metric") !== "housing_starts_total") {
        await route.continue();
        return;
      }
      signalRequestStarted();
      await new Promise((resolve) => setTimeout(resolve, 600));
      await route.continue().catch(() => undefined);
    });

    await page.goto("/?level=census_tract&metric=housing_starts_total&year=1901");
    await requestStarted;
    await page.evaluate(() => {
      window.history.pushState({}, "", "/?keep=navigation&level=municipality&metric=population");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });

    const map = page.getByTestId("civic-map");
    await expect(map).toHaveAttribute("data-geography-type", "municipality");
    await expect(map).toHaveAttribute("data-metric", "population");
    await page.waitForTimeout(750);
    await expect(map).toHaveAttribute("data-metric", "population");
    await expect.poll(() => {
      const url = new URL(page.url());
      return `${url.searchParams.get("keep")}|${url.searchParams.get("metric")}|${url.searchParams.has("year")}`;
    }).toBe("navigation|population|false");
  });

  test("comparison keeps requested areas when a metric is unavailable", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/");
    await page.getByLabel("Map metric").selectOption("vacancy_rate");

    const comparison = page.getByTestId("comparison-panel");
    await expect(comparison).toContainText("default GTA municipalities");
    await expect(comparison.locator("tbody tr")).toHaveCount(5);
    await expect(comparison).toContainText("Not available");
  });

  test("switching between Census and CMHC metrics does not produce API errors", async ({ page }) => {
    const apiErrors: string[] = [];
    page.on("response", (response) => {
      if (response.url().includes("/api/") && response.status() >= 400) {
        apiErrors.push(`${response.status()} ${response.url()}`);
      }
    });
    await blockExternalMapAssets(page);

    await page.goto("/");
    await expect(page.getByTestId("summary-panel")).toContainText("25 GTA municipalities");

    await page.getByLabel("Map metric").selectOption("vacancy_rate");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-metric", "vacancy_rate");

    await page.getByLabel("Map metric").selectOption("median_income");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-metric", "median_income");

    await page.getByLabel("Map metric").selectOption("housing_starts_total");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-metric", "housing_starts_total");

    expect(apiErrors).toEqual([]);
  });

  test("census tract map-data exposes field-level provenance for tract metrics", async ({ request }) => {
    const response = await request.get(
      `${API_BASE}/api/map-data?metric=rent_burden&type=census_tract&detail=display`
    );
    expect(response.ok(), await response.text()).toBeTruthy();
    const payload = (await response.json()) as MapPayload;

    expect(payload.metadata.data_quality.metric_status).toBe("official");
    expect(payload.metadata.data_quality.label).toBe("Official tract metrics");

    const withQuality = payload.features.filter((f) => f.properties.metrics.data_quality);
    expect(withQuality.length).toBe(payload.features.length);

    const statuses = new Set(
      payload.features.map((f) => f.properties.metrics.data_quality?.rent_burden_pct)
    );
    // Missing values are not silently imputed in this refreshed archive.
    expect(statuses.has("official")).toBe(true);
    expect(statuses.has("estimated")).toBe(false);
    expect(statuses.has("unavailable")).toBe(true);
  });

  test("estimated tract rent burden is visibly flagged, not presented as official", async ({ page }) => {
    await blockExternalMapAssets(page);
    // Exercise the fallback presentation independently of which source rows
    // happen to be suppressed in the current official archive.
    await page.route(`${API_BASE}/api/map-data?**`, async route => {
      const response = await route.fetch();
      const payload = (await response.json()) as MapPayload;
      if (payload.metadata.geography_type === "census_tract") {
        const fixture = payload.features.find(feature => feature.properties.geoid === "5320105.17");
        if (fixture) {
          fixture.properties.metrics.rent_burden_pct = 36;
          fixture.properties.metrics.data_quality = { ...fixture.properties.metrics.data_quality, rent_burden_pct: "estimated" };
        }
        payload.metadata.data_quality = { metric_status: "mixed", label: "Official + estimated tract metrics" };
      }
      await route.fulfill({ response, json: payload });
    });
    await page.route(`${API_BASE}/api/geographies?**`, async route => {
      const response = await route.fetch();
      const payload = await response.json() as { items: MapFeaturePayload["properties"][] };
      const fixture = payload.items.find(item => item.geoid === "5320105.17");
      if (fixture) {
        fixture.metrics.rent_burden_pct = 36;
        fixture.metrics.data_quality = { ...fixture.metrics.data_quality, rent_burden_pct: "estimated" };
      }
      await route.fulfill({ response, json: payload });
    });
    await page.goto("/");
    await page.getByRole("button", { name: "Census tracts" }).click();
    await expect(page.getByTestId("civic-map")).toHaveAttribute(
      "data-geography-type",
      "census_tract",
      { timeout: 30000 }
    );

    // The synthetic estimated value must retain its explicit provenance.
    await page.getByTestId("geography-search").fill("5320105.17");
    const result = page.getByRole("option").filter({ hasText: "5320105.17" });
    await expect(result).toHaveCount(1);
    await result.click();

    const panel = page.getByTestId("detail-panel");
    await expect(panel).toContainText("Whitby census tract 0105.17");
    await expect(panel.getByTestId("estimated-flag").first()).toBeVisible();
    await expect(panel).toContainText("Rent burden estimated from median rent and income");
  });

  test("tract with a tiny previous population flags low-confidence growth", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/");
    await page.getByRole("button", { name: "Census tracts" }).click();
    await expect(page.getByTestId("civic-map")).toHaveAttribute(
      "data-geography-type",
      "census_tract",
      { timeout: 30000 }
    );

    // Whitby tract 0105.22: 2016 base population of 5 produces an absurd growth %.
    await page.getByTestId("geography-search").fill("5320105.22");
    const result = page.getByRole("option").filter({ hasText: "5320105.22" });
    await expect(result).toHaveCount(1);
    await result.click();

    const panel = page.getByTestId("detail-panel");
    await page.getByLabel("Map metric").selectOption("population_growth_pct");
    await expect(panel.getByTestId("low-confidence-flag").first()).toBeVisible();
    await expect(panel).toContainText("Fewer than 100 residents were counted in 2016.");

    const comparisonPanel = page.getByTestId("comparison-panel");
    await expect(comparisonPanel).toContainText("Low confidence — very small 2016 base");
    await expect(comparisonPanel).toContainText(
      "Chart omitted because the available growth values are low confidence"
    );

    const downloadPromise = page.waitForEvent("download");
    await comparisonPanel.getByRole("button", { name: "Export CSV for comparison" }).click();
    const download = await downloadPromise;
    const downloadPath = await download.path();
    expect(downloadPath).not.toBeNull();
    const csv = await readFile(downloadPath!, "utf8");
    expect(csv).toContain("low_confidence");
  });

  test("tract with a suppressed value renders Not available without crashing", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/");
    await page.getByRole("button", { name: "Census tracts" }).click();
    await expect(page.getByTestId("civic-map")).toHaveAttribute(
      "data-geography-type",
      "census_tract",
      { timeout: 30000 }
    );

    // Whitby tract 0105.24 has a suppressed median rent.
    await page.getByTestId("geography-search").fill("5320105.24");
    const result = page.getByRole("option").filter({ hasText: "5320105.24" });
    await expect(result).toHaveCount(1);
    await result.click();

    const panel = page.getByTestId("detail-panel");
    await expect(panel).toContainText("Whitby census tract 0105.24");
    await expect(panel).toContainText("Not available");
  });

  test("population growth map scale excludes tiny-base outliers in tract mode", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/");
    await page.getByRole("button", { name: "Census tracts" }).click();
    const map = page.getByTestId("civic-map");
    await expect(map).toHaveAttribute("data-geography-type", "census_tract", { timeout: 30000 });

    await page.getByLabel("Map metric").selectOption("population_growth_pct");
    await expect(map).toHaveAttribute("data-metric", "population_growth_pct");

    // A handful of near-empty 2016-base tracts reach ~29,580% growth; they must
    // not define the color scale (they are still shown, flagged, on click).
    const domainMax = Number(await map.getAttribute("data-domain-max"));
    const scaleMax = Number(await map.getAttribute("data-scale-max"));
    expect(domainMax).toBeGreaterThan(0);
    expect(domainMax).toBeLessThan(5000);
    expect(scaleMax).toBe(domainMax);
  });

  test("CMHC tract starts provenance follows the selected year and clears stale official flags", async ({ page }, testInfo) => {
    await blockExternalMapAssets(page);
    await page.goto("/");
    await page.getByRole("button", { name: "Census tracts" }).click();
    const map = page.getByTestId("civic-map");
    await expect(map).toHaveAttribute("data-geography-type", "census_tract", { timeout: 30000 });

    await page.getByLabel("Map metric").selectOption("housing_starts_total");
    await expect(map).toHaveAttribute("data-metric", "housing_starts_total");
    const year = page.getByLabel("CMHC data year", { exact: true });
    await expect(year).toHaveValue("2025");
    const badge = page.getByTestId("data-quality-badge").first();
    await expect(badge).toHaveText("Official CMHC tract values");

    await page.getByTestId("geography-search").fill("5350017.01");
    const result = page.getByRole("option").filter({ hasText: "5350017.01" });
    await expect(result).toHaveCount(1);
    await result.click();

    const panel = page.getByTestId("detail-panel");
    const construction = panel.locator('[data-topic="construction"]');
    const starts = construction.locator('[data-metric="housing_starts_total"]');
    // A published zero must survive a switch to a historical parent allocation and back.
    for (const [index, state] of [
      { year: "2025", value: "0", official: true },
      { year: "2022", value: "179", official: false },
      { year: "2023", value: "2,304", official: true },
      { year: "2024", value: "1,738", official: true },
      { year: "2025", value: "0", official: true }
    ].entries()) {
      if (index > 0) await year.selectOption(state.year);
      await expect(year).toHaveValue(state.year);
      await expect(map).toHaveAttribute("aria-busy", "false");
      await expect(map).toHaveAttribute("data-selected-geoid", "5350017.01");
      await expect(panel).toContainText("census tract 0017.01");
      await expect(construction.locator(":scope > summary")).toContainText(state.year);
      const label = state.official
        ? "Official CMHC tract values"
        : "CMHC tract values (official + estimated)";
      await expect(badge).toHaveText(label);
      await expect(panel.getByTestId("data-quality-badge")).toHaveText(state.official
        ? "Housing starts · CMHC tract count"
        : "Housing starts · Estimated from parent tract");
      await expect(starts.locator(".tabular-nums")).toHaveText(state.value);
      const note = starts.getByTestId(state.official ? "official-flag" : "parent-est-flag");
      await expect(note).toHaveText(state.official ? "CMHC tract data" : "Parent tract estimate");
      const amount = await starts.locator(".tabular-nums").boundingBox();
      const source = await note.boundingBox();
      expect(source!.y).toBeGreaterThanOrEqual(amount!.y + amount!.height - 1);
      await expect(starts.getByTestId("official-flag")).toHaveCount(state.official ? 1 : 0);
      await expect(starts.getByTestId("cmhc-estimated-flag")).toHaveCount(0);
      await expect(starts.getByTestId("parent-est-flag")).toHaveCount(state.official ? 0 : 1);
      // Census fields must never inherit a CMHC construction provenance flag.
      await expect(panel.locator("[data-section='census']").getByTestId("official-flag")).toHaveCount(0);
      await construction.screenshot({ path: testInfo.outputPath(`cmhc-starts-${index}-${state.year}.png`) });
    }
  });

  test("published completions preserve real zeros and replace older parent estimates", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/?level=census_tract&metric=housing_completions&geoid=5350017.01&year=2022");
    const year = page.getByLabel("CMHC data year", { exact: true });
    const panel = page.getByTestId("detail-panel");
    const completions = panel.locator('[data-topic="construction"] [data-metric="housing_completions"]');
    await expect(completions.getByTestId("parent-est-flag")).toBeVisible();
    for (const [period, value] of [["2023", "0"], ["2024", "770"], ["2025", "206"]]) {
      await year.selectOption(period);
      await expect(completions.locator(".tabular-nums")).toHaveText(value);
      await expect(completions.getByTestId("official-flag")).toHaveText("CMHC tract data");
      await expect(completions.getByTestId("official-flag")).toBeVisible();
      await expect(completions.getByTestId("parent-est-flag")).toHaveCount(0);
      await expect(panel.getByTestId("data-quality-badge")).toHaveText("Housing completions · CMHC tract count");
    }
    await year.selectOption("2022");
    await expect(completions.getByTestId("parent-est-flag")).toBeVisible();
    await expect(completions.getByTestId("official-flag")).toHaveCount(0);
  });

  test("a split tract identifies the parent estimate and explains the boundary change", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/");
    await page.getByRole("button", { name: "Census tracts" }).click();
    await expect(page.getByTestId("civic-map")).toHaveAttribute(
      "data-geography-type",
      "census_tract",
      { timeout: 30000 }
    );
    await page.getByLabel("Map metric").selectOption("housing_starts_total");
    await page.getByLabel("CMHC data year", { exact: true }).selectOption("2018");
    await page.getByTestId("geography-search").fill("5350011.01");
    await page.getByRole("option").filter({ hasText: "5350011.01" }).first().click();

    const panel = page.getByTestId("detail-panel");
    await expect(panel.getByTestId("parent-est-flag").first()).toBeVisible();
    await expect(panel.getByTestId("parent-est-flag").first()).toHaveText("Parent tract estimate");
    await expect(panel).toContainText("Parent-tract estimates split a published count");
  });

  test("tract rental counts switch between published, estimated and missing without carrying over", async ({ page }) => {
    await page.goto("/?level=census_tract&metric=average_rent_total&year=2025&geoid=5350017.01");
    const panel = page.getByTestId("detail-panel");
    const stock = panel.locator('[data-metric="rental_universe"]');
    const rent = panel.locator('[data-metric="average_rent_total"]');
    const year = page.getByLabel("CMHC data year", { exact: true });
    const missing = panel.getByText("No rental unit count is available for this tract and survey year.");
    await expect(stock).toContainText("770");
    await expect(stock).toContainText("Published tract count");
    await expect(rent).toContainText("Survey zone");
    await year.selectOption("2022");
    await expect(stock).toContainText("674");
    await expect(stock).toContainText("Estimated from municipality");
    await expect(rent).toContainText("Parent municipality");
    await year.selectOption("2023");
    await expect(missing).toBeVisible();
    await expect(stock).toHaveCount(0);
    await expect(rent).toContainText("$2,114");
    await year.selectOption("2025");
    await page.getByTestId("geography-search").fill("5350200.01");
    await page.getByRole("option").filter({ hasText: "5350200.01" }).click();
    await expect(panel.getByTestId("detail-panel-header")).toContainText("5350200.01");
    await expect(stock).toContainText("1,492");
    await expect(stock).toContainText("Published tract count");
    await expect(missing).toHaveCount(0);
    await expect(rent).toContainText("$1,773");
    await expect(rent).toContainText("This tract · Grade A");
  });

  test("CMHC tract rents mix direct observations and wider-area fallbacks", async ({ request }) => {
    const response = await request.get(
      `${API_BASE}/api/map-data?metric=average_rent_total&type=census_tract&detail=display&year=2024`
    );
    expect(response.ok()).toBeTruthy();
    const payload = (await response.json()) as MapPayload;

    expect(payload.metadata.data_quality.metric_status).toBe("mixed");
    expect(payload.metadata.data_quality.label).toBe("Tract and wider-area survey data");

    const toronto = payload.features.filter((f) => f.properties.name?.includes("Toronto census tract"));
    const values = new Set(toronto.map((f) => (f.properties as Record<string, unknown>).value));
    expect(values.size).toBeGreaterThan(5);
  });

  test("Richmond Hill uses its own CMHC municipal figures", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/");
    // Municipality mode (default). Select a CMHC metric so rental data loads.
    await page.getByLabel("Map metric").selectOption("vacancy_rate");
    await page.getByTestId("geography-search").fill("Richmond Hill");
    await page.getByRole("option").filter({ hasText: "Richmond Hill" }).first().click();

    const panel = page.getByTestId("detail-panel");
    const year = page.getByLabel("CMHC data year", { exact: true });
    await expect(year).toHaveValue("2026");
    await expect(panel.locator('[data-metric="vacancy_rate"] .tabular-nums')).toContainText("4.1%");
    await expect(panel.locator('[data-metric="average_rent_total"] .tabular-nums')).toContainText("$1,812");
    await year.selectOption("2025");
    await expect(panel.locator('[data-metric="vacancy_rate"] .tabular-nums')).toContainText("2.4%");
    await expect(panel.locator('[data-metric="average_rent_total"] .tabular-nums')).toContainText("$1,726");
    await expect(panel.getByTestId("survey-zone-note")).toHaveCount(0);
  });

  test("map legend is titled with the metric and split into quantile classes", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/");
    await page.getByRole("button", { name: "Census tracts" }).click();
    const map = page.getByTestId("civic-map");
    await expect(map).toHaveAttribute("data-geography-type", "census_tract", { timeout: 30000 });

    await page.getByLabel("Map metric").selectOption("population");
    await expect(map).toHaveAttribute("data-metric", "population");

    // Quantile legend: titled with the metric and split into multiple classes so
    // skewed data (population) is differentiated rather than washed into one band.
    const legend = page.getByTestId("map-legend");
    await expect(legend).toContainText("Population");
    const classes = legend.locator("[data-legend-class]");
    await expect(classes.first()).toBeVisible();
    expect(await classes.count()).toBeGreaterThanOrEqual(3);
  });

  test("data-sources footer attributes Statistics Canada and CMHC", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/");
    const footer = page.locator("footer");
    await expect(footer).toContainText("Statistics Canada");
    await expect(footer).toContainText("CMHC");
  });

  test("CMHC rates disclose direct and wider-area coverage independently", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/?year=2024&metric=average_rent_total&level=census_tract");
    await page.getByRole("button", { name: "Census tracts" }).click();
    const map = page.getByTestId("civic-map");
    await expect(map).toHaveAttribute("data-geography-type", "census_tract", { timeout: 30000 });

    await page.getByLabel("Map metric").selectOption("average_rent_total");
    await expect(map).toHaveAttribute("data-metric", "average_rent_total");

    const badge = page.getByTestId("data-quality-badge").first();
    await expect(badge).toContainText("Tract and wider-area survey data");
    await expect(page.locator("#tract-scope-note")).toContainText("196 direct");
    await expect(badge).not.toContainText(/allocation/i);
  });

  test("metric dropdown does not include unsupported metrics", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/");
    const select = page.getByLabel("Map metric");
    const options = select.locator("option");
    const texts = await options.allTextContents();
    expect(texts).not.toContain("Turnover rate");
    expect(texts).not.toContain("Availability rate");
  });

  test("search with no matches shows a no-results message", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/");
    await expect(page.getByTestId("dashboard-root")).toHaveAttribute("data-url-state-ready", "true");
    const search = page.getByTestId("geography-search");
    await search.click();
    await search.fill("zzzznomatch");
    await expect(page.getByTestId("search-empty")).toContainText("No", { timeout: 5000 });
  });

  test("API failure is visible and retry restores the map", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.route(`${API_BASE}/api/summary**`, (route) => route.abort("failed"));
    let failMap = true;
    await page.route(`${API_BASE}/api/map-data**`, async (route) => {
      if (failMap) {
        await route.abort("failed");
      } else {
        await route.continue();
      }
    });

    await page.goto("/");
    await expect(page.getByText("Map data is unavailable")).toBeVisible();
    await expect(page.getByTestId("summary-panel")).toContainText("GTA data unavailable");
    await expect(page.getByTestId("summary-panel")).not.toContainText("0 GTA municipalities");

    const globalRetry = page.getByTestId("api-error").getByRole("button", { name: "Retry" });
    await globalRetry.focus();
    expect(await globalRetry.evaluate((element) => getComputedStyle(element).boxShadow)).not.toBe(
      "none"
    );
    const mapRetry = page.getByRole("button", { name: "Retry map", exact: true });
    await mapRetry.focus();
    expect(await mapRetry.evaluate((element) => getComputedStyle(element).boxShadow)).not.toBe(
      "none"
    );

    failMap = false;
    await mapRetry.click();
    await expect(page.getByText("Map data is unavailable")).toBeHidden({ timeout: 30000 });
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-feature-count", "25");
  });

  test("search network failures are not reported as no matches", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.route(`${API_BASE}/api/geographies**`, (route) => route.abort("failed"));
    await page.goto("/");
    await expect(page.getByTestId("dashboard-root")).toHaveAttribute("data-url-state-ready", "true");
    await page.getByTestId("geography-search").fill("Toronto");

    await expect(page.getByTestId("search-error")).toContainText("temporarily unavailable");
    await expect(page.getByTestId("search-empty")).toHaveCount(0);
  });

  test("mobile details control exposes its expanded state", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await blockExternalMapAssets(page);
    await page.goto("/");

    const summaryBox = await page.getByTestId("summary-panel").boundingBox();
    const mapBox = await page.getByTestId("map-panel").boundingBox();
    expect(summaryBox).not.toBeNull();
    expect(mapBox).not.toBeNull();
    expect(summaryBox?.y).toBeLessThan(mapBox?.y ?? 0);

    const toggle = page.getByTestId("details-toggle");
    const panel = page.locator("#selected-geography-details");
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
    await expect(toggle).toHaveAttribute("aria-controls", "selected-geography-details");
    await expect(panel).toBeHidden();
    await toggle.click();
    await expect(toggle).toHaveAttribute("aria-expanded", "true");
    await expect(panel).toBeVisible();
  });

  test("keyboard focus is visibly indicated on primary controls", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/");
    await expect(page.getByTestId("dashboard-root")).toHaveAttribute("data-url-state-ready", "true");

    const metric = page.getByLabel("Map metric");
    await metric.focus();
    await expect(metric).toBeFocused();
    const metricShadow = await metric.evaluate((element) => getComputedStyle(element).boxShadow);
    expect(metricShadow).not.toBe("none");

    const theme = page.getByRole("button", { name: "Dark theme" });
    await theme.focus();
    await expect(theme).toBeFocused();
    const themeShadow = await theme.evaluate((element) => getComputedStyle(element).boxShadow);
    expect(themeShadow).not.toBe("none");

    const search = page.getByTestId("geography-search");
    await search.fill("Toronto");
    const searchOption = page.locator("#geography-search-results").getByRole("option").first();
    await expect(searchOption).toBeVisible();
    await page.keyboard.press("Tab");
    await expect(searchOption).toBeFocused();
    expect(await searchOption.evaluate((element) => getComputedStyle(element).boxShadow)).not.toBe(
      "none"
    );

    await search.fill("5");
    const resultList = page.locator("#geography-search-results");
    await expect(resultList.getByRole("option")).toHaveCount(8);
    for (let index = 0; index < 8; index += 1) {
      await page.keyboard.press("ArrowDown");
    }
    const activeResultId = await search.getAttribute("aria-activedescendant");
    expect(activeResultId).toBeTruthy();
    const activeResult = page.locator(`#${activeResultId}`);
    await expect(activeResult).toHaveAttribute("aria-selected", "true");
    expect(
      await activeResult.evaluate((element) => {
        const optionBounds = element.getBoundingClientRect();
        const listBounds = element.parentElement?.getBoundingClientRect();
        return Boolean(
          listBounds &&
            optionBounds.top >= listBounds.top - 1 &&
            optionBounds.bottom <= listBounds.bottom + 1
        );
      })
    ).toBe(true);

    const exportButton = page.getByRole("button", { name: "Export CSV for comparison" });
    await exportButton.focus();
    expect(await exportButton.evaluate((element) => getComputedStyle(element).boxShadow)).not.toBe(
      "none"
    );
  });

  test("the no-results message does not block other controls", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/");
    await expect(page.getByTestId("summary-panel")).toContainText("25 GTA municipalities");
    // Leave a no-match query in the box so the empty-state dropdown is showing,
    // then switch geography level — the overlay must not intercept the click.
    await page.getByTestId("geography-search").fill("zzzznomatch");
    await expect(page.getByTestId("search-empty")).toBeVisible();
    await page.getByRole("button", { name: "Census tracts" }).click();
    await expect(page.getByTestId("civic-map")).toHaveAttribute(
      "data-geography-type",
      "census_tract",
      { timeout: 30000 }
    );
  });

  test("selecting Toronto via search sets map selected state", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/");
    await expect(page.getByTestId("summary-panel")).toContainText("25 GTA municipalities");

    await page.getByTestId("geography-search").fill("Toronto");
    await page.getByRole("option").filter({ hasText: "3520005" }).click();

    const map = page.getByTestId("civic-map");
    await expect(map).toHaveAttribute("data-selected-geoid", "3520005");
    // After selection animation settles, the map should still show data
    await expect(map).toHaveAttribute("data-feature-count", "25");
  });

  test("selecting a census tract sets map selected state", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/");
    await page.getByRole("button", { name: "Census tracts" }).click();
    const map = page.getByTestId("civic-map");
    await expect(map).toHaveAttribute("data-geography-type", "census_tract", { timeout: 30000 });

    await page.getByTestId("geography-search").fill("5350092.00");
    const result = page.getByRole("option").filter({ hasText: "5350092.00" });
    await expect(result).toHaveCount(1);
    await result.click();

    await expect(map).toHaveAttribute("data-selected-geoid", "5350092.00");
    await expect(page.getByTestId("detail-panel")).toContainText("census tract");
  });

  test("map exposes an accessible region label", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/");
    const map = page.getByTestId("civic-map");
    await expect(map).toHaveAttribute("role", "region");
    await expect(map).toHaveAttribute("aria-label", /map of .+ by/i);
  });

  test("no critical or serious accessibility violations on initial load", async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.goto("/");
    await expect(page.getByTestId("summary-panel")).toContainText("25 GTA municipalities");
    const results = await new AxeBuilder({ page })
      .exclude("[data-testid='map-canvas-host']")
      .withTags(["wcag2a", "wcag2aa"])
      .analyze();
    const serious = results.violations.filter(
      (v) => v.impact === "critical" || v.impact === "serious"
    );
    expect(serious, `Accessibility violations: ${JSON.stringify(serious, null, 2)}`).toHaveLength(0);
  });

  test("no critical or serious accessibility violations in a populated mobile transit state", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await blockExternalMapAssets(page);
    await page.goto("/");
    await page.getByLabel("Map metric").selectOption("transit_score");
    await expect(page.getByTestId("transit-coverage-notice")).toContainText(
      "Schedules from 9 agencies"
    );
    await page.getByTestId("geography-search").fill("5350001.00");
    await page.getByRole("option").filter({ hasText: "5350001.00" }).click();

    const detailsToggle = page.getByTestId("details-toggle");
    await expect(detailsToggle).toHaveAttribute("aria-expanded", "true");
    await expect(page.locator("#selected-geography-details")).toBeVisible();
    await expect(page.getByTestId("detail-panel")).toContainText("Toronto census tract 0001.00");
    await page.getByRole("button", { name: "What is Transit access score?" }).first().click();
    await expect(page.getByRole("tooltip")).toBeVisible();

    const lightResults = await new AxeBuilder({ page })
      .exclude("[data-testid='map-canvas-host']")
      .withTags(["wcag2a", "wcag2aa"])
      .analyze();
    const lightSerious = lightResults.violations.filter(
      (violation) => violation.impact === "critical" || violation.impact === "serious"
    );
    expect(
      lightSerious,
      `Light-theme accessibility violations: ${JSON.stringify(lightSerious, null, 2)}`
    ).toHaveLength(0);

    await page.getByRole("button", { name: "Dark theme" }).click();
    await expect(page.locator("html")).toHaveClass(/dark/);
    const transitButton = page.getByRole("button", { name: "Transit", exact: true });
    await transitButton.click();
    await expect(transitButton).toHaveAttribute("aria-expanded", "true");
    await expect(page.locator("#transit-layer-panel")).toBeVisible();
    const darkResults = await new AxeBuilder({ page })
      .exclude("[data-testid='map-canvas-host']")
      .withTags(["wcag2a", "wcag2aa"])
      .analyze();
    const darkSerious = darkResults.violations.filter(
      (violation) => violation.impact === "critical" || violation.impact === "serious"
    );
    expect(
      darkSerious,
      `Dark-theme accessibility violations: ${JSON.stringify(darkSerious, null, 2)}`
    ).toHaveLength(0);
  });
});

function countCoordinatePairs(value: unknown): number {
  if (!Array.isArray(value)) {
    return 0;
  }

  if (typeof value[0] === "number" && typeof value[1] === "number") {
    return 1;
  }

  return value.reduce((total: number, item) => total + countCoordinatePairs(item), 0);
}

async function blockExternalMapAssets(page: Page) {
  await page.route("https://tiles.openfreemap.org/**", async (route) => {
    if (new URL(route.request().url()).pathname.startsWith("/styles/")) {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({
          version: 8,
          glyphs: "https://tiles.openfreemap.org/fonts/{fontstack}/{range}.pbf",
          sources: {
            "openfreemap-attribution": {
              type: "geojson",
              data: { type: "FeatureCollection", features: [] },
              attribution: "OpenFreeMap © OpenMapTiles Data from OpenStreetMap"
            }
          },
          layers: [
            {
              id: "background",
              type: "background",
              paint: { "background-color": "#eef2ed" }
            },
            {
              id: "early-symbol",
              type: "symbol",
              source: "openfreemap-attribution",
              layout: { "text-field": "" }
            },
            {
              id: "openfreemap-attribution-layer",
              type: "circle",
              source: "openfreemap-attribution",
              paint: { "circle-opacity": 0 }
            },
            {
              id: "top-label",
              type: "symbol",
              source: "openfreemap-attribution",
              layout: { "text-field": "" }
            }
          ]
        })
      });
      return;
    }
    await route.abort();
  });
}
