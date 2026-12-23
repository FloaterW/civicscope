import { readFile } from "node:fs/promises";
import { expect, test, type Page } from "@playwright/test";
import { dataCopyEnabled } from "../lib/data-copy";

const localFilter = "Show selected geography only";
const tract = "/?level=census_tract&geoid=5350004.00&metric=average_rent_total&year=2026";
const compare = "&compare=5350004.00,5350400.16&trend=average_rent_total&trend_period=2026";

test.beforeEach(async ({ page }) => {
  await page.route("https://tiles.openfreemap.org/styles/*", route => route.fulfill({ json: {
    version: 8, sources: {}, layers: [{ id: "background", type: "background", paint: { "background-color": "#eef2ed" } }]
  } }));
});

async function downloadCsv(page: Page, name = "Export geography data as CSV") {
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name, exact: true }).click();
  return readFile((await (await download).path())!, "utf8");
}

test("filter, saved view, map, trend and both CSV files agree on the geographic source of each rent", async ({ page }, info) => {
  await page.goto(tract + compare);
  const panel = page.getByTestId("detail-panel");
  const rental = panel.locator('[data-topic="rental"]');
  const filter = page.getByRole("checkbox", { name: localFilter });
  const coverage = page.locator("#tract-scope-note");
  await expect(coverage).toContainText("197 direct · 1,128 wider-area · 13 unavailable");
  await expect(rental).toContainText("October 2026");
  await expect(rental).toContainText("$1,502");
  await expect(rental).toContainText("This tract · Grade A");
  await expect(rental).toContainText("3.2%");
  await expect(rental).toContainText("This tract · Grade C");
  await expect(rental).toContainText("$2,343");
  await expect(rental).toContainText("Parent municipality");
  await expect(panel.locator('[data-topic="construction"]')).toContainText("Full year unavailable");
  const trends = page.getByTestId("historical-trends");
  const markham = trends.getByRole("row").filter({ hasText: "Markham" });
  await expect(markham).toContainText("$1,764");
  await filter.press("Space");
  await expect(filter).toBeChecked();
  await expect(coverage).toContainText("197 of 1,338");
  await expect(page).toHaveURL(/scope=local/);
  await expect(rental).not.toContainText("$2,343");
  await expect(rental).not.toContainText("Parent municipality");
  await expect(markham).not.toContainText("$1,764");
  await expect(trends.getByRole("row").filter({ hasText: "Toronto" })).toContainText("$1,502");
  const selected = await downloadCsv(page);
  expect(selected).toContain('"Average rent","1502","October 2026 survey"');
  expect(selected).toContain('"Geography filter","Selected geography only"');
  expect(selected).not.toMatch(/"2343"|parent municipality|Calendar year 2026/);
  const comparison = await downloadCsv(page, "Export CSV for comparison");
  expect(comparison).toContain('"5350004.00","1502"');
  expect(comparison).toContain('"5350400.16","","unavailable"');
  expect(comparison).toContain("No direct tract value · Selected geography only");
  const series = await downloadCsv(page, "Download trend CSV");
  expect(series).toContain("Selected geography only.");
  expect(series).not.toContain('"2026","1764"');
  expect(series).toContain("no direct tract observation");
  await page.getByRole("button", { name: "Saved views" }).click();
  const name = page.getByLabel("View name");
  await name.fill("Direct rent checks");
  await name.press("Enter");
  const view = page.getByRole("link", { name: /Direct rent checks/ });
  await expect(view).toHaveAttribute("href", /scope=local/);
  await expect(page.getByRole("dialog")).toContainText("Selected geography only");
  await page.keyboard.press("Escape");
  await page.reload();
  await expect(filter).toBeChecked();
  await expect(coverage).toContainText("197 of 1,338");
  await expect(rental).toContainText("$1,502");
  await expect(rental).not.toContainText("$2,343");
  await page.getByTestId("civic-map").scrollIntoViewIfNeeded();
  await expect(page.getByTestId("civic-map")).toHaveAttribute("aria-busy", "false");
  await page.screenshot({ path: info.outputPath("direct-rents.png") });
  await filter.uncheck();
  await expect(rental).toContainText("$2,343");
  await expect(markham).toContainText("$1,764");
  await page.getByRole("button", { name: "Municipalities" }).click();
  await expect(page).not.toHaveURL(/scope=local/);
  await expect(filter).toHaveCount(0);
});

