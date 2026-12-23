import { readFile } from "node:fs/promises";
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { TRREB_MODE } from "../lib/trreb-mode";

const toronto = "/?level=municipality&geoid=3520005&metric=population";
const markhamTract = "/?level=census_tract&geoid=5350400.16&metric=rent_burden_pct";

test.beforeEach(async ({ page }) => {
  await page.route("https://tiles.openfreemap.org/styles/*", route => route.fulfill({ json: {
    version: 8, sources: {}, layers: [{ id: "background", type: "background", paint: { "background-color": "#eef2ed" } }]
  } }));
});

for (const [action, title] of [
  ["stay", "stays on the chart"],
  ["wheel", "respects scrolling away"],
  ["home", "respects Home before the map arrives"]
] as const) {
  test(`mobile shared link ${title} while comparison loads`, async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    let resume!: () => void;
    const delayed = new Promise<void>(resolve => { resume = resolve; });
    // Hold the comparison until the visitor has had a chance to scroll away.
    const pattern = action === "home" ? "**/api/{compare,map-data}?**" : "**/api/compare?**";
    await page.route(pattern, async route => {
      await delayed;
      await route.continue();
    });
    const panel = page.getByTestId("historical-trends");
    const shortcut = page.getByRole("button", { name: "View trends", exact: true });
    try {
      await page.goto(toronto + "&compare=3520005,3524001&trend=average_rent_total&trend_period=2024#trends");
      if (action === "wheel") {
        await expect(page.getByTestId("detail-panel").locator('[data-metric="population"]')).toContainText("2,794,356");
      }
      await expect(panel.getByText("Loading historical trends…")).toBeInViewport();
      if (action === "wheel") {
        await page.mouse.move(7, 500);
        // Exercise a real sequence of wheel events. One 5,000px delta can
        // be truncated by WebKit's asynchronous scrolling during layout.
        for (let i = 0; i < 8; i++) await page.mouse.wheel(0, -700);
      } else if (action === "home") {
        await expect(page.getByTestId("detail-panel")).not.toBeVisible();
        await page.keyboard.press("Home");
      }
      if (action !== "stay") await expect(shortcut).toBeInViewport({ ratio: 0.9 });
      if (action !== "wheel") {
        // The slow-request notice must stay in the pending panel. A new
        // banner above the dashboard can interrupt native WebKit scrolling.
        const pending = page.getByTestId(action === "home" ? "map-panel" : "comparison-panel");
        await expect(pending.getByTestId("data-service-status")).toBeVisible();
        await expect(action === "home" ? shortcut : panel.getByText("Loading historical trends…")).toBeInViewport();
      }
    } finally {
      resume();
    }
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-selected-geoid", "3520005");
    await expect(panel.locator("tbody tr")).toHaveCount(2);
    await expect(panel.getByLabel("Trend period", { exact: true })).toHaveValue("2024");
    await expect(panel.locator("svg.recharts-surface")).toBeVisible();
    await expect(action === "stay" ? panel.getByTestId("trend-plot") : shortcut).toBeInViewport({ ratio: 0.9 });
  });
}

test("the trends shortcut follows changes to the comparison without losing the map", async ({ page }) => {
  await page.goto("/?level=municipality&geoid=3520005&compare=3524001");
  const trends = page.getByTestId("historical-trends");
  const rows = trends.locator("tbody tr");
  await page.getByRole("button", { name: "View trends", exact: true }).click();
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("Oakville");
  await expect(trends).toBeInViewport();
  await page.getByRole("button", { name: "Add selected area to comparison" }).click();
  await expect(rows).toHaveCount(2);
  await expect(rows.last()).toContainText("Toronto");
  await page.getByRole("button", { name: "Remove Oakville from comparison" }).click();
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("Toronto");
  await expect(page.getByTestId("civic-map")).toHaveAttribute("data-selected-geoid", "3520005");
});

test("reads historical data for pinned areas and restores the prior year", async ({ page }) => {
  await page.goto("/?level=municipality&geoid=3520005&compare=3524001,3520005&trend=housing_completions");
  const trends = page.getByTestId("historical-trends");
  const period = trends.getByLabel("Trend period", { exact: true });
  await expect(period).toHaveValue("2025");
  const rows = trends.locator("tbody tr");
  await expect(rows).toHaveCount(2);
  await expect(rows.first()).toContainText("Oakville");
  await expect(rows.first()).toContainText("3,543");
  await expect(rows.last()).toContainText("14,753");
  await trends.getByRole("button", { name: "Previous trend period" }).click();
  await expect(period).toHaveValue("2024");
  await page.goBack();
  await expect(period).toHaveValue("2025");
  await expect(rows.last()).toContainText("14,753");
});

