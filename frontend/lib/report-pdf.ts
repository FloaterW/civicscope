import { PDFDocument, StandardFonts, rgb, type PDFFont, type PDFPage } from "pdf-lib";
import { getMetricLabel } from "@/lib/api";
import { siteUrl } from "@/lib/site";
import { dataCopyDate, usingDataCopy } from "@/lib/data-copy";
import { mapArtwork, png, trendArtwork } from "@/lib/report-graphics";
import { reportData, type ReportOptions } from "@/lib/report-data";
import { mapPeriod, metricCell, type ReportContext } from "@/lib/reporting";
import { transitAgencyNames, transitCoverageLabel, transitCoverageNote } from "@/lib/transit";
import attribution from "@/data/transit-attribution.json";

const ink = rgb(.09, .16, .23), teal = rgb(.03, .38, .36), muted = rgb(.27, .34, .41);
const line = rgb(.82, .86, .89), pale = rgb(.90, .96, .95);
const width = 792, height = 612, margin = 32, right = width - margin, span = right - margin;

function pageTools(page: PDFPage, regular: PDFFont, bold: PDFFont) {
  function text(value: string, x: number, top: number, size = 10, color = ink, strong = false, alignRight = false, max = span) {
    const font = strong ? bold : regular;
    // Built-in PDF fonts use WinAnsi. Use ordinary spaces for Intl digit groups.
    const str = value.replace(/[\u202f\u00a0]/g, " ").replaceAll("−", "-");
    const factor = Math.min(1, max / (font.widthOfTextAtSize(str, size) || 1));
    const dx = alignRight ? font.widthOfTextAtSize(str, size * factor) : 0;
    page.drawText(str, { x: x - dx, y: height - top, size: size * factor, font, color });
  }
  function rect(x: number, top: number, w: number, h: number, color = line) {
    page.drawRectangle({ x, y: height - top - h, width: w, height: h, color });
  }
  function wrap(str: string, max: number, size: number) {
    const lines: string[] = [];
    let current = "";
    for (const word of str.split(/\s+/)) {
      const next = current.length ? current + " " + word : word;
      if (current && regular.widthOfTextAtSize(next, size) > max) {
        lines.push(current);
        current = word;
      } else current = next;
    }
    return [...lines, current];
  }
  function paragraph(str: string, x: number, top: number, max: number, size = 9, leading = 12) {
    for (const value of wrap(str, max, size)) {
      text(value, x, top, size, muted);
      top += leading;
    }
    return top;
  }
  return { text, rect, wrap, paragraph };
}

