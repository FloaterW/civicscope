"""Fetch CMHC Rental Market Survey data from the HMIP portal.

The HMIP portal serves data via internal POST endpoints that return CSV.
No authentication required. The ExportTable endpoint requires POST with
specific parameters including Survey type, time period, and export type.

Municipal observations come directly from CMHC's census subdivision tables.
The separate survey-zone export is used only by the tract verifier.

Usage:
    python etl/load_cmhc.py --update-seed       # Fetch from HMIP and write seed file
    python etl/load_cmhc.py --from-seed          # Load packaged seed into database
    python etl/load_cmhc.py --verify-annual-starts  # Independent read-only check
    python etl/load_cmhc.py --print-url          # Print HMIP endpoint URLs
    python etl/load_cmhc.py --year 2023 --update-seed --output /tmp/cmhc-2023.json
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.services.cmhc_reliability import check_cautions
from etl.cmhc_geography import CMA_PREFIX, CSD_DIRECTORY, check_csd_directory

HMIP_EXPORT_URL = "https://www03.cmhc-schl.gc.ca/hmip-pimh/en/TableMapChart/ExportTable"

# Toronto CMA geography ID in HMIP
TORONTO_CMA_GEO_ID = 2270

# HMIP GeographyTypeIds
GEO_TYPE_CMA = 3
GEO_TYPE_CSD = 4  # Census subdivision (municipality-level Scss queries)
GEO_TYPE_ZONE = 5  # Survey zone breakdown (used by RMS)

TABLE_RMS_SUMMARY = "2.1.31.3"  # Zone
TABLE_RMS_CSD = "2.1.31.4"  # Census subdivision

# Scss (Starts & Completions Survey) tables, queried per CSD
TABLE_SCSS_STARTS = "1.1.1"  # Housing starts by dwelling type
TABLE_SCSS_STARTS_HISTORY = "1.2.1"  # Monthly or quarterly starts by dwelling type
TABLE_SCSS_COMPLETIONS = "1.2.2"  # Historical completions by dwelling type
TABLE_SCSS_UNDER_CONSTRUCTION = "1.2.3"  # Historical under-construction inventory
TABLE_SCSS_UNABSORBED = "1.2.4"  # Historical completed-and-unabsorbed inventory

# RMS survey month, the Rental Market Survey is conducted in October each year.
RMS_SURVEY_MONTH = 10

SEED_PATH = PROJECT_ROOT / "app" / "data" / "cmhc_seed.json"

REQUEST_DELAY = 0.3  # seconds between requests to be polite

ALL_GTA_GEOIDS = {uid: entry[1] for uid, entry in CSD_DIRECTORY.items()}
# CMHC's Market Absorption Survey covers CMAs with at least 100,000
# residents. The portal returns zero-filled timelines even for the two
# smaller standalone centres, which are outside that survey's scope.
NO_ABSORPTION_SURVEY = {
    uid for uid, (centre, _, _) in CSD_DIRECTORY.items() if centre not in CMA_PREFIX
}
DEFAULT_START_YEAR = 2018
DEFAULT_END_YEAR = 2025


@dataclass
class CmhcRow:
    geoid: str
    year: int
    vacancy_rate: float | None = None
    average_rent_total: float | None = None
    average_rent_bachelor: float | None = None
    average_rent_1br: float | None = None
    average_rent_2br: float | None = None
    average_rent_3br_plus: float | None = None
    turnover_rate: float | None = None
    availability_rate: float | None = None
    rental_universe: int | None = None
    housing_starts_total: int | None = None
    housing_starts_single: int | None = None
    housing_starts_semi: int | None = None
    housing_starts_row: int | None = None
    housing_starts_apartment: int | None = None
    housing_completions: int | None = None
    units_under_construction: int | None = None
    unabsorbed_units: int | None = None
    rms_surveyed: bool = False


@dataclass
class ZoneData:
    """CMHC's reported summary for a survey zone or census subdivision."""

    zone_name: str
    vacancy_rate: float | None = None
    availability_rate: float | None = None
    average_rent: float | None = None
    rental_universe: int | None = None
    cautions: tuple[str, ...] = ()

    def flagged_totals(self, *, zone: bool = False) -> dict:
        values = {"vacancy_rate": self.vacancy_rate, "average_rent_total": self.average_rent}
        if not zone:
            values["availability_rate"] = self.availability_rate
        return {key: value for key, value in values.items() if key in self.cautions}


# ---------------------------------------------------------------------------
# HMIP API
# ---------------------------------------------------------------------------


def _optional_int(value: str | None) -> int | None:
    raw = (value or "").strip()
    if raw in {"", "**", "N/A", "--", "..", "++"}:
        return None
    if not re.fullmatch(r"(?:\d+|\d{1,3}(?:,\d{3})+)", raw):
        raise ValueError(f"Invalid CMHC count {raw!r}")
    return int(raw.replace(",", ""))


