import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { DataStatus } from "../../components/DataStatus";

describe("source-check disclosure", () => {
  it("does not imply a CMHC check covers the separately maintained zone snapshot", () => {
    const html = renderToStaticMarkup(createElement(DataStatus));
    expect(html).toContain("CMHC checks cover municipal and tract files");
    expect(html).toContain("Survey zones are maintained separately");
    expect(html).toContain("TRREB resale covers 2020–2025 full years and months through November 2026");
    expect(html).toContain("Loading update status…");
    expect(html).not.toContain("Update status is currently unavailable");
  });
});