export async function createReport(context: ReportContext, options: ReportOptions, signal: AbortSignal) {
  const { map, areas } = context;
  const { groups, series, view, notices, archive } = await reportData(context, options, signal);
  signal.throwIfAborted();
  const profile = areas.length === 1;
  const tract = map.metadata.geography_type === "census_tract";
  const snapshot = map.metadata.transit_snapshot;
  const title = profile ? areas[0].name : `${tract ? "Census tract" : "Municipal"} comparison`;
  const date = new Intl.DateTimeFormat("en-CA", { year: "numeric", month: "long", day: "numeric", timeZone: "America/Toronto" }).format(new Date());
  const doc = await PDFDocument.create();
  doc.setTitle(`CivicScope | ${title}`);
  doc.setAuthor("CivicScope");
  doc.setLanguage("en-CA");
  const regular = await doc.embedFont(StandardFonts.Helvetica);
  const bold = await doc.embedFont(StandardFonts.HelveticaBold);
  const page = doc.addPage([width, height]);
  const { text, rect, wrap, paragraph } = pageTools(page, regular, bold);
  rect(0, 0, width, 6, teal);
  text("CivicScope", margin, 35, 16, teal, true);
  const edition = usingDataCopy() ? `     /     DATA COPY ${dataCopyDate.toUpperCase()}` : "";
  text(`${profile ? "AREA PROFILE" : "AREA COMPARISON"}     /     ${date.toUpperCase()}${edition}`, right, 35, 9, muted, true, true);
  text(title, margin, 65, 24, ink, true);
  text("Greater Toronto Area   /   Housing and affordability   /   Canadian dollars", margin, 83, 10, muted);
  const tableRight = profile ? 412 : right;
  const col = (tableRight - margin - 149) / areas.length;
  text("INDICATOR", margin, 108, 8, muted, true);
  areas.forEach((area, i) => {
    const edge = margin + 149 + (i + 1) * col - 5;
    text(tract ? area.county ?? "Census tract" : area.name, edge, 103, 10, ink, true, true, col-5);
    text(area.geoid, edge, 114, 8.5, muted, false, true, col-5);
  });
  let y = 120;
  const rowCount = groups.reduce((total, group) => total + group.rows.length, 0);
  const rowHeight = Math.min(archive ? 14.7 : 16.6, Math.max(12.5,
    (405 - 20 * groups.length) / Math.max(1, rowCount)));
  for (const group of groups) {
    rect(margin, y, tableRight-margin, 18, pale);
    text(group.title, margin+5, y+12, 9.5, teal, true, false, tableRight-margin-10);
    y += 18;
    for (const row of group.rows) {
      if (row.active) rect(margin, y+2, 2.5, rowHeight-4, teal);
      text(row.name, margin+6, y + rowHeight*.72, 9.5, row.active ? teal : ink, row.active, false, 142);
      row.values.forEach((value, i) => text(value, margin+149+(i+1)*col-5,
        y+rowHeight*.72, 10, row.active ? teal : ink, row.active, true, col-7));
      y += rowHeight;
      rect(margin, y, tableRight-margin, .4);
    }
    y += 2;
  }
  if (profile) {
    const x = 442, w = right-x;
    const metric = map.metadata.metric;
    const cell = metricCell(areas[0], map, metric);
    rect(x, 120, w, 94, ink);
    text(getMetricLabel(metric), x+16, 143, 12, rgb(1,1,1), true);
    text(cell.display, x+16, 175, 26, rgb(1,1,1), true);
    text(`${mapPeriod(map)}   /   ${cell.status}${cell.caution ? " · use with caution" : ""}`, x+16, 198, 10, rgb(.8,.94,.93), false, false, w-30);
    text("Reading the figures", x, 242, 13, teal, true);
    let top = 263;
    const notes = [
      "Rent burden measures the share of tenant households spending at least 30% of income on shelter. Median rent is the monthly Census shelter cost for rented dwellings.",
      "The affordability index compares median rent with median household income. A score of 100 corresponds to 30% of income. Higher scores indicate greater affordability.",
      "CMHC measures purpose-built rental housing in October. The survey includes existing tenants, so its rents can differ from prices on new leases.",
      tract ? map.metadata.local_only ? "Selected geography only. Blank CMHC values indicate gaps in direct coverage." :
        "A census tract is a statistical area. Some figures apply to a larger area. Check the flags beside each figure." :
        archive ? "TRREB figures describe transactions in its reporting area. Property days on market includes eligible relistings. Annual figures come from the year-end report." :
        "Housing starts and completions are annual flows. Under-construction and unabsorbed units are December snapshots."
    ];
    if (tract && !map.metadata.local_only && areas[0].cmhc_metrics?.survey_zone) notes.push("CMHC survey zone · " + areas[0].cmhc_metrics.survey_zone);
    for (const note of notes) top = paragraph(note, x, top, w, 10, 13) + 9;
    y = Math.max(y, top - 8);
  }
  y += 13;
  const notes = [
    "A dash means unavailable or suppressed.  calc. = calculated   /   est. = estimated   /   ! = growth from fewer than 100 residents.",
    ...(groups.some(group => group.rows.some(row => row.values.some(value => value.endsWith("*"))))
      ? ["* CMHC grade D. Use the marked survey estimates with caution."] : []),
    ...(tract ? [
      ...(!map.metadata.local_only ? ["zone = CMHC survey zone   /   parent = parent municipality   /   split = estimated from a parent tract. Other estimated counts use renter-household shares."] : []),
      `${transitCoverageLabel(snapshot)} · ${transitAgencyNames(snapshot?.included_agencies)}. Unique routes with a passenger stop within 800 m. ${transitCoverageNote(snapshot)}`,
      attribution.metrolinx,
      attribution.oakville,
      attribution.yrt,
      attribution.milton
    ] : archive ? [
      "Toronto Regional Real Estate Board (TRREB) reporting areas may differ from Census boundaries. Lease rents cover MLS apartment transactions."
    ] : []),
    ...notices
  ];
  // Reserve space under each graphic for longer attributions and notices.
  // Keep a complete notice together and never trim it to meet a page budget.
  const overflow: string[][] = [];
  for (const note of notes) {
    const lines = wrap(note, span, 8.7);
    if (overflow.length || y + (lines.length - 1) * 11 > 570) {
      overflow.push(lines);
      continue;
    }
    for (const value of lines) {
      text(value, margin, y, 8.7, muted);
      y += 11;
    }
  }
  for (const makeGraphic of [() => mapArtwork(context), () => trendArtwork(view, series)]) {
    signal.throwIfAborted();
    const sheet = doc.addPage([width, height]);
    const image = await doc.embedPng(await (await png(makeGraphic())).arrayBuffer());
    sheet.drawImage(image, { x: 0, y: height - width * 760 / 1200, width, height: width * 760 / 1200 });
    if (overflow.length) {
      const extra = pageTools(sheet, regular, bold);
      let top = 518;
      while (overflow.length && top + (overflow[0].length - 1) * 11 <= 570) {
        for (const value of overflow.shift()!) {
          extra.text(value, margin, top, 8.7, muted);
          top += 11;
        }
      }
    }
  }
  if (overflow.length) {
    let top = 580;
    let next = text;
    for (const value of overflow.flat()) {
      if (top > 570) {
        const continuation = pageTools(doc.addPage([width, height]), regular, bold);
        continuation.rect(0, 0, width, 6, teal);
        continuation.text("Sources and notes", margin, 46, 18, teal, true);
        next = continuation.text;
        top = 76;
      }
      next(value, margin, top, 8.7, muted);
      top += 11;
    }
  }
  for (const [i, sheet] of doc.getPages().entries()) {
    const footer = pageTools(sheet, regular, bold);
    footer.rect(margin, 580, span, .7);
    footer.text(`CivicScope    /    ${new URL(siteUrl).host}/methodology`, margin, 597, 9, teal, true, false, 305);
    footer.text(`${title}      /      ${i+1} of ${doc.getPageCount()}`, right, 597, 9, muted, false, true, 410);
  }
  const content = await doc.save();
  return new Blob([new Uint8Array(content)], { type: "application/pdf" });
}
