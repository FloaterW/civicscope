import type {
  CmhcCountSource,
  CmhcMetricValues,
  CmhcRmsSource,
  GeographyLevel,
  MetricFieldStatus,
  MetricValues,
  TransitSnapshot
} from "@/types";
import {
  transitAgencyNames,
  transitMetricStatus,
  transitServicePeriod,
  transitSnapshotDate
} from "@/lib/transit";

import { gradeText, inventoryNote, rentSource, type RENTAL_FIELDS } from "@/lib/observation-scope";
import attribution from "@/data/transit-attribution.json";

export const CSV_HEADERS = ["Metric", "Value", "Period", "Source", "Method", "Status"];

type Row = [string, string, string, string, string, string];

function valueText(value: number | null | undefined): string {
  return value == null ? "" : String(value);
}

function censusStatus(status: MetricFieldStatus | undefined): string {
  return status ?? "unavailable";
}

function censusMethod(key: string, status: MetricFieldStatus | undefined): string {
  if (status === "unavailable") return "Suppressed or unavailable";
  if (status === "estimated" && key === "rent_burden_pct") {
    return "Estimated from median rent and household income";
  }
  if (status === "low_confidence") {
    return "Derived from a small 2016 population base; use with caution";
  }
  if (key === "population_growth_pct") {
    return "Derived from published 2016 and 2021 population counts";
  }
  if (key === "affordability_index") {
    return "Derived from median rent and household income";
  }
  return "Published value";
}

function rmsSourceLabel(source: CmhcRmsSource | null | undefined, zone?: string | null): string {
  if (source === null) return "CMHC Rental Market Survey";
  if (source === "official") return "CMHC Rental Market Survey — census tract";
  if (source === "survey_zone") {
    return `CMHC Rental Market Survey — survey zone${zone ? ` (${zone})` : ""}`;
  }
  if (source === "inherited_municipality") {
    return "CMHC Rental Market Survey — parent municipality";
  }
  return "CMHC Rental Market Survey — municipality";
}

function rmsMethod(source: CmhcRmsSource | null | undefined): string {
  if (source === null) return "Suppressed or unavailable";
  if (source === "official") return "Published tract value";
  if (source === "survey_zone") return "Published at survey-zone granularity";
  if (source === "inherited_municipality") return "Inherited from parent municipality";
  return "Published or aggregated at municipality granularity";
}

function countProvenance(
  source: CmhcCountSource | null | undefined,
  geographyLevel: GeographyLevel,
  metric: keyof CmhcMetricValues
): [string, string, string] {
  const survey = metric === "unabsorbed_units"
    ? "CMHC Market Absorption Survey"
    : "CMHC Starts & Completions Survey";
  if (geographyLevel === "municipality") {
    return [`${survey} — municipality`, "Published value", "official"];
  }
  if (source === "official") {
    return [`${survey} — census tract`, "Published tract value", "official"];
  }
  if (source === "estimated_parent") {
    return [
      `${survey} — parent census tract`,
      "Allocated from a published parent tract after a boundary split",
      "estimated_parent"
    ];
  }
  return [
    `${survey} — parent municipality`,
    "Allocated by renter-household share",
    "estimated"
  ];
}

