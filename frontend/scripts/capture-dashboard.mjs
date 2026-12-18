// Keep the documentation scripts in sync with the interactive dashboard.
// Ongoing tile requests make network idleness unreliable as a readiness check.
export const baseURL = process.env.CIVICSCOPE_SCREENSHOT_URL ?? "http://localhost:3000";

export async function waitForMap(page, metric, count = 25) {
  await page.waitForFunction(({ metric, count }) => {
    const map = document.querySelector('[data-testid="civic-map"]');
    return map?.getAttribute("aria-busy") === "false" && map.dataset.metric === metric &&
      Number(map.dataset.featureCount) === count && map.dataset.basemapStatus !== "loading";
  }, { metric, count }, { timeout: 60_000 });
  await page.locator(".maplibregl-canvas").waitFor({ state: "visible" });
  await page.evaluate(() => document.fonts.ready);
}

export async function openDashboard(page) {
  await page.goto(baseURL, { waitUntil: "domcontentloaded" });
  await page.getByTestId("summary-panel").waitFor({ state: "visible", timeout: 60_000 });
  await page.getByLabel("Map metric").selectOption("rent_burden_pct");
  await waitForMap(page, "rent_burden_pct");
}

export async function selectArea(page, query, geoid) {
  await page.getByTestId("geography-search").fill(query);
  await page.getByRole("option").filter({ hasText: geoid }).click();
  await page.getByTestId("detail-panel").getByText(geoid, { exact: false }).first().waitFor({ state: "visible" });
}

export async function openReports(page) {
  await page.getByRole("button", { name: "Reports", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Download PDF" }).waitFor();
}