def fetch_export_csv(params: dict[str, str]) -> str:
    """Retry transient transport failures, never read an empty failure as a gap."""
    request = Request(
        HMIP_EXPORT_URL, data=urlencode(params).encode(),
        headers={"User-Agent": "civicscope-etl/1.0"},
    )
    for attempt in range(3):
        try:
            with urlopen(request, timeout=60) as response:
                raw = response.read(2_000_001)
            if not raw or len(raw) > 2_000_000:
                raise ValueError("Empty or oversized HMIP response")
            return raw.decode("cp1252")
        except (URLError, TimeoutError, ConnectionError) as exc:
            if isinstance(exc, HTTPError) and exc.code not in {429, 500, 502, 503, 504}:
                raise
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
    raise AssertionError("unreachable")


def fetch_rms_summary_csv(
    year: int, *, cma: str = str(TORONTO_CMA_GEO_ID),
    by_csd: bool = False, bedroom: str = "Bedroom Type - Total",
) -> str:
    """Request the municipality or survey-zone table explicitly by its table ID."""
    params = {
        "TableId": TABLE_RMS_CSD if by_csd else TABLE_RMS_SUMMARY,
        "GeographyId": cma,
        "GeographyTypeId": str(GEO_TYPE_CMA),
        "BreakdownGeographyTypeId": str(GEO_TYPE_CSD if by_csd else GEO_TYPE_ZONE),
        "DisplayAs": "Table",
        "Ytd": "False",
        "DefaultDataField": "vacancy_rate_pct",
        "Survey": "Rms",
        "ForTimePeriod.Year": str(year),
        "ForTimePeriod.Month": str(RMS_SURVEY_MONTH),
        "ExportType": "csv",
    }
    if bedroom != TOTAL:
        params.update({
            "AppliedFilters[0].Key": "dwelling_type_desc_en",
            "AppliedFilters[0].Value": "Row / Apartment",
            "AppliedFilters[1].Key": "bedroom_count_type_desc_en",
            "AppliedFilters[1].Value": bedroom,
        })
    return fetch_export_csv(params)


# All non-CivicScope rows contribute to a centre's published totals. Verify
# these rows too, then omit them from the output. Unknown names need review.
OUTSIDE_GTA = {
    "2270": {"Bradford West Gwillimbury (T)", "New Tecumseth (T)", "Orangeville (T)"},
    "0610": {"Hamilton (C)", "Grimsby (T)"},
}
RMS_LABELS = {
    centre: {
        f"{name} ({suffix})": geoid
        for geoid, (code, name, suffix) in CSD_DIRECTORY.items()
        if centre == code and suffix
    }
    for centre in sorted({entry[0] for entry in CSD_DIRECTORY.values()})
}
RMS_GEOIDS = {uid for labels in RMS_LABELS.values() for uid in labels.values()}

BEDROOM_TYPES = {
    "Studio": "average_rent_bachelor",
    "1 Bedroom": "average_rent_1br",
    "2 Bedroom": "average_rent_2br",
    "3 Bedroom +": "average_rent_3br_plus",
}
TOTAL = "Bedroom Type - Total"
RMS_HEADER = [
    "", "Vacancy Rate (%)", "", "Availability Rate (%)", "", "Average Rent ($)", "",
    "Median Rent ($)", "", "% Change", "", "Units", "",
]


def _rms_value(value: str, *, rate: bool = False) -> float | int | None:
    if value == "**":
        return None
    if not re.fullmatch(r"\d+(?:\.\d+)?" if rate else r"(?:\d+|\d{1,3}(?:,\d{3})+)", value):
        raise ValueError(f"Unexpected CMHC RMS numeric field {value!r}")
    if not rate:
        return int(value.replace(",", ""))
    number = float(value)
    if number > 100:
        raise ValueError(f"Unexpected CMHC RMS percentage {value!r}")
    return number


def validate_rms_source(lines: list[str], year: int, context: str) -> None:
    """Verify the agency and declared metropolitan and subdivision definitions."""
    vintage = 2016 if year < 2021 else 2021
    if f'"CMA, CA and CSD definitions are based on {vintage} Census Geography Definitions"' not in lines:
        raise ValueError(f"Review municipality definitions for {context}")
    if lines.count("Source,CMHC Rental Market Survey") != 1:
        raise ValueError(f"Unexpected rental survey source for {context}")