test("annual population estimates, Census, construction and survey dates stay separate on a phone", async ({ page }, info) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await page.goto("/?level=municipality&metric=population_estimate&geoid=3520005&year=2025&trend=average_rent_total&trend_period=2026");
  const panel = page.getByTestId("detail-panel");
  const population = panel.locator('[data-topic="population"]');
  await expect(population).toContainText("3,271,830");
  await expect(population).toContainText("2,794,356");
  await expect(population).toContainText("preliminary");
  await expect(panel.locator('[data-topic="construction"] > summary')).toContainText("2025");
  await expect(panel.locator('[data-topic="rental"] > summary')).toContainText("Oct 2026");
  const year = page.getByLabel("Population estimate year", { exact: true });
  await year.selectOption("2024");
  await expect(population).toContainText("3,280,417");
  await expect(population).not.toContainText("preliminary");
  await expect(page).toHaveURL(/year=2024/);
  const detail = await downloadCsv(page);
  expect(detail).toContain('"Population estimate","3280417","July 1, 2024"');
  expect(detail).toContain('"Housing starts","10561","Calendar year 2025"');
  expect(detail).toContain('"Average rent","1906","October 2026 survey"');
  const trends = page.getByTestId("historical-trends");
  const city = trends.getByRole("row").filter({ hasText: "Toronto" });
  await expect(city).toContainText("$1,906");
  await expect(city).toContainText("-0.5%");
  await expect(city).toContainText("+1.0%");
  await expect(city).toContainText("Grade A");
  await city.scrollIntoViewIfNeeded();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: info.outputPath("same-buildings-mobile.png") });
  const metric = page.getByLabel("Map metric", { exact: true });
  await metric.selectOption("average_rent_total");
  const cmhcYear = page.getByLabel("CMHC data year", { exact: true });
  await expect(cmhcYear).toHaveValue("2026");
  await metric.selectOption("housing_starts_total");
  await expect(cmhcYear).toHaveValue("2025");
  await expect(cmhcYear.locator('option[value="2026"]')).toHaveCount(0);
  await expect(panel.locator('[data-topic="construction"]')).toContainText("10,561");
});

test("published construction counts retain zero, changed boundaries and independent municipal totals", async ({ page }) => {
  await page.goto("/?level=census_tract&metric=units_under_construction&geoid=5350017.01&year=2025");
  const section = page.getByTestId("detail-panel").locator('[data-topic="construction"]');
  const count = (key: string) => section.locator('[data-metric="' + key + '"] .tabular-nums');
  const year = page.getByLabel("CMHC data year", { exact: true });
  const filter = page.getByRole("checkbox", { name: localFilter });
  await expect(count("housing_starts_total")).toHaveText("0");
  await expect(count("units_under_construction")).toHaveText("3,272");
  await expect(count("unabsorbed_units")).toHaveText("17");
  await year.selectOption("2024");
  await expect(count("units_under_construction")).toHaveText("3,478");
  await expect(section.getByRole("note")).toContainText("60,476 combined vs. 60,467 published");
  await section.getByText("Starts by dwelling type").click();
  await expect(section.getByText("Apartment and other").locator("..")).toContainText("1,738");
  await year.selectOption("2022");
  await expect(count("housing_starts_total")).toHaveText("179");
  await expect(section).toContainText("Parent tract estimate");
  await expect(section.getByText("Starts by dwelling type")).toHaveCount(0);
  await filter.check();
  await expect(count("housing_starts_total")).toHaveText("Not available");
  await expect(section).toContainText("Historical counts are hidden");
  await page.goto("/?level=census_tract&metric=housing_starts_total&geoid=5350065.01&year=2022&scope=local");
  await expect(filter).toBeChecked();
  await expect(count("housing_starts_total")).toHaveText("1,261");
  await expect(section.getByText("Starts by dwelling type")).toBeVisible();
});

