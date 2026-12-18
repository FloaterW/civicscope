"""Validated CMHC rental observations and survey-zone assignments."""

import csv
import re
from collections import Counter
from math import isfinite
from pathlib import Path

# Only these years have reviewed tract identities and independent metro,
# survey-zone and municipal reconciliations. An absent row is not a zero.
TRACT_RENTAL_YEARS = (2023, 2024, 2025)
TRACT_RENTAL_PATH = Path(__file__).resolve().parents[1] / "data/cmhc_tract_rms.csv"
TRACT_ID = re.compile(r"(?:532|535|537)\d{4}\.\d{2}")
ZoneRates = dict[tuple[str, int], dict[str, float | None]]


def load_tract_zone_crosswalk(path: Path) -> dict[str, str]:
    """Keep assignments unique within each metropolitan survey area."""
    assignments, zone_codes, zone_names = {}, {}, {}
    with path.open(encoding="utf-8", newline="") as stream:
        rows = csv.reader(stream, strict=True)
        if next(rows, []) != ["geoid", "zone_code", "zone_name", "match_type"]:
            raise ValueError("Invalid CMHC crosswalk header")
        for geoid, code, name, match in rows:
            key = geoid[:3], code
            if (not TRACT_ID.fullmatch(geoid) or not re.fullmatch(r"\d{2}", code)
                    or not name.strip() or name != name.strip() or match != "direct"
                    or geoid in assignments or zone_codes.get(key, name) != name
                    or zone_names.get(name, key) != key):
                raise ValueError(f"Invalid or duplicate CMHC tract assignment for {geoid}")
            assignments[geoid] = name
            zone_codes[key] = name
            zone_names[name] = key
    if not assignments:
        raise ValueError("Empty CMHC tract crosswalk")
    return assignments


def _zone_number(value: str, *, rate=False) -> float:
    if not re.fullmatch(r"\d+(?:\.\d+)?" if rate else r"\d+(?:\.0+)?", value):
        raise ValueError("Malformed CMHC zone observation")
    parsed = float(value)
    if not isfinite(parsed) or (rate and parsed > 100):
        raise ValueError("Invalid CMHC zone observation")
    return parsed


def load_zone_rms(path: Path) -> ZoneRates:
    """A blank field is a survey gap. Malformed observations must fail validation."""
    rates: ZoneRates = {}
    with path.open(encoding="utf-8", newline="") as stream:
        rows = csv.reader(stream, strict=True)
        if next(rows, []) != ["zone_name", "year", "vacancy_rate", "average_rent_total", "rental_universe"]:
            raise ValueError("Invalid CMHC zone header")
        for name, year, vacancy, rent, count in rows:
            if (not name.strip() or name != name.strip()
                    or not re.fullmatch(r"\d{4}", year) or int(year) not in TRACT_RENTAL_YEARS
                    or (name, int(year)) in rates):
                raise ValueError(f"Invalid or duplicate CMHC zone observation for {name}/{year}")
            rates[name, int(year)] = {
                "vacancy_rate": _zone_number(vacancy, rate=True) if vacancy else None,
                "average_rent_total": _zone_number(rent) if rent else None,
                "rental_universe": _zone_number(count),
            }
    if not rates:
        raise ValueError("Empty CMHC zone observations")
    return rates


def reconcile_zone_counts(assignments: dict[str, str], rates: ZoneRates, rentals: dict[tuple[str, int], int]) -> None:
    """Every in-scope zone is completely covered by the current tract roster."""
    expected = {(name, year) for name in set(assignments.values()) for year in TRACT_RENTAL_YEARS}
    if rates.keys() != expected:
        raise ValueError("Incomplete CMHC zone observations")
    totals = Counter()
    for (geoid, year), count in rentals.items():
        if geoid not in assignments:
            raise ValueError(f"Missing CMHC survey zone for {geoid}")
        totals[assignments[geoid], year] += count
    if any(totals.get(key) != row["rental_universe"] for key, row in rates.items()):
        raise ValueError("Tract rental counts do not reconcile with CMHC zones")


def load_tract_rentals(path: Path = TRACT_RENTAL_PATH) -> dict[tuple[str, int], int]:
    values = {}
    with path.open(encoding="utf-8", newline="") as stream:
        rows = csv.reader(stream, strict=True)
        if next(rows, []) != ["geoid", "year", "rental_universe"]:
            raise ValueError("Invalid CMHC tract rental header")
        for geoid, year, units in rows:
            if (not TRACT_ID.fullmatch(geoid)
                    or not re.fullmatch(r"\d{4}", year) or int(year) not in TRACT_RENTAL_YEARS
                    or not re.fullmatch(r"\d+", units)):
                raise ValueError(f"Invalid CMHC tract rental record for {geoid}/{year}")
            key = geoid, int(year)
            if key in values:
                raise ValueError(f"Duplicate CMHC tract rental record for {geoid}/{year}")
            values[key] = int(units)
    if {year for _, year in values} != set(TRACT_RENTAL_YEARS):
        raise ValueError("Missing CMHC tract rental year")
    return values