def parse_survey_table(
    raw: str, centre: str, year: int, bedroom: str, *, by_zone: bool = False,
) -> dict[str, ZoneData]:
    """Check survey date, scope, columns, counts and suppression for each row."""
    title = "Rental Market Statistics Summary by " + ("Zone" if by_zone else "Census Subdivision")
    expected = f"October {year} Row / Apartment {bedroom}"
    context = f"CMHC {centre}, {year}, {bedroom}"
    lines = raw.splitlines()
    if len(lines) < 5 or not lines[0].endswith(title) or lines[1] != expected:
        raise ValueError(f"Unexpected survey table or period for {context}")
    validate_rms_source(lines, year, context)
    rows = csv.reader(lines[2:], strict=True)
    if next(rows) != RMS_HEADER:
        raise ValueError(f"Unexpected survey columns for {context}")
    values = {}
    for row in rows:
        if not row or row == ["Notes"]:
            break
        if len(row) != len(RMS_HEADER) or row[0] in values:
            raise ValueError(f"Duplicate or truncated subdivision row for {context}")
        for index in (1, 3, 5):
            grade = row[index + 1].strip()
            allowed = {""} if row[index] == "**" else {"a", "b", "c", "d"}
            if grade not in allowed:
                raise ValueError(f"Unexpected CMHC survey reliability grade for {context}")
        values[row[0]] = ZoneData(
            zone_name=row[0],
            vacancy_rate=_rms_value(row[1], rate=True),
            availability_rate=_rms_value(row[3], rate=True),
            average_rent=_rms_value(row[5]),
            rental_universe=_rms_value(row[11]),
            cautions=tuple(
                field for column, field in ((2, "vacancy_rate"), (4, "availability_rate"), (6, "average_rent_total"))
                if row[column].strip() == "d"
            ),
        )
    summary = values.pop("", None)
    if not summary or not values or any(v.rental_universe is None for v in values.values()):
        raise ValueError(f"Missing rental-unit totals for {context}")
    if sum(v.rental_universe for v in values.values()) != summary.rental_universe:
        raise ValueError(f"Rental-unit totals do not reconcile for {context}")
    return values


def parse_csd_summary(raw: str, centre: str, year: int, bedroom: str) -> dict[str, ZoneData]:
    """Check the complete CMHC subdivision table before keeping any one city."""
    values = parse_survey_table(raw, centre, year, bedroom)
    names = set(RMS_LABELS[centre]) | OUTSIDE_GTA.get(centre, set())
    # HMIP can omit a subdivision from a single bedroom table. The other
    # bedroom counts must then exhaust the subdivision's total exactly.
    if values.keys() - names or (bedroom == TOTAL and values.keys() != names):
        raise ValueError(f"Missing or changed subdivision names for CMHC {centre}, {year}, {bedroom}")
    return values


def fetch_csd_rents_for_year(year: int) -> list[CmhcRow]:
    """Use published municipal rents including each bedroom, never a zonal proxy."""
    result = []
    for centre, labels in RMS_LABELS.items():
        tables = {}
        for bedroom in (TOTAL, *BEDROOM_TYPES):
            raw = fetch_rms_summary_csv(year, cma=centre, by_csd=True, bedroom=bedroom)
            tables[bedroom] = parse_csd_summary(raw, centre, year, bedroom)
            time.sleep(REQUEST_DELAY)
        for name, total in tables[TOTAL].items():
            units = sum(tables[bed][name].rental_universe for bed in BEDROOM_TYPES if name in tables[bed])
            if units != total.rental_universe:
                raise ValueError(f"Bedroom counts for {name}/{year} do not sum to total rental units")
            if name not in labels:
                continue
            flagged = total.flagged_totals()
            for bed, field in BEDROOM_TYPES.items():
                bedroom = tables[bed].get(name)
                if bedroom is not None and "average_rent_total" in bedroom.cautions:
                    flagged[field] = bedroom.average_rent
            check_cautions("municipality", labels[name], year, flagged)
            result.append(CmhcRow(
                geoid=labels[name], year=year, rms_surveyed=True,
                vacancy_rate=total.vacancy_rate,
                availability_rate=total.availability_rate,
                average_rent_total=total.average_rent,
                rental_universe=total.rental_universe,
                **{field: tables[bed][name].average_rent if name in tables[bed] else None
                   for bed, field in BEDROOM_TYPES.items()},
            ))
    return result


# ---------------------------------------------------------------------------
# Scss (Starts & Completions Survey), per-CSD queries
# ---------------------------------------------------------------------------

# Month abbreviations used in HMIP historical CSV rows (e.g. "Jan 2024", "Dec 2025")
_MONTH_NAMES = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
_MONTH_ABBREVS = {name[:3]: number for number, name in enumerate(_MONTH_NAMES, 1)}


def historical_period_end(header: str, year: int, *, quarterly: bool) -> tuple[int, int]:
    """Check the requested survey universe, frequency and start year."""
    prefix, suffix = f"January {year} to ", " Intended Markets - All"
    if header.startswith(prefix) and header.endswith(suffix):
        period = header[len(prefix):-len(suffix)]
        if quarterly:
            match = re.fullmatch(r"(\d{4}) Q([1-4])", period)
            if match and int(match[1]) >= year:
                return int(match[1]), 3 * int(match[2])
        else:
            match = re.fullmatch(r"([A-Za-z]+) (\d{4})", period)
            if match and match[1] in _MONTH_NAMES and int(match[2]) >= year:
                return int(match[2]), _MONTH_NAMES.index(match[1]) + 1
    raise ValueError(f"Unexpected CMHC historical reporting period {header!r}")