export function buildGeographyExportRows(
  geographyLevel: GeographyLevel,
  metrics: MetricValues,
  cmhcMetrics?: CmhcMetricValues | null,
  cmhcYear?: number | null,
  transitSnapshot?: TransitSnapshot
): string[][] {
  const rows: Row[] = [];
  const quality = metrics.data_quality;
  const add = (
    label: string,
    value: number | null | undefined,
    period: string,
    source: string,
    method: string,
    status: string,
    whenMissing = "Suppressed or unavailable"
  ) => rows.push([
    label, valueText(value), period, source,
    value == null ? whenMissing : method,
    value == null ? "unavailable" : status
  ]);

  const censusFields: Array<[string, keyof MetricValues]> = [
    ["Median household income", "median_income"],
    ["Median rent", "median_rent"],
    ["Rent burden", "rent_burden_pct"],
    ["Population growth", "population_growth_pct"],
    ["Population", "population"],
    ["Affordability index", "affordability_index"]
  ];
  for (const [label, key] of censusFields) {
    const status = metrics[key] == null ? "unavailable" : quality?.[key as keyof typeof quality];
    add(
      label,
      metrics[key] as number | null,
      "2021 Census",
      "Statistics Canada Census Profile",
      censusMethod(key, status),
      censusStatus(status)
    );
  }

  if (geographyLevel === "municipality" && metrics.population_estimate_year != null) {
    const period = metrics.population_estimate_year;
    add("Population estimate", metrics.population_estimate, `July 1, ${period}`,
      "Statistics Canada Table 17-10-0155-01", "Population estimate on 2021 boundaries" +
        (period === 2025 ? " · preliminary" : ""), "official");
  }
  if (cmhcMetrics) {
    const firstCmhc = rows.length;
    const year = cmhcMetrics.construction_year ?? cmhcYear ?? cmhcMetrics.year;
    const rentalYear = cmhcMetrics.rental_year ?? year;
    const rmsFields: Array<[string, typeof RENTAL_FIELDS[number]]> = [
      ["Vacancy rate", "vacancy_rate"],
      ["Availability rate", "availability_rate"],
      ["Average rent", "average_rent_total"],
      ["Turnover rate", "turnover_rate"],
      ["Bachelor rent", "average_rent_bachelor"],
      ["1-bedroom rent", "average_rent_1br"],
      ["2-bedroom rent", "average_rent_2br"],
      ["3-bedroom+ rent", "average_rent_3br_plus"]
    ];
    for (const [label, key] of rmsFields) {
      const source = cmhcMetrics[key] == null ? null : rentSource(cmhcMetrics, key);
      const grade = gradeText(cmhcMetrics, key);
      add(
        label,
        cmhcMetrics[key],
        `October ${rentalYear} survey`,
        rmsSourceLabel(source, cmhcMetrics.survey_zone),
        [rmsMethod(source), grade, cmhcMetrics.rms_suppressed?.includes(key) ? "Local figure withheld" : ""].filter(Boolean).join(" · "),
        source === "inherited_municipality" ? "inherited" : "official",
        cmhcMetrics.rms_suppressed?.includes(key) ? "Withheld by CMHC" : undefined
      );
    }

    const tract = geographyLevel === "census_tract";
    const change = cmhcMetrics.same_sample_rent_change_status;
    if (!tract && change) {
      const value = change === "published" ? cmhcMetrics.same_sample_rent_change_pct : null;
      const method = change === "not_significant" ? "Not statistically significant" :
        change === "suppressed" ? "Withheld by CMHC" : gradeText(cmhcMetrics, "same_sample_rent_change_pct");
      rows.push(["Same-building rent change (%)", valueText(value), `October ${rentalYear - 1} to October ${rentalYear}`,
        rmsSourceLabel("municipality"), ["Buildings surveyed both years", method].filter(Boolean).join(" · "), change]);
    }
    const direct = cmhcMetrics.rental_universe_source === "official";
    // Older API deployments allocated all tract stock. Never promote such a
    // count to official based on the observation year or the rent's source.
    const allocated = tract && !direct;
    const unpublished = cmhcMetrics.rental_universe == null;
    add(
      "Rental universe",
      cmhcMetrics.rental_universe,
      `October ${rentalYear} survey`,
      tract && (direct || unpublished) ? "CMHC Rental Market Survey — census tract"
        : rmsSourceLabel(allocated ? "inherited_municipality" : "municipality"),
      unpublished ? "Suppressed or unavailable" : allocated
        ? "Allocated from the parent municipality by renter-household share"
        : tract ? "Published tract value" : "Published municipal value",
      allocated ? "estimated" : "official"
    );

    const supplyFields: Array<[
      string,
      keyof CmhcMetricValues,
      "annual" | "december",
      CmhcCountSource | null | undefined
    ]> = [
      ["Housing starts", "housing_starts_total", "annual", cmhcMetrics.starts_source],
      ["Housing completions", "housing_completions", "annual", cmhcMetrics.completions_source],
      ["Starts, single-detached", "housing_starts_single", "annual", cmhcMetrics.housing_starts_single_source],
      ["Starts, semi-detached", "housing_starts_semi", "annual", cmhcMetrics.housing_starts_semi_source],
      ["Starts, row", "housing_starts_row", "annual", cmhcMetrics.housing_starts_row_source],
      ["Starts, apartment and other", "housing_starts_apartment", "annual", cmhcMetrics.housing_starts_apartment_source],
      ["Units under construction", "units_under_construction", "december", cmhcMetrics.units_under_construction_source],
      ["Unabsorbed units", "unabsorbed_units", "december", cmhcMetrics.unabsorbed_units_source]
    ];
    for (const [label, key, periodType, countSource] of supplyFields) {
      if (cmhcMetrics.construction_year === null) continue;
      const provenance = countProvenance(countSource, geographyLevel, key);
      if (cmhcMetrics[key] == null) {
        provenance[0] = provenance[0].split(" — ")[0];
      } else if (countSource === "official" && cmhcMetrics.construction_boundary_match === false) {
        provenance[1] += " · 2016 tract boundaries";
      }
      add(
        label,
        cmhcMetrics[key] as number | null,
        periodType === "annual" ? `Calendar year ${year}` : `December ${year}`,
        provenance[0],
        [provenance[1], key === "units_under_construction" || key === "unabsorbed_units"
          ? inventoryNote(cmhcMetrics, key) : ""].filter(Boolean).join(" · "),
        provenance[2]
      );
    }

    // The comparison file contains just the active metric, so each extracted
    // method needs to explain empty values even without the footer row.
    if (cmhcMetrics.local_only) {
      for (const row of rows.slice(firstCmhc)) {
        const method = row[4] === "Suppressed or unavailable" ? "No direct tract value" : row[4];
        row[4] = `${method} · Selected geography only`;
      }
      rows.push(["Geography filter", "Selected geography only", "", "CMHC",
        "Wider-area figures and allocated estimates are hidden", "filtered"]);
    }
  }

  // Transit measures are only calculated for tracts. Do not append unrelated
  // route information or imply a municipal score was suppressed.
  if (geographyLevel !== "census_tract") return [CSV_HEADERS, ...rows];
  const transitPeriod = transitServicePeriod(transitSnapshot) ?? "Current packaged GTFS snapshot";
  add(
    "Transit access score",
    metrics.transit_score,
    transitPeriod,
    "Agency-published GTFS schedules",
    "Unique routes within 800m, normalized across GTA tracts",
    transitMetricStatus(metrics.data_quality?.transit_score, transitSnapshot)
  );
  add(
    "Transit routes nearby",
    metrics.transit_route_count,
    transitPeriod,
    "Agency-published GTFS schedules",
    "Unique scheduled routes with a stop within 800m",
    transitMetricStatus(metrics.data_quality?.transit_route_count, transitSnapshot)
  );

  rows.push([
    "Transit snapshot coverage",
    transitSnapshot?.coverage_status ?? "unknown",
    transitSnapshotDate(transitSnapshot),
    `Included agencies: ${transitAgencyNames(transitSnapshot?.included_agencies)}`,
    `Missing agencies: ${transitAgencyNames(transitSnapshot?.missing_agencies)}`,
    transitSnapshot?.coverage_status ?? "unknown"
  ]);

  if (transitSnapshot?.included_agencies.some(a => a.name === "GO Transit" || a.name === "UP Express")) {
    rows.push(["Transit attribution", "", transitPeriod, "Metrolinx", attribution.metrolinx, ""]);
  }
  if (transitSnapshot?.included_agencies.some(a => a.id === "oakville")) {
    rows.push(["Transit attribution", "", transitPeriod, "Oakville Transit", attribution.oakville, attribution.oakvilleLicense]);
  }
  if (transitSnapshot?.included_agencies.some(a => a.id === "yrt")) {
    rows.push(["Transit attribution", "", transitPeriod, "York Region Transit", attribution.yrt, attribution.yrtLicense]);
  }
  if (transitSnapshot?.included_agencies.some(a => a.id === "milton")) {
    rows.push(["Transit attribution", "", transitPeriod, "Milton Transit", attribution.milton, attribution.miltonLicense]);
  }
  return [CSV_HEADERS, ...rows];
}

export function rowsToCsv(rows: string[][]): string {
  return rows
    .map((row) =>
      row
        .map((cell) => {
          const text = String(cell);
          // A strict negative decimal is data, not a formula. Keep other
          // formula-leading strings escaped, including expressions like -1+2.
          const negativeNumber = /^-\d+(?:\.\d+)?$/.test(text);
          const spreadsheetSafe = !negativeNumber && /^[\t\r ]*[=+\-@]/.test(text) ? `'${text}` : text;
          return `"${spreadsheetSafe.replace(/"/g, '""')}"`;
        })
        .join(",")
    )
    .join("\n");
}