test("CMHC trends share the exact period, keyboard navigation, chart selection and a full CSV", async ({ page }) => {
  const requests: string[] = [];
  page.on("request", request => {
    if (new URL(request.url()).pathname === "/api/history") requests.push(request.url());
  });
  await page.goto(toronto + "&trend=average_rent_total&trend_frequency=annual&trend_period=2024");
  const panel = page.getByTestId("historical-trends");
  const period = panel.getByLabel("Trend period", { exact: true });
  const torontoRow = panel.getByRole("row").filter({ hasText: "Toronto" });
  await expect(period).toHaveValue("2024");
  await expect(torontoRow).toContainText("$1,851");
  const initialRequests = requests.length;
  await panel.getByRole("button", { name: "Next trend period" }).press("Enter");
  await expect(torontoRow).toContainText("$1,916");
  await expect(torontoRow).toContainText("+3.5%");
  await expect(page).toHaveURL(/trend_period=2025/);
  await panel.getByLabel("Trend metric").selectOption("vacancy_rate");
  await expect(torontoRow).toContainText("+0.5 pp");
  const plot = panel.getByTestId("trend-plot");
  const point = plot.locator("circle.recharts-line-dot").nth(4);
  await expect(point).toBeVisible();
  await plot.scrollIntoViewIfNeeded();
  const box = (await point.boundingBox())!;
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
  await expect(period).toHaveValue("2022");
  await expect(torontoRow).toContainText("1.7%");
  expect(requests).toHaveLength(initialRequests);
  await panel.getByLabel("Trend metric").selectOption("housing_starts_total");
  await expect(torontoRow).toContainText("20,864");
  const downloaded = page.waitForEvent("download");
  await panel.getByRole("button", { name: "Download trend CSV" }).click();
  const csv = await readFile((await (await downloaded).path())!, "utf8");
  expect(csv).toContain('"2018","22761"');
  expect(csv).toContain('"2025","10561"');
  await page.reload();
  await expect(period).toHaveValue("2022");
  await expect(panel.getByLabel("Trend metric")).toHaveValue("housing_starts_total");
  await expect(torontoRow).toContainText("20,864");
  expect((await new AxeBuilder({ page }).include('[data-testid="historical-trends"]').analyze()).violations).toEqual([]);
});

test("a failed map on a dated shared link cannot leave trends loading forever", async ({ page }) => {
  let failed = true;
  await page.route("**/api/map-data?**", route => failed
    ? route.fulfill({ status: 503, json: { detail: "Temporary error" } }) : route.continue());
  await page.goto("/?level=municipality&metric=average_rent_total&year=2024&trend=average_rent_total&trend_period=2023");
  const panel = page.getByTestId("historical-trends");
  await expect(panel.getByRole("alert")).toContainText("Comparison areas could not be loaded");
  failed = false;
  await panel.getByRole("button", { name: "Retry historical trends" }).click();
  await expect(panel.getByLabel("Trend period", { exact: true })).toHaveValue("2023");
  await expect(page.getByLabel("CMHC data year", { exact: true })).toHaveValue("2024");
});

test("a failed comparison explains why history is unavailable and retries without losing pins", async ({ page }) => {
  let failed = true;
  await page.route("**/api/compare?**", route => failed
    ? route.fulfill({ status: 503, json: { detail: "Temporary error" } }) : route.continue());
  await page.goto(toronto + "&compare=3520005&trend=housing_starts_total");
  const panel = page.getByTestId("historical-trends");
  await expect(panel.getByRole("alert")).toContainText("Comparison areas could not be loaded");
  await expect(panel.getByRole("button", { name: "Download trend CSV" })).toBeDisabled();
  failed = false;
  await panel.getByRole("button", { name: "Retry historical trends" }).click();
  await expect(panel.locator("tbody tr")).toHaveCount(1);
  await expect(panel.locator("tbody")).toContainText("10,561");
  await expect(page).toHaveURL(/compare=3520005/);
});