def fetch_scss_csv(
    geoid: str,
    table_id: str,
    year: int,
    month: int = 12,
    ytd: bool = True,
) -> str:
    """Fetch an Scss CSV from HMIP for one CSD.

    For starts (table 1.1.1): use Ytd=True, Month=12 for annual totals.
    For completions (1.2.2) / under construction (1.2.3): use Ytd=False,
    Month=1 to get monthly or quarterly rows from January onward.
    """
    params = {
        "TableId": table_id,
        "GeographyId": geoid,
        "GeographyTypeId": str(GEO_TYPE_CSD),
        "DisplayAs": "Table",
        "Ytd": str(ytd),
        "Survey": "Scss",
        "ForTimePeriod.Year": str(year),
        "ForTimePeriod.Month": str(month),
        "ExportType": "csv",
    }
    raw = fetch_export_csv(params)
    titles = {
        TABLE_SCSS_STARTS: "Starts",
        TABLE_SCSS_STARTS_HISTORY: "Historical Starts",
        TABLE_SCSS_COMPLETIONS: "Historical Completions",
        TABLE_SCSS_UNDER_CONSTRUCTION: "Historical Under Construction Inventory",
        TABLE_SCSS_UNABSORBED: "Historical Inventory of Completed and Unabsorbed Homeowner and Condominium Units",
    }
    lines = raw.splitlines()
    starts = table_id == TABLE_SCSS_STARTS
    source = "Market Absorption" if table_id == TABLE_SCSS_UNABSORBED else "Starts and Completions"
    if (len(lines) < 4 or not lines[0].strip().endswith(f"{titles[table_id]} by Dwelling Type")
            or (starts and lines[1] != f"January - December {year} Intended Markets - All")
            or f"Source,CMHC {source} Survey" not in lines
            or lines[2] != ("" if starts else ",") + "Single,Semi-Detached,Row,Apartment,All,"):
        raise ValueError(f"Unexpected CMHC table or period for {geoid}/{year}/{table_id}")
    if not starts:
        historical_period_end(lines[1], year, quarterly=geoid in NO_ABSORPTION_SURVEY)
    return raw


@dataclass
class ScssStartsRow:
    """Annual housing starts for a single CSD and year."""

    single: int | None = None
    semi: int | None = None
    row: int | None = None
    apartment: int | None = None
    total: int | None = None


def parse_scss_starts_csv(csv_text: str) -> ScssStartsRow | None:
    """Parse annual starts CSV (table 1.1.1 with Ytd=True).

    Format:
      Line 1: " — Starts by Dwelling Type"
      Line 2: "January - December 2025 Intended Markets - All"
      Line 3: "Single,Semi-Detached,Row,Apartment,All,"
      Line 4: "230,0,771,\"1,004\",\"2,005\","
    """
    if not csv_text:
        return None

    rows = [row for row in csv.reader(csv_text.splitlines()[3:], strict=True)
            if row and row[0] != "Source"]
    if len(rows) != 1 or len(rows[0]) not in {5, 6} or (len(rows[0]) == 6 and rows[0][5]):
        raise ValueError("Expected one annual CMHC starts row with five counts")
    return ScssStartsRow(*(_optional_int(field) for field in rows[0][:5]))


@dataclass
class ScssMonthlyRow:
    """Period ending in month, with monthly and quarterly records distinguished."""

    year: int
    month: int
    total: int | None = None
    period_months: int = 1
    dwelling_counts: tuple[int, ...] | None = None


def parse_scss_historical_csv(
    csv_text: str, *, check_totals_for: tuple[int, ...] = (),
) -> list[ScssMonthlyRow]:
    """Parse monthly or quarterly series (tables 1.2.1 through 1.2.4).

    Format:
      Line 1: " — Historical Completions by Dwelling Type"
      Line 2: "January 2024 to March 2026 Intended Markets - All"
      Line 3: ",Single,Semi-Detached,Row,Apartment,All,"
      Line 4+: "Jan 2024,15,0,138,0,153,"  or  "Dec 2024,14,0,13,0,27,"
    """
    rows: list[ScssMonthlyRow] = []
    if not csv_text:
        return rows

    for fields in csv.reader(csv_text.splitlines(), strict=True):
        if not fields:
            continue
        # Brock and Scugog report quarterly, e.g. "2025/Q4".
        quarter = re.fullmatch(r"(\d{4})/Q([1-4])", fields[0].strip())
        monthly = re.fullmatch(r"([A-Za-z]{3}) (\d{4})", fields[0].strip())
        if not quarter and not monthly:
            continue
        if len(fields) not in {6, 7} or (len(fields) == 7 and fields[6]):
            raise ValueError("Unexpected CMHC historical columns")
        if quarter:
            year, month, interval = int(quarter[1]), 3 * int(quarter[2]), 3
        else:
            if monthly[1] not in _MONTH_ABBREVS:
                raise ValueError(f"Unknown CMHC month {monthly[1]}")
            year, month, interval = int(monthly[2]), _MONTH_ABBREVS[monthly[1]], 1
        total = _optional_int(fields[5])
        counts = None
        if year in check_totals_for:
            counts = tuple(_optional_int(field) for field in fields[1:5])
            if None in counts or sum(counts) != total:
                raise ValueError(f"CMHC dwelling counts do not reconcile for {fields[0]}")
        rows.append(ScssMonthlyRow(year, month, total, interval, counts))

    return rows


