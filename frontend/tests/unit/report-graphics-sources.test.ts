import { afterEach, describe, expect, it, vi } from "vitest";

import { applyMetricToMapData } from "@/lib/api";
import { mapArtwork, trendArtwork } from "@/lib/report-graphics";
import { buildTrendSeries } from "@/lib/trends";
import type { CmhcTrend } from "@/lib/trend-model";
import type { CmhcMetricValues, MapData } from "@/types";

// Read the actual drawing calls, including each value's neighbouring labels.
function captureText() {
  const labels: string[] = [];
  const noop = () => undefined;
  const pen = {
    scale: noop, fillRect: noop, strokeRect: noop, fill: noop, stroke: noop,
    beginPath: noop, moveTo: noop, lineTo: noop, arc: noop, setLineDash: noop,
    fillText: (text: string) => labels.push(text)
  };
  vi.stubGlobal("document", { createElement: () => ({ getContext: () => pen }) });
  vi.stubGlobal("Path2D", class { moveTo = noop; lineTo = noop; closePath = noop; arc = noop; });
  return labels;
}

afterEach(() => vi.unstubAllGlobals());

function drawTracts(metric: CmhcTrend, year: number, rows: Partial<CmhcMetricValues>[], localOnly = false) {
  const labels = captureText();
  const data = {
    metadata: { geography_type: "census_tract", metric, cmhc_year: year,
      data_quality: { label: "All sources", description: "Coverage varies." } },
    features: rows.map((row, i) => ({
      geometry: { type: "Polygon", coordinates: [[[0, 0], [1, 0], [1, 1], [0, 0]]] },
      properties: { geoid: String(i), name: "Area " + i, type: "census_tract", bbox: [0, 0, 1, 1],
        metrics: { year: 2021 }, cmhc_metrics: { year, ...row } }
    }))
  } as unknown as MapData;
  const map = applyMetricToMapData(data, metric, localOnly)!;
  const areas = map.features.map(feature => feature.properties);
  mapArtwork({ map, areas });
  const mapLabels = labels.splice(0);
  const view = { metric, period: String(year), frequency: "annual", open: true } as const;
  const items = rows.map((row, i) => ({ geoid: String(i), observations: [{ year, ...row }] }));
  trendArtwork(view, buildTrendSeries({ items }, areas, "census_tract", view, localOnly));
  return { mapLabels, trendLabels: labels };
}

describe("CMHC geography labels in PNGs", () => {
  const rates: Partial<CmhcMetricValues>[] = [
    { vacancy_rate: 0, vacancy_rate_source: "official", rms_grades: { vacancy_rate: "D" }, rms_cautions: ["vacancy_rate"] },
    { vacancy_rate: 2, vacancy_rate_source: "survey_zone", rms_grades: { vacancy_rate: "A" }, rms_suppressed: ["vacancy_rate"] },
    { vacancy_rate: 3.4, vacancy_rate_source: "inherited_municipality", rms_grades: { vacancy_rate: "C" } },
    { vacancy_rate: null, rms_suppressed: ["vacancy_rate"] }
  ];

  it("pairs a real zero, zone and parent values with their own geography and grade", () => {
    const { mapLabels, trendLabels } = drawTracts("vacancy_rate", 2026, rates);
    expect(mapLabels.slice(mapLabels.indexOf("Area 0"), mapLabels.indexOf("Area 3") + 2)).toEqual([
      "Area 0", "Tract", "0.0%*", "Area 1", "Survey zone", "2.0%", "Area 2", "Municipality", "3.4%", "Area 3", "—"
    ]);
    expect(trendLabels.slice(trendLabels.indexOf("Area 0"), trendLabels.indexOf("Area 3") + 2)).toEqual([
      "Area 0", "Tract", "0.0% (D)", "Area 1", "Survey zone", "2.0% (A)", "Area 2", "Municipality", "3.4% (C)", "Area 3", "—"
    ]);
  });

  it("omits sources and grades for hidden fallback values", () => {
    for (const labels of Object.values(drawTracts("vacancy_rate", 2026, rates, true))) {
      expect(labels.slice(labels.indexOf("Area 1"), labels.indexOf("Area 3") + 2)).toEqual([
        "Area 1", "—", "Area 2", "—", "Area 3", "—"
      ]);
    }
  });

  it("uses the selected bedroom's source even when the all-unit rent covers a different area", () => {
    const { mapLabels, trendLabels } = drawTracts("average_rent_1br", 2026, [
      { average_rent_1br: 1_500, average_rent_1br_source: "official", rms_grades: { average_rent_1br: "B" },
        average_rent_total_source: "survey_zone", other_rms_source: "inherited_municipality" }
    ]);
    expect(mapLabels.slice(mapLabels.indexOf("Area 0"), mapLabels.indexOf("Area 0") + 3)).toEqual(["Area 0", "Tract", "$1,500"]);
    expect(trendLabels.slice(trendLabels.indexOf("Area 0"), trendLabels.indexOf("Area 0") + 3)).toEqual(["Area 0", "Tract", "$1,500 (B)"]);
  });

  it("distinguishes earlier boundaries and both allocation methods from direct figures", () => {
    const rows: Partial<CmhcMetricValues>[] = [
      { housing_starts_total: 0, starts_source: "official", construction_boundary_match: false },
      { housing_starts_total: 1, starts_source: "estimated_parent" },
      { housing_starts_total: 2, starts_source: "estimated" },
      { housing_starts_total: 3, starts_source: "official", construction_boundary_match: true }
    ];
    for (const labels of Object.values(drawTracts("housing_starts_total", 2022, rows))) {
      expect(labels.slice(labels.indexOf("Area 0"), labels.indexOf("Area 3") + 3)).toEqual([
        "Area 0", "2016 tract", "0", "Area 1", "Split tract est.", "1", "Area 2", "Municipal est.", "2", "Area 3", "Tract", "3"
      ]);
    }
  });

  it("dates inventory differences to the affected December even when used for the next year's change", () => {
    const labels = captureText();
    const metric = "units_under_construction";
    const area = { name: "Toronto", geoid: "3520005" };
    const view = { metric, period: "2025", frequency: "annual", open: true } as const;
    const observations: Partial<CmhcMetricValues>[] = [
      { year: 2024, units_under_construction: 60467, inventory_discrepancies: [
        { level: "CSD", geoid: area.geoid, metric, year: 2024, month: 12, tract_sum: 60476, published_total: 60467, difference: 9 }
      ] },
      { year: 2025, units_under_construction: 56964 }
    ];
    const series = buildTrendSeries({ items: [{ ...area, observations }] }, [area], "municipality", view);
    expect(series[0].points.at(-1)?.inventoryWarnings).toMatchObject([{ year: 2024 }]);
    for (const period of ["2024", "2025"]) {
      labels.length = 0;
      trendArtwork({ ...view, period }, series);
      expect(labels.filter(line => line.includes("tract sums differ"))).toEqual([
        "December 2024 · CMHC tract sums differ from published totals in some areas."
      ]);
    }
  });
});
