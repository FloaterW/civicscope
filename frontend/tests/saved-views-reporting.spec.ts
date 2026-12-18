import { expect, test } from "@playwright/test";

test("a name field focused at first open keeps keyboard input and Escape returns to the trigger", async ({ page }) => {
  await page.addInitScript(() => {
    // Reproduce focus arriving before Strict Mode restarts the effect.
    // Focus just once so a second showModal must preserve it itself.
    const show = HTMLDialogElement.prototype.showModal;
    HTMLDialogElement.prototype.showModal = function () {
      show.call(this);
      const input = this.querySelector<HTMLInputElement>("#saved-view-name");
      if (input) {
        HTMLDialogElement.prototype.showModal = show;
        input.focus();
      }
    };
  });
  await page.route("https://tiles.openfreemap.org/**", route => route.fulfill({ json: {
    version: 8, sources: {}, layers: [{ id: "background", type: "background" }]
  } }));
  await page.goto("/?level=municipality&metric=population&geoid=3520005");
  const trigger = page.getByRole("button", { name: "Saved views" });
  await trigger.click();
  const input = page.getByLabel("View name");
  await expect(input).toBeFocused();
  await expect(page.getByTestId("detail-panel")).toContainText("Toronto");
  await page.keyboard.type("River comparison");
  await expect(input).toHaveValue("River comparison");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog").getByRole("status")).toContainText("Saved “River comparison”");
  await page.keyboard.press("Escape");
  await expect(trigger).toBeFocused();
});

test("long saved views keep each date clear and removal controls in reach on a small screen", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 600 });
  await page.route("https://tiles.openfreemap.org/**", route => route.fulfill({ json: {
    version: 8, sources: {}, layers: [{ id: "background", type: "background", paint: { "background-color": "#eef2ed" } }]
  } }));
  const ids = "5350430.03,5350430.05,5350430.06,5350430.07,5350430.08,5350431.01";
  await page.goto(`/?level=census_tract&metric=vacancy_rate&geoid=5350430.03&year=2018&compare=${ids}&trend=housing_completions&trend_frequency=annual&trend_period=2019`);
  await page.getByRole("button", { name: "Saved views" }).click();
  const dialog = page.getByRole("dialog", { name: "Saved views" });
  const input = dialog.getByLabel("View name");
  const longName = "95xZ".repeat(18);
  for (const name of [longName, "Région “Été” & 愛 <Brock>"]) {
    await input.fill(name);
    await input.press("Enter");
    await expect(dialog.getByRole("status")).toContainText(`Saved “${name}”`);
  }
  const link = dialog.getByRole("link", { name: /^95xZ/ });
  await expect(link).toContainText("Vacancy rate (2018) · Census tracts · 5350430.03 · 6 pinned · Housing completions trend (2019)");
  const ask = dialog.getByRole("button", { name: `Remove ${longName}`, exact: true });
  const cancel = dialog.getByRole("button", { name: "Cancel" });
  const remove = dialog.getByRole("button", { name: "Remove", exact: true });
  await ask.click();
  await expect(cancel).toBeFocused();
  await expect(cancel).toBeInViewport({ ratio: 1 });
  await expect(remove).toBeInViewport({ ratio: 1 });
  expect(await link.evaluate(el => el.clientWidth)).toBeGreaterThan(200);
  await cancel.press("Enter");
  await expect(ask).toBeFocused();
  await expect(ask).toBeInViewport({ ratio: 1 });
  await ask.press("Enter");
  await expect(cancel).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(remove).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(input).toBeFocused();
  await expect(input).toBeInViewport({ ratio: 1 });
  await expect(dialog.getByRole("status")).toContainText(`Removed “${longName}”`);
  await expect(link).toHaveCount(0);
  await expect(dialog.getByRole("link", { name: /Région/ })).toHaveCount(1);
  expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
});
