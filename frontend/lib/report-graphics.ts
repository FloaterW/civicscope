import { formatMetric, getMetricLabel } from "@/lib/api";
import { buildChoroplethScale, NULL_COLOR } from "@/lib/colors";
import { formatLegendClass } from "@/lib/legend";
import { mapPeriod, metricCell, type ReportContext } from "@/lib/reporting";
import { dataCopyDate, usingDataCopy } from "@/lib/data-copy";
import { isTransitMetric, transitAgencyNames, transitCoverageLabel } from "@/lib/transit";
import { TREND_METRICS, type TrendSeries, type TrendView } from "@/lib/trend-model";
import { periodLabel, trendRows, valueLabel } from "@/components/trends/presentation";
import type { MapData } from "@/types";
import attribution from "@/data/transit-attribution.json";

// Render from the actual data, independent of WebGL, tile loading, overlays,
// display density and dark mode. Artwork is 2400 × 1520 at export resolution.
const ink = "#182d40", muted = "#46596a", teal = "#096762", rule = "#ccd7da";
type Pen = CanvasRenderingContext2D;

function label(pen: Pen, text: string, x: number, y: number, size: number, width: number,
  color = ink, weight = 500, align: CanvasTextAlign = "left") {
  pen.fillStyle = color;
  pen.font = `${weight} ${size}px "Public Sans Variable", Arial, sans-serif`;
  pen.textAlign = align;
  pen.fillText(text, x, y, width);
}

function line(pen: Pen, x: number, y: number, x2: number, y2: number, color = rule, width = 1) {
  pen.strokeStyle = color;
  pen.lineWidth = width;
  pen.beginPath();
  pen.moveTo(x, y);
  pen.lineTo(x2, y2);
  pen.stroke();
}

function sheet(title: string, subtitle: string, kind: string) {
  const canvas = document.createElement("canvas");
  canvas.width = 2400;
  canvas.height = 1520;
  const pen = canvas.getContext("2d");
  if (!pen) throw new Error("Graphics unavailable");
  pen.scale(2, 2);
  pen.fillStyle = "white";
  pen.fillRect(0, 0, 1200, 760);
  pen.fillStyle = teal;
  pen.fillRect(0, 0, 1200, 9);
  label(pen, "CivicScope", 44, 55, 24, 220, teal, 800);
  const edition = usingDataCopy() ? `   /   DATA COPY ${dataCopyDate.toUpperCase()}` : "";
  label(pen, kind.toUpperCase() + edition, 1156, 55, 17, 650, muted, 650, "right");
  label(pen, title, 44, 108, 39, 1112, ink, 720);
  label(pen, subtitle, 44, 145, 21, 1112, muted);
  line(pen, 44, 168, 1156, 168);
  return pen;
}

function credits(pen: Pen, notes: string[]) {
  line(pen, 44, 637, 1156, 637);
  // Wrap long disclosures into the reserved footer. Keep explicit line breaks
  // for separate sources and fit the full notice even for partial coverage.
  const lines: string[] = [];
  for (const text of notes.filter(Boolean)) {
    let current = "";
    for (const word of text.split(/\s+/)) {
      if (current.length + word.length > 140) { lines.push(current); current = ""; }
      current += (current ? " " : "") + word;
    }
    if (current) lines.push(current);
  }
  const step = Math.min(23, 104 / lines.length);
  lines.forEach((text, index) => label(pen, text, 44, 642 + step * (index + 1), Math.min(16, step - 2), 1112, muted));
}

function mapCredits(map: MapData) {
  const { metric, data_quality, transit_snapshot } = map.metadata;
  if (isTransitMetric(metric)) {
    return [`GTFS · ${transitCoverageLabel(transit_snapshot)} · ${transitAgencyNames(transit_snapshot?.included_agencies)}`, attribution.metrolinx, attribution.oakville];
  }
  if (metric.startsWith("housing_") || metric === "average_rent_total" || metric === "vacancy_rate") {
    return [`CMHC · ${metric.startsWith("housing_") ? "Starts and Completions Survey" : "Rental Market Survey"} · ${data_quality.label}`,
      ...(map.metadata.geography_type === "census_tract" ? [data_quality.description] : [])];
  }
  return [`Statistics Canada · 2021 Census Profile   /   ${data_quality.label}`];
}

