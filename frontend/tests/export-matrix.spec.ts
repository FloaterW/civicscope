import { expect, test } from "@playwright/test";
import { download } from "./report-files";

// The dashboard suite runs this full matrix once in Chromium. The shorter
// reporting suite also exercises the file formats in Firefox and WebKit.
for (const { level, geoid, area, width, count } of [
  { level: "municipality", geoid: "3520005", area: "Toronto", width: 1344, count: 22 },
  { level: "census_tract", geoid: "5350400.16", area: "Markham", width: 320, count: 23 }
]) {
  test(`${level}: every map metric produces the right area PDF, map and comparison`, async ({ page }, info) => {
    test.setTimeout(240_000);
    await page.setViewportSize({ width, height: 840 });
    await page.route("https://tiles.openfreemap.org/**", route => route.fulfill({ json: {
      version: 8, sources: {}, layers: [{ id: "background", type: "background" }]
    } }));
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    page.on("response", response => {
      const path = new URL(response.url()).pathname;
      if (path === "/api/client-errors" || (path.startsWith("/api/") && response.status() >= 400)) {
        errors.push(`${path} ${response.status()}`);
      }
    });
    await page.goto(`/?level=${level}&metric=vacancy_rate&year=2023&geoid=${geoid}`);
    const select = page.getByLabel("Map metric", { exact: true });
    await expect(select).toBeEnabled();
    const options = await select.locator("option").evaluateAll(list => list.map(option => {
      const { value, label } = option as HTMLOptionElement;
      return { value, label };
    }));
    // Annual estimates are municipal. Transit is tract-only. Exclude only
    // options that change geography and intentionally clear this selection.
    const metrics = options.filter(o => level === "census_tract"
      ? o.value !== "population_estimate" : !o.value.startsWith("transit_"));
    expect(metrics).toHaveLength(count);
    const trigger = page.getByRole("button", { name: "Reports", exact: true });
    const panel = page.getByTestId("detail-panel");
    const dialog = page.getByRole("dialog");
    for (const { value, label } of metrics) {
      await test.step(label, async () => {
        await select.selectOption(value);
        await expect(panel.locator("[data-selected-metric]")).toHaveAttribute("data-metric", value);
        await trigger.click();
        await expect(dialog.getByRole("radio", { name: new RegExp(`Area profile.*${area}`) })).toBeChecked();
        await expect(dialog).toContainText(label);
        expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
        const profile = await download(page, "Download PDF", `${value}.pdf`, info);
        expect(profile.name).toBe(`civicscope-${geoid}-${value}.pdf`);
        expect(profile.title).toContain(area);
        for (const [name, kind] of [["Map PNG", "map"], ["Comparison PNG", "comparison"]]) {
          const filename = `civicscope-${kind}-${value}.png`;
          expect((await download(page, name, filename, info)).name).toBe(filename);
        }
        await page.keyboard.press("Escape");
        await expect(trigger).toBeFocused();
      });
    }
    expect(errors).toEqual([]);
  });
}
