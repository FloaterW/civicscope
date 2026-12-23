import { formatMetric, getMetricLabel, isCmhcMetric } from "@/lib/api";
import { inventoryNote, isConstruction, isRentalMetric, isSurveyMeasure, rentSource } from "@/lib/observation-scope";
import { buildChoroplethScale, NULL_COLOR } from "@/lib/colors";
import { formatLegendClass } from "@/lib/legend";
import { mapPeriod, metricCell, type ReportContext } from "@/lib/reporting";
import { dataCopyDate, usingDataCopy } from "@/lib/data-copy";
import { isTransitMetric, transitAgencyNames, transitCoverageLabel, transitCoverageNote } from "@/lib/transit";
import { isCmhcTrend, TREND_METRICS, type TrendSeries, type TrendView } from "@/lib/trend-model";
import { cmhcMethod } from "@/lib/trends";
import { changeLabel, periodLabel, periodWarnings, trendRows, valueLabel } from "@/components/trends/presentation";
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
    return [`GTFS · ${transitCoverageLabel(transit_snapshot)} · ${transitAgencyNames(transit_snapshot?.included_agencies)}. ${transitCoverageNote(transit_snapshot)}`, attribution.metrolinx, attribution.oakville, attribution.yrt, attribution.milton];
  }
  if (metric === "population_estimate") {
    return ["Statistics Canada · Table 17-10-0155-01 · Municipal population estimates on 2021 boundaries."];
  }
  if (isCmhcMetric(metric)) {
    const survey = metric === "unabsorbed_units" ? "Market Absorption Survey"
      : isRentalMetric(metric) ? "Rental Market Survey" : "Starts and Completions Survey";
    const scope = map.metadata.geography_type === "census_tract" ? ` · ${data_quality.label}` : "";
    return [`CMHC · ${survey}${scope}`,
      ...(map.metadata.geography_type === "census_tract" ? [data_quality.description] : []),
      ...(map.features.some(({ properties }) => inventoryNote(properties.cmhc_metrics, metric))
        ? ["CMHC tract sums and municipal totals differ in some areas. See the area profile for details."] : [])];
  }
  return [`Statistics Canada · 2021 Census Profile   /   ${data_quality.label}`];
}

function panel(map: MapData, kind: string) {
  const { geography_type, metric } = map.metadata;
  const level = geography_type === "municipality" ? "Municipalities" : "Census tracts";
  return sheet(getMetricLabel(metric), `Greater Toronto Area   /   ${level}   /   ${mapPeriod(map)}`, kind);
}

type Position = [number, number];