function panel(map: MapData, kind: string) {
  const { geography_type, metric } = map.metadata;
  const level = geography_type === "municipality" ? "Municipalities" : "Census tracts";
  return sheet(getMetricLabel(metric), `Greater Toronto Area   /   ${level}   /   ${mapPeriod(map)}`, kind);
}

type Position = [number, number];

// During staggered deployments or cache revalidation a repaired boundary
// can still include collapsed line segments alongside polygons. Draw the
// area components, retaining each outer ring together with its holes.
export function areaPolygons(geometry: unknown): Position[][][] {
  if (!geometry || typeof geometry !== "object" || !("type" in geometry)) return [];
  if (geometry.type === "GeometryCollection" && "geometries" in geometry && Array.isArray(geometry.geometries)) {
    return geometry.geometries.flatMap(areaPolygons);
  }
  if (!("coordinates" in geometry) || !Array.isArray(geometry.coordinates) || !geometry.coordinates.length) return [];
  if (geometry.type === "Polygon") return [geometry.coordinates as Position[][]];
  if (geometry.type === "MultiPolygon") return geometry.coordinates as Position[][][];
  return [];
}

export function mapArtwork({ map, areas }: ReportContext) {
  const pen = panel(map, "Regional map");
  const scale = buildChoroplethScale(map);
  const ids = new Set(areas.map(a => a.geoid));
  const boxes = map.features.map(f => f.properties.bbox);
  const west = Math.min(...boxes.map(b => b[0])), east = Math.max(...boxes.map(b => b[2]));
  const south = Math.min(...boxes.map(b => b[1])), north = Math.max(...boxes.map(b => b[3]));
  const ratio = Math.cos((north + south) * Math.PI / 360);
  const k = Math.min(694 / ((east - west) * ratio), 425 / (north - south));
  if (!Number.isFinite(k) || k <= 0) throw new Error("Invalid map bounds");
  const selected: Path2D[] = [];
  for (const { geometry, properties } of map.features) {
    const polys = areaPolygons(geometry);
    if (!polys.length) throw new Error("A map boundary has no polygon");
    const path = new Path2D();
    for (const rings of polys) for (const ring of rings) {
      ring.forEach(([lon, lat], i) => {
        const x = 396 + (lon - (west + east) / 2) * k * ratio;
        const y = 400 - (lat - (south + north) / 2) * k;
        if (i) path.lineTo(x, y); else path.moveTo(x, y);
      });
      path.closePath();
    }
    const value = properties.value;
    const band = scale.classes.findLast(c => value !== null && value >= c.lower) ?? scale.classes[0];
    pen.fillStyle = value === null ? NULL_COLOR : band?.color ?? NULL_COLOR;
    pen.fill(path, "evenodd");
    pen.strokeStyle = "#45586a";
    pen.lineWidth = map.metadata.geography_type === "municipality" ? 0.9 : 0.32;
    pen.stroke(path);
    if (ids.has(properties.geoid)) selected.push(path);
  }
  pen.lineJoin = "round";
  // At the regional scale an urban tract can be smaller than the outline.
  // Put the locator outside the entire bounding box, never over its fill.
  const locators = new Path2D();
  let hasLocators = false;
  for (const { properties } of map.features) {
    if (!ids.has(properties.geoid)) continue;
    const [w, s, e, n] = properties.bbox;
    const diagonal = Math.hypot((e - w) * k * ratio, (n - s) * k);
    if (diagonal >= 30) continue;
    const x = 396 + (w + e - west - east) * k * ratio / 2;
    const y = 400 - (s + n - south - north) * k / 2;
    const radius = Math.max(13, diagonal / 2 + 5);
    locators.moveTo(x + radius, y);
    locators.arc(x, y, radius, 0, 2 * Math.PI);
    hasLocators = true;
  }
  if (hasLocators) {
    pen.strokeStyle = "white";
    pen.lineWidth = 6;
    pen.stroke(locators);
    pen.strokeStyle = ink;
    pen.lineWidth = 2.5;
    pen.stroke(locators);
  }
  // Keep the exact outlines visible even when nearby circles intersect.
  for (const path of selected) {
    pen.strokeStyle = "white";
    pen.lineWidth = 4.5;
    pen.stroke(path);
    pen.strokeStyle = "#102036";
    pen.lineWidth = 2.7;
    pen.stroke(path);
  }
  line(pen, 761, 196, 761, 606);
  label(pen, "N", 65, 207, 16, 30, muted, 700, "center");
  line(pen, 65, 218, 65, 258, muted, 2);
  line(pen, 65, 218, 59, 235, muted, 2);
  line(pen, 65, 218, 71, 235, muted, 2);
  label(pen, scale.flat ? "Reported value" : "Grouped by quantiles", 796, 211, 19, 350, ink, 680);
  const legend = scale.classes.map(band => ({
    color: band.color, name: scale.flat ? formatMetric(map.metadata.metric, band.lower) : formatLegendClass(map.metadata.metric, band)
  }));
  if (scale.noDataCount) legend.push({ color: NULL_COLOR, name: `No data (${scale.noDataCount})` });
  legend.forEach(({ color, name }, i) => {
    pen.fillStyle = color;
    pen.strokeStyle = muted;
    pen.lineWidth = 1;
    pen.fillRect(796, 233 + 30*i, 19, 19);
    pen.strokeRect(796, 233 + 30*i, 19, 19);
    label(pen, name, 827, 249 + 30*i, 17, 329);
  });
  const cells = areas.map(area => metricCell(area, map, map.metadata.metric));
  if (areas.length) {
    label(pen, "Outlined areas", 796, 446, 19, 350, ink, 680);
    areas.forEach((area, i) => {
      label(pen, area.name, 796, 475 + 27*i, 16, 242);
      label(pen, cells[i].display + (cells[i].caution ? "*" : ""), 1156, 475 + 27*i, 16, 104, teal, 700, "right");
    });
  }
  credits(pen, ["Boundaries · Statistics Canada, 2021 Census cartographic files. Simplified for display." +
    (hasLocators ? " Circles locate small selections." : ""), ...mapCredits(map),
    ...(cells.some(cell => cell.caution) ? ["* CMHC grade D. Use the marked survey estimates with caution."] : [])]);
  return pen.canvas;
}

