import { readFile } from "node:fs/promises";
import { gunzipSync } from "node:zlib";
import { expect, it } from "vitest";
import { applyMetricToMapData, isCmhcMetric, metricOptions } from "@/lib/api";
import { localTract } from "@/lib/observation-scope";
import { isCmhcTrend, TREND_METRICS } from "@/lib/trend-model";
import { buildTrendSeries } from "@/lib/trends";
import type { CmhcMetricValues, MapData } from "@/types";

// Exercise the real published files independently of a running API. Check every
// metric and area, including missing cells, zero counts and older boundaries.
for (const level of ["municipality", "census_tract"] as const) {
  it(`keeps all published ${level} map observations and trends in sync`, async () => {
    const file = await readFile(`public/published/${level}.json.gz`);
    const { base, years } = JSON.parse(gunzipSync(file).toString()) as {
      base: MapData;
      years: Record<string, { rows: Record<string, CmhcMetricValues> }>;
    };
    const metrics = Object.keys(TREND_METRICS).filter(isCmhcTrend);
    expect(metrics.sort()).toEqual(metricOptions.map(m => m.key).filter(isCmhcMetric).sort());
    expect(metrics).toHaveLength(15);
    const areas = base.features.map(({ properties: { geoid, name } }) => ({ geoid, name }));
    expect(areas).toHaveLength(level === "municipality" ? 25 : 1338);
    const items = areas.map(({ geoid }) => ({
      geoid, observations: Object.values(years).map(({ rows }) => rows[geoid])
    }));
    const checks = level === "census_tract" ? [false, true] : [false];
    for (const local of checks) {
      let cells = 0;
      for (const metric of metrics) {
        const history = buildTrendSeries({ items }, areas, level, { open: true, metric, frequency: "annual" }, local);
        const construction = metric.startsWith("housing_") || ["units_under_construction", "unabsorbed_units"].includes(metric);
        expect(history[0].points).toHaveLength(construction ? 8 : 9);
        for (const [index, { period }] of history[0].points.entries()) {
          const { rows } = years[period];
          const map = applyMetricToMapData({ ...base, features: base.features.map(f => ({
            ...f, properties: { ...f.properties, cmhc_metrics: rows[f.properties.geoid] }
          })) }, metric, local)!;
          for (const [i, series] of history.entries()) {
            const { geoid } = series;
            const row = rows[geoid];
            const method = metric === "housing_starts_total" ? row.starts_source :
              metric === "housing_completions" ? row.completions_source : row[`${metric}_source`];
            const hidden = local && (method !== "official" ||
              (construction && Number(period) < 2023 && row.construction_boundary_match !== true));
            const expected = hidden ? null : row[metric];
            const point = series.points[index];
            if (point.value !== expected || map.features[i].properties.value !== expected ||
                (local && localTract(row)[metric] !== expected) ||
                (expected != null && (!method || point.source.includes("unavailable"))) ||
                (point.yoy != null && (expected == null || series.points[index - 1]?.value == null))) {
              throw new Error(`${level} ${geoid} ${period} ${metric} local=${local} expected=${expected} source=${method} trend=${point.value}`);
            }
            cells++;
          }
        }
      }
      expect(cells).toBe(areas.length * (8 * 8 + 7 * 9));
    }
  }, 30_000);
}