test("a bedroom metric opens its own historical view and hides borrowed observations throughout", async ({ page }) => {
  await page.goto(tract.replace("average_rent_total", "average_rent_3br_plus"));
  const card = page.getByTestId("detail-panel").locator("[data-selected-metric]");
  await expect(card).toHaveAttribute("data-metric", "average_rent_3br_plus");
  await expect(card).toContainText("$2,343");
  await expect(card).toContainText("Parent municipality");
  const panel = page.getByTestId("historical-trends");
  await panel.getByRole("button", { name: /Historical trends/ }).click();
  await expect(panel.getByLabel("Trend metric")).toHaveValue("average_rent_3br_plus");
  await expect(panel.getByLabel("Trend period", { exact: true })).toHaveValue("2026");
  await expect(panel.locator("tbody")).toContainText("$2,343");
  await expect(panel.locator("tbody")).toContainText("parent municipality");
  await expect(panel).toContainText("October Rental Market Survey");
  await page.getByRole("checkbox", { name: localFilter }).check();
  await expect(card).toContainText("Not published");
  await expect(panel.locator("tbody")).toContainText("Not available");
  const csv = await downloadCsv(page, "Download trend CSV");
  expect(csv).toContain('"2026","","CAD",""');
  expect(csv).not.toMatch(/"2343"|"3238"/);
  await expect(page.getByTestId("comparison-panel")).not.toContainText("$2,343");
});

test("dwelling starts and December inventories agree on years, sources and reconciliation notes", async ({ page }) => {
  await page.goto("/?level=census_tract&metric=housing_starts_apartment&geoid=5350017.01&year=2024");
  const selected = page.getByTestId("detail-panel").locator("[data-selected-metric]");
  await expect(selected).toHaveAttribute("data-metric", "housing_starts_apartment");
  await expect(selected).toContainText("1,738");
  const panel = page.getByTestId("historical-trends");
  await panel.getByRole("button", { name: /Historical trends/ }).click();
  await expect(panel.getByLabel("Trend metric")).toHaveValue("housing_starts_apartment");
  const period = panel.getByLabel("Trend period", { exact: true });
  await expect(period).toHaveValue("2024");
  await expect(period.locator("option")).toHaveCount(8);
  await expect(panel.locator("tbody")).toContainText("1,738");
  await panel.getByLabel("Trend metric").selectOption("units_under_construction");
  await expect(panel.locator("tbody")).toContainText("3,478");
  await expect(panel).toContainText("60,476 combined vs. 60,467 published");
  const csv = await downloadCsv(page, "Download trend CSV");
  expect(csv).toContain('"2024","3478"');
  expect(csv).toContain("December");
  expect(csv).toContain("60,476 combined vs. 60,467 published");
  expect(csv).not.toContain('"2026"');
  await page.getByRole("checkbox", { name: localFilter }).check();
  await expect(panel).not.toContainText("60,476 combined");
  await expect(panel).toContainText("tract sum differs");
  await period.selectOption("2022");
  await expect(panel.locator("tbody")).toContainText("Not available");
  await period.selectOption("2025");
  await expect(panel.locator("tbody")).toContainText("3,272");
});

test("a search result uses the chosen estimate year even when the map cannot load", async ({ page }) => {
  await page.route("**/api/map-data?**", route => route.fulfill({ status: 503, json: { detail: "Map unavailable" } }));
  await page.goto("/?level=municipality&metric=population_estimate&year=2018");
  const year = page.getByLabel("Population estimate year", { exact: true });
  await expect(year).toHaveValue("2018");
  await page.getByTestId("geography-search").fill("Toronto");
  await page.getByRole("option").filter({ hasText: "Toronto" }).first().click();
  const population = page.getByTestId("detail-panel").locator('[data-topic="population"]');
  await expect(population).toContainText("July 1, 2018");
  await expect(population).toContainText("2,903,971");
  await expect(population).not.toContainText("3,271,830");
  await year.selectOption("2024");
  await expect(population).toContainText("3,280,417");
});