def _activity_periods(monthly_rows: list[ScssMonthlyRow], year: int) -> list[ScssMonthlyRow] | None:
    """Require twelve distinct months or four distinct quarters for the full year."""
    yearly = [row for row in monthly_rows if row.year == year]
    intervals = {row.period_months for row in yearly}
    if intervals not in ({1}, {3}):
        return None
    step = intervals.pop()
    if sorted(row.month for row in yearly) != list(range(step, 13, step)):
        return None
    if any(type(row.total) is not int or row.total < 0 for row in yearly):
        return None
    return yearly


def _sum_completions_for_year(monthly_rows: list[ScssMonthlyRow], year: int) -> int | None:
    periods = _activity_periods(monthly_rows, year)
    return sum(row.total for row in periods) if periods else None


def _sum_starts_for_year(monthly_rows: list[ScssMonthlyRow], year: int) -> ScssStartsRow | None:
    periods = _activity_periods(monthly_rows, year)
    if not periods or any(row.dwelling_counts is None for row in periods):
        return None
    columns = zip(*(row.dwelling_counts for row in periods), strict=True)
    return ScssStartsRow(*(sum(column) for column in columns), total=sum(row.total for row in periods))


def _dec_snapshot_for_year(monthly_rows: list[ScssMonthlyRow], year: int) -> int | None:
    """Use a single year-end snapshot, never a sum of inventories."""
    totals = [r.total for r in monthly_rows if r.year == year and r.month == 12]
    return totals[0] if len(totals) == 1 else None


def fetch_scss_for_municipality(
    geoid: str,
    years: list[int],
) -> dict[int, dict[str, Any]]:
    """Fetch all Scss data for one municipality across all years.

    Returns: {year: {housing_starts_total, ..single, ..semi, ..row, ..apartment,
                     housing_completions, units_under_construction}}
    """
    result: dict[int, dict[str, Any]] = {}

    # One historical export covers all eight years and all dwelling types.
    # The separate annual-table check verifies these totals independently.
    csv_text = fetch_scss_csv(geoid, TABLE_SCSS_STARTS_HISTORY, years[0], month=1, ytd=False)
    periods = parse_scss_historical_csv(csv_text, check_totals_for=tuple(years))
    for year in years:
        starts = _sum_starts_for_year(periods, year)
        result[year] = {
            "housing_starts_total": starts.total if starts else None,
            "housing_starts_single": starts.single if starts else None,
            "housing_starts_semi": starts.semi if starts else None,
            "housing_starts_row": starts.row if starts else None,
            "housing_starts_apartment": starts.apartment if starts else None,
            "housing_completions": None,
            "units_under_construction": None,
            "unabsorbed_units": None,
        }
    time.sleep(REQUEST_DELAY)

    # 2. Fetch completions, one call from start year, returns all months
    csv_text = fetch_scss_csv(
        geoid, TABLE_SCSS_COMPLETIONS, years[0], month=1, ytd=False
    )
    comp_monthly = parse_scss_historical_csv(csv_text, check_totals_for=tuple(years))
    for year in years:
        result[year]["housing_completions"] = _sum_completions_for_year(comp_monthly, year)
    time.sleep(REQUEST_DELAY)

    # 3. Fetch under construction, one call from start year, take Dec snapshot
    csv_text = fetch_scss_csv(
        geoid, TABLE_SCSS_UNDER_CONSTRUCTION, years[0], month=1, ytd=False
    )
    uc_monthly = parse_scss_historical_csv(csv_text, check_totals_for=tuple(years))
    for year in years:
        result[year]["units_under_construction"] = _dec_snapshot_for_year(uc_monthly, year)
    time.sleep(REQUEST_DELAY)

    # 4. Fetch unabsorbed inventory, one call from start year, take Dec snapshot
    if geoid in NO_ABSORPTION_SURVEY:
        return result
    csv_text = fetch_scss_csv(
        geoid, TABLE_SCSS_UNABSORBED, years[0], month=1, ytd=False
    )
    ua_monthly = parse_scss_historical_csv(csv_text, check_totals_for=tuple(years))
    for year in years:
        result[year]["unabsorbed_units"] = _dec_snapshot_for_year(ua_monthly, year)
    time.sleep(REQUEST_DELAY)

    return result


def fetch_scss_all_municipalities(
    years: list[int],
) -> dict[str, dict[int, dict[str, Any]]]:
    """Fetch Scss data for all 25 GTA municipalities.

    Returns: {geoid: {year: {starts, completions, under_construction fields}}}
    """
    all_scss: dict[str, dict[int, dict[str, Any]]] = {}
    total = len(ALL_GTA_GEOIDS)

    for idx, (geoid, name) in enumerate(sorted(ALL_GTA_GEOIDS.items()), 1):
        print(f"  [{idx}/{total}] Fetching Scss for {name} ({geoid})...")
        try:
            scss_data = fetch_scss_for_municipality(geoid, years)
            all_scss[geoid] = scss_data
            # Log a sample for verification
            latest = years[-1]
            starts = scss_data.get(latest, {}).get("housing_starts_total")
            print(f"    {latest} starts: {starts}")
        except Exception as exc:
            print(f"    Warning: {exc} — skipping", file=sys.stderr)

    return all_scss


