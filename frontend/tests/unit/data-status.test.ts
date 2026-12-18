import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { DataStatus } from "../../components/DataStatus";

describe("source-check disclosure", () => {
  it("identifies the municipal, tract and survey-zone files covered by CMHC verification", () => {
    const html = renderToStaticMarkup(createElement(DataStatus));
    expect(html).toContain("CMHC checks cover municipal, tract and survey-zone files");
    expect(html).toContain("TRREB resale covers 2020–2025 full years and months through November 2026");
    expect(html).toContain("Loading update status…");
    expect(html).not.toContain("Update status is currently unavailable");
  });
});
