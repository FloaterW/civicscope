import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { download } from "./report-files";
import { siteUrl } from "../lib/site";

const view = "/?level=municipality&metric=vacancy_rate&year=2024&geoid=3520005&compare=3520005,3524001&trend=rent_one&trend_frequency=quarterly&trend_period=2024-Q4&campaign=other";
const mobile = { width: 320, height: 690 };
test.beforeEach(async ({ page }) => {
  await page.route("https://tiles.openfreemap.org/**", route => route.fulfill({ json: {
    version: 8, sources: {}, layers: [{ id: "background", type: "background", paint: { "background-color": "#eef2ed" } }]
  } }));
});

async function accessible(page: Page, selector: string) {
  const results = await new AxeBuilder({ page }).include(selector).analyze();
  expect(results.violations.map(v => [v.id, v.nodes.map(n => [n.target, n.failureSummary])])).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
}

test("backward navigation keeps report buttons clear of the heading on short screens", async ({ page }) => {
  await page.setViewportSize({ width: 568, height: 320 });
  await page.emulateMedia({ forcedColors: "active", reducedMotion: "reduce" });
  const ids = "5350430.03,5350430.05,5350430.06,5350430.07,5350430.08,5350431.01";
  await page.goto(`/?level=census_tract&metric=vacancy_rate&geoid=5350430.03&year=2018&compare=${ids}`);
  await expect(page.getByTestId("comparison-panel").locator("tbody tr")).toHaveCount(6);
  await expect(page.getByTestId("detail-panel")).toContainText("Whitchurch");
  await page.getByRole("button", { name: "Reports", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("link").focus();
  for (const name of ["Comparison PNG", "Map PNG", "Download PDF"]) {
    await page.keyboard.press("Shift+Tab");
    const button = dialog.getByRole("button", { name, exact: true });
    await expect(button).toBeFocused();
    // A sticky heading can obscure a button even when it is in the viewport.
    await expect.poll(() => button.evaluate(el => {
      const box = el.getBoundingClientRect();
      return el.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2));
    })).toBe(true);
  }
});

test("shared pages have distinct canonical links and full-size social previews", async ({ page }) => {
  for (const path of ["/", "/methodology"]) {
    await page.goto(path === "/" ? view : path);
    const canonical = new URL(path, siteUrl).href;
    const link = await page.locator('link[rel="canonical"]').getAttribute("href");
    const social = await page.locator('meta[property="og:url"]').getAttribute("content");
    expect(new URL(link!).href).toBe(canonical);
    expect(new URL(social!).href).toBe(canonical);
    for (const [selector, file] of [
      ['meta[property="og:image"]', "opengraph-image"],
      ['meta[name="twitter:image"]', "twitter-image"]
    ] as const) {
      const tag = page.locator(selector);
      await expect(tag).toHaveAttribute("content", /^https?:\/\//);
      const source = new URL((await tag.getAttribute("content"))!);
      expect(source.pathname).toBe((path === "/" ? "" : path) + "/" + file);
      const response = await page.request.get(source.pathname + source.search);
      expect(response.status()).toBe(200);
      expect(response.headers()["content-type"]).toContain("image/png");
      const bytes = await response.body();
      expect([bytes.readUInt32BE(16), bytes.readUInt32BE(20)]).toEqual([1200, 630]);
    }
  }
});

test("rental cautions follow the year and survive compact exports", async ({ page }, info) => {
  await page.setViewportSize(mobile);
  await page.goto("/?level=municipality&metric=vacancy_rate&year=2025&geoid=3524001&compare=3524001,3518039&trend=vacancy_rate&trend_frequency=annual&trend_period=2025");
  const panel = page.getByTestId("detail-panel");
  const vacancy = panel.locator('[data-metric="vacancy_rate"]');
  await expect(vacancy).toContainText("3.3%");
  await expect(vacancy).toContainText("CMHC grade D");
  await expect(panel.locator('[data-metric="average_rent_total"]')).not.toContainText("grade D");
  await expect(page.getByTestId("historical-trends")).toContainText(/with caution/i);
  const done = page.waitForEvent("download");
  await panel.getByRole("button", { name: "Export geography data as CSV" }).click();
  const csv = await readFile((await (await done).path())!, "utf8");
  expect(csv).toMatch(/"Vacancy rate","3\.3".+CMHC grade D/);
  await page.getByRole("button", { name: "Reports", exact: true }).click();
  await page.getByRole("radio", { name: /Comparison.*Oakville/ }).check();
  await download(page, "Download PDF", "caution.pdf", info);
  await page.keyboard.press("Escape");
  await page.getByLabel("CMHC data year", { exact: true }).selectOption("2024");
  await expect(vacancy).not.toContainText("grade D");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
});

test("reports and graphics work with keyboard navigation and real data", async ({ page }, info) => {
  test.setTimeout(100_000);
  await page.goto(view);
  const reports = page.getByRole("button", { name: "Reports", exact: true });
  await expect(reports).toBeEnabled();
  await reports.focus();
  await expect(reports).toBeFocused();
  await reports.press("Enter");
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("radio", { name: /Area profile.*Toronto/ })).toBeChecked();
  await expect(dialog).toContainText("Q4 2024");
  await expect(dialog).toContainText("CMHC rentals Oct 2024");
  await expect(dialog).toContainText("Construction 2024");
  await accessible(page, "dialog");
  await download(page, "Download PDF", "toronto.pdf", info);
  await dialog.getByRole("radio", { name: /Comparison.*Oakville/ }).check();
  await download(page, "Download PDF", "comparison.pdf", info);
  await download(page, "Map PNG", "map.png", info);
  await download(page, "Comparison PNG", "chart.png", info);
  await page.keyboard.press("Escape");
  await expect(dialog).not.toBeVisible();
  await expect(reports).toBeFocused();
  await download(page, "Download chart PNG", "trend.png", info);
});

