import { chromium } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { baseURL, openDashboard, openReports, selectArea, waitForMap } from "./capture-dashboard.mjs";

const screenshotDir = resolve(dirname(fileURLToPath(import.meta.url)), "../../docs/screenshots");
await mkdir(screenshotDir, { recursive: true });

const browser = await chromium.launch();
try {
  const page = await browser.newPage({ viewport: { width: 1320, height: 1142 }, reducedMotion: "reduce" });

  async function save(name) {
    await page.evaluate(() => window.scrollTo({ top: 0, left: 0, behavior: "instant" }));
    // Let MapLibre finish painting the new data after React commits the update.
    await page.waitForTimeout(1000);
    await page.screenshot({ path: resolve(screenshotDir, name), animations: "disabled" });
  }

  await openDashboard(page);
  await save("overview-dashboard.png");

  await page.getByLabel("Map metric").selectOption("median_income");
  await waitForMap(page, "median_income");
  await selectArea(page, "Toronto", "3520005");
  await save("selected-toronto.png");

  await page.getByLabel("Map metric").selectOption("population_growth_pct");
  await waitForMap(page, "population_growth_pct");
  await save("population-growth.png");
  await openReports(page);
  await save("area-report.png");
  await page.keyboard.press("Escape");

  await page.getByRole("button", { name: "Census tracts" }).click();
  await page.getByLabel("Map metric").selectOption("rent_burden_pct");
  await waitForMap(page, "rent_burden_pct", 1338);
  await save("census-tracts.png");

  await page.setViewportSize({ width: 1440, height: 875 });
  const rentView = new URL(baseURL);
  rentView.search = new URLSearchParams({
    level: "census_tract", metric: "average_rent_total", year: "2026",
    geoid: "5350004.00", scope: "local"
  }).toString();
  await page.goto(rentView.href, { waitUntil: "domcontentloaded" });
  await waitForMap(page, "average_rent_total", 1338);
  await page.locator("#tract-scope-note").filter({ hasText: "197 of 1,338" }).waitFor();
  await page.getByTestId("detail-panel").getByText("$1,502", { exact: true }).first().waitFor();
  await save("direct-tract-rents.png");

  await page.setViewportSize({ width: 390, height: 1060 });
  await openDashboard(page);
  await save("mobile-overview.png");
  console.log(`Screenshots saved to ${screenshotDir}`);
} finally {
  await browser.close();
}