test("a failed tract request does not disable a later successful load of the same map", async ({ page }) => {
  await page.goto("/?level=municipality&metric=population");
  const map = page.getByTestId("civic-map");
  await expect(map).toHaveAttribute("aria-busy", "false");
  const tracts = page.getByRole("button", { name: "Census tracts" });
  await page.route("**/api/map-data?**", route => route.fulfill({
    status: 503, json: { detail: "Temporary map outage" }
  }), { times: 1 });
  await tracts.click();
  await expect(page.getByText("Temporary map outage", { exact: false }).first()).toBeVisible();
  await page.getByRole("button", { name: "Municipalities" }).click();
  await expect(map).toHaveAttribute("data-geography-type", "municipality");
  await tracts.click();
  await expect(map).toHaveAttribute("data-geography-type", "census_tract");
  await expect(page.getByRole("checkbox", { name: localFilter })).toBeVisible();
  await expect(page.getByText("Temporary map outage", { exact: false })).toHaveCount(0);
});

for (const [metric, period, value] of [
  ["average_rent_2br", "2026", "$2,062"],
  ["housing_starts_apartment", "2025", "9,712"]
]) {
  test(`opening trends while the first ${metric} map is pending keeps its real reporting year`, async ({ page }) => {
    let release!: () => void;
    const gate = new Promise<void>(resolve => { release = resolve; });
    await page.route("**/api/map-data?**", async route => {
      await gate;
      await route.continue();
    });
    const year = page.getByLabel("CMHC data year", { exact: true });
    try {
      await page.goto("/?level=municipality&geoid=3520005&metric=" + metric);
      await expect(year).toBeDisabled();
      await expect(year).not.toHaveValue("2021");
      await page.getByRole("button", { name: "View trends", exact: true }).click();
      await expect(page).toHaveURL(new RegExp("trend=" + metric));
      await expect(page).not.toHaveURL(/trend_period=2021/);
    } finally {
      release();
    }
    await expect(year).toHaveValue(period);
    const trends = page.getByTestId("historical-trends");
    await expect(trends.getByLabel("Trend period", { exact: true })).toHaveValue(period);
    await expect(trends.getByRole("row").filter({ hasText: "Toronto" })).toContainText(value);
    await expect(page.getByTestId("detail-panel").locator("[data-selected-metric]")).toContainText(value);
  });
}

test("a change of survey metric during first load keeps the requested historical year", async ({ page }) => {
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/map-data?**", async route => {
    await gate;
    await route.continue();
  });
  try {
    await page.goto("/?level=municipality&metric=average_rent_total&year=2019&geoid=3520005");
    await page.getByLabel("Map metric", { exact: true }).selectOption("vacancy_rate");
    await expect(page).toHaveURL(/year=2019/);
  } finally {
    release();
  }
  await expect(page.getByLabel("CMHC data year", { exact: true })).toBeEnabled();
  await expect(page.getByLabel("CMHC data year", { exact: true })).toHaveValue("2019");
  await expect(page.getByTestId("detail-panel").locator('[data-topic="rental"]')).toContainText("October 2019");
});

test("transit comparisons wait for map provenance before exporting", async ({ page }) => {
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/map-data?**", async route => {
    await gate;
    await route.continue();
  });
  const exportButton = page.getByRole("button", { name: "Export CSV for comparison" });
  try {
    await page.goto("/?level=census_tract&metric=transit_score&geoid=5350403.16");
    await expect(page.getByTestId("comparison-panel")).toContainText("84.2");
    await expect(exportButton).toBeDisabled();
  } finally {
    release();
  }
  await expect(exportButton).toBeEnabled();
  const comparison = await downloadCsv(page, "Export CSV for comparison");
  expect(comparison).toContain("York Region Transit");
  expect(comparison).toContain("Milton Transit");
  expect(comparison).toContain("Burlington Transit is excluded");
  expect(comparison).toContain("2026-12-13");
  expect(comparison).not.toContain("Unknown");
});

