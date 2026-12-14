import { readArchivedResale } from "@/lib/server/trreb-archive";
import { readQuarterlyLeases } from "@/lib/server/trreb-supplement";
import { trendPeriods } from "@/lib/trend-model";
import { TRREB_MODE } from "@/lib/trreb-mode";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
const headers = { "Cache-Control": "no-store" };

function observation(geoid: string, period: string) {
  if (period.includes("-Q")) {
    const row = readQuarterlyLeases(geoid, period);
    if (!row) return []; // The report omitted this area. This is not zero leases.
    const rent = (bedroom: string) => {
      const cell = row.bedrooms.find(b => b.bedroom === bedroom);
      return cell?.quality === "reported" ? cell.average_rent : null;
    };
    return [{
      period, source_area: row.source_area, source_url: row.source_url, source_page: row.source_page,
      leased: row.total_leased, rent_bachelor: rent("bachelor"), rent_one: rent("one"),
      rent_two: rent("two"), rent_three: rent("three"),
      warning: row.warnings.length ? "TRREB’s published Halton totals differ from the sum of municipal rows. Municipal figures are shown as published." : undefined
    }];
  }
  const [year, month] = period.split("-");
  const row = readArchivedResale(geoid, Number(year), month ? Number(month) : undefined);
  if (!row) throw new Error("Missing resale observation");
  return [{
    period, source_area: row.source_area, source_url: row.source_url, source_page: row.source_page,
    sales: row.sales, median_price: row.median_price, property_days: row.property_days,
    warning: row.warnings.length ? "TRREB’s regional totals differ from municipal rows in this report. Municipal figures are shown as published." : undefined
  }];
}

export async function GET(request: Request) {
  if (TRREB_MODE !== "archive" || process.env.TRREB_ARCHIVE_DISABLED === "1") {
    return Response.json({ detail: "Not found" }, { status: 404, headers });
  }
  const params = new URL(request.url).searchParams;
  const ids = (params.get("ids") ?? "").split(",");
  const frequency = params.get("frequency");
  if (params.getAll("frequency").length !== 1 || params.getAll("ids").length !== 1 ||
      (frequency !== "monthly" && frequency !== "annual" && frequency !== "quarterly") ||
      ids.length > 6 || new Set(ids).size !== ids.length || ids.some(id => !/^\d{7}$/.test(id))) {
    return Response.json({ detail: "Choose 1–6 unique municipalities and a valid frequency." }, { status: 422, headers });
  }
  try {
    if (ids.some(id => !readArchivedResale(id, 2025))) {
      return Response.json({ detail: "No municipal TRREB reporting area" }, { status: 404, headers });
    }
    const periods = trendPeriods(frequency === "quarterly" ? "lease" : "resale", frequency);
    const items = ids.map(geoid => ({
      geoid, observations: periods.map(period => observation(geoid, period)).flat()
    }));
    return Response.json({ periods, items }, { headers });
  } catch {
    return Response.json({ detail: "TRREB archive is temporarily unavailable." }, { status: 503, headers });
  }
}