export function comparisonArtwork({ map, areas }: ReportContext) {
  const pen = panel(map, "Area comparison");
  const cells = areas.map(area => metricCell(area, map, map.metadata.metric));
  const values = cells.map(c => c.status === "low confidence" ? 0 : c.value ?? 0);
  const lo = Math.min(0, ...values), hi = Math.max(0, ...values);
  const x = (n: number) => 360 + 635 * (n - lo) / (hi - lo || 1);
  const h = Math.min(99, 420 / areas.length);
  const y0 = 401 - h * areas.length / 2;
  areas.forEach((area, i) => {
    const y = y0 + (i + .5) * h;
    const { display, status } = cells[i];
    label(pen, area.name, 44, y - 1, 21, 288, ink, 650);
    label(pen, status + (cells[i].caution ? " · use with caution" : ""), 44, y + 21, 15, 286, muted);
    pen.fillStyle = values[i] < 0 ? "#a64822" : teal;
    pen.fillRect(Math.min(x(0), x(values[i])), y - 14, Math.abs(x(values[i]) - x(0)), 28);
    label(pen, display, 1156, y + 7, 23, 148, ink, 700, "right");
  });
  line(pen, x(0), y0, x(0), y0 + areas.length*h, muted, 1.4);
  credits(pen, ["Bars start at zero. A dash indicates missing data. Low-confidence growth rates are shown as figures only.", ...mapCredits(map)]);
  return pen.canvas;
}

const styles: [string, number[]][] = [
  [teal, []], ["#285b9f", [12, 5]], ["#a45c0f", [3, 4]],
  ["#7541a1", [12, 4, 3, 4]], ["#a82e55", [6, 5]], [muted, [18, 5]]
];