test("withheld observations, mobile navigation and long area labels stay clear on narrow screens", async ({ page }, info) => {
  await page.setViewportSize({ width: 320, height: 690 });
  await page.goto("/?level=municipality&geoid=3519036&metric=vacancy_rate&year=2025" +
    "&compare=3519036,3519049,3520005,3519038,3518013,3524001&trend=average_rent_total&trend_period=2026");
  const details = page.getByTestId("detail-panel");
  await expect(details).toContainText("Withheld by CMHC");
  const jump = page.getByRole("button", { name: "View details", exact: true });
  await jump.click();
  await expect(page.locator("#selected-geography-details")).toBeFocused();
  await expect(details.getByTestId("detail-panel-header")).toBeInViewport();
  const selection = await downloadCsv(page);
  expect(selection.split("\n").find(row => row.startsWith('"Vacancy rate",'))).toContain("Withheld by CMHC");
  const comparison = await downloadCsv(page, "Export CSV for comparison");
  expect(comparison.split("\n").find(row => row.includes('"3519036"'))).toContain("Withheld by CMHC");
  expect(comparison.split("\n").find(row => row.includes('"3519049"'))).not.toContain("Withheld by CMHC");
  const panel = page.getByTestId("historical-trends");
  const row = panel.getByRole("row").filter({ hasText: "Richmond Hill" });
  await expect(row).toContainText("Grade D");
  const name = row.getByRole("rowheader");
  expect((await name.boundingBox())!.width).toBeGreaterThan(210);
  await panel.screenshot({ path: info.outputPath("narrow-trends.png") });
  await panel.getByLabel("Trend metric").selectOption("vacancy_rate");
  await panel.getByLabel("Trend period", { exact: true }).selectOption("2025");
  const series = await downloadCsv(page, "Download trend CSV");
  expect(series.split("\n").find(line => line.includes('"3519036"') && line.includes('"2025"'))).toContain("withheld by CMHC");
});

test("a staggered release keeps the requested year and pins in a clearly dated copy", async ({ page }) => {
  test.skip(!dataCopyEnabled, "A legacy database mode has no self-contained dashboard copy.");
  await page.route("**/api/map-data?**", async route => {
    if (new URL(route.request().url()).searchParams.get("metric") === "population_estimate") {
      return route.fulfill({ status: 400, json: { detail: "Unsupported metric: population_estimate" } });
    }
    const response = await route.fetch();
    const body = await response.json();
    delete body.metadata.rental_years;
    delete body.metadata.population_years;
    delete body.metadata.metric_catalog.population_estimate;
    body.metadata.cmhc_year = 2025;
    return route.fulfill({ response, json: body });
  });
  await page.goto(tract + compare + "&scope=local");
  await expect(page.getByTestId("data-copy")).toContainText("Live update checks are off.");
  const params = new URL(page.url()).searchParams;
  expect(params.get("year")).toBe("2026");
  expect(params.get("scope")).toBe("local");
  expect(params.get("compare")).toBe("5350004.00,5350400.16");
  await expect(page.getByTestId("detail-panel").locator("[data-selected-metric]")).toContainText("$1,502");
  await page.goto("/?level=municipality&metric=population_estimate&year=2024&geoid=3520005");
  await expect(page.getByTestId("data-copy")).toContainText("Live update checks are off.");
  await expect(page.getByTestId("detail-panel").locator("[data-selected-metric]")).toContainText("3,280,417");
  await page.unroute("**/api/map-data?**");
  await page.getByRole("button", { name: "Reconnect to data service" }).click();
  await expect(page).not.toHaveURL(/data=copy/);
  await expect(page.getByTestId("detail-panel").locator("[data-selected-metric]")).toContainText("3,280,417");
});

test("the published dashboard copy respects direct-only coverage and survey year offline", async ({ page }) => {
  test.skip(!dataCopyEnabled, "The legacy TRREB service requires the API");
  const requests: string[] = [];
  await page.route("**/api/**", route => {
    if (new URL(route.request().url()).port === "8000") {
      requests.push(route.request().url());
      return route.abort();
    }
    return route.continue();
  });
  await page.goto(tract + "&scope=local&data=copy");
  const coverage = page.locator("#tract-scope-note");
  await expect(coverage).toContainText("197 of 1,338");
  const rental = page.getByTestId("detail-panel").locator('[data-topic="rental"]');
  await expect(rental).toContainText("$1,502");
  await page.getByLabel("CMHC data year", { exact: true }).selectOption("2025");
  await expect(coverage).toContainText("187 of 1,338");
  await expect(rental).toContainText("$1,460");
  await expect(rental).not.toContainText("Parent municipality");
  expect(requests).toEqual([]);
});