// A single image can show observations from several geographic levels.
// Label each value so a zone or allocated count cannot pass for a tract figure.
function tractSource(method?: string | null, earlierBoundary = false) {
  switch (method) {
    case "official": return earlierBoundary ? "2016 tract" : "Tract";
    case "survey_zone": return "Survey zone";
    case "inherited_municipality": return "Municipality";
    case "estimated": return "Municipal est.";
    case "estimated_parent": return "Split tract est.";
    default: return "";
  }
}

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
    const { metric } = map.metadata;
    const tags = areas.map(({ type, cmhc_metrics: row }, index) => {
      if (type !== "census_tract" || !row || !isCmhcTrend(metric) || cells[index].value === null) return "";
      const method = isSurveyMeasure(metric) ? rentSource(row, metric) : cmhcMethod(row, metric);
      return tractSource(method, isConstruction(metric) && row.construction_boundary_match === false);
    });
    const labelled = tags.some(Boolean);
    label(pen, "Outlined areas", 796, 446, 19, 194, ink, 680);
    if (labelled) {
      label(pen, "Source", 1075, 446, 15, 85, muted, 650, "right");
      label(pen, "Value", 1156, 446, 15, 72, muted, 650, "right");
    }
    areas.forEach((area, i) => {
      const y = 475 + 27*i;
      label(pen, area.name, 796, y, labelled ? 14 : 16, labelled ? 188 : 242);
      if (tags[i]) label(pen, tags[i], 1075, y, 14, 82, muted, 500, "right");
      label(pen, cells[i].display + (cells[i].caution ? "*" : ""), 1156, y, 16, labelled ? 72 : 104, teal, 700, "right");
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
    const middle = (hi + lo) / 2;
    const ticks = [...new Set([lo, unit === "percent" ? middle : Math.round(middle), hi])]
      .filter(tick => tick >= lo && tick <= hi);
    for (const tick of ticks) {
      label(pen, valueLabel(tick, unit), 163, y(tick) + 6, 17, 127, muted, 500, "right");
      line(pen, 184, y(tick), 1109, y(tick));
    }
    const index = rows.indexOf(selected);
    pen.setLineDash([4, 5]);
    line(pen, x(index), 189, x(index), 466, muted, 1.5);
    pen.setLineDash([]);
    const count = Math.min(view.frequency === "annual" ? 10 : 8, rows.length);
    for (let i = 0; i < count; i++) {
      const j = Math.round(i * (rows.length - 1) / Math.max(1, count - 1));
      label(pen, periodLabel(rows[j].period), x(j), 490, 17, 106, muted, 500, "center");
    }
  } else {
    label(pen, data.some(area => area.localOnly) ? "No direct tract observations for this range" : "No published values in this period",
      600, 335, 26, 1000, muted, 650, "center");
  }
  const matched = selected.points.some(point => point?.sameSample);
  if (matched) {
    // Use the same two changes as the dashboard. A grade belongs only to
    // its own estimate, and a non-significant change is never a zero.
    for (const left of data.length > 1 ? [44, 624] : [44]) {
      label(pen, `Oct ${selected.period}`, left, 530, 17, 172, ink, 650);
      label(pen, "Rent", left + 297, 530, 16, 90, muted, 650, "right");
      label(pen, "Raw YoY", left + 392, 530, 16, 90, muted, 650, "right");
      label(pen, "Same buildings", left + 530, 530, 16, 133, muted, 650, "right");
    }
  } else {
    label(pen, `Values for ${periodLabel(selected.period)}`, 44, 532, 18, 920, ink, 650);
  }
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
    const value = selected.values[i];
    const point = selected.points[i];
    const amount = value === null ? "—" : valueLabel(value, unit);
    if (matched) {
      const grade = point?.grade;
      const same = point?.sameSample;
      const change = same?.change != null ? changeLabel(same.change, unit) + (same.grade ? ` (${same.grade})` : "")
        : same?.status === "not_significant" ? "Not significant" : same?.status === "suppressed" ? "Withheld" : "—";
      label(pen, area.name, left + 48, top + 6, 16, 142);
      label(pen, amount + (grade && value !== null ? ` (${grade})` : ""), left + 297, top + 6, 16, 100, ink, 700, "right");
      label(pen, point?.yoy == null ? "—" : changeLabel(point.yoy, unit), left + 392, top + 6, 16, 87, ink, 500, "right");
      label(pen, change, left + 530, top + 6, 16, 129, ink, 500, "right");
    } else {
      const tag = value === null ? "" : tractSource(point?.cmhcMethod, point?.earlierBoundary);
      const grade = point?.grade ?? (point?.caution ? "D" : undefined);
      label(pen, area.name, left + 48, top + 6, 17, tag ? 238 : 325);
      if (tag) label(pen, tag, left + 404, top + 6, 15, 108, muted, 500, "right");
      label(pen, amount + (grade && value !== null ? ` (${grade})` : ""), left + 525, top + 6, 18, tag ? 110 : 135, ink, 700, "right");
    }
  });
  const p = selected.points.find(point => point?.sourceUrl);
  const pages = new Set(selected.points.flatMap(point => point?.page ? [point.page] : []));
  const methods = new Set(selected.points.flatMap(point => point?.source.split(" · ")[1] ?? []));
  const notes = source === "cmhc"
    ? [`CMHC · ${view.metric === "unabsorbed_units" ? "Market Absorption Survey (December)"
        : view.metric === "units_under_construction" ? "Starts and Completions Survey (December)"
        : isRentalMetric(view.metric) ? "Rental Market Survey (October)" : "Starts and Completions Survey (calendar year)"}.`,
       ...(matched ? ["Raw YoY compares all surveyed rents. Same buildings compares properties in both surveys. CMHC grades range from A to D."] :
       methods.size ? [`Selected period · ${[...methods].join(", ")}`] : [])]
    : [`Toronto Regional Real Estate Board · ${source === "lease" ? "Rental Market Report" : "Market Watch"} · Reporting areas may differ from census boundaries.`,
       ...(p ? [`${p.sourceUrl}   /   p. ${[...pages].join(", ")}`] : [])];
  const inventoryYears = new Map(selected.points.flatMap(point =>
    point?.inventoryWarnings?.map(({ year, message }) => [message, year] as const) ?? []));
  const warnings = [...new Set(periodWarnings(selected.points).map(message => {
    const year = inventoryYears.get(message);
    return year === undefined ? `${periodLabel(selected.period)} · ${message}`
      : `December ${year} · CMHC tract sums differ from published totals in some areas.`;
  }))];
  credits(pen, [...notes, "Gaps indicate missing values. See the trend CSV for sources, methods and warnings for all periods.", ...warnings]);
  return pen.canvas;
}

export function png(canvas: HTMLCanvasElement) {
  return new Promise<Blob>((resolve, reject) =>
    canvas.toBlob(blob => blob ? resolve(blob) : reject(new Error("Could not encode PNG")), "image/png"));
}
