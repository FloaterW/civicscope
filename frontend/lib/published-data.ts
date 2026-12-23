import manifest from "@/data/published.json";
import { applyMetricToMapData, isCmhcMetric } from "@/lib/api";
import { INVENTORY, isRentalMetric, START_TYPES, SURVEY_FIELDS } from "@/lib/observation-scope";
import type { CmhcMetricValues, MapData, MetricKey, Summary } from "@/types";

type FileKey = keyof typeof manifest.files;
type Layer = {
  base: MapData;
  years: Record<number, {
    metadata: MapData["metadata"];
    summary: Summary;
    rows: Record<string, CmhcMetricValues>;
  }>;
  defaults: string[];
};

async function download(name: FileKey): Promise<unknown> {
  const { sha256, bytes } = manifest.files[name];
  const response = await fetch(`/published/${name}.json.gz?v=${sha256}`, {
    credentials: "omit", referrerPolicy: "no-referrer", redirect: "error",
    signal: AbortSignal.timeout(30_000)
  });
  if (!response.ok) throw new Error("Missing data copy");
  // A host may serve gzip as a file or as a Content-Encoding that fetch
  // already decoded. Verify the uncompressed bytes in both cases.
  const buffer = await response.arrayBuffer();
  const prefix = new Uint8Array(buffer, 0, 2);
  const raw = prefix[0] === 31 && prefix[1] === 139
    ? await new Response(new Blob([buffer]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer()
    : buffer;
  if (raw.byteLength !== bytes) throw new Error("Incomplete data copy");
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", raw));
  if (Array.from(digest, part => part.toString(16).padStart(2, "0")).join("") !== sha256) {
    throw new Error("Data copy does not match this release");
  }
  return JSON.parse(new TextDecoder().decode(raw));
}

// Map, summary and comparison often start together. A cancelled caller must
// not cancel another reader. Failed downloads may be retried immediately.
const cache = new Map<FileKey, Promise<unknown>>();
function load(name: FileKey, signal: AbortSignal) {
  signal.throwIfAborted();
  let pending = cache.get(name);
  if (!pending) {
    pending = download(name).catch(error => {
      cache.delete(name);
      throw error;
    });
    cache.set(name, pending);
  }
  return new Promise<unknown>((resolve, reject) => {
    const cancel = () => reject(signal.reason);
    signal.addEventListener("abort", cancel, { once: true });
    pending.then(resolve, reject).finally(() => signal.removeEventListener("abort", cancel));
  });
}

// Reuse the same annual records for profile cards, comparisons and trends.
// No arbitrary API path, user input or selected ID becomes a file name.
export async function readPublished(path: string, signal: AbortSignal) {
  signal.throwIfAborted();
  const { pathname, searchParams: params } = new URL(path, "https://civicscope.invalid");
  if (pathname === "/api/transit-routes") return load("transit", signal);
  if (pathname === "/api/data-status") {
    return { sources: manifest.sources.map(source => ({ ...source, check_status: "unknown", last_checked_at: null })) };
  }
  const level = params.get("type");
  if (level !== "municipality" && level !== "census_tract") throw new Error("Unknown area type");
  const { base, defaults, years } = await load(level, signal) as Layer;
  const { features, metadata } = base;
  const items = features.map(feature => feature.properties);
  const metric = params.get("metric") as MetricKey;
  const cmhc = pathname !== "/api/map-data" || isCmhcMetric(metric);
  const latest = params.get("latest_rentals") === "true" && (!cmhc || !params.has("year"));
  const defaultYear = pathname === "/api/map-data" && isRentalMetric(metric)
    ? metadata.rental_years?.at(-1) ?? metadata.cmhc_year : metadata.cmhc_year;
  const year = Number(cmhc && params.has("year") ? params.get("year") : defaultYear);
  const annual = years[year];
  if (!annual) throw new Error("Unknown data year");
  const ids = params.get("ids")?.split(",") ?? defaults;

  switch (pathname) {
    case "/api/map-data":
      if (!metadata.metric_catalog?.[metric]) throw new Error("Unknown map metric");
      return applyMetricToMapData({
        ...base,
        metadata: !cmhc && latest ? metadata : annual.metadata,
        features: features.map(({ properties, geometry, type }) => ({
          type, geometry, properties: {
            ...properties, cmhc_metrics: latest ? properties.cmhc_metrics : annual.rows[properties.geoid], cmhc_year: year
          }
        }))
      }, metric, false, metric === "population_estimate" && params.has("year")
        ? Number(params.get("year")) : undefined);
    case "/api/summary":
      if (params.has("ids")) throw new Error("Only regional summaries are published");
      return annual.summary;
    case "/api/geographies": {
      const term = params.get("search")?.trim().toLowerCase();
      return {
        year: metadata.year,
        items: items.filter(item => !term || [item.name, item.geoid, item.county].some(
          value => value?.toLowerCase().includes(term)
        )).sort((a, b) => a.name < b.name ? -1 : a.name > b.name ? 1 : 0).slice(0, 50)
          .map(({ id, geoid, name, type, county, state, bbox, geometry_source, metrics }) =>
            ({ id, geoid, name, type, county, state, bbox, geometry_source, metrics }))
      };
    }
    case "/api/compare":
      return {
        year: metadata.year,
        cmhc_year: year,
        items: ids.flatMap(geoid => {
          const item = items.find(area => area.geoid === geoid);
          if (!item) return [];
          const { name, type, county, metrics } = item;
          return [{ geoid, name, type, county, metrics, cmhc_metrics: latest ? item.cmhc_metrics : annual.rows[geoid] }];
        })
      };
    case "/api/history":
      return {
        years: metadata.rental_years,
        construction_years: metadata.available_years,
        items: ids.map(geoid => {
          const item = items.find(area => area.geoid === geoid);
          if (!item) throw new Error("Unknown historical area");
          const { name, type, county } = item;
          const observations = Object.values(years).map(({ rows }) => {
            const { year, housing_starts_total, housing_completions, vacancy_rate, average_rent_total,
              starts_source, completions_source, vacancy_rate_source, average_rent_total_source,
              survey_zone, rms_cautions, rms_grades, rms_suppressed, construction_boundary_match,
              same_sample_rent_change_status, same_sample_rent_change_pct } = rows[geoid];
            const extended = params.get("detail") === "extended";
            const row = rows[geoid];
            const extra = extended ? {
              inventory_discrepancies: row.inventory_discrepancies ?? [],
              ...Object.fromEntries([...SURVEY_FIELDS.slice(2), "rental_universe", ...START_TYPES, ...INVENTORY].flatMap(
                key => [key, `${key}_source`].map(field => [field, row[field as keyof CmhcMetricValues] ?? null])
              ))
            } : {};
            const inHistory = (field: string) => extended || field === "vacancy_rate" || field === "average_rent_total"
              || field === "same_sample_rent_change_pct";
            return { ...extra, year, housing_starts_total, housing_completions, vacancy_rate, average_rent_total,
              starts_source, completions_source, vacancy_rate_source, average_rent_total_source, survey_zone,
              construction_boundary_match, same_sample_rent_change_status, same_sample_rent_change_pct,
              rms_grades: Object.fromEntries(Object.entries(rms_grades ?? {}).filter(([key]) => inHistory(key))),
              rms_suppressed: rms_suppressed?.filter(inHistory), rms_cautions: rms_cautions?.filter(inHistory) };
          });
          return { geoid, name, type, county, observations };
        })
      };
    default:
      throw new Error("Unknown data request");
  }
}