for (const [width, back] of [[320, "scroll"], [390, "keyboard"]] as const) {
  test(`the first trend retry stays in place as a shared profile loads at ${width}px (${back})`, async ({ page }) => {
    let release!: () => void;
    const pending = new Promise<void>(resolve => { release = resolve; });
    await page.route("**/api/map-data?**", async route => {
      await pending;
      await route.continue();
    });
    let requests = 0;
    await page.route("**/api/history?**", route => ++requests === 1
      ? route.fulfill({ status: 503, json: { detail: "Temporary error" } }) : route.continue());
    await page.setViewportSize({ width, height: 820 });
    const profile = page.locator("#selected-geography-details");
    const trends = page.getByTestId("historical-trends");
    const retry = trends.getByRole("button", { name: "Retry historical trends" });
    const add = page.getByRole("button", { name: "Add selected area to comparison" });
    const position = () => retry.evaluate(el => [window.scrollY, el.getBoundingClientRect().top]);
    try {
      await page.goto(markhamTract);
      await expect(page.getByTestId("comparison-panel").locator("tbody tr")).toHaveCount(1);
      await expect(page.getByTestId("comparison-panel")).toContainText("the inspected census tract");
      await expect(add).toHaveAccessibleDescription(/Keep Markham census tract 0400\.16/);
      await expect(add).toBeDisabled();
      await trends.getByRole("button", { name: /Historical trends/ }).press("Enter");
      await expect(retry).toBeVisible();
      await page.evaluate(() => document.fonts.ready);
      await retry.evaluate(el => el.scrollIntoView({ block: "center", behavior: "instant" }));
      await expect(profile).not.toBeInViewport();
      await expect(profile.getByText("Loading selected area…")).toBeVisible();
      const rect = (await retry.boundingBox())!;
      await page.mouse.move(rect.x + rect.width / 2, rect.y + rect.height / 2);
      await page.mouse.down();
      const before = await position();
      release();
      await expect(profile.getByTestId("detail-panel")).toContainText("Markham census tract 0400.16");
      await expect(add).toBeEnabled();
      // Native scroll anchoring can keep the button visually still while
      // WebKit directs the press to the previous document coordinates.
      expect(await position()).toEqual(before);
    } finally {
      release();
      await page.mouse.up();
    }
    await expect(trends.locator("tbody")).toContainText("$1,764");
    expect(requests).toBe(2);

    const sources = profile.locator("summary").filter({ hasText: "Boundary & source details" });
    if (back === "keyboard") {
      await sources.focus();
      await expect(sources).toBeFocused();
      await expect(sources).toBeInViewport();
    } else {
      await page.getByTestId("details-toggle").scrollIntoViewIfNeeded();
    }
    await expect.poll(() => profile.evaluate(el => el.scrollHeight - el.clientHeight)).toBeLessThanOrEqual(1);
    await sources.click();
    await expect(profile.getByText(/Census and CMHC cover different periods/)).toBeVisible();
  });
}