# ---------------------------------------------------------------------------
# Seed file I/O
# ---------------------------------------------------------------------------


def load_geoids_from_seed() -> list[str]:
    demo_seed_path = PROJECT_ROOT / "app" / "data" / "demo_seed.json"
    seed = json.loads(demo_seed_path.read_text(encoding="utf-8"))
    return sorted(
        item["geoid"]
        for item in seed["geographies"]
        if item.get("type") == "municipality"
    )


def validate_seed_coverage(
    metrics: list[CmhcRow],
    expected_geoids: set[str],
    years: list[int],
    *,
    allow_partial: bool = False,
) -> dict[str, Any]:
    """Fail closed when an HMIP refresh is missing expected slices or fields."""
    expected_pairs = {(geoid, year) for geoid in expected_geoids for year in years}
    by_pair = {(row.geoid, row.year): row for row in metrics}
    missing_pairs = expected_pairs - set(by_pair)
    unexpected_pairs = set(by_pair) - expected_pairs
    missing_scss = {
        pair
        for pair in expected_pairs & set(by_pair)
        if by_pair[pair].housing_starts_total is None
        and by_pair[pair].housing_completions is None
    }
    starts_by_type = ("housing_starts_single", "housing_starts_semi", "housing_starts_row", "housing_starts_apartment")
    outside_scope = {key for key in expected_pairs if key[0] in NO_ABSORPTION_SURVEY}
    scss_field_coverage = {}
    for field in ("housing_starts_total", *starts_by_type, "housing_completions",
                  "units_under_construction", "unabsorbed_units"):
        pairs = expected_pairs - outside_scope if field == "unabsorbed_units" else expected_pairs
        if pairs:
            observed = [getattr(by_pair[key], field) for key in pairs & by_pair.keys()]
            valid = sum(type(value) is int and value >= 0 for value in observed)
            scss_field_coverage[field] = 100 * valid / len(pairs)
    mismatches = [
        pair for pair, row in by_pair.items()
        if all(type(getattr(row, field)) is int for field in starts_by_type)
        and sum(getattr(row, field) for field in starts_by_type) != row.housing_starts_total
    ]
    rms_geoids = RMS_GEOIDS & expected_geoids
    missing_rms = {
        pair
        for pair in {(geoid, year) for geoid in rms_geoids for year in years}
        if pair not in by_pair
        or not by_pair[pair].rms_surveyed
        or type(by_pair[pair].rental_universe) is not int
        or by_pair[pair].rental_universe < 0
    }
    duplicate_count = len(metrics) - len(by_pair)
    report = {
        "expected_rows": len(expected_pairs),
        "actual_rows": len(by_pair),
        "missing_pairs": len(missing_pairs),
        "unexpected_pairs": len(unexpected_pairs),
        "missing_scss_pairs": len(missing_scss),
        "outside_absorption_survey": len(outside_scope),
        "starts_total_mismatches": len(mismatches),
        "scss_field_coverage_pct": {
            field: round(value, 1) for field, value in scss_field_coverage.items()
        },
        "missing_rms_pairs": len(missing_rms),
        "duplicate_rows": duplicate_count,
    }
    problems = []
    if missing_pairs:
        problems.append(f"{len(missing_pairs)} missing municipality/year rows")
    if not expected_pairs:
        problems.append("no expected municipality/year rows")
    if any(by_pair[key].unabsorbed_units is not None for key in outside_scope & by_pair.keys()):
        problems.append("unabsorbed units outside Market Absorption Survey coverage")
    if unexpected_pairs:
        problems.append(f"{len(unexpected_pairs)} unexpected municipality/year rows")
    if mismatches:
        problems.append(f"{len(mismatches)} starts totals disagree with dwelling types")
    if missing_scss:
        problems.append(f"{len(missing_scss)} rows missing both starts and completions")
    for field, coverage in scss_field_coverage.items():
        if coverage < 100.0:
            problems.append(f"{field} coverage {coverage:.1f}% is below 100.0%")
    if missing_rms:
        problems.append(f"{len(missing_rms)} surveyed rows missing RMS values")
    if duplicate_count:
        problems.append(f"{duplicate_count} duplicate rows")
    if problems and not allow_partial:
        raise ValueError(
            "CMHC refresh failed coverage validation: " + "; ".join(problems)
            + ". Re-run with --allow-partial only for diagnostic output."
        )
    report["partial"] = bool(problems)
    return report


