import { chromium } from "@playwright/test";
import { mkdir, mkdtemp, rmdir } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { openDashboard, openReports, selectArea, waitForMap } from "./capture-dashboard.mjs";

const demoDir = resolve(dirname(fileURLToPath(import.meta.url)), "../../docs/demo");
const outputPath = resolve(demoDir, "civicscope-demo.webm");
await mkdir(demoDir, { recursive: true });

const browser = await chromium.launch();
const dir = await mkdtemp(join(tmpdir(), "civicscope-demo-"));
let video;
let context;
try {
  const viewport = { width: 1320, height: 900 };
  context = await browser.newContext({ viewport, recordVideo: { dir, size: viewport } });
  const page = await context.newPage();
  video = page.video();

  // Pauses pace the recording only. Wait for the actual data at each step.
  await openDashboard(page);
  await page.waitForTimeout(1600);
  await page.getByLabel("Map metric").selectOption("median_income");
  await waitForMap(page, "median_income");
  await page.waitForTimeout(1300);
  await selectArea(page, "Toronto", "3520005");
  await page.waitForTimeout(2000);
  await page.getByRole("button", { name: "View trends" }).click();
  await page.getByLabel("Trend period", { exact: true }).waitFor();
  await page.waitForTimeout(2600);
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: "smooth" }));
  await page.waitForTimeout(1100);
  await page.getByRole("button", { name: "Census tracts" }).click();
  await page.getByLabel("Map metric").selectOption("rent_burden_pct");
  await waitForMap(page, "rent_burden_pct", 1338);
  await page.waitForTimeout(1400);
  await selectArea(page, "5350200.01", "5350200.01");
  await page.waitForTimeout(2300);
  await openReports(page);
  await page.waitForTimeout(2400);
  await page.keyboard.press("Escape");
  await page.waitForTimeout(1200);

  await context.close();
  await video.saveAs(outputPath);
  console.log(`Demo video saved to ${outputPath}`);
} finally {
  try {
    // The recording must be finalized, and its Playwright connection must
    // still be open, when deleting the original after the copy.
    await context?.close();
    await video?.delete();
    await rmdir(dir);
  } finally {
    await browser.close();
  }
}