test("tract trends load on demand, retry in place and distinguish missing values from zero on mobile", async ({ page }) => {
  let requests = 0;
  await page.route("**/api/history?**", route => ++requests === 1
    ? route.fulfill({ status: 503, json: { detail: "Temporary error" } }) : route.continue());
  await page.setViewportSize({ width: 320, height: 820 });
  await page.goto(markhamTract);
  const panel = page.getByTestId("historical-trends");
  await expect(page.getByTestId("comparison-panel").locator("tbody tr")).toHaveCount(1);
  expect(requests).toBe(0);
  const toggle = panel.getByRole("button", { name: /Historical trends/ });
  await toggle.press("Enter");
  await expect(panel.getByRole("alert")).toBeVisible();
  await expect(panel.getByRole("button", { name: "Download trend CSV" })).toBeDisabled();
  await panel.getByRole("button", { name: "Retry historical trends" }).click();
  await expect(panel.getByLabel("Trend source")).toHaveCount(0);
  const row = panel.getByRole("row").filter({ hasText: "Markham" });
  await expect(row).toContainText("$1,764");
  await panel.getByLabel("Trend metric").selectOption("vacancy_rate");
  await expect(row.getByRole("cell").first()).toContainText("3.2%");
  await panel.getByLabel("Trend period", { exact: true }).selectOption("2025");
  await expect(row.getByRole("cell").first()).toContainText("Not available");
  await panel.getByLabel("Trend metric").selectOption("housing_starts_total");
  await expect(row.getByRole("cell").first()).toHaveText("0");
  await expect(row).toContainText("-100.0%");
  await page.getByRole("button", { name: "Dark theme", exact: true }).click();
  await panel.scrollIntoViewIfNeeded();
  await expect(panel.getByTestId("trend-plot").locator("svg.recharts-surface")).toBeVisible();
  expect(await panel.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  expect((await new AxeBuilder({ page }).include('[data-testid="historical-trends"]').analyze()).violations).toEqual([]);
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  await expect(page).not.toHaveURL(/trend=/);
});

test("annual resale, monthly resale and quarterly apartment lease reports stay distinct", async ({ page }) => {
  test.skip(TRREB_MODE !== "archive", "The archive is disabled in this build.");
  await page.goto(toronto + "&trend=median_price");
  const panel = page.getByTestId("historical-trends");
  const row = panel.getByRole("row").filter({ hasText: "Toronto" });
  const period = panel.getByLabel("Trend period", { exact: true });
  await expect(period).toHaveValue("2025");
  await expect(row).toContainText("$855,000");
  await panel.getByLabel("Trend frequency").selectOption("monthly");
  await expect(period).toHaveValue("2026-11");
  await expect(row).toContainText("$812,500");
  await period.selectOption("2020-01");
  await expect(row).toContainText("$725,000");
  await expect(panel.getByRole("button", { name: "Previous trend period" })).toBeDisabled();
  await page.setViewportSize({ width: 390, height: 840 });
  await panel.getByLabel("Trend source").selectOption("lease");
  await expect(period).toHaveValue("2026-Q3");
  await expect(row).toContainText("15,917");
  await panel.getByLabel("Trend metric").selectOption("rent_two");
  await expect(row).toContainText("$3,198");
  await expect(panel.getByRole("link", { name: /Q3 2026 report/ }).first()).toHaveAttribute("href", /rental_report_Q3-2026\.pdf#page=2$/);
  expect(await panel.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  await panel.getByLabel("Trend source").selectOption("cmhc");
  await expect(period).toHaveValue("2026");
  await expect(row).toContainText("$1,906");
  await expect(row).toContainText("-0.5%");
  await expect(row).toContainText("+1.0%");
  await period.selectOption("2025");
  await expect(row).toContainText("$1,916");
  await expect(panel.getByText(/MLS® apartment leases/)).toHaveCount(0);
});

test("quarterly trends preserve custom comparisons and distinguish an omitted municipality from no leases", async ({ page }) => {
  test.skip(TRREB_MODE !== "archive", "The archive is disabled in this build.");
  await page.goto(toronto + "&compare=3518039%2C3520005&trend=leased&trend_frequency=quarterly&trend_period=2026-Q2");
  const panel = page.getByTestId("historical-trends");
  const row = panel.getByRole("row").filter({ hasText: "Brock" });
  await expect(panel.locator("tbody tr")).toHaveCount(2);
  await expect(row.getByRole("cell").first()).toContainText("Not available");
  await panel.getByRole("button", { name: "Next trend period" }).click();
  await expect(row.getByRole("cell").first()).toHaveText("0");
  await expect(row.getByRole("cell").last()).toContainText("Not available");
  await expect(page).toHaveURL(/trend_period=2026-Q3/);
});

test("six monthly series and long municipality names fit on desktop and small screens", async ({ page }) => {
  test.skip(TRREB_MODE !== "archive", "The archive is disabled in this build.");
  const pins = ["3519054", "3519044", "3520005", "3521005", "3519038", "3524015"];
  await page.goto(toronto + "&compare=" + pins.join(",") + "&trend=median_price&trend_frequency=monthly");
  const panel = page.getByTestId("historical-trends");
  await expect(panel.locator("tbody tr")).toHaveCount(6);
  await expect(panel.getByRole("row").filter({ hasText: "East Gwillimbury" })).toBeVisible();
  await expect(panel.getByTestId("trend-plot").locator(".recharts-line-curve")).toHaveCount(6);
  await expect(panel.getByText("City of Toronto")).toHaveCount(0);
  const highlight = panel.getByRole("button", { name: /Mississauga.*Highlight trend/ });
  await highlight.press("Enter");
  await expect(highlight).toHaveAttribute("aria-pressed", "true");
  for (const width of [1365, 768, 320]) {
    await page.setViewportSize({ width, height: 900 });
    await panel.scrollIntoViewIfNeeded();
    await expect.poll(() => panel.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  }
  await highlight.click();
  await expect(highlight).toHaveAttribute("aria-pressed", "false");
});
