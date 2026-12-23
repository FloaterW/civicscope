"""Build or verify the October CMHC Rental Market Survey release.

Run python -m etl.verify_cmhc_rms for offline consistency checks.
Use --live for a complete comparison with the public HMIP tables, or
--live --output ../out/<new-file> to stage a candidate for review.
An optional --cache ../out/<run-name> resumes the same collection.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from app.services import cmhc_rms as rms
from app.services.cmhc_reliability import check_cautions
from app.services.cmhc_rentals import (
    TRACT_RENTAL_YEARS,
    load_tract_rentals,
    load_zone_rms,
)
from etl import load_cmhc as cmhc
from etl.cmhc_geography import (
    CMA_PREFIX,
    CSD_DIRECTORY,
    check_cma_directory,
    check_csd_directory,
    verify_tract_ids,
)
from etl.verify_cmhc_zones import fetch_directory, zone_assignments

DATA = rms.PATH.parent
OUT = DATA.parents[2] / "out"
# HMIP distinguishes "Neighbourhood" (.5) from the actual survey zone (.3).
LEVELS = {"3": "Zone", "4": "Census Subdivision", "6": "Census Tract"}
TITLES = {
    "1": "Vacancy Rates by Bedroom Type",
    "11": "Average Rent by Bedroom Type",
    "12": "% Change of Average Rents by Bedroom Type",
    "26": "Universe by Bedroom Type",
    "31": "Rental Market Statistics Summary",
}
ROOMS = (*cmhc.BEDROOM_TYPES, "Total")
ROOM_HEADER = ["", *(cell for room in ROOMS for cell in (room, "")), ""]
STOCK_HEADER = ["", *ROOMS, ""]
HEADERS = {"1": ROOM_HEADER, "11": ROOM_HEADER, "12": ROOM_HEADER, "26": STOCK_HEADER, "31": cmhc.RMS_HEADER}
Fetch = Callable[[str, str, int], str]
Cell = tuple[str, str]


@dataclass(frozen=True)
class Observation:
    stock: int
    vacancy: Cell
    rent: Cell
    bedrooms: tuple[Cell, ...]
    change: Cell = ("", "")

    def fields(self) -> list[int | str]:
        return [self.stock, *self.vacancy, *self.rent,
                *(part for pair in self.bedrooms for part in pair), *self.change]


def _report(raw: str, table: str, year: int) -> dict[str, list[str]]:
    """Verify title, definition, period, schema and uniqueness, including the total."""
    _, _, measure, level = table.split(".")
    lines = raw.splitlines()
    title = f"{TITLES[measure]} by {LEVELS[level]}"
    period = f"October {year} Row / Apartment" + (f" {cmhc.TOTAL}" if measure == "31" else "")
    if len(lines) < 7 or lines[0].strip(" -\u2014") != title or lines[1] != period:
        raise ValueError(f"Wrong RMS report or period for {table} {year}")
    cmhc.validate_rms_source(lines, year, table)
    if lines.count("Notes") != 1:
        raise ValueError(f"Missing RMS report footer in {table}")
    notes_at = lines.index("Notes")
    notes = lines[notes_at + 1:]
    # Changes to the legend can change the meaning of an unchanged value.
    if (not any("a \u2014 Excellent, b \u2014 Very good, c \u2014 Good, d \u2014 Poor" in line for line in notes)
            or not any(line.startswith("**") and "Data suppressed" in line for line in notes)
            or not any(line.startswith("++") and "not statistically significant" in line for line in notes)):
        raise ValueError(f"Review CMHC reliability and suppression definitions for {table} {year}")
    if measure == "12" and not any("fixed sample (existing structures only)" in line for line in notes):
        raise ValueError(f"Review CMHC sample definition for {table} {year}")
    reader = csv.reader(lines[2:notes_at], strict=True)
    header = HEADERS[measure]
    if next(reader, []) != header:
        raise ValueError(f"Wrong columns for {table} {year}")
    rows = {}
    for row in reader:
        if not row:
            continue
        if (len(row) != len(header) or row[-1] or row[0] != row[0].strip()
                or row[0] in rows or "" in rows):
            raise ValueError(f"Duplicate, misplaced or malformed row in {table} {year}")
        rows[row[0]] = row
    if len(rows) < 2 or "" not in rows:
        raise ValueError(f"Missing total or detail in {table} {year}")
    return rows


def _count(raw: str) -> int:
    if not re.fullmatch(r"(?:[0-9]+|[1-9][0-9]{0,2}(?:,[0-9]{3})+)", raw):
        raise ValueError(f"Unexpected CMHC rental stock {raw!r}")
    return int(raw.replace(",", ""))


def _cell(row: list[str], index: int, field: str) -> Cell:
    raw, grade = row[index], row[index + 1].strip().upper()
    if field.startswith("average_rent_") and raw != "**":
        raw = str(_count(raw))
    rms.read_measure(field, raw, grade)
    return raw, grade


def _table(
    fetch: Fetch, centre: str, year: int, level: str, *, full: bool = True,
) -> dict[str, Observation]:
    """In a full review, check even summary rates and stocks against dedicated exports."""
    def report(key: str):
        code = f"2.1.{key}.{level}"
        return _report(fetch(code, centre, year), code, year)

    rents = report("11")
    rates = report("1" if level == "6" else "31")
    vacancy_check = report("1") if full and level != "6" else None
    stock = report("26") if level != "3" or full else None
    changes = report("12") if level == "4" else None
    context = f"{centre} {year} {LEVELS[level]}"
    if any(t is not None and t.keys() != rents.keys() for t in (rates, vacancy_check, stock, changes)):
        raise ValueError(f"Rental table rosters do not agree for {context}")

    def total_vacancy(cells: list[str]) -> Cell:
        # Check every column, even though the dashboard uses the total only.
        return [_cell(cells, k, "vacancy_rate") for k in (1, 3, 5, 7, 9)][-1]

    records = {}
    for area, row in rents.items():
        rate_row = rates[area]
        rent = _cell(row, 9, "average_rent_total")
        bedrooms = tuple(_cell(row, 1 + i * 2, field) for i, field in enumerate(rms.BEDROOMS))
        change = ("", "")
        if level == "6":
            vacancy = total_vacancy(rate_row)
        else:
            vacancy = _cell(rate_row, 1, "vacancy_rate")
            if vacancy_check and vacancy != total_vacancy(vacancy_check[area]):
                raise ValueError(f"Vacancy or grade mismatch for {area} {context}")
            if rent != _cell(rate_row, 5, "average_rent_total"):
                raise ValueError(f"Average rent or grade mismatch for {area} {context}")
            if changes:
                change = _cell(rate_row, 9, rms.CHANGE)
                published = [_cell(changes[area], k, rms.CHANGE) for k in (1, 3, 5, 7, 9)]
                if change != published[-1]:
                    raise ValueError(f"Fixed-sample change or grade mismatch for {area} {context}")
        if stock:
            units = _count(stock[area][5])
            # Never fill a suppressed stock cell. Published counts currently
            # exhaust the total in every row, including the centre totals.
            if sum(_count(v) for v in stock[area][1:5] if v != "**") != units:
                raise ValueError(f"Bedroom counts disagree with stock for {area} {context}")
            if level != "6" and units != _count(rate_row[11]):
                raise ValueError(f"Stock differs from the summary for {area} {context}")
        else:
            units = _count(rate_row[11])
        records[area] = Observation(units, vacancy, rent, bedrooms, change)
    if sum(rec.stock for key, rec in records.items() if key) != records[""].stock:
        raise ValueError(f"CMHC rental stock does not reconcile for {context}")
    return records


def _city_labels(centre: str, year: int) -> dict[str, str]:
    labels = cmhc.RMS_LABELS[centre].copy()
    # Same CMHC centre + CSD ID 3519038, independently checked via the
    # subdivision directory. Do not generally strip or infer legal types.
    if centre == "2270" and year == 2026:
        labels["Richmond Hill (CY)"] = labels.pop("Richmond Hill (T)")
    return labels


def _parents() -> dict[str, str]:
    areas = json.loads((DATA / "demo_seed.json").read_text(encoding="utf-8"))["geographies"]
    if len({g["geoid"] for g in areas}) != len(areas):
        raise ValueError("Duplicate seed geography in CMHC rental roster")
    cities = {g["name"]: g["geoid"] for g in areas if g["type"] == "municipality"}
    if len(cities) != sum(g["type"] == "municipality" for g in areas):
        raise ValueError("Ambiguous municipal name in CMHC rental roster")
    if cities != {name: uid for uid, (_, name, _) in CSD_DIRECTORY.items()}:
        raise ValueError("Municipal seed differs from the CMHC CSD directory")
    return {g["geoid"]: cities[g["county"]] for g in areas if g["type"] == "census_tract"}


def _check_areas(
    centre: str, directory: dict[str, tuple[str, str]], parents: dict[str, str],
) -> set[str]:
    """Use the full prefix and the CMHC zone ID, never short tract names alone."""
    verify_tract_ids(centre, directory)
    prefix = CMA_PREFIX[centre]
    with (DATA / "cmhc_tract_zone_crosswalk.csv").open(encoding="utf-8", newline="") as f:
        expected = {
            row["geoid"][3:]: (row["zone_code"], row["zone_name"])
            for row in csv.DictReader(f, strict=True) if row["geoid"].startswith(prefix)
        }
    if (expected.keys() != {k[3:] for k in parents if k.startswith(prefix)}
            or any(directory.get(short) != zone for short, zone in expected.items())):
        raise ValueError(f"RMS zone assignments changed for {centre}")
    return {zone for _, zone in expected.values()}


def build_release(fetch: Fetch, directory_fetch=fetch_directory, *, latest: bool = False) -> bytes:
    """Reconcile the complete reporting areas before selecting our municipalities."""
    parents = _parents()
    tables = {}
    directories, zones = {}, {}
    for centre in CMA_PREFIX:
        directories[centre] = zone_assignments(centre, directory_fetch(centre))
        zones[centre] = _check_areas(centre, directories[centre], parents)

    def save(level, area, parent, year, record):
        key = level, area, parent, year
        if key in tables:
            raise ValueError(f"Ambiguous rental observation {key}")
        tables[key] = record.fields() if record else [""] * (len(rms.HEADER) - 4)

    years = rms.RENTAL_YEARS
    if latest:
        years = years[-1:]
        with rms.PATH.open(encoding="utf-8", newline="") as f:
            reader = csv.reader(f, strict=True)
            next(reader)
            for level, area, parent, year, *fields in reader:
                if int(year) not in years:
                    tables[level, area, parent, int(year)] = fields

    for year in years:
        for centre in cmhc.RMS_LABELS:
            labels = _city_labels(centre, year)
            cities = _table(fetch, centre, year, "4", full=not latest)
            summary = cities.pop("")
            if cities.keys() != set(labels) | cmhc.OUTSIDE_GTA.get(centre, set()):
                raise ValueError(f"Unexpected RMS subdivision roster for {centre} {year}")
            for name, uid in labels.items():
                save("municipality", uid, uid, year, cities[name])
            for uid, (code, _, suffix) in CSD_DIRECTORY.items():
                if code == centre and suffix is None:
                    save("municipality", uid, uid, year, None)

            if centre not in CMA_PREFIX or year not in rms.DIRECT_YEARS:
                continue
            prefix = CMA_PREFIX[centre]
            reports = _table(fetch, centre, year, "3", full=not latest)
            tracts = _table(fetch, centre, year, "6")
            for total in (reports.pop(""), tracts.pop("")):
                if (total.stock, total.vacancy, total.rent, total.bedrooms) != (
                    summary.stock, summary.vacancy, summary.rent, summary.bedrooms,
                ):
                    raise ValueError(f"Disagreement across CMHC metro controls for {centre} {year}")
            grouped = Counter()
            for short, rec in tracts.items():
                if short not in directories[centre]:
                    raise ValueError(f"Unknown CMHC tract {short} for {centre}")
                grouped[directories[centre][short][1]] += rec.stock
                uid = prefix + short
                if uid in parents:
                    save("census_tract", uid, parents[uid], year, rec)
            if dict(grouped) != {zone: rec.stock for zone, rec in reports.items()}:
                raise ValueError(f"CMHC tract stock does not reconcile to survey zones for {centre} {year}")
            for zone in zones[centre]:
                save("survey_zone", zone, "", year, reports[zone])

    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(rms.HEADER)
    writer.writerows([*key, *tables[key]] for key in sorted(tables))
    data = stream.getvalue().encode("utf-8")
    validate(data)
    return data


def validate(data: bytes) -> dict:
    """Recheck all archived values, grade D flags and the joins used in production."""
    records = rms.parse_observations(data)
    cities = {(key, year): row for (level, key, year), row in records.items() if level == "municipality"}
    zones = {(key, year): row for (level, key, year), row in records.items() if level == "survey_zone"}
    tracts = {(key, year): row for (level, key, year), row in records.items() if level == "census_tract"}
    parents = _parents()
    crosswalk = rms.reviewed_zones()
    if parents.keys() != crosswalk.keys() or len(parents) != 1338:
        raise ValueError("Incomplete CMHC tract roster")
    if cities.keys() != {(uid, y) for uid in CSD_DIRECTORY for y in rms.RENTAL_YEARS}:
        raise ValueError("Incomplete RMS municipal observations")
    if zones.keys() != {(name, y) for name in set(crosswalk.values()) for y in rms.DIRECT_YEARS}:
        raise ValueError("Incomplete RMS zone observations")
    if any(row.rms_surveyed != (uid in cmhc.RMS_GEOIDS) for (uid, _), row in cities.items()):
        raise ValueError("Unexpected CSD coverage in CMHC survey")

    by_city = Counter()
    by_zone = Counter()
    for (uid, year), row in tracts.items():
        if row.municipality != parents.get(uid):
            raise ValueError(f"Incorrect parent of CMHC rental tract {uid}")
        by_zone[crosswalk[uid], year] += row.rental_universe
        by_city[row.municipality, year] += row.rental_universe
    if any(by_zone.get(key) != row.rental_universe for key, row in zones.items()):
        raise ValueError("CMHC tract inventory does not match zone stock")
    for key in {(uid, year) for uid in set(parents.values()) for year in rms.DIRECT_YEARS}:
        if by_city.get(key) != cities[key].rental_universe:
            raise ValueError(f"CMHC tract inventory does not match municipal stock for {key}")

    def check_archive(level, name, year, row, archived, fields):
        if any(getattr(row, field) != archived[field] for field in fields):
            raise ValueError(f"Review revised CMHC values for {name} {year}")
        flags = {field: getattr(row, field) for field, grade in row.grades if field in fields and grade == "D"}
        check_cautions(level, name, year, flags)

    legacy = json.loads((DATA / "cmhc_seed.json").read_text(encoding="utf-8"))["metrics"]
    expected = {
        (uid, y) for uid in CSD_DIRECTORY for y in range(cmhc.DEFAULT_START_YEAR, cmhc.DEFAULT_END_YEAR + 1)
    }
    if len(legacy) != len(expected) or {(row["geoid"], row["year"]) for row in legacy} != expected:
        raise ValueError("Incomplete or duplicate archived CMHC rental municipalities")
    for archived in legacy:
        uid, year = archived["geoid"], archived["year"]
        check_archive("municipality", uid, year, cities[uid, year], archived,
                      (*rms.RENT_FIELDS, "rental_universe", "rms_surveyed"))

    legacy_zones = load_zone_rms(DATA / "cmhc_zone_rms.csv")
    if legacy_zones.keys() != {(name, y) for name in set(crosswalk.values()) for y in TRACT_RENTAL_YEARS}:
        raise ValueError("Incomplete archived CMHC rental zones")
    for (name, year), archived in legacy_zones.items():
        check_archive("survey_zone", name, year, zones[name, year], archived, tuple(archived))
    counts = {
        key: row.rental_universe for key, row in tracts.items() if row.year in TRACT_RENTAL_YEARS
    }
    if counts != load_tract_rentals():
        raise ValueError("Tract rental inventory differs from the reviewed archive")
    return {
        "municipal_rows": len(cities),
        "zone_rows": len(zones),
        "tract_rows": len(tracts),
        "same_sample_changes": dict(Counter(row.same_sample_rent_change_status or "no_row"
                                            for row in cities.values())),
        "direct_tract_coverage": {
            str(year): {
                field: sum(row.year == year and getattr(row, field) is not None for row in tracts.values())
                for field in ("rental_universe", *rms.RENT_FIELDS)
            }
            for year in rms.DIRECT_YEARS
        },
    }


def verify_release() -> dict:
    """Verify the exact reviewed CSV as well as its numeric controls."""
    data = rms.PATH.read_bytes().replace(b"\r\n", b"\n")
    digest = hashlib.sha256(data).hexdigest()
    if digest != rms.SHA256:
        raise ValueError("CMHC observations differ from the reviewed rental release")
    return {"sha256": digest, **validate(data)}


def _live_reader(cache: Path | None) -> Fetch:
    """Re-use only files explicitly selected for a single resumable collection."""
    def read(table: str, centre: str, year: int) -> str:
        path = cache / f"{table}-{centre}-{year}.csv" if cache else None
        if path and path.exists():
            return path.read_bytes().decode("cp1252")
        time.sleep(cmhc.REQUEST_DELAY)
        if table.startswith("2.1.31."):
            raw = cmhc.fetch_rms_summary_csv(year, cma=centre, by_csd=table == "2.1.31.4")
        else:
            raw = cmhc.fetch_export_csv({
                "TableId": table, "GeographyId": centre, "GeographyTypeId": "3",
                "ForTimePeriod.Year": str(year), "ForTimePeriod.Month": "10", "ExportType": "csv",
                "AppliedFilters[0].Key": "dwelling_type_desc_en",
                "AppliedFilters[0].Value": "Row / Apartment",
            })
        if path:
            _report(raw, table, year)
            with path.open("xb") as f:
                f.write(raw.encode("cp1252"))
        return raw
    return read


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Compare against current HMIP exports")
    parser.add_argument("--latest", action="store_true", help="Use live exports only for the latest survey")
    parser.add_argument("--cache", type=Path, help="Optional collection directory under out")
    parser.add_argument("--output", type=Path, help="Stage a candidate in a new file under out")
    args = parser.parse_args()
    if not args.live and (args.output or args.cache or args.latest):
        parser.error("--output, --cache and --latest require --live")
    if args.latest and args.output:
        parser.error("Use the complete series to stage a release")
    for path in (args.output, args.cache):
        if path and (path.resolve() == OUT.resolve() or not path.resolve().is_relative_to(OUT.resolve())):
            parser.error("Use a path beneath the repository out directory")
    if args.output and args.output.exists():
        parser.error("Choose a new output file")
    if args.cache:
        args.cache.mkdir(parents=True, exist_ok=True)
    result = {} if args.output else verify_release()
    if args.live:
        check_cma_directory()
        check_csd_directory()
        candidate = build_release(_live_reader(args.cache), latest=args.latest)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("xb") as f:
                f.write(candidate)
            result = {"candidate_sha256": hashlib.sha256(candidate).hexdigest(), **validate(candidate)}
        elif candidate != rms.PATH.read_bytes().replace(b"\r\n", b"\n"):
            raise ValueError("Review the revised CMHC rental observations before publication")
        result["survey_years_compared"] = rms.RENTAL_YEARS[-1:] if args.latest else rms.RENTAL_YEARS
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
