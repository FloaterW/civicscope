import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { download } from "./report-files";
import { dataCopyDate } from "../lib/data-copy";

const core = /\/api\/(?:map-data|summary|compare|geographies|history|transit-routes|data-status)(?:\?|$)/;
const openCopy = (page: Page) => page.getByRole("button", { name: "Open data copy" });
const reconnect = (page: Page) => page.getByRole("button", { name: "Reconnect to data service" });

test.beforeEach(async ({ page }) => {
  await page.route("https://tiles.openfreemap.org/**", route => route.fulfill({ json: {
    version: 8, sources: {}, layers: [{ id: "background", type: "background" }]
  } }));
});

test("a narrow landing page keeps both recovery actions in view and supports a second reconnect", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 690 });
  await page.route(core, route => route.fulfill({ status: 503, body: "" }));
  await page.goto("/");
  const retry = page.getByTestId("api-error").getByRole("button", { name: "Retry", exact: true });
  const guidance = page.getByTestId("detail-panel");
  await expect(page.getByText("Map data is unavailable")).toBeVisible();
  await expect(retry).toBeInViewport({ ratio: 1 });
  await expect(openCopy(page)).toContainText(dataCopyDate);
  await expect(openCopy(page)).toBeInViewport({ ratio: 1 });
  await expect(guidance).not.toContainText("select one on the map");
  await openCopy(page).click();
  await expect(page.getByTestId("civic-map")).toHaveAttribute("data-feature-count", "25");
  await expect(guidance).toContainText("select one on the map");
  await reconnect(page).click();
  await expect(page).not.toHaveURL(/data=copy/);
  await expect(retry).toBeVisible();
  await openCopy(page).click();
  await expect(page.getByTestId("summary-panel")).toContainText("25 GTA municipalities");
  await page.unroute(core);
  await reconnect(page).click();
  await expect(page).not.toHaveURL(/data=copy/);
  await expect(page.getByTestId("civic-map")).toHaveAttribute("data-feature-count", "25");
  await expect(page.getByTestId("data-copy")).toHaveCount(0);
});

test("an outage offers a dated copy without losing pins, CMHC warnings, trends or exports", async ({ page }, info) => {
  await page.setViewportSize({ width: 320, height: 690 });
  const reads: string[] = [];
  const files: string[] = [];
  await page.route(core, route => {
    reads.push(route.request().url());
    return route.abort("failed");
  });
  page.on("request", request => {
    const path = new URL(request.url()).pathname;
    if (path.startsWith("/published/")) files.push(path);
  });
  await page.goto("/?level=municipality&metric=vacancy_rate&year=2025&geoid=3524001&compare=3524001,3518039&trend=vacancy_rate&trend_frequency=annual&trend_period=2025");
  await expect(openCopy(page)).toBeVisible();
  await expect(page.getByTestId("api-error")).toContainText("Data could not be loaded");
  await expect(page.getByTestId("map-panel").getByTestId("data-quality-badge")).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(files).toEqual([]);
  await openCopy(page).click();
  await expect(page).toHaveURL(/data=copy/);
  reads.length = 0;
  const banner = page.getByTestId("data-copy");
  await expect(banner).toContainText("Live update checks are off");
  await expect(banner).toContainText(dataCopyDate);
  const vacancy = page.getByTestId("detail-panel").locator('[data-metric="vacancy_rate"]');
  await expect(vacancy).toContainText("3.3%");
  await expect(vacancy).toContainText("CMHC grade D");
  await expect(page.getByTestId("comparison-panel").locator("tbody tr")).toHaveCount(2);
  await expect(page.getByTestId("historical-trends")).toContainText(/with caution/i);
  await page.getByText("Data dates and update status", { exact: true }).click();
  await expect(page.locator("footer")).toContainText("Reconnect for current source checks");
  await expect(page.locator("footer")).not.toContainText("Source checked");
  const audit = await new AxeBuilder({ page }).include('[data-testid="data-copy"]').analyze();
  expect(audit.violations.map(v => v.id)).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.getByRole("button", { name: "Reports", exact: true }).click();
  await download(page, "Download PDF", "copy.pdf", info);
  await download(page, "Map PNG", "copy.png", info);
  await page.keyboard.press("Escape");
  await page.getByLabel("CMHC data year", { exact: true }).selectOption("2024");
  await expect(vacancy).not.toContainText("grade D");
  await page.getByTestId("geography-search").fill("Toronto");
  await page.getByRole("option").filter({ hasText: "3520005" }).click();
  await expect(page.getByTestId("detail-panel")).toContainText("Toronto");
  await page.getByRole("button", { name: "Saved views" }).click();
  await page.getByLabel("View name").fill("My copy");
  await page.getByLabel("View name").press("Enter");
  await expect(page.getByRole("link", { name: /My copy/ })).toHaveAttribute("href", /data=copy/);
  await page.keyboard.press("Escape");
  expect(files).toEqual(["/published/municipality.json.gz"]);
  expect(reads).toEqual([]);
  await page.unroute(core);
  await reconnect(page).click();
  await expect(page).not.toHaveURL(/data=copy/);
  await expect(page.getByTestId("detail-panel")).toContainText("Toronto");
  await expect(page.getByLabel("CMHC data year", { exact: true })).toHaveValue("2024");
  await expect(banner).toHaveCount(0);
  expect(new URL(page.url()).searchParams.get("compare")).toBe("3524001,3518039");
});

