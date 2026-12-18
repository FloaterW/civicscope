import { readFile } from "node:fs/promises";
import { expect, type Page, type TestInfo } from "@playwright/test";
import { PDFDocument } from "pdf-lib";

export async function download(page: Page, name: string, filename: string, info: TestInfo) {
  const [file] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name, exact: true }).click()
  ]);
  expect(file.suggestedFilename()).toMatch(/^civicscope-.*\.(pdf|png)$/);
  const path = info.outputPath(filename);
  await file.saveAs(path);
  const bytes = await readFile(path);
  if (filename.endsWith(".png")) {
    expect(bytes.subarray(1, 4).toString()).toBe("PNG");
    expect([bytes.readUInt32BE(16), bytes.readUInt32BE(20)]).toEqual([2400, 1520]);
    return { name: file.suggestedFilename() };
  } else {
    const pdf = await PDFDocument.load(bytes);
    expect(pdf.getPageCount()).toBe(3);
    expect(pdf.getTitle()).toMatch(/^CivicScope/);
    return { name: file.suggestedFilename(), title: pdf.getTitle() };
  }
}