def write_seed(
    metrics: list[CmhcRow],
    years: list[int],
    coverage: dict[str, Any] | None = None,
    output_path: Path = SEED_PATH,
) -> int:
    seed = {
        "metadata": {
            "source": "cmhc_hmip",
            "years": sorted(years),
            "fetched_at": datetime.now(UTC).isoformat(),
            "coverage": coverage or {},
            "notes": [
                "CMHC Rental Market Survey, Starts and Completions Survey and Market Absorption Survey.",
                "Source is the CMHC Housing Market Information Portal (HMIP ExportTable endpoint).",
                "RMS uses table 2.1.31.4, October Row / Apartment by census subdivision.",
                "CSD definitions follow the 2016 Census for 2018-20 and the 2021 Census for 2021-25.",
                "Tables 1.2.1 through 1.2.4 were queried per CSD (municipality) within survey scope.",
                "Starts and completions require twelve valid months or four valid quarters. Incomplete years remain missing.",
                "Each bedroom rent is the published municipal value. Suppressed and missing cells remain null.",
                "Under construction is year-end inventory, measured in December or Q4.",
                "Unabsorbed units are completed homeowner and condominium units still unabsorbed at year-end.",
                "Brock and Scugog are outside the Market Absorption Survey. Their unabsorbed counts remain null.",
                "Municipalities without published RMS rows retain their construction and inventory data."
            ],
        },
        "metrics": [asdict(m) for m in metrics],
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = output_path.with_suffix(f"{output_path.suffix}.tmp")
    # Match the repository's LF contract before provenance hashes are computed.
    temporary_path.write_text(json.dumps(seed, indent=2) + "\n", encoding="utf-8", newline="\n")
    temporary_path.replace(output_path)
    return len(metrics)


def load_from_seed() -> int:
    from app.db.init_db import init_db
    from app.db.session import SessionLocal
    from app.models import CmhcMetric, Geography

    init_db()
    db = SessionLocal()
    try:
        seed = json.loads(SEED_PATH.read_text(encoding="utf-8"))
        count = 0
        for item in seed["metrics"]:
            geoid = item["geoid"]
            if db.query(Geography).filter(Geography.geoid == geoid).one_or_none() is None:
                continue
            existing = (
                db.query(CmhcMetric)
                .filter(CmhcMetric.geoid == geoid, CmhcMetric.year == item["year"])
                .one_or_none()
            )
            values = {k: v for k, v in item.items() if k not in ("geoid", "year")}
            if existing:
                for key, value in values.items():
                    setattr(existing, key, value)
            else:
                db.add(CmhcMetric(geoid=geoid, year=item["year"], **values))
            count += 1
        db.commit()
        return count
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Update seed: fetch from HMIP, parse, aggregate, write
# ---------------------------------------------------------------------------


def update_seed(
    years: list[int] | None = None,
    *,
    allow_partial: bool = False,
    output_path: Path = SEED_PATH,
) -> int:
    """Fetch RMS + Scss data from HMIP for the given years and write the seed file."""
    if years is None:
        years = list(range(DEFAULT_START_YEAR, DEFAULT_END_YEAR + 1))
    if not years or years != sorted(set(years)):
        raise ValueError("CMHC years must be unique and ascending")

    if output_path.resolve() == SEED_PATH.resolve() and (
        allow_partial or years != list(range(DEFAULT_START_YEAR, DEFAULT_END_YEAR + 1))
    ):
        raise ValueError("Use a noncanonical --output for a partial or single-year CMHC refresh")
    known_geoids = set(load_geoids_from_seed())
    if known_geoids != set(ALL_GTA_GEOIDS):
        raise ValueError("Review the CMHC crosswalk for the current municipality set")
    check_csd_directory()

    print("\n=== Phase 1: Municipal Rental Market Survey (RMS) ===")
    rms_by_key: dict[tuple[str, int], CmhcRow] = {}
    for year in years:
        print(f"  Fetching published municipal rents for {year}...")
        for row in fetch_csd_rents_for_year(year):
            rms_by_key[(row.geoid, year)] = row

    # ---- Phase 2: Scss (starts & completions per CSD) ----
    print("\n=== Phase 2: Starts & Completions Survey (Scss) ===")
    all_scss = fetch_scss_all_municipalities(years)

    # ---- Phase 3: Merge RMS + Scss into unified CmhcRow list ----
    print("\n=== Phase 3: Merging RMS + Scss data ===")
    all_metrics: list[CmhcRow] = []

    # Build the full set of (geoid, year) pairs, union of RMS and Scss coverage
    all_keys: set[tuple[str, int]] = set(rms_by_key.keys())
    for geoid, year_data in all_scss.items():
        if geoid in known_geoids:
            for year in year_data:
                all_keys.add((geoid, year))

    for geoid, year in sorted(all_keys):
        row = rms_by_key.get((geoid, year)) or CmhcRow(geoid=geoid, year=year)

        # Overlay Scss fields
        scss_year_data = all_scss.get(geoid, {}).get(year)
        if scss_year_data:
            row.housing_starts_total = scss_year_data.get("housing_starts_total")
            row.housing_starts_single = scss_year_data.get("housing_starts_single")
            row.housing_starts_semi = scss_year_data.get("housing_starts_semi")
            row.housing_starts_row = scss_year_data.get("housing_starts_row")
            row.housing_starts_apartment = scss_year_data.get("housing_starts_apartment")
            row.housing_completions = scss_year_data.get("housing_completions")
            row.units_under_construction = scss_year_data.get("units_under_construction")
            row.unabsorbed_units = scss_year_data.get("unabsorbed_units")

        all_metrics.append(row)

    if not all_metrics:
        raise ValueError("No CMHC data fetched; seed file not updated")

    coverage = validate_seed_coverage(
        all_metrics, known_geoids, years, allow_partial=allow_partial
    )
    if coverage["partial"]:
        print(f"WARNING: writing partial CMHC data: {coverage}", file=sys.stderr)
    count = write_seed(all_metrics, years, coverage, output_path)
    print(f"\nWrote {count} metric rows to {output_path}")

    # Quick verification: check that starts vary across municipalities
    sample_year = years[-1]
    starts_vals = {
        m.geoid: m.housing_starts_total
        for m in all_metrics
        if m.year == sample_year and m.housing_starts_total is not None
    }
    unique_starts = len(set(starts_vals.values()))
    print(f"Verification: {unique_starts} unique housing_starts_total values for {sample_year}")
    if unique_starts <= 1 and len(starts_vals) > 1:
        print("  WARNING: All municipalities have the same value — Scss fetch may have failed!")

    return count


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_export_url(
    table_id: str,
    geography_id: int,
    geography_type_id: int,
    breakdown_geography_type_id: int | None = None,
) -> str:
    params = {
        "TableId": table_id,
        "GeographyId": geography_id,
        "GeographyTypeId": geography_type_id,
        "DisplayAs": "Table",
        "GeographyName": "Toronto",
    }
    if breakdown_geography_type_id is not None:
        params["BreakdownGeographyTypeId"] = str(breakdown_geography_type_id)
    return f"{HMIP_EXPORT_URL}?{urlencode(params)}"


def print_urls() -> None:
    print("CMHC HMIP Export URLs (reference only — use POST for actual fetching):")
    print(f"  RMS Summary (municipality): {build_export_url(TABLE_RMS_CSD, TORONTO_CMA_GEO_ID, GEO_TYPE_CMA, GEO_TYPE_CSD)}")


def verify_annual_starts(path: Path = SEED_PATH) -> int:
    """Compare each municipal starts history against the separate annual table 1.1.1."""
    check_csd_directory()
    seed = json.loads(path.read_bytes())
    keys = {(uid, year) for uid in ALL_GTA_GEOIDS for year in seed["metadata"]["years"]}
    if not keys or len(seed["metrics"]) != len(keys) or keys != {(r["geoid"], r["year"]) for r in seed["metrics"]}:
        raise ValueError("Invalid CMHC municipal control roster")
    for row in seed["metrics"]:
        uid, year = row["geoid"], row["year"]
        response = fetch_scss_csv(uid, TABLE_SCSS_STARTS, year, month=12, ytd=True)
        annual = parse_scss_starts_csv(response)
        if annual is None or any(value is None or row[f"housing_starts_{key}"] != value
                                 for key, value in asdict(annual).items()):
            raise ValueError(f"CMHC annual starts verification failed for {uid}/{year}")
        time.sleep(REQUEST_DELAY)
    return len(keys)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Fetch CMHC Rental Market Survey data from HMIP portal."
    )
    parser.add_argument(
        "--update-seed",
        "--fetch-all",
        action="store_true",
        help="Fetch from HMIP and write seed file.",
    )
    parser.add_argument(
        "--from-seed",
        action="store_true",
        help="Load packaged seed into database.",
    )
    parser.add_argument(
        "--print-url",
        action="store_true",
        help="Print HMIP endpoint URLs.",
    )
    parser.add_argument(
        "--year",
        type=int,
        help="Fetch a specific year only (default: 2018-2025).",
    )
    parser.add_argument(
        "--allow-partial",
        action="store_true",
        help="Allow diagnostic output that fails coverage validation; requires noncanonical --output.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Output seed path (default: canonical app/data/cmhc_seed.json).",
    )
    parser.add_argument(
        "--verify-annual-starts", action="store_true",
        help="Check the packaged municipal starts against the separate annual table without writing files.",
    )
    args = parser.parse_args()

    if args.verify_annual_starts:
        print(f"Verified {verify_annual_starts()} municipal starts records.")
        return

    if args.print_url:
        print_urls()
        return

    if args.from_seed:
        count = load_from_seed()
        print(f"Loaded {count} CMHC metric rows from seed.")
        return

    if args.update_seed:
        output_path = args.output or SEED_PATH
        if args.allow_partial and (
            args.output is None or output_path.resolve() == SEED_PATH.resolve()
        ):
            parser.error(
                "--allow-partial requires an explicit noncanonical --output path; "
                "partial diagnostics cannot replace the packaged seed."
            )
        print("Fetching CMHC Rental Market Survey data from HMIP portal...")
        years = [args.year] if args.year else None
        count = update_seed(
            years,
            allow_partial=args.allow_partial,
            output_path=output_path,
        )
        if count:
            print(f"Done. {count} rows written to seed file.")
        return

    parser.error("--update-seed, --from-seed, --verify-annual-starts, or --print-url is required.")


if __name__ == "__main__":
    main()