test("six-area comparisons keep all five period-specific source notices in the PDF", async ({ page }, info) => {
  await page.goto("/?level=municipality&metric=population&geoid=3524001&compare=3524001,3518001,3519036,3521005,3520005,3524015&resale_year=2023&resale_open=1&trend=rent_two&trend_frequency=quarterly&trend_period=2024-Q4");
  await page.getByRole("button", { name: "Reports", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("radio", { name: /Comparison.*Oakville/ }).check();
  await expect(dialog).toContainText("Q4 2024");
  await download(page, "Download PDF", "six-notices.pdf", info);
});

test("saved views restore the full comparison and history without retaining unrelated parameters", async ({ page }) => {
  await page.setViewportSize(mobile);
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto(view);
  await expect(page.getByTestId("detail-panel")).toContainText("Toronto");
  const button = page.getByRole("button", { name: "Saved views" });
  await button.click();
  const name = page.getByLabel("View name");
  await name.fill("Two cities");
  await expect(page.getByRole("button", { name: "Save view", exact: true })).toBeEnabled();
  await name.press("Enter");
  const link = page.getByRole("link", { name: /Two cities/ });
  await expect(link).not.toHaveAttribute("href", /campaign/);
  await accessible(page, "dialog");
  await name.fill("Two cities");
  await name.press("Enter");
  await expect(page.getByRole("dialog").getByRole("alert")).toContainText("already in use");
  await page.keyboard.press("Escape");
  await page.goto("/");
  await button.click();
  await link.click();
  await expect(page.getByLabel("CMHC data year")).toHaveValue("2024");
  await expect(page.getByLabel("Trend period", { exact: true })).toHaveValue("2024-Q4");
  await expect(page.getByTestId("comparison-panel").locator("tbody tr")).toHaveCount(2);
  await button.click();
  await page.getByRole("button", { name: "Remove Two cities" }).click();
  await page.getByRole("button", { name: "Remove", exact: true }).click();
  await page.reload();
  await button.click();
  await expect(page.getByRole("dialog")).toContainText("Your saved views will appear here");
  await name.fill("95xZ".repeat(18));
  await name.press("Enter");
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("status")).toContainText("Saved");
  expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
});

test("the small-screen map keeps the legend out of the way and the methodology is readable", async ({ page }) => {
  await page.setViewportSize(mobile);
  await page.goto("/?geoid=3520005&metric=rent_burden_pct");
  const legend = page.getByTestId("map-legend");
  const button = legend.getByRole("button");
  await expect(button).toHaveAttribute("aria-expanded", "false");
  expect((await legend.boundingBox())!.height).toBeLessThan(55);
  await button.press("Enter");
  await expect(legend.locator("[data-legend-class]").first()).toBeVisible();
  await button.press("Escape");
  await expect(legend.locator("[data-legend-class]").first()).not.toBeVisible();
  await page.getByRole("link", { name: "Methodology", exact: true }).click();
  await expect(page.getByRole("heading", { name: "How to read the housing data" })).toBeVisible();
  await accessible(page, "main");
  await page.getByRole("button", { name: "Dark theme" }).click();
  await expect(page.locator("html")).toHaveClass(/dark/);
  await accessible(page, "main");
  await page.goBack();
  await expect(page.getByTestId("detail-panel")).toContainText("Toronto");
});

test("tract reports also work with older map responses containing collapsed line fragments", async ({ page }, info) => {
  let mixed = false;
  await page.route("**/api/map-data?**", async route => {
    const response = await route.fetch();
    const json = await response.json();
    const tract = json.features.find((f: { properties: { geoid: string } }) => f.properties.geoid === "5350017.01");
    if (tract) {
      mixed = true;
      tract.geometry = { type: "GeometryCollection", geometries: [
        tract.geometry, { type: "LineString", coordinates: [[-79.3567, 43.65475], [-79.3566, 43.6547]] }
      ] };
    }
    await route.fulfill({ response, json });
  });
  await page.goto("/?level=census_tract&metric=housing_completions&year=2025&geoid=5350017.01");
  await expect(page.getByTestId("detail-panel").locator('[data-metric="housing_completions"]')).toContainText("206");
  expect(mixed).toBe(true);
  await page.getByRole("button", { name: "Reports", exact: true }).click();
  await download(page, "Map PNG", "earlier-map.png", info);
  await download(page, "Download PDF", "earlier-map.pdf", info);
});

test("a transit tract report stays local to the selected geography and works with storage unavailable", async ({ page }, info) => {
  await page.setViewportSize(mobile);
  await page.addInitScript(() => Object.defineProperty(window, "localStorage", { get() { throw new Error("Storage unavailable"); } }));
  const archive: string[] = [];
  page.on("request", r => { if (r.url().includes("/api/trreb-archive")) archive.push(r.url()); });
  await page.goto("/?level=census_tract&metric=transit_score&geoid=5350403.16");
  await page.getByRole("button", { name: "Saved views" }).click();
  await expect(page.getByRole("dialog")).toContainText("Bookmark the dashboard link");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Reports", exact: true }).click();
  await expect(page.getByRole("dialog")).toContainText("Markham");
  await download(page, "Download PDF", "tract.pdf", info);
  expect(archive).toEqual([]);
});
