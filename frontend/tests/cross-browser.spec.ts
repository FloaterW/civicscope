import { expect, test, type Locator, type Page } from "@playwright/test";

test.describe("critical cross-browser journeys", () => {
  test.beforeEach(async ({ page }) => {
    await blockExternalMapAssets(page);
  });

  for (const { path, scheme } of [
    { path: "/", scheme: "light" },
    { path: "/methodology", scheme: "dark" }
  ] as const) {
    test(`the theme control waits for startup and responds on the first activation at ${path}`, async ({ page }) => {
      await page.emulateMedia({ colorScheme: scheme });
      await page.addInitScript(() => {
        // Block only theme storage so framework settings are unaffected.
        const { getItem, setItem } = Storage.prototype;
        Storage.prototype.getItem = function (key) {
          if (key === "civicscope-theme") throw new DOMException("Blocked", "SecurityError");
          return getItem.call(this, key);
        };
        Storage.prototype.setItem = function (key, value) {
          if (key === "civicscope-theme") throw new DOMException("Blocked", "SecurityError");
          setItem.call(this, key, value);
        };
      });
      const { resume } = await pauseDashboardAssets(page, "script");
      const toggle = page.getByRole("button", { name: "Dark theme", exact: true });
      const dark = scheme === "dark";
      try {
        await page.goto(path, { waitUntil: "commit" });
        await expect(toggle).toBeVisible();
        await expect(page.locator("html")).toHaveCSS("color-scheme", scheme);
        await expect(toggle).toBeDisabled();
      } finally {
        resume();
      }
      await expect(toggle).toBeEnabled();
      await expect(toggle).toHaveAttribute("aria-pressed", String(dark));
      if (dark) await toggle.press("Space");
      else await toggle.click();
      await expect(toggle).toHaveAttribute("aria-pressed", String(!dark));
      await expect(page.locator("html")).toHaveCSS("color-scheme", dark ? "light" : "dark");
      await expect(page.locator("html")).not.toHaveClass(/theme-changing/);
    });
  }

  test("a late web font keeps the toolbar in place across narrow widths", async ({ page }) => {
    const { resume, requests } = await pauseDashboardAssets(page, "font");
    const toggle = page.getByRole("button", { name: "Dark theme", exact: true });
    const measure = async () => {
      const positions = [];
      // Include each side of the title, subtitle and toolbar breakpoints.
      for (const width of [320, 390, 465, 512, 560, 575, 576, 607, 608, 639, 640, 1280]) {
        await page.setViewportSize({ width, height: 844 });
        positions.push(await toggle.evaluate(element => ({
          width: window.innerWidth,
          top: element.getBoundingClientRect().top + window.scrollY,
          shortcuts: [...document.querySelectorAll("header nav button")].map(button => {
            const { left, width } = button.getBoundingClientRect();
            return { left, width };
          })
        })));
      }
      return positions;
    };
    let initial;
    try {
      await page.goto("/", { waitUntil: "domcontentloaded" });
      await expect(toggle).toBeEnabled();
      await expect(page.getByTestId("dashboard-root")).toHaveAttribute("data-url-state-ready", "true");
      await expect.poll(requests).toBeGreaterThan(0);
      initial = await measure();
    } finally {
      resume();
    }
    await page.evaluate(async () => { await document.fonts.ready; });
    expect(await page.evaluate(() => document.fonts.check('12px "Public Sans Variable"'))).toBe(true);
    expect(await measure()).toEqual(initial);
  });

  for (const [setting, styles] of [
    ["larger text", "html { font-size: 125% !important; }"],
    ["wider spacing", "* { letter-spacing: .12em !important; word-spacing: .16em !important; line-height: 1.5 !important; }"]
  ]) {
    test(`toolbar and statistics fit with ${setting}`, async ({ page }) => {
      await page.goto("/?level=census_tract&metric=housing_completions&geoid=5350400.16&year=2025");
      const profile = page.getByTestId("detail-panel");
      await expect(profile.locator("[data-selected-metric]")).toContainText("Completions");
      await profile.locator('[data-topic="census"] summary').click();
      await expect(profile.locator('[data-metric="median_income"]')).toContainText("$148,000");
      await page.addStyleTag({ content: styles });
      await page.evaluate(async () => { await document.fonts.ready; });

      for (const width of [320, 360, 375, 390, 400, 640, 768, 1280, 1600]) {
        await page.setViewportSize({ width, height: 900 });
        const overflow = await page.getByTestId("dashboard-toolbar").evaluate(toolbar => {
          const years = toolbar.querySelector<HTMLSelectElement>('select[aria-label="CMHC data year"]')!;
          const style = getComputedStyle(years);
          const sample = document.createElement("span");
          Object.assign(sample.style, {
            position: "absolute", whiteSpace: "nowrap", fontFamily: style.fontFamily,
            fontWeight: style.fontWeight, fontSize: style.fontSize, letterSpacing: style.letterSpacing
          });
          sample.textContent = years.value;
          toolbar.append(sample);
          const labelWidth = sample.getBoundingClientRect().width;
          sample.remove();
          const available = years.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
          const buttons = [...toolbar.querySelectorAll<HTMLElement>('[role="group"] button')];
          return {
            labels: buttons.filter(button => button.scrollWidth > button.clientWidth + 1).map(button => button.innerText),
            year: labelWidth > available + 1 ? years.value : null
          };
        });
        expect.soft(overflow, `Toolbar at ${width}px`).toEqual({ labels: [], year: null });
        const clipped = await profile.locator("details[open] [data-metric]").evaluateAll(cards =>
          cards.filter(card => {
            const bounds = card.getBoundingClientRect();
            return [...card.querySelectorAll("button, .tabular-nums")].some(child => {
              const box = child.getBoundingClientRect();
              return box.left < bounds.left - 1 || box.right > bounds.right + 1 || child.scrollWidth > child.clientWidth + 1;
            });
          }).map(card => card.getAttribute("data-metric"))
        );
        expect.soft(clipped, `Statistics at ${width}px`).toEqual([]);
        const [income, rent] = await profile.locator('[data-section="census"] .tabular-nums')
          .evaluateAll(values => values.slice(0, 2).map(value => {
            const { top, bottom, left } = value.getBoundingClientRect();
            return { top, bottom, left };
          }));
        if (setting === "larger text" && width === 320) {
          expect.soft(income.bottom).toBeLessThan(rent.top);
        } else if (setting === "wider spacing" || width >= 400) {
          expect.soft(income.left).toBeLessThan(rent.left);
          expect.soft(Math.abs(income.top - rent.top), `Value alignment at ${width}px`).toBeLessThan(1);
        }
      }

      await profile.getByRole("button", { name: "Clear selected geography" }).click();
      const summary = page.getByTestId("summary-panel");
      await expect(summary).toContainText("1,338 GTA census tracts");
      for (const width of [360, 390, 425, 1280]) {
        await page.setViewportSize({ width, height: 900 });
        const contained = await summary.locator(".tabular-nums").evaluateAll(values => values.map(value => {
          const card = value.parentElement!;
          const help = card.querySelector("button")!;
          return value.scrollWidth <= value.clientWidth + 1 &&
            help.getBoundingClientRect().right <= card.getBoundingClientRect().right + 1;
        }));
        expect.soft(contained, `Regional values and help buttons at ${width}px`).toEqual(Array(6).fill(true));
      }
    });
  }

  test("View trends accepts a press that spans a web font change", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 844 });
    const { resume, requests } = await pauseDashboardAssets(page, "font");
    const tools = page.getByRole("navigation", { name: "Dashboard tools" });
    const shortcut = tools.getByRole("button", { name: "View trends", exact: true });
    const positions = () => tools.locator("a, button").evaluateAll(actions =>
      actions.map(action => {
        const { left, width } = action.getBoundingClientRect();
        return [left, width];
      })
    );
    let initial;
    try {
      await page.goto("/", { waitUntil: "domcontentloaded" });
      await expect(shortcut).toBeEnabled();
      await expect.poll(requests).toBeGreaterThan(0);
      initial = await positions();
      const box = await shortcut.boundingBox();
      if (!box) throw new Error("Expected the trends shortcut to be visible");
      // Its right edge used to move out from under the pointer during the press.
      await page.mouse.move(box.x + box.width - 3, box.y + box.height / 2);
      await page.mouse.down();
    } finally {
      resume();
    }
    await page.evaluate(async () => { await document.fonts.ready; });
    const loaded = await positions();
    await page.mouse.up();
    await expect(page.locator("#trends")).toBeFocused();
    expect(loaded).toEqual(initial);
  });

  test("rapid theme switches apply the panel colours together on the first frame", async ({ page }) => {
    await page.emulateMedia({ colorScheme: "light" });
    await page.goto("/?level=municipality&metric=vacancy_rate&year=2025&geoid=3524001");
    const toggle = page.getByRole("button", { name: "Dark theme", exact: true });
    await expect(toggle).toHaveAttribute("title", "Switch to dark theme");
    await expect(page.getByLabel("CMHC data year", { exact: true })).toBeEnabled();
    const frames = await toggle.evaluate(async (button: HTMLButtonElement) => {
      const samples = [];
      const controls = ["Map metric", "CMHC data year"].map(label =>
        document.querySelector<HTMLSelectElement>(`select[aria-label="${label}"]`)!);
      const sample = () => ({
        backgrounds: controls.map(control => getComputedStyle(control).backgroundColor),
        icon: getComputedStyle(button).color
      });
      samples.push(sample());
      for (let i = 0; i < 4; i++) {
        button.click();
        await new Promise<void>(resolve => requestAnimationFrame(() => resolve()));
        samples.push(sample());
      }
      return samples;
    });
    const light = { backgrounds: Array(2).fill("rgb(255, 255, 255)"), icon: "rgb(79, 91, 107)" };
    const dark = { backgrounds: Array(2).fill("rgb(30, 41, 59)"), icon: "rgb(148, 163, 184)" };
    expect(frames).toEqual([light, dark, light, dark, light]);
    await expect(page.locator("html")).not.toHaveClass(/theme-changing/);
    await expect(toggle).toHaveAttribute("aria-pressed", "false");
  });

  test("the selected label follows the observation independently of the map coverage", async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 800 });
    await page.goto("/?level=census_tract&metric=vacancy_rate&geoid=5350400.16&year=2025");
    const panel = page.getByTestId("detail-panel");
    const selection = panel.getByTestId("data-quality-badge");
    const layer = page.getByTestId("map-panel").getByTestId("data-quality-badge");
    const picker = page.getByLabel("Map metric", { exact: true });
    await expect(panel.locator('[data-metric="vacancy_rate"]')).toContainText("Not published");
    await expect(selection).toHaveText("Vacancy rate · Unavailable");
    await expect(layer).toHaveText("Tract and wider-area survey data");
    await picker.selectOption("average_rent_total");
    await expect(selection).toHaveText("Average rent · CMHC survey zone");
    await page.getByLabel("CMHC data year", { exact: true }).selectOption("2022");
    await expect(selection).toHaveText("Average rent · Parent municipality");
    await picker.selectOption("housing_starts_total");
    await expect(layer).toHaveText("CMHC tract values (official + estimated)");
    await expect(selection).toHaveText("Housing starts · CMHC · 2016 tract boundaries");
    await expect(selection.locator("svg")).toHaveClass(/lucide-triangle-alert/);
    const starts = panel.locator('[data-metric="housing_starts_total"]');
    await expect(starts.locator(".tabular-nums")).toHaveText("0");
    await expect(starts.getByTestId("official-flag")).toHaveText("CMHC tract data");
    await expect(panel).not.toContainText("Parent-tract estimates");
    expect(await selection.evaluate(node => node.getBoundingClientRect().right)).toBeLessThanOrEqual(320);
  });

  test("construction cards explain the year-end inventory at both map levels", async ({ page }) => {
    for (const [width, level, geoid] of [
      [320, "census_tract", "5350400.16"],
      [1440, "municipality", "3524001"],
    ] as const) {
      await page.setViewportSize({ width, height: 815 });
      await page.goto(`/?level=${level}&metric=housing_completions&year=2025&geoid=${geoid}`);
      const panel = page.getByTestId("detail-panel");
      const card = panel.locator('[data-metric="units_under_construction"]');
      await expect(card).toBeVisible();
      const help = card.getByRole("button", { name: "What is Housing under construction?" });
      await expect(help).toBeVisible();
      await help.scrollIntoViewIfNeeded();
      await help.focus();
      const tooltip = page.getByRole("tooltip");
      await expect(tooltip).toContainText("end of December");
      await expect(tooltip).toContainText("CMHC Starts and Completions Survey");
      await expect(tooltip).toBeInViewport({ ratio: 1 });
      await help.press("Escape");
      await expect(tooltip).toBeHidden();
      await expect(help).toBeFocused();
      expect(await card.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    }
  });

  test("the whole dropdown is clickable and a wrapped warning keeps rental figures aligned", async ({ page }) => {
    await page.goto("/?level=municipality&metric=vacancy_rate&year=2025&geoid=3524001");
    const rental = page.locator('[data-topic="rental"]');
    const vacancy = rental.locator('[data-metric="vacancy_rate"]');
    await expect(vacancy).toContainText("CMHC grade D");
    await page.evaluate(() => document.fonts.ready);
    for (const width of [320, 768, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      for (const label of ["Map metric", "CMHC data year"]) {
        const control = page.getByLabel(label, { exact: true });
        const target = await control.evaluate(node => {
          node.scrollIntoView({ block: "center", behavior: "instant" });
          const box = node.parentElement!.getBoundingClientRect();
          const style = getComputedStyle(node);
          return {
            height: node.getBoundingClientRect().height,
            appearance: style.appearance,
            edges: [box.left + 12, box.right - 12].map(x =>
              document.elementFromPoint(x, box.top + box.height / 2) === node)
          };
        });
        expect.soft(target, label + " at " + width).toEqual({ height: 44, appearance: "none", edges: [true, true] });
      }
      const amounts = rental.locator('[data-metric="vacancy_rate"] .tabular-nums, [data-metric="average_rent_total"] .tabular-nums');
      await expect(amounts).toHaveCount(2);
      const [first, second] = await amounts.evaluateAll(nodes => nodes.map(node => node.getBoundingClientRect().top));
      expect.soft(Math.abs(first - second), "Value alignment at " + width).toBeLessThan(1);
      const units = rental.locator('[data-metric="rental_universe"]');
      expect.soft(await units.evaluate(node => node.clientWidth / node.parentElement!.clientWidth),
        "Last unpaired card fills the row at " + width).toBeGreaterThan(0.98);
    }
  });

  test("the dwelling total spans both tenure shares on phones and desktops", async ({ page }) => {
    await page.goto("/?level=municipality&metric=population&geoid=3520005");
    const stock = page.getByTestId("detail-panel").locator('[data-topic="stock"]');
    await stock.locator("summary").click();
    const tenure = stock.locator(".statistic-grid").first();
    await expect(tenure.locator(".tabular-nums")).toHaveText(["1,160,890", "51.9%", "48.1%"]);
    await page.evaluate(() => document.fonts.ready);

    for (const width of [320, 768, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      const [total, owner, renter] = await tenure.locator(".statistic-card").evaluateAll(cards => cards.map(card => {
        const { left, right, top, bottom } = card.getBoundingClientRect();
        return { left, right, top, bottom };
      }));
      expect.soft(total.left).toBe(owner.left);
      expect.soft(total.right).toBe(renter.right);
      expect.soft(total.bottom).toBeLessThan(owner.top);
      expect.soft(owner.right).toBeLessThan(renter.left);
      expect.soft(owner.top).toBe(renter.top);
      expect.soft(owner.bottom).toBe(renter.bottom);
    }
  });

  test("a tap on Transit survives the map credits wrapping to a second line", async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 690 });
    const style = Promise.withResolvers<void>();
    await page.route("https://tiles.openfreemap.org/styles/**", async route => {
      await style.promise;
      await route.fallback();
    });
    const map = page.getByTestId("civic-map");
    const transit = map.getByRole("button", { name: "Transit", exact: true });
    const legend = map.getByRole("button", { name: "Legend", exact: true });
    const credits = map.locator(".maplibregl-ctrl-attrib");
    const tops = async () => Promise.all([legend, transit].map(button =>
      button.evaluate(node => node.getBoundingClientRect().top)));
    let initial: number[];
    try {
      await page.goto("/?metric=population&geoid=3520005", { waitUntil: "domcontentloaded" });
      await expect(credits).toBeAttached();
      await page.evaluate(() => document.fonts.ready);
      await transit.scrollIntoViewIfNeeded();
      initial = await tops();
      const box = (await transit.boundingBox())!;
      await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
      await page.mouse.down();
    } finally {
      style.resolve();
    }
    try {
      await expect(credits).toContainText("OpenStreetMap");
      await expect.poll(() => credits.evaluate(node => node.clientHeight)).toBeGreaterThan(24);
      await page.evaluate(() => new Promise<void>(resolve =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
      expect.soft(await tops()).toEqual(initial);
    } finally {
      await page.mouse.up();
    }
    await expect(transit).toHaveAttribute("aria-expanded", "true");
    await expect(page.getByRole("checkbox", { name: "Subway", exact: true })).toBeEnabled();
  });

  test("loads the live data dashboard and changes geography level", async ({ page }) => {
    await page.goto("/");

    await expect(
      page.getByRole("heading", { name: "Greater Toronto Housing Affordability Explorer" })
    ).toBeVisible();
    await expect(page.getByTestId("summary-panel")).toContainText("25 GTA municipalities");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-feature-count", "25");
    await expect(page.getByTestId("comparison-panel")).toContainText("Toronto");

    await page.getByRole("button", { name: "Census tracts" }).click();
    await expect(page.getByTestId("civic-map")).toHaveAttribute(
      "data-geography-type",
      "census_tract",
      { timeout: 30_000 }
    );
    await expect(page.getByTestId("summary-panel")).toContainText("1,338 GTA census tracts");
    await expect(page.getByTestId("summary-panel")).toContainText("Brock and Scugog");
  });

  test("map hover dismisses the previous metric after a keyboard change and recovers on movement", async ({ page }) => {
    await page.goto("/?level=census_tract&metric=population&geoid=5350400.16");
    const map = page.getByTestId("civic-map");
    await expect(map).toHaveAttribute("data-selected-geoid", "5350400.16");
    await expect(page.getByTestId("map-canvas-host")).toHaveAttribute("data-civic-layer-order", "valid");
    const metric = page.getByLabel("Map metric", { exact: true });
    await metric.focus();
    const canvas = (await map.locator("canvas").boundingBox())!;
    const point = { x: canvas.x + canvas.width / 2, y: canvas.y + canvas.height / 2 };
    const popup = page.locator(".civic-map-popup");
    // Style readiness precedes worker-side GeoJSON hit testing in some engines.
    // Wait for a real rendered polygon hover before exercising the transition.
    await expect.poll(async () => {
      await page.mouse.move(point.x - 1, point.y);
      await page.mouse.move(point.x, point.y);
      return popup.count().then(async (count) => count ? popup.textContent() : null);
    }).toContain("Markham census tract 0400.16");
    await expect(popup.locator(".civic-map-popup__metric")).toHaveText("Population");
    await expect(popup.locator(".civic-map-popup__value")).toHaveText("5,203");

    // Keep the pointer over the polygon: no mouseleave should rescue a stale popup.
    await page.keyboard.press("ArrowDown");
    await expect(metric).toHaveValue("population_growth_pct");
    await expect(map).toHaveAttribute("data-metric", "population_growth_pct");
    await expect(popup).toHaveCount(0);

    // A fresh pointer action must show the new metric and value, not stay dismissed.
    await expect.poll(async () => {
      await page.mouse.move(point.x + 1, point.y);
      await page.mouse.move(point.x + 2, point.y);
      return popup.count().then(async (count) => count ? popup.textContent() : null);
    }).toContain("Population growth");
    await expect(popup.locator(".civic-map-popup__metric")).toHaveText("Population growth");
    await expect(popup.locator(".civic-map-popup__value")).toHaveText("-3.4% (derived)");
  });

  test("map stays busy until the geography is drawn on first load and after a theme change", async ({ page }) => {
    const worker = await gateGeographyWorker(page, true);
    await page.setViewportSize({ width: 320, height: 844 });
    await page.goto("/?level=census_tract&metric=housing_starts_total&year=2022&geoid=5350400.16");
    const map = page.getByTestId("civic-map");
    const host = page.getByTestId("map-canvas-host");
    const status = map.getByText("Drawing boundaries…", { exact: true });
    for (const theme of ["light", "dark"]) {
      if (theme === "dark") {
        await worker.pause();
        await page.getByRole("button", { name: "Dark theme", exact: true }).click();
      }
      try {
        await expect(host).toHaveAttribute("data-map-theme", theme);
        await expect(map).toHaveAttribute("data-feature-count", "1338");
        await expect(map).toHaveAttribute("data-basemap-status", "ready");
        await expect.poll(worker.queued).toBeGreaterThan(0);
        await expect(map).toHaveAttribute("aria-busy", "true", { timeout: 3000 });
        await expect(status).toBeVisible();
        await expect(map.getByRole("button", { name: "Transit", exact: true })).toBeEnabled();
      } finally {
        await worker.release();
      }
      await expect(map).toHaveAttribute("aria-busy", "false");
      await expect(status).toHaveCount(0);
      await map.locator("canvas").hover();
      const popup = map.locator(".civic-map-popup");
      await expect(popup.locator(".civic-map-popup__name")).toHaveText("Markham census tract 0400.16");
      await expect(popup.locator(".civic-map-popup__value")).toHaveText("0");
      await expect(popup.locator(".civic-map-popup__scope")).toHaveText("2016 tract boundaries");
    }
  });

  test("map hover uses current year values while the geometry worker is delayed and recovers across geography levels", async ({ page }) => {
    const worker = await gateGeographyWorker(page);
    // Warm both years: cached transitions keep the existing map/worker alive,
    // unlike an uncached request whose empty loading state recreates the map.
    await page.goto("/?level=census_tract&metric=average_rent_total&year=2024&geoid=5350400.16");
    const map = page.getByTestId("civic-map");
    const popup = page.locator(".civic-map-popup");
    const value = page.getByTestId("detail-panel").locator("[data-selected-metric] .tabular-nums");
    await expect(map).toHaveAttribute("data-selected-geoid", "5350400.16");
    await expect(page.getByTestId("map-canvas-host")).toHaveAttribute("data-civic-layer-order", "valid");
    await expect(value).toContainText("$");
    const cachedValue = (await value.innerText()).trim();
    const year = page.getByLabel("CMHC data year", { exact: true });
    await year.focus();
    await page.keyboard.press("ArrowDown");
    await expect(year).toHaveValue("2025");
    await expect(value).toContainText("$");
    await expect(value).not.toHaveText(cachedValue);
    const originalValue = (await value.innerText()).trim();
    await year.focus();
    let canvas = (await map.locator("canvas").boundingBox())!;
    let point = { x: canvas.x + canvas.width / 2, y: canvas.y + canvas.height / 2 };
    const hover = async (expected: string) => {
      await expect.poll(async () => {
        await page.mouse.move(point.x - 1, point.y);
        await page.mouse.move(point.x, point.y);
        return await popup.count() ? popup.textContent() : "";
      }).toContain(expected);
    };
    await hover("Markham census tract 0400.16");
    await expect(popup.locator(".civic-map-popup__value")).toHaveText(originalValue);
    await expect(popup.locator(".civic-map-popup__scope")).toContainText("Survey zone");

    await worker.pause();
    try {
      await page.keyboard.press("ArrowUp");
      await expect(year).toHaveValue("2024");
      await expect(popup).toHaveCount(0);
      await expect(value).toContainText("$");
      await expect(value).not.toHaveText(originalValue);
      const updatedValue = (await value.innerText()).trim();
      await expect.poll(worker.queued).toBeGreaterThan(0);
      await expect(map).toHaveAttribute("aria-busy", "true");
      await hover("Markham census tract 0400.16");
      // The worker is still holding 2025. Its old numeric properties must not
      // replace the 2024 value already shown in the selected-area details.
      await expect(popup.locator(".civic-map-popup__value")).toHaveText(updatedValue);
      await expect(popup.locator(".civic-map-popup__metric")).toHaveText("Average rent (CMHC)");
    } finally {
      await worker.release();
    }
    await expect(map).toHaveAttribute("aria-busy", "false");
    await hover((await value.innerText()).trim());
    await page.getByRole("button", { name: "Municipalities", exact: true }).focus();
    await page.keyboard.press("Enter");
    await expect(popup).toHaveCount(0);
    await expect(map).toHaveAttribute("data-geography-type", "municipality");
    await expect(map).toHaveAttribute("data-feature-count", "25");
    await expect(map).toHaveAttribute("data-selected-geoid", "");
    canvas = (await map.locator("canvas").boundingBox())!;
    point = { x: canvas.x + canvas.width * 0.47, y: canvas.y + canvas.height * 0.67 };
    await hover("Toronto");
    await expect(popup.locator(".civic-map-popup__metric")).toHaveText("Average rent (CMHC)");
  });

  test("opening source dates before startup requires only one click", async ({ page }) => {
    const hydrationErrors: string[] = [];
    page.on("console", message => {
      if (message.type() === "error" && /hydrat/i.test(message.text())) hydrationErrors.push(message.text());
    });
    const { resume } = await pauseDashboardAssets(page, "script");
    let requests = 0;
    await page.route("**/api/data-status?**", route => {
      requests++;
      return route.fulfill({ json: { sources: [
        { source: "census", observation_year: 2021, last_checked_at: null, check_status: "unknown" }
      ] } });
    });
    const disclosure = page.locator("footer details");
    try {
      await page.goto("/", { waitUntil: "commit" });
      await disclosure.locator("summary").click();
      await expect(disclosure).toHaveJSProperty("open", true);
      expect(requests).toBe(0);
    } finally {
      resume();
    }
    await expect(disclosure.getByText("Latest observation year 2021")).toBeVisible();
    expect(requests).toBe(1);
    expect(hydrationErrors).toEqual([]);
  });

  for (const copy of [false, true]) {
    test(`shared area reserves the map and profile from first paint (${copy ? "dated copy" : "live"})`, async ({ page }) => {
      await page.setViewportSize({ width: 768, height: 1024 });
      const { resume } = await pauseDashboardAssets(page, "script");
      let release!: () => void;
      const pending = new Promise<void>(resolve => { release = resolve; });
      await page.route("**/api/map-data?**", async route => {
        await pending;
        await route.continue();
      });
      const map = page.getByTestId("civic-map");
      const toggle = page.getByTestId("details-toggle");
      const mapTop = () => map.evaluate(element => element.getBoundingClientRect().top + window.scrollY);
      try {
        await page.goto("/?level=census_tract&metric=vacancy_rate&year=2025&geoid=5350400.16" + (copy ? "&data=copy" : ""), { waitUntil: "commit" });
        await expect(page.getByTestId("dashboard-root")).toHaveAttribute("data-url-state-ready", "false");
        await expect(page.getByTestId("summary-panel")).not.toBeVisible();
        await expect(map).toBeInViewport({ ratio: 0.95 });
        const top = await mapTop();
        resume();
        if (!copy) {
          await expect(toggle).toHaveAttribute("aria-expanded", "true");
          await expect(page.getByText("Loading selected area…")).toBeVisible();
          await expect(page.getByTestId("comparison-panel")).not.toBeInViewport();
          expect(Math.abs(await mapTop() - top)).toBeLessThan(8);
          await toggle.click();
          release();
        }
        await expect(map).toHaveAttribute("data-selected-geoid", "5350400.16");
        await expect(page.getByTestId("map-panel")).toContainText(/\d+ direct · [\d,]+ wider-area · \d+ unavailable/);
        expect(Math.abs(await mapTop() - top)).toBeLessThan(8);
        await expect(toggle).toHaveAttribute("aria-expanded", String(copy));
        if (!copy) await toggle.click();
        await expect(page.getByTestId("detail-panel")).toContainText("Markham census tract 0400.16");
      } finally {
        resume();
        release();
      }
    });
  }

  test("the area details button stays under a press while the survey note loads", async ({ page }) => {
    await page.setViewportSize({ width: 768, height: 1024 });
    let release!: () => void;
    const pending = new Promise<void>(resolve => { release = resolve; });
    await page.route("**/api/map-data?**", async route => {
      await pending;
      await route.continue();
    });
    const toggle = page.getByTestId("details-toggle");
    try {
      await page.goto("/?level=census_tract&metric=average_rent_total&geoid=5350400.16");
      await expect(toggle).toHaveAttribute("aria-expanded", "true");
      await toggle.hover();
      const before = (await toggle.boundingBox())!;
      await page.mouse.down();
      release();
      await expect(page.getByTestId("detail-panel")).toContainText("Markham census tract 0400.16");
      await expect(page.getByTestId("map-panel")).toContainText(/\d+ direct · [\d,]+ wider-area · \d+ unavailable/);
      expect(Math.abs((await toggle.boundingBox())!.y - before.y)).toBeLessThan(4);
    } finally {
      release();
      await page.mouse.up();
    }
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
  });

  for (const width of [390, 1280]) {
    test(`source dates stay under the pointer as the comparison arrives at ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 800 });
      let resume!: () => void;
      const comparison = new Promise<void>(resolve => { resume = resolve; });
      await page.route("**/api/compare?**", async route => {
        await comparison;
        await route.continue();
      });
      const summary = page.locator("footer details summary");
      const panel = page.getByTestId("comparison-panel");
      try {
        await page.goto("/");
        await expect(page.getByTestId("summary-panel")).toContainText("25 GTA municipalities");
        await expect(panel.getByRole("button", { name: "Export CSV for comparison" })).toBeDisabled();
        await page.evaluate(() => document.fonts.ready);
        await summary.hover();
        const before = (await summary.boundingBox())!;
        await page.mouse.down();
        resume();
        await expect(panel.locator("tbody tr")).toHaveCount(5);
        const after = (await summary.boundingBox())!;
        expect(Math.abs(after.y - before.y)).toBeLessThan(4);
      } finally {
        resume();
        await page.mouse.up();
      }
      await expect(page.locator("footer details")).toHaveJSProperty("open", true);
      await expect(page.locator("footer").getByText("Latest observation year 2021")).toBeVisible();
    });
  }

  for (const succeeds of [true, false]) {
    test(`source status distinguishes loading from ${succeeds ? "success" : "failure"}`, async ({ page }) => {
      let release!: () => void;
      const pending = new Promise<void>((resolve) => { release = resolve; });
      await page.route("**/api/data-status?**", async (route) => {
        await pending;
        await route.fulfill({
          status: succeeds ? 200 : 503,
          json: succeeds ? { sources: [{ source: "census", observation_year: 2021, last_checked_at: null, check_status: "unknown", packaged_at: null, coverage: null }] } : { detail: "Unavailable" }
        });
      });
      try {
        await page.goto("/");
        await expect(page.getByTestId("comparison-panel").locator("tbody tr")).toHaveCount(5);
        const disclosure = page.locator("footer details");
        await disclosure.locator("summary").click();
        await expect(disclosure.getByText("Loading update status…")).toBeVisible();
        await expect(disclosure).not.toContainText("currently unavailable");
        release();
        await expect(disclosure.getByText(succeeds ? "Latest observation year 2021" : "Update status is currently unavailable.")).toBeVisible();
        await expect(disclosure).not.toContainText("Loading update status…");
      } finally {
        release();
      }
    });
  }

  test("inconsistent source checks can be retried without reloading the dashboard", async ({ page }) => {
    const row = { source: "census", observation_year: 2021, check_status: "checked", last_checked_at: "2026-12-18T15:00:00Z" };
    let attempts = 0;
    await page.route("**/api/data-status?**", route => {
      const sources = ++attempts === 1 ? [row, row] : attempts === 2 ? [{ ...row, last_checked_at: "bad date" }] : [row];
      return route.fulfill({ json: { sources } });
    });
    await page.goto("/");
    await page.getByText("Data dates and update status", { exact: true }).click();
    const retry = page.getByRole("button", { name: "Retry update status" });
    await retry.click();
    await retry.click();
    await expect(page.locator("footer")).toContainText("Latest observation year 2021");
    await expect(page.locator("footer")).not.toContainText("Invalid Date");
    await expect(page.getByText("Source check unavailable", { exact: true })).toHaveCount(5);
    expect(attempts).toBe(3);
  });

  test("shared views skip unused requests and reuse a verified map when changing topics", async ({ page }) => {
    const requests: URL[] = [];
    page.on("request", request => {
      const url = new URL(request.url());
      if (url.pathname.startsWith("/api/")) requests.push(url);
    });
    const count = (path: string) => requests.filter(url => url.pathname === "/api/" + path).length;
    await page.goto("/?level=municipality&metric=population&geoid=3524001");
    await expect(page.getByTestId("detail-panel")).toContainText("Oakville");
    await expect(page.getByTestId("comparison-panel").locator("tbody")).toContainText("Oakville");
    expect(count("summary")).toBe(0);
    expect(count("compare")).toBe(1);
    expect(count("data-status")).toBe(0);
    const metric = page.getByLabel("Map metric", { exact: true });
    await metric.selectOption("average_rent_total");
    await expect(page.getByTestId("map-panel")).toContainText("CMHC Oct 2026");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("aria-busy", "false");
    // A mixed 2026 survey/2025 construction profile must never be cached
    // as a single-year response. Same-survey switches still reuse geometry.
    expect(count("map-data")).toBe(2);
    await metric.selectOption("vacancy_rate");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-metric", "vacancy_rate");
    expect(count("map-data")).toBe(2);
    const year = page.getByLabel("CMHC data year", { exact: true });
    await year.selectOption("2024");
    await expect(page.getByTestId("map-panel")).toContainText("CMHC Oct 2024");
    await year.selectOption("2026");
    await expect(page.getByTestId("map-panel")).toContainText("CMHC Oct 2026");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("aria-busy", "false");
    expect(count("map-data")).toBe(3);
    expect(count("summary")).toBe(0);
    await page.getByRole("button", { name: "Clear selected geography" }).click();
    await expect(page.getByTestId("summary-panel")).toContainText("25 GTA municipalities");
    expect(count("summary")).toBe(1);
    const dates = page.getByText("Data dates and update status", { exact: true });
    await dates.click();
    await expect(page.locator("footer")).toContainText("Latest observation year 2021");
    await dates.click();
    await dates.click();
    expect(count("data-status")).toBe(1);
  });

  test("supports search, selection, theme, and browser history", async ({ page }) => {
    await page.goto("/?campaign=compatibility#dashboard");
    await expect(page.getByTestId("summary-panel")).toContainText("25 GTA municipalities");

    await page.getByTestId("geography-search").fill("Toronto");
    await page.getByRole("option").filter({ hasText: "3520005" }).click();
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-selected-geoid", "3520005");
    await expect(page).toHaveURL(/geoid=3520005/);

    await page.getByRole("button", { name: "Dark theme" }).click();
    await expect(page.locator("html")).toHaveClass(/dark/);
    await expect(page.getByRole("button", { name: "Dark theme" })).toHaveAttribute(
      "aria-pressed",
      "true"
    );

    await page.goBack();
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-selected-geoid", "");
    expect(new URL(page.url()).searchParams.get("campaign")).toBe("compatibility");
    expect(new URL(page.url()).hash).toBe("#dashboard");

    await page.goForward();
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-selected-geoid", "3520005");
  });

  test("search selection survives a held pointer and cancels a dragged release", async ({ page }) => {
    await page.goto("/?level=municipality&metric=population&geoid=3520005");
    await expect(page.getByTestId("detail-panel")).toContainText("Toronto");
    const search = page.getByTestId("geography-search");
    await search.fill("Oakville");
    const option = page.getByRole("option").filter({ hasText: "3524001" });
    await expect(option).toBeVisible();
    const box = (await option.boundingBox())!;
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    let remainsOpen: boolean;
    try {
      // A press can span frames; a blur callback must not remove the click target.
      await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
      remainsOpen = await option.isVisible();
    } finally {
      await page.mouse.up();
    }
    expect(remainsOpen).toBe(true);
    await expect(search).toBeFocused();
    await expect(page.getByTestId("detail-panel")).toContainText("Oakville");

    await search.fill("Toronto");
    const other = page.getByRole("option").filter({ hasText: "3520005" });
    await expect(other).toBeVisible();
    const otherBox = (await other.boundingBox())!;
    await page.mouse.move(otherBox.x + otherBox.width / 2, otherBox.y + otherBox.height / 2);
    await page.mouse.down();
    await page.mouse.move(0, 0);
    await page.mouse.up();
    await expect(page.getByTestId("detail-panel")).toContainText("Oakville");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-selected-geoid", "3524001");
  });

  test("search result keyboard selection, Escape reopening, and Tab dismissal remain usable", async ({ page }) => {
    await page.goto("/?level=municipality&metric=population&geoid=3520005");
    await expect(page.getByTestId("detail-panel")).toContainText("Toronto");
    const search = page.getByTestId("geography-search");
    await search.fill("Oakville");
    const oakville = page.getByRole("option").filter({ hasText: "3524001" });
    await expect(oakville).toBeVisible();
    await search.press("Tab");
    await expect(oakville).toBeFocused();
    await oakville.press("Enter");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-selected-geoid", "3524001");
    await expect(search).toBeFocused();

    await search.fill("Toronto");
    const toronto = page.getByRole("option").filter({ hasText: "3520005" });
    await expect(toronto).toBeVisible();
    await search.press("Tab");
    await expect(toronto).toBeFocused();
    await toronto.press("Tab");
    await expect(page.getByRole("listbox")).toBeHidden();
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-selected-geoid", "3524001");

    await search.focus();
    await expect(toronto).toBeVisible();
    await search.press("Escape");
    await expect(search).toBeFocused();
    await expect(search).toHaveValue("Toronto");
    await expect(search).toHaveAttribute("aria-expanded", "false");
    await expect(search).not.toHaveAttribute("aria-activedescendant");
    await search.press("Enter");
    await expect(page.getByRole("listbox")).toBeHidden();
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-selected-geoid", "3524001");

    const refreshedResults = page.waitForResponse(response => {
      const url = new URL(response.url());
      return url.pathname === "/api/geographies" && url.searchParams.get("search") === "Toronto";
    });
    await search.press("ArrowDown");
    await expect(toronto).toBeVisible();
    await expect(search).toBeFocused();
    await expect(search).toHaveAttribute("aria-activedescendant", "search-option-3520005");
    await (await refreshedResults).finished();
    // Reopening refreshes the same query. Its response must not erase the
    // keyboard highlight before a user has time to press Enter.
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    await expect(search).toHaveAttribute("aria-activedescendant", "search-option-3520005");
    await search.press("Enter");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-selected-geoid", "3520005");
  });

  test("a delayed shared map preserves a new search", async ({ page }) => {
    let releaseMap!: () => void;
    const mapReady = new Promise<void>(resolve => { releaseMap = resolve; });
    await page.route("**/api/map-data?*", async route => {
      await mapReady;
      await route.continue();
    });
    await page.goto("/?level=municipality&metric=population&geoid=3520005");
    const search = page.getByTestId("geography-search");
    try {
      await search.fill("Oakville");
      await expect(page.getByRole("option", { name: /Oakville/ })).toBeVisible();
    } finally {
      releaseMap();
    }
    const map = page.getByTestId("civic-map");
    await expect(map).toHaveAttribute("data-selected-geoid", "3520005");
    await expect(search).toHaveValue("Oakville");
    await search.press("ArrowDown");
    await search.press("Enter");
    await expect(map).toHaveAttribute("data-selected-geoid", "3524001");
  });

  test("keyboard users can restart a dismissed in-flight search without retyping", async ({ page }) => {
    await page.goto("/?geoid=3520005");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-selected-geoid", "3520005");
    const search = page.getByTestId("geography-search");
    let releaseSearch!: () => void;
    const pending = new Promise<void>(resolve => { releaseSearch = resolve; });
    await page.route("**/api/geographies?*", async route => {
      await pending;
      await route.continue();
    });
    try {
      await search.fill("Oakville");
      await expect(page.getByTestId("search-empty")).toHaveText("Searching…");
      await search.press("Escape");
      await search.press("ArrowDown");
    } finally {
      releaseSearch();
    }
    await expect(search).toHaveAttribute("aria-activedescendant", "search-option-3524001");
    await search.press("Enter");
    await expect(page.getByTestId("detail-panel")).toContainText("Oakville");
  });

  test("search arrows ignore empty results and reopen the last result with ArrowUp", async ({ page }) => {
    await page.goto("/?level=municipality&metric=population&geoid=3520005");
    const map = page.getByTestId("civic-map");
    await expect(map).toHaveAttribute("data-selected-geoid", "3520005");
    const search = page.getByTestId("geography-search");

    for (const query of ["", "   ", "zzzznomatch"]) {
      await search.fill(query);
      if (query.trim()) await expect(page.getByTestId("search-empty")).toContainText("No municipalities match");
      await search.press("Escape");
      for (const key of ["ArrowDown", "ArrowUp", "Enter"]) await search.press(key);
      await expect(search).toBeFocused();
      await expect(search).toHaveAttribute("aria-expanded", "false");
      await expect(search).not.toHaveAttribute("aria-activedescendant");
      await expect(page.getByRole("listbox")).toBeHidden();
      await expect(map).toHaveAttribute("data-selected-geoid", "3520005");
    }

    await search.fill("a");
    const options = page.getByRole("listbox").getByRole("option");
    await expect.poll(() => options.count()).toBeGreaterThan(1);
    const lastOptionId = (await options.last().getAttribute("id"))!;
    await search.press("Enter");
    await expect(map).toHaveAttribute("data-selected-geoid", "3520005");
    await search.press("Escape");
    await search.press("ArrowUp");
    await expect(search).toHaveAttribute("aria-expanded", "true");
    await expect(search).toHaveAttribute("aria-activedescendant", lastOptionId);
    await expect(options.last()).toHaveAttribute("aria-selected", "true");
    await search.press("Enter");
    await expect(map).toHaveAttribute("data-selected-geoid", lastOptionId.replace("search-option-", ""));
  });

  test("keeps the mobile layout usable without horizontal overflow", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/");
    await expect(page.getByTestId("summary-panel")).toContainText("25 GTA municipalities");

    const summaryBox = await page.getByTestId("summary-panel").boundingBox();
    const mapBox = await page.getByTestId("map-panel").boundingBox();
    expect(summaryBox).not.toBeNull();
    expect(mapBox).not.toBeNull();
    expect(summaryBox!.y).toBeLessThan(mapBox!.y);

    const dimensions = await page.evaluate(() => ({
      clientWidth: document.documentElement.clientWidth,
      scrollWidth: document.documentElement.scrollWidth
    }));
    expect(dimensions.scrollWidth).toBeLessThanOrEqual(dimensions.clientWidth);

    const detailsToggle = page.getByTestId("details-toggle");
    await expect(detailsToggle).toBeVisible();
    await detailsToggle.click();
    await expect(detailsToggle).toHaveAttribute("aria-expanded", "true");
    await expect(page.locator("#selected-geography-details")).toBeVisible();
  });

  test("narrow screens keep the geography heading, dates and long search messages within the panel", async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 720 });
    await page.goto("/?level=census_tract&geoid=5350400.16");
    const panel = page.getByTestId("detail-panel");
    const heading = panel.getByRole("heading", { name: /Markham census tract/ });
    await expect(heading).toBeVisible();
    const header = page.getByTestId("detail-panel-header");
    const headingBox = (await heading.boundingBox())!;
    expect(headingBox.width).toBeGreaterThanOrEqual((await header.boundingBox())!.width - 2);
    const period = panel.locator('[data-topic="census"] > summary span').first();
    await expect(period).toContainText("2021 Census");
    expect(await period.evaluate(el => el.clientHeight <= parseFloat(getComputedStyle(el).lineHeight) + 1 && el.getClientRects().length === 1)).toBe(true);
    await page.getByTestId("geography-search").fill("z".repeat(90));
    await expect(page.getByTestId("search-empty")).toContainText("No census tracts match");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  });

  test("comparison values support keyboard navigation, dismissal, and pointer recovery", async ({ page }) => {
    await page.goto("/?level=municipality&metric=population&geoid=3520005");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-selected-geoid", "3520005");
    const panel = page.getByTestId("comparison-panel");
    await expect(panel).toContainText("2,794,356");
    const chart = panel.getByRole("application", { name: /Population comparison chart/ });
    const tooltip = panel.locator(".recharts-tooltip-wrapper");
    const rows = panel.locator("tbody tr");
    const firstName = await rows.nth(0).locator("td").first().innerText();
    const secondName = await rows.nth(1).locator("td").first().innerText();

    await chart.scrollIntoViewIfNeeded();
    await chart.focus();
    await expect(tooltip).toBeVisible();
    await expect(tooltip).toContainText(firstName);
    await chart.press("ArrowRight");
    await expect(tooltip).toContainText(secondName);
    await expect(tooltip.getByRole("status")).toHaveAttribute("aria-live", "polite");
    await chart.press("Enter");
    await expect(tooltip).toBeHidden();
    await chart.press("Enter");
    await expect(tooltip).toBeVisible();
    await chart.press("Escape");
    await expect(tooltip).toBeHidden();
    await chart.press("ArrowLeft");
    await expect(tooltip).toBeVisible();
    await expect(tooltip).toContainText(firstName);
    await expect(tooltip).toContainText("2,794,356");

    await page.setViewportSize({ width: 390, height: 844 });
    await expect(tooltip).toBeHidden();
    await chart.press("ArrowRight");
    await expect(tooltip).toBeVisible();
    await expect(tooltip).toContainText(secondName);
    await chart.press("ArrowUp");
    await expect(tooltip).toContainText(firstName);
    await chart.press("ArrowDown");
    await expect(tooltip).toContainText(secondName);
    await chart.press("Tab");
    await expect(chart).not.toBeFocused();
    await expect(tooltip).toBeHidden();

    await panel.locator(".recharts-bar-rectangle").first().hover();
    await expect(tooltip).toBeVisible();
    await expect(tooltip).toContainText(firstName);
    await expect(tooltip).toContainText("2,794,356");
    await expect(tooltip.getByRole("status")).toHaveCount(0);
    await page.mouse.move(0, 0);
    await expect(tooltip).toBeHidden();
  });

  test("delayed geography hydration dismisses chart hover and permits fresh interaction", async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 390, height: 844 });
    let releaseMap!: () => void;
    const mapReady = new Promise<void>(resolve => { releaseMap = resolve; });
    await page.route("**/api/map-data?**", async route => {
      const response = await route.fetch();
      await mapReady;
      await route.fulfill({ response });
    });
    try {
      await page.goto("/?level=municipality&metric=population&geoid=3520005");
      const panel = page.getByTestId("comparison-panel");
      await expect(panel).toContainText("2,794,356");
      await expect(panel.locator("[data-comparison-value]")).toHaveCount(5);
      const chart = panel.getByRole("application", { name: /Population comparison chart/ });
      const tooltip = panel.locator(".recharts-tooltip-wrapper");
      await panel.locator(".recharts-bar-rectangle").first().hover();
      await expect(tooltip).toContainText("Toronto");
      await expect(tooltip).toBeVisible();

      // In Firefox the inserted mobile detail panel can move/remove the hovered
      // bar without delivering mouseout from it. The selection must dismiss it.
      releaseMap();
      await expect(page.getByTestId("civic-map")).toHaveAttribute("data-selected-geoid", "3520005");
      await expect(page.getByTestId("detail-panel")).toContainText("Toronto");
      const clearSelection = page.getByRole("button", { name: "Clear selected geography", exact: true });
      // Use a real outside target: detached-hover CSS state can be stale.
      await clearSelection.hover();
      const outsidePointer = await clearSelection.evaluate(button => {
        const bounds = button.getBoundingClientRect();
        const x = bounds.x + bounds.width / 2;
        const y = bounds.y + bounds.height / 2;
        const hit = document.elementFromPoint(x, y);
        const chart = document.querySelector('[data-testid="comparison-panel"] .recharts-wrapper')!;
        const chartBounds = chart.getBoundingClientRect();
        return { point: { x, y }, buttonHit: button.contains(hit), chartHit: chart.contains(hit),
          chartBounds: chartBounds.toJSON(),
          outsideChartBounds: x < chartBounds.left || x >= chartBounds.right || y < chartBounds.top || y >= chartBounds.bottom };
      });
      await testInfo.attach("hydration-pointer-target", { body: JSON.stringify(outsidePointer), contentType: "application/json" });
      expect(outsidePointer).toMatchObject({ buttonHit: true, chartHit: false, outsideChartBounds: true });
      await expect(tooltip).toBeHidden();

      // Returning to the original overview must not resurrect its old hover.
      await clearSelection.click();
      await expect(page.getByTestId("civic-map")).toHaveAttribute("data-selected-geoid", "");
      await page.mouse.move(0, 0);
      await expect(tooltip).toBeHidden();

      await panel.locator(".recharts-bar-rectangle").first().hover();
      await expect(tooltip).toBeVisible();
      await expect(tooltip).toContainText("2,794,356");
      await page.mouse.move(0, 0);
      await expect(tooltip).toBeHidden();
      await chart.focus();
      await expect(tooltip).toContainText("Toronto");
      await chart.press("ArrowRight");
      await expect(tooltip).toContainText("Mississauga");
      await expect(tooltip.getByRole("status")).toHaveAttribute("aria-live", "polite");
      await chart.press("Escape");
      await expect(tooltip).toBeHidden();
    } finally {
      releaseMap();
    }
  });

  test("comparison pointer leave wins over a queued hover frame", async ({ page }, testInfo) => {
    // Exercise event ordering independently of shared-selection hydration. That
    // transition can replace the chart while this controlled race is running.
    await page.goto("/?level=municipality&metric=population");
    const panel = page.getByTestId("comparison-panel");
    await expect(page.getByTestId("summary-panel")).toContainText("25 GTA municipalities");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-feature-count", "25");
    await expect(panel).toContainText("2,794,356");
    // Wait for a populated chart before capturing the target geometry.
    await expect(panel.locator(".recharts-label-list .recharts-label")).toHaveCount(5);
    const tooltip = panel.locator(".recharts-tooltip-wrapper");
    await panel.locator(".recharts-bar-rectangle").first().hover();
    await expect(tooltip).toBeVisible();
    await page.mouse.move(0, 0);
    await expect(tooltip).toBeHidden();

    // Hold frames scheduled by an inside move until after mouseleave settles.
    // The real pointer stays outside: a synthetic mouseout does not move it and
    // must not compete with legitimate native hover events during rendering.
    const eventOrder = await panel.locator(".recharts-wrapper").evaluate(async element => {
      const bounds = element.querySelector(".recharts-bar-rectangle")!.getBoundingClientRect();
      const outside = document.querySelector('[data-testid="comparison-panel"] table')!;
      const events: { type: string; trusted: boolean; x: number; y: number }[] = [];
      const recordEvent = (event: Event) => {
        if (event instanceof MouseEvent) events.push({
          type: event.type, trusted: event.isTrusted, x: event.clientX, y: event.clientY
        });
      };
      if (element.matches(":hover")) throw new Error("The real pointer must be outside the controlled chart race");
      const pendingFrames = new Map<number, FrameRequestCallback>();
      const originalFrame = window.requestAnimationFrame;
      const originalCancelFrame = window.cancelAnimationFrame;
      element.addEventListener("mousemove", recordEvent);
      element.addEventListener("mouseout", recordEvent);
      window.requestAnimationFrame = callback => {
        const id = originalFrame(() => {});
        pendingFrames.set(id, callback);
        return id;
      };
      window.cancelAnimationFrame = id => {
        pendingFrames.delete(id);
        originalCancelFrame(id);
      };
      try {
        element.dispatchEvent(new MouseEvent("mousemove", {
          bubbles: true, clientX: bounds.x + bounds.width / 2, clientY: bounds.y + bounds.height / 2
        }));
        window.requestAnimationFrame = originalFrame;
        element.dispatchEvent(new MouseEvent("mouseout", { bubbles: true, relatedTarget: outside }));
        await new Promise(resolve => originalFrame(resolve));
        for (const [id, callback] of pendingFrames) {
          pendingFrames.delete(id);
          originalCancelFrame(id);
          callback(performance.now());
        }
        await new Promise(resolve => originalFrame(() => originalFrame(resolve)));
      } finally {
        window.requestAnimationFrame = originalFrame;
        window.cancelAnimationFrame = originalCancelFrame;
        for (const id of pendingFrames.keys()) originalCancelFrame(id);
        element.removeEventListener("mousemove", recordEvent);
        element.removeEventListener("mouseout", recordEvent);
      }
      return { events, pointerOutside: !element.matches(":hover") };
    });
    await testInfo.attach("pointer-event-order", { body: JSON.stringify(eventOrder), contentType: "application/json" });
    expect(eventOrder.events.map(({ type, trusted }) => ({ type, trusted }))).toEqual([
      { type: "mousemove", trusted: false }, { type: "mouseout", trusted: false }
    ]);
    expect(eventOrder.pointerOutside).toBe(true);
    await expect(tooltip).toBeHidden();
  });

  test("small comparisons keep different rents distinct when the chart changes direction", async ({ page }) => {
    await page.goto("/?level=municipality&metric=average_rent_total&year=2025&geoid=3520005&compare=3520005,3524001");
    const panel = page.getByTestId("comparison-panel");
    const values = ["$1,916", "$2,192"];
    await expect(panel.locator("tbody .tabular-nums")).toHaveCount(2);
    await expect(panel.locator("tbody td:nth-child(2)")).toContainText(values);
    await page.evaluate(() => document.fonts.ready);
    // Both bar labels previously rounded to "2K" on a 390px screen.
    for (const width of [390, 320, 640, 335]) {
      await page.setViewportSize({ width, height: 850 });
      await panel.scrollIntoViewIfNeeded();
      await expectLabelsToFit(panel, ["Toronto", "Oakville"], values);
    }
  });

  test("tract numbers shared by different municipalities stay distinguishable", async ({ page }) => {
    const ids = "5320204.00,5350204.00,5370204.00,5320001.00,5350001.00,5350400.16";
    await page.goto(`/?level=census_tract&metric=population&geoid=5320204.00&compare=${ids}`);
    const panel = page.getByTestId("comparison-panel");
    const names = ["Clarington 0204.00", "Toronto 0204.00", "Burlington 0204.00", "Oshawa 0001.00", "Toronto 0001.00", "CT 0400.16"];
    const values = ["4,548", "4,596", "5,083", "3,578", "599", "5,203"];
    await expect(panel.locator("tbody td:first-child")).toHaveText([
      "Clarington census tract 0204.00", "Toronto census tract 0204.00", "Burlington census tract 0204.00",
      "Oshawa census tract 0001.00", "Toronto census tract 0001.00", "Markham census tract 0400.16"
    ]);
    await expect(panel.locator("tbody td:nth-child(2)")).toContainText(values);
    await page.evaluate(() => document.fonts.ready);
    for (const width of [320, 970, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      await panel.scrollIntoViewIfNeeded();
      await expectLabelsToFit(panel, names, values);
    }
  });

  test("six close rent burdens keep every place, value and table column readable", async ({ page }, testInfo) => {
    // The six values are particularly close, including two identical heights.
    // This also exercises the longest municipal name and a third table column.
    const ids = "3519044,3519054,3518001,3518005,3518009,3519048";
    await page.goto(`/?level=municipality&metric=rent_burden_pct&geoid=3519044&compare=${ids}`);
    const panel = page.getByTestId("comparison-panel");
    const rows = panel.locator("tbody tr");
    await expect(rows).toHaveCount(6);
    const names = await rows.locator("td:first-child").allTextContents();
    expect(names[0]).toBe("Whitchurch-Stouffville");
    const values = await rows.locator("td:nth-child(2)").evaluateAll(cells =>
      cells.map(cell => cell.firstChild?.textContent ?? ""));
    expect(values).toEqual(["43.6%", "44.0%", "38.4%", "37.8%", "39.5%", "39.5%"]);
    await page.evaluate(() => document.fonts.ready);
    for (const width of [320, 390, 768, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      await panel.scrollIntoViewIfNeeded();
      await expectLabelsToFit(panel, names, values);
      if (width <= 390) {
        await expect(panel.locator("[data-comparison-scale]")).toHaveText(["0.0%", "44.0%"]);
      }
      await panel.screenshot({ path: testInfo.outputPath(`six-rents-${width}.png`) });
    }
  });

  for (const [cohort, values] of [
    ["negative", [-3.4, -2, -1, -4, -5]],
    ["positive", [3.4, 2, 1, 4, 5]],
    ["mixed", [-5, -2, 0, 2, 5]],
    ["all zero", [0, 0, 0, 0, 0]],
    ["partially reported", [null, -4, 0, null, 5]],
    ["zero and missing", [0, null, null, null, null]],
    ["low confidence", [-3.4, 29580, null, null, null]],
  ] as const) {
    test(`comparison bars retain a zero baseline for ${cohort} values`, async ({ page }, testInfo) => {
      await page.route("**/api/compare?**", async (route) => {
        const response = await route.fetch();
        const payload = await response.json();
        payload.items.forEach((item: { metrics: { population_growth_pct: number | null; data_quality: Record<string, string> } }, index: number) => {
          item.metrics.population_growth_pct = values[index];
          item.metrics.data_quality.population_growth_pct = cohort === "low confidence" && index === 1 ? "low_confidence" : values[index] === null ? "unavailable" : "derived";
        });
        await route.fulfill({ response, json: payload });
      });
      await page.goto("/?level=municipality&metric=population_growth_pct");
      const panel = page.getByTestId("comparison-panel");
      // The first HTML also contains a comparison placeholder. Wait for
      // the returned cohort before scrolling or measuring the chart.
      await expect(panel.locator("tbody tr")).toHaveCount(5);
      await expect(panel.locator("tbody").getByText("Not available", { exact: true })).toHaveCount(values.filter(v => v === null).length);
      await expect(panel.locator("tbody")).not.toContainText("Unavailable");
      const plotted = values.filter((value, index): value is Exclude<typeof value, null> => value !== null && (cohort !== "low confidence" || index !== 1));
      for (const width of [1440, 320]) {
        await page.setViewportSize({ width, height: 1000 });
        await panel.scrollIntoViewIfNeeded();
        if (width === 320 && plotted.length > 1) {
          // In rows, each track spans the full numeric domain. Compare the
          // painted endpoints with the expected zero, independent of signs.
          await expect(panel.locator("[data-comparison-value]")).toHaveText(plotted.map(v => `${v.toFixed(1)}%`));
          const bars = await panel.locator("rect[data-comparison-bar]").evaluateAll(elements => elements.map(element => {
            // Browsers can return an empty client rect at (0,0) for a zero.
            // Measure the SVG dimensions and its visible baseline directly.
            const bar = element as SVGRectElement;
            const track = bar.parentElement!.querySelector<SVGRectElement>("[data-comparison-track]")!;
            const marker = bar.parentElement!.querySelector("line");
            const start = bar.x.baseVal.value - track.x.baseVal.value;
            const zero = marker ? marker.x1.baseVal.value - track.x.baseVal.value : 0;
            return { start, end: start + bar.width.baseVal.value, span: track.width.baseVal.value, zero };
          }));
          expect(bars).toHaveLength(plotted.length);
          const min = Math.min(0, ...plotted);
          const max = Math.max(0, ...plotted);
          bars.forEach(({ start, end, span, zero }, index) => {
            expect(span).toBeGreaterThan(0);
            const scale = (value: number) => (value - min) * span / (max - min || 1);
            expect(Math.abs(zero - scale(0))).toBeLessThanOrEqual(1);
            expect(Math.abs(start - scale(Math.min(0, plotted[index])))).toBeLessThanOrEqual(1);
            expect(Math.abs(end - scale(Math.max(0, plotted[index])))).toBeLessThanOrEqual(1);
          });
          await panel.screenshot({ path: testInfo.outputPath(`zero-baseline-${width}.png`) });
          continue;
        }
        const ticks = panel.locator('.recharts-cartesian-axis-tick-value[orientation="left"]');
        await expect.poll(() => ticks.count()).toBeGreaterThan(1);
        await expect(panel.locator(".recharts-label-list .recharts-label")).toHaveText(plotted.map(v => `${v.toFixed(1)}%`));
        const tickValues = (await ticks.allTextContents()).map((value) => Number.parseFloat(value));
        expect(Math.min(...tickValues)).toBeLessThanOrEqual(Math.min(0, ...plotted));
        expect(Math.max(...tickValues)).toBeGreaterThanOrEqual(Math.max(0, ...plotted));
        // A mixed-sign axis need not put a tick exactly on zero. Derive its
        // screen position from two rendered ticks and check the actual bars.
        const geometry = await panel.evaluate((element) => {
          const points = [...element.querySelectorAll('.recharts-cartesian-axis-tick-value[orientation="left"]')].map((tick) => {
            const box = tick.getBoundingClientRect();
            return { value: Number.parseFloat(tick.textContent ?? ""), y: box.top + box.height / 2 };
          }).sort((a, b) => a.value - b.value);
          const first = points[0];
          const last = points.at(-1)!;
          const zeroY = first.y + (0 - first.value) * (last.y - first.y) / (last.value - first.value);
          const bars = [...element.querySelectorAll("path.recharts-rectangle")].map((bar) => {
            const box = bar.getBoundingClientRect();
            return { top: box.top, bottom: box.bottom, height: box.height };
          }).filter((bar) => bar.height > 0);
          return { zeroY, bars };
        });
        const nonzero = plotted.filter((value) => value !== 0);
        expect(geometry.bars).toHaveLength(nonzero.length);
        geometry.bars.forEach((bar, index) => {
          expect(Math.abs((nonzero[index] > 0 ? bar.bottom : bar.top) - geometry.zeroY)).toBeLessThanOrEqual(3);
        });
        if (cohort === "zero and missing") {
          await expect(panel.locator("tbody tr")).toHaveCount(5);
          await expect(panel.locator("tbody")).toContainText("0.0%");
          await expect(panel.locator("tbody").getByText("Not available", { exact: false })).toHaveCount(4);
          await expect(panel).not.toContainText("No comparison data available.");
        }
        if (cohort === "low confidence") {
          await expect(panel.locator("tbody")).toContainText("29580.0%");
          await expect(panel.locator("tbody")).toContainText("Low confidence");
          expect(Math.max(...tickValues)).toBeLessThan(100);
        }
        await panel.screenshot({ path: testInfo.outputPath(`zero-baseline-${width}.png`) });
      }
    });
  }

  for (const metric of ["population", "population_growth_pct", "median_income"]) {
    test(`comparison bar values fit inside the chart at desktop and mobile widths: ${metric}`, async ({ page }, testInfo) => {
      if (metric === "population_growth_pct") {
        // Exercise both signs, including a negative bar at the lower axis bound.
        // Population retains the actual Toronto payload that exposed the defect.
        await page.route("**/api/compare?**", async (route) => {
          const response = await route.fetch();
          const payload = await response.json();
          payload.items.forEach((item: { metrics: { population_growth_pct: number; data_quality: Record<string, string> } }, index: number) => {
            item.metrics.population_growth_pct = [-20, -2.5, 1, 2.5, 20][index];
            item.metrics.data_quality.population_growth_pct = "derived";
          });
          await route.fulfill({ response, json: payload });
        });
      }
      if (metric === "median_income") {
        // Identical heights expose label-to-label collisions that varied bars hide.
        await page.route("**/api/compare?**", async (route) => {
          const response = await route.fetch();
          const payload = await response.json();
          payload.items.forEach((item: { metrics: { median_income: number } }) => {
            item.metrics.median_income = 107_000;
          });
          await route.fulfill({ response, json: payload });
        });
      }
      await page.goto(`/?level=municipality&metric=${metric}&geoid=3520005`);
      const panel = page.getByTestId("comparison-panel");
      await expect(panel).toContainText(metric === "population" ? "2,794,356" : metric === "median_income" ? "$107,000" : "-20.0%");

      const rows = panel.locator("tbody tr");
      await expect(rows).toHaveCount(5);
      const names = await rows.locator("td:first-child").allTextContents();
      const values = await rows.locator("td:nth-child(2)").evaluateAll(cells =>
        cells.map(cell => cell.firstChild?.textContent ?? ""));
      for (const width of [1440, 390, 320]) {
        await page.setViewportSize({ width, height: 1000 });
        await panel.scrollIntoViewIfNeeded();
        await expectLabelsToFit(panel, names, values);
        if (width === 1440 && metric === "median_income") {
          await expect(panel.locator('.recharts-cartesian-axis-tick-value[orientation="left"]').first()).toContainText("$");
        }
        await panel.screenshot({ path: testInfo.outputPath(`comparison-labels-${width}.png`) });
      }
    });
  }
});

test.describe("touch search", () => {
  test.use({ hasTouch: true, viewport: { width: 390, height: 844 } });
  test.beforeEach(async ({ page }) => {
    await blockExternalMapAssets(page);
  });

  test("selects a result on tap and dismisses outside", async ({ page }) => {
    await page.goto("/?level=municipality&metric=population&geoid=3520005");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-selected-geoid", "3520005");
    const search = page.getByTestId("geography-search");
    await search.fill("Oakville");
    await page.getByRole("option").filter({ hasText: "3524001" }).tap();
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-selected-geoid", "3524001");
    await search.fill("Toronto");
    await expect(page.getByRole("listbox")).toBeVisible();
    await page.getByRole("heading", { name: "Greater Toronto Housing Affordability Explorer" }).tap();
    await expect(page.getByRole("listbox")).toBeHidden();
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-selected-geoid", "3524001");
  });

  test("scrolling the results does not select the pressed option", async ({ page, browserName }) => {
    // Playwright's cross-browser touchscreen API supports taps only. Chromium's
    // protocol supplies a native touch sequence to verify scroll cancellation.
    test.skip(browserName !== "chromium", "Native touch drag requires Chromium's protocol");
    await page.goto("/?level=municipality&metric=population&geoid=3520005");
    await expect(page.getByTestId("civic-map")).toHaveAttribute("data-selected-geoid", "3520005");
    await page.getByTestId("geography-search").fill("a");
    const results = page.getByRole("listbox");
    await expect(results.getByRole("option")).toHaveCount(8);
    const box = (await results.boundingBox())!;
    const client = await page.context().newCDPSession(page);
    const x = box.x + box.width / 2;
    const startY = box.y + box.height - 30;
    try {
      await client.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y: startY }] });
      for (let step = 1; step <= 8; step++) {
        await client.send("Input.dispatchTouchEvent", {
          type: "touchMove", touchPoints: [{ x, y: startY - step * 20 }]
        });
      }
      await client.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
      await expect.poll(() => results.evaluate(element => element.scrollTop)).toBeGreaterThan(0);
      await expect(page.getByTestId("civic-map")).toHaveAttribute("data-selected-geoid", "3520005");
      await expect(results).toBeVisible();
    } finally {
      await client.detach();
    }
  });
});

for (const pending of [false, true]) {
  test(`clearing Toronto reuses the ${pending ? "pending" : "completed"} default comparison`, async ({ page }) => {
    await blockExternalMapAssets(page);
    await page.setViewportSize({ width: 320, height: 900 });
    const requests: string[] = [];
    let release!: () => void;
    const gate = new Promise<void>(resolve => { release = resolve; });
    await page.route("**/api/compare?**", async route => {
      if (route.request().method() === "GET") {
        requests.push(route.request().url());
        if (pending) await gate;
      }
      await route.continue();
    });
    const table = page.getByTestId("comparison-panel").locator("tbody");
    try {
      await page.goto("/?level=municipality&metric=population&geoid=3520005");
      await expect(page.getByTestId("detail-panel")).toContainText("Toronto");
      await expect.poll(() => requests.length).toBe(1);
      if (!pending) await expect(table).toContainText("Toronto");
      const summary = page.waitForResponse(response =>
        new URL(response.url()).pathname === "/api/summary" && response.request().method() === "GET"
      );
      await page.getByRole("button", { name: "Clear selected geography", exact: true }).click();
      expect((await summary).status()).toBe(200);
      await expect(page.getByTestId("summary-panel")).toContainText("25 GTA municipalities");
    } finally {
      release();
    }
    await expect(table).toContainText("Toronto");
    await expect(table.locator("tr")).toHaveCount(5);
    expect(requests).toHaveLength(1);
  });
}

type GateWindow = Window & { civicWorkerGate: { hold: boolean; queued: () => number; release: () => void } };

async function gateGeographyWorker(page: Page, hold = false) {
  await page.addInitScript((hold) => {
    const original = Worker.prototype.postMessage;
    const pending: Array<() => void> = [];
    const gate = {
      hold,
      queued: () => pending.length,
      release: () => {
        gate.hold = false;
        pending.splice(0).forEach(send => send());
      }
    };
    Object.assign(window, { civicWorkerGate: gate });
    Worker.prototype.postMessage = function (...args: [unknown, (StructuredSerializeOptions | Transferable[])?]) {
      const message = args[0] as { type?: string; data?: { source?: string } };
      // Hold only MapLibre’s geography data. The style and controls can load.
      if (gate.hold && message?.type === "LD" && message.data?.source === "civic-geographies") {
        pending.push(() => Reflect.apply(original, this, args));
        return;
      }
      Reflect.apply(original, this, args);
    };
  }, hold);
  return {
    queued: () => page.evaluate(() => (window as unknown as GateWindow).civicWorkerGate.queued()),
    pause: () => page.evaluate(() => { (window as unknown as GateWindow).civicWorkerGate.hold = true; }),
    release: () => page.evaluate(() => (window as unknown as GateWindow).civicWorkerGate.release())
  };
}

async function expectLabelsToFit(panel: Locator, names: string[], values: string[]) {
  const chart = panel.locator("svg.recharts-surface");
  await expect.poll(() => chart.evaluate(svg => {
    const rows = svg.querySelectorAll("[data-comparison-name]");
    const labels = rows.length ? rows : svg.querySelectorAll('[orientation="bottom"].recharts-cartesian-axis-tick-value');
    return [...labels].map(label => label.textContent);
  })).toEqual(names);
  await expect(chart.locator('[data-comparison-value], .recharts-label-list .recharts-label')).toHaveText(values);
  await expect.poll(() => panel.evaluate((el, count) => {
    const svg = el.querySelector("svg.recharts-surface")!;
    const frame = svg.getBoundingClientRect();
    const container = svg.closest(".recharts-responsive-container")!.getBoundingClientRect();
    const table = el.querySelector("table")!;
    const labels = [...svg.querySelectorAll("text")].map(label => label.getBoundingClientRect());
    const bars = [...svg.querySelectorAll("[data-comparison-bar],path.recharts-rectangle")];
    // Reject stale geometry before ResizeObserver has applied the new width.
    if (Math.abs(frame.width - container.width) > 1 || frame.left < container.left - 1 ||
        frame.right > container.right + 1) return "chart has not resized";
    if (bars.length !== count || bars.some(bar => {
      const box = bar.getBoundingClientRect();
      return box.width <= 0 || box.height <= 0;
    })) return "missing bars";
    if (table.parentElement!.scrollWidth > table.parentElement!.clientWidth ||
        [...table.querySelectorAll("th,td")].some(cell => cell.scrollWidth > cell.clientWidth + 1)) return "table overflow";
    for (const [index, box] of labels.entries()) {
      if (box.width <= 0 || box.height <= 0 || box.left < frame.left - 1 ||
          box.right > frame.right + 1 || box.top < frame.top - 1 || box.bottom > frame.bottom + 1) return "clipped label";
      if (labels.slice(index + 1).some(other =>
        box.right + 3 > other.left && other.right + 3 > box.left &&
        box.bottom > other.top && other.bottom > box.top)) return "overlapping labels";
    }
    return "fits";
  }, names.length)).toBe("fits");
}

async function pauseDashboardAssets(page: Page, resource: "script" | "font") {
  let resume!: () => void;
  let count = 0;
  const waiting = new Promise<void>(resolve => { resume = resolve; });
  await page.route("**/_next/static/**", async route => {
    if (route.request().resourceType() === resource) {
      count++;
      await waiting;
    }
    await route.continue();
  });
  return { resume, requests: () => count };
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
            attribution: {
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
              id: "labels",
              type: "symbol",
              source: "attribution",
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