test("a slow service offers a choice and can recover without downloading the copy", async ({ page }) => {
  const files: string[] = [];
  const pending = Promise.withResolvers<void>();
  page.on("request", request => {
    if (new URL(request.url()).pathname.startsWith("/published/")) files.push(request.url());
  });
  await page.route(core, async route => {
    await pending.promise;
    await route.continue();
  });
  try {
    await page.goto("/");
    await expect(page.getByTestId("data-service-status")).toHaveCount(1);
    await expect(openCopy(page)).toBeVisible({ timeout: 20_000 });
    await expect(page.getByTestId("data-service-status")).toHaveCount(1);
    await expect(page.getByTestId("api-error")).toHaveCount(0);
  } finally {
    pending.resolve();
  }
  await expect(page.getByTestId("summary-panel")).toContainText("25 GTA municipalities");
  await expect(page.getByTestId("data-copy")).toHaveCount(0);
  expect(files).toEqual([]);
});

test("leaving a pending comparison for the data copy does not report an outage", async ({ page }) => {
  // Check the outgoing report in the old document. A network observer may
  // miss requests made while the document is being discarded.
  await page.addInitScript(() => {
    const read = window.fetch;
    window.addEventListener("pagehide", () => sessionStorage.setItem("left-page", "yes"));
    window.fetch = (input, init) => {
      const url = new URL(input instanceof Request ? input.url : input, location.href);
      if (url.pathname === "/api/client-errors") {
        sessionStorage.setItem("unexpected-report", "yes");
        return Promise.resolve(new Response(null, { status: 204 }));
      }
      return read(input, init);
    };
  });
  const pending = Promise.withResolvers<void>();
  await page.route("**/api/compare?**", async route => {
    await pending.promise;
    await route.abort().catch(() => undefined);
  });
  try {
    const comparison = page.waitForRequest("**/api/compare?**");
    await page.goto("/?level=municipality&metric=population&geoid=3524001");
    await comparison;
    await expect(page.getByTestId("detail-panel")).toContainText("Oakville");
    await page.goto("/?data=copy&level=municipality&metric=population&geoid=3524001");
    await expect(page.getByTestId("data-copy")).toContainText("Live update checks are off");
    expect(await page.evaluate(() => sessionStorage.getItem("left-page"))).toBe("yes");
    expect(await page.evaluate(() => sessionStorage.getItem("unexpected-report"))).toBeNull();
  } finally {
    pending.resolve();
  }
});

test("a slow comparison offers a copy in the chart space without moving a shared trend", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 690 });
  const pending = Promise.withResolvers<void>();
  await page.route("**/api/compare?**", async route => {
    await pending.promise;
    await route.continue();
  });
  const comparison = page.getByTestId("comparison-panel");
  const trend = page.getByTestId("historical-trends");
  const trendTop = () => trend.evaluate(node => Math.round(node.getBoundingClientRect().top + scrollY));
  try {
    await page.goto("/?level=municipality&metric=population&geoid=3520005&compare=3520005,3524001&trend=average_rent_total&trend_period=2024#trends");
    await expect(comparison.getByTestId("data-service-status")).toContainText("Still loading the comparison");
    await expect(trend.getByText("Loading historical trends…")).toBeInViewport();
    const before = await trendTop();
    await expect(comparison.getByRole("button", { name: "Open data copy" })).toBeVisible({ timeout: 20_000 });
    await expect(openCopy(page)).toHaveCount(1);
    expect(await trendTop()).toBe(before);
    await expect(trend.getByText("Loading historical trends…")).toBeInViewport();
    await openCopy(page).click();
    await expect(page).toHaveURL(/data=copy/);
  } finally {
    pending.resolve();
  }
  await expect(trend.locator("tbody tr")).toHaveCount(2);
  await expect(trend.getByLabel("Trend period", { exact: true })).toHaveValue("2024");
  await expect(reconnect(page)).toBeVisible();
});

test("a shared tract copy supports all tracts, annual history and lazy transit", async ({ page }) => {
  const attempts: string[] = [];
  await page.route(core, route => {
    attempts.push(route.request().url());
    return route.abort("failed");
  });
  await page.goto("/?data=copy&level=census_tract&metric=housing_starts_total&year=2018&geoid=5350400.16&compare=5350403.16,5350403.05");
  await expect(page.getByTestId("civic-map")).toHaveAttribute("data-feature-count", "1338");
  await expect(page.getByTestId("detail-panel")).toContainText("Markham");
  await expect(page.getByLabel("CMHC data year", { exact: true })).toHaveValue("2018");
  await page.getByLabel("CMHC data year", { exact: true }).selectOption("2025");
  await expect(page.getByTestId("comparison-panel").locator("tbody tr")).toHaveCount(2);
  await page.getByRole("button", { name: "Transit", exact: true }).click();
  await expect(page.getByRole("checkbox", { name: "Subway", exact: true })).toBeEnabled();
  expect(attempts).toEqual([]);
});

test("a damaged copy cannot show numbers and a new download can recover", async ({ page }) => {
  let corrupt = true;
  await page.route("**/published/municipality.json.gz*", async route => {
    if (corrupt) return route.fulfill({ body: '{"items":[]}' });
    return route.continue();
  });
  await page.goto("/?data=copy");
  const error = page.getByTestId("api-error");
  await expect(error).toContainText("could not be loaded or verified");
  await expect(reconnect(page)).toBeVisible();
  await expect(page.getByTestId("summary-panel")).not.toContainText("25 GTA municipalities");
  await expect(page.getByTestId("summary-panel")).not.toContainText("Not available");
  corrupt = false;
  await error.getByRole("button", { name: "Retry", exact: true }).click();
  await expect(page.getByTestId("summary-panel")).toContainText("25 GTA municipalities");
  await expect(page.getByTestId("civic-map")).toHaveAttribute("data-feature-count", "25");
  await expect(error).toHaveCount(0);
});
