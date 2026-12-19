import { readFile } from "node:fs/promises";
import { expect, test, type Page } from "@playwright/test";

async function selectArea(page: Page, name: string) {
  await page.getByTestId("geography-search").fill(name);
  await page.getByRole("option").filter({ hasText: name }).click();
  await expect(page.getByTestId("detail-panel")).toContainText(name);
}

test.describe("launch comparison journeys", () => {
  test.beforeEach(async ({ page }) => {
    await page.route("https://tiles.openfreemap.org/**", async (route) => {
      if (new URL(route.request().url()).pathname.startsWith("/styles/")) {
        await route.fulfill({ json: { version: 8, sources: {}, layers: [{ id: "background", type: "background", paint: { "background-color": "#eef2ed" } }] } });
      } else await route.abort();
    });
  });

  test("custom Oakville and Burlington comparison survives sharing, reload, and history", async ({ page, context }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await page.goto("/?campaign=launch#comparison");
    const panel = page.getByTestId("comparison-panel");
    const add = panel.getByRole("button", { name: "Add selected area to comparison" });
    await expect(add).toBeDisabled();
    await expect(add).toHaveAccessibleDescription(/Select an area on the map/);
    await selectArea(page, "Oakville");
    await expect(add).toHaveAccessibleDescription("Start with Oakville only. This replaces the suggested group.");
    await add.click();
    await expect(panel.locator("tbody tr")).toHaveCount(1);
    await expect(add).toHaveAccessibleDescription(/Oakville is already in your list/);
    await selectArea(page, "Burlington");
    await expect(add).toHaveAccessibleDescription("Add Burlington as area 2 of 6.");
    await add.click();
    await expect(panel.locator("tbody tr")).toHaveCount(2);
    await expect(panel.locator("tbody")).toContainText("Oakville");
    await expect(panel.locator("tbody")).toContainText("Burlington");
    await expect(add).toBeDisabled();
    const shared = new URL(page.url());
    expect(shared.searchParams.get("compare")?.split(",")).toHaveLength(2);
    expect(shared.searchParams.get("campaign")).toBe("launch");
    expect(shared.hash).toBe("#comparison");
    await panel.getByRole("button", { name: "Copy view link" }).click();
    await expect(panel.getByRole("status")).toHaveText("View link copied.");
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(shared.href);
    await page.reload();
    await expect(panel.locator("tbody tr")).toHaveCount(2);
    await panel.getByRole("button", { name: "Remove Oakville from comparison" }).click();
    await expect(panel.locator("tbody tr")).toHaveCount(1);
    await expect(panel.locator("tbody")).toContainText("Burlington");
    await page.goBack();
    await expect(panel.locator("tbody tr")).toHaveCount(2);
    expect(new URL(page.url()).searchParams.get("compare")).toBe(shared.searchParams.get("compare"));
  });

  test("unknown comparison areas do not consume slots or survive in a copied link", async ({ page, context }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await page.goto("/?geoid=3520005&compare=9999999,3524001,9999998,9999997,9999996,9999995&resale_year=2023&campaign=test#comparison");
    const panel = page.getByTestId("comparison-panel");
    await expect(panel.getByRole("button", { name: "Remove Oakville from comparison" })).toBeVisible();
    await expect(page.getByTestId("detail-panel")).toContainText("Toronto");
    const add = panel.getByRole("button", { name: "Add selected area to comparison" });
    await expect(add).toBeEnabled();
    await panel.getByRole("button", { name: "Copy view link" }).click();
    await expect(panel.getByRole("status")).toHaveText("View link copied.");
    const copied = new URL(await page.evaluate(() => navigator.clipboard.readText()));
    expect(copied.searchParams.get("compare")).toBe("3524001");
    expect(copied.searchParams.get("resale_year")).toBe("2023");
    expect(copied.searchParams.get("campaign")).toBe("test");
    expect(copied.hash).toBe("#comparison");
    await add.click();
    await expect(panel.getByRole("status")).toBeEmpty();
    await expect(panel.locator("tbody tr")).toHaveCount(2);
    await page.goBack();
    await expect(panel.locator("tbody tr")).toHaveCount(1);
    expect(new URL(page.url()).searchParams.get("compare")).toBe("3524001");
  });

  test("a comparison failure preserves the link until a successful retry confirms missing areas", async ({ page }) => {
    let fail = true;
    await page.route("**/api/compare?**", route => fail
      ? route.fulfill({ status: 503, json: { detail: "Temporarily unavailable" } })
      : route.continue());
    await page.goto("/?compare=9999999");
    await expect(page.getByTestId("api-error")).toBeVisible();
    expect(new URL(page.url()).searchParams.get("compare")).toBe("9999999");
    fail = false;
    await page.getByTestId("api-error").getByRole("button", { name: "Retry" }).click();
    await expect(page.getByText("No shared areas were found. Default comparison restored.")).toBeVisible();
    await expect(page.getByTestId("comparison-panel").locator("tbody")).toContainText("Toronto");
    expect(new URL(page.url()).searchParams.has("compare")).toBe(false);
  });

  test("search and comparisons remain usable when WebGL2 is unavailable", async ({ page }) => {
    await page.addInitScript(() => {
      const original = HTMLCanvasElement.prototype.getContext;
      Object.defineProperty(HTMLCanvasElement.prototype, "getContext", {
        value: function (this: HTMLCanvasElement, kind: string, options?: unknown) {
          return kind === "webgl2" ? null : Reflect.apply(original, this, [kind, options]);
        }
      });
    });
    await page.goto("/");
    await expect(page.getByTestId("civic-map").getByRole("alert")).toContainText("WebGL2");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("aria-busy", "false");
    await expect(page.getByText("Drawing boundaries…")).toHaveCount(0);
    await selectArea(page, "Oakville");
    const panel = page.getByTestId("comparison-panel");
    await panel.getByRole("button", { name: "Add selected area to comparison" }).click();
    await expect(panel.locator("tbody tr")).toHaveCount(1);
    await expect(panel.locator("tbody")).toContainText("Oakville");
  });

  test("comparison guidance explains the limit and how to keep a tract at 320px", async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 740 });
    const panel = page.getByTestId("comparison-panel");
    const add = panel.getByRole("button", { name: "Add selected area to comparison" });
    await page.goto("/?level=municipality&metric=population&geoid=3524001&compare=3524001,3518001,3519036,3521005,3520005,3524015#comparison");
    await expect(panel.locator("tbody tr")).toHaveCount(6);
    await expect(add).toBeDisabled();
    await expect(add).toHaveAccessibleDescription("6 areas added. Remove one to add another.");
    await panel.getByRole("button", { name: "Remove Oakville from comparison" }).click();
    await expect(add).toBeEnabled();
    await expect(add).toHaveAccessibleDescription("Add Oakville as area 6 of 6.");
    await page.goto("/?level=census_tract&metric=population&geoid=5350400.16#comparison");
    await expect(add).toHaveAccessibleDescription(/Keep Markham census tract 0400\.16/);
    expect(await panel.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
  });

  test("comparison CSV preserves Census period and source for selected areas", async ({ page }) => {
    await page.goto("/?metric=population");
    const panel = page.getByTestId("comparison-panel");
    for (const area of ["Oakville", "Burlington"]) {
      await selectArea(page, area);
      await panel.getByRole("button", { name: "Add selected area to comparison" }).click();
    }
    await expect(panel.locator("tbody tr")).toHaveCount(2);
    const exportButton = panel.getByRole("button", { name: "Export CSV for comparison", exact: true });
    await expect(exportButton).toHaveText("Export CSV");
    const pending = page.waitForEvent("download");
    await exportButton.click();
    const download = await pending;
    const path = await download.path();
    expect(path).not.toBeNull();
    const csv = await readFile(path!, "utf8");
    const lines = csv.trim().split(/\r?\n/);
    expect(lines).toHaveLength(3);
    expect(lines[0]).toContain('"Period","Source","Method"');
    for (const name of ["Oakville", "Burlington"]) {
      const row = lines.find((line) => line.startsWith(`"${name}",`));
      expect(row).toContain('"2021 Census","Statistics Canada Census Profile","Published value"');
    }
    expect(download.suggestedFilename()).toBe("civicscope-population-municipality-2021.csv");
  });

  test("switching geography clears custom pins and stale shared-view announcements", async ({ page }) => {
    await page.goto("/?level=municipality&metric=population&geoid=3520005&compare=3520005");
    await expect(page.getByText("Loaded the shared view for Toronto.", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Census tracts", exact: true }).click();
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-geography-type", "census_tract", { timeout: 30_000 });
    await expect(page.getByRole("button", { name: "Reset comparison", exact: true })).toHaveCount(0);
    await expect(page.getByText("Loaded the shared view for Toronto.", { exact: true })).toHaveCount(0);
    expect(new URL(page.url()).searchParams.has("compare")).toBe(false);
    expect(new URL(page.url()).searchParams.has("geoid")).toBe(false);
  });
});