export function trendArtwork(view: TrendView, data: TrendSeries[]) {
  const { label: title, unit, source } = TREND_METRICS[view.metric];
  const rows = trendRows(data);
  const selected = rows.find(r => r.period === view.period) ?? rows.at(-1)!;
  const values = rows.flatMap(row => row.values.filter(v => v !== null));
  const lo = Math.min(...values), hi = Math.max(...values);
  const labelSource = source === "lease" ? "TRREB apartment leases" : source === "resale" ? "TRREB resale" : "CMHC";
  const pen = sheet(title, `${labelSource}   /   ${view.frequency}   /   ${periodLabel(rows[0].period)} – ${periodLabel(rows.at(-1)!.period)}`, "Historical trends");
  const x = (i: number) => 184 + 925 * i / Math.max(1, rows.length - 1);
  const y = (v: number) => hi === lo ? 333 : 456 - 252 * (v - lo) / (hi - lo);
  if (values.length) {
    const ticks = hi === lo ? [lo] : [...new Set([lo, (hi + lo) / 2, hi].map(v => unit === "count" || unit === "days" ? Math.round(v) : v))];
    for (const tick of ticks) {
      label(pen, valueLabel(tick, unit), 163, y(tick) + 6, 17, 127, muted, 500, "right");
      line(pen, 184, y(tick), 1109, y(tick));
    }
    const index = rows.indexOf(selected);
    pen.setLineDash([4, 5]);
    line(pen, x(index), 189, x(index), 466, muted, 1.5);
    pen.setLineDash([]);
    const count = Math.min(8, rows.length);
    for (let i = 0; i < count; i++) {
      const j = Math.round(i * (rows.length - 1) / Math.max(1, count - 1));
      label(pen, periodLabel(rows[j].period), x(j), 490, 17, 106, muted, 500, "center");
    }
  } else {
    label(pen, "No published values in this period", 600, 335, 26, 1000, muted, 650, "center");
  }
  label(pen, `Values for ${periodLabel(selected.period)}`, 44, 532, 18, 920, ink, 650);
  data.forEach((area, i) => {
    const [color, dash] = styles[i];
    pen.setLineDash(dash);
    pen.beginPath();
    rows.forEach(({ values }, j) => {
      const value = values[i];
      if (value === null) return;
      if (rows[j-1]?.values[i] == null) pen.moveTo(x(j), y(value));
      else pen.lineTo(x(j), y(value));
    });
    pen.lineWidth = 3;
    pen.strokeStyle = color;
    pen.stroke();
    const left = 44 + (i % 2) * 580, top = 555 + Math.floor(i / 2) * 29;
    line(pen, left, top, left + 37, top, color, 3);
    pen.setLineDash([]);
    rows.forEach(({ values, period }, j) => {
      const value = values[i];
      if (value === null) return;
      pen.beginPath();
      pen.arc(x(j), y(value), period === selected.period ? 6 : rows.length > 24 ? 1.8 : 3.5, 0, 2 * Math.PI);
      pen.fillStyle = color;
      pen.fill();
    });
    label(pen, area.name, left + 48, top + 6, 17, 325);
    const value = selected.values[i];
    const caution = selected.points[i]?.caution;
    label(pen, value === null ? "—" : valueLabel(value, unit) + (caution ? " (D)" : ""), left + 525, top + 6, 18, 135, ink, 700, "right");
  });
  const p = selected.points.find(point => point?.sourceUrl);
  const pages = new Set(selected.points.flatMap(point => point?.page ? [point.page] : []));
  const methods = new Set(selected.points.flatMap(point => point?.source.split(" · ")[1] ?? []));
  const notes = source === "cmhc"
    ? [`CMHC · ${view.metric.startsWith("housing_") ? "Starts and Completions Survey (calendar year)" : "Rental Market Survey (October)"}.`,
       ...(methods.size ? [`Selected period · ${[...methods].join(", ")}`] : [])]
    : [`Toronto Regional Real Estate Board · ${source === "lease" ? "Rental Market Report" : "Market Watch"} · Reporting areas may differ from census boundaries.`,
       ...(p ? [`${p.sourceUrl}   /   p. ${[...pages].join(", ")}`] : [])];
  const warnings = [...new Set(selected.points.flatMap(p => p?.warning ? [`${periodLabel(p.period)} · ${p.warning}`] : []))];
  credits(pen, [...notes, "Gaps indicate missing values. See the trend CSV for sources, methods and warnings for all periods.", ...warnings]);
  return pen.canvas;
}

export function png(canvas: HTMLCanvasElement) {
  return new Promise<Blob>((resolve, reject) =>
    canvas.toBlob(blob => blob ? resolve(blob) : reject(new Error("Could not encode PNG")), "image/png"));
}
