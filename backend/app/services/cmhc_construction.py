"""Small, file-backed CMHC construction release. No network access on app startup."""

import csv
import hashlib
import re
from functools import cache
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
TRACT_CONSTRUCTION_PATH = DATA / "cmhc_tract_construction.csv"
LEGACY_STARTS_PATH = DATA / "cmhc_legacy_starts.csv"
GEOGRAPHY_PATH = DATA / "cmhc_construction_geography_20261223.csv"
DISCREPANCY_PATH = DATA / "cmhc_inventory_discrepancies_20261223.csv"

DISCREPANCY_SHA256 = "0b75510d9b31dfeb9950c694010033f66fe5ef53e7f0661da5694150694ee9d7"
TRACT_CONSTRUCTION_SHA256 = "af08b99a5eef2f3e646bddd498743043d9da12577dbb3e9aa1fc5ae259c602ba"
LEGACY_STARTS_SHA256 = "8237c70c434f777a9d6ffc939d5f3144ec23e270e2be6ec5eef5522ddcc7c00b"
GEOGRAPHY_SHA256 = "c14d7e0eb1d07447128b605d50f589f293d77eb0848fe75b8dc95cee70a05ceb"

TRACT_CONSTRUCTION_YEARS = frozenset({2023, 2024, 2025})
LEGACY_START_YEARS = frozenset(range(2018, 2023))
START_FIELDS = (
    "housing_starts_single", "housing_starts_semi", "housing_starts_row",
    "housing_starts_apartment", "housing_starts_total",
)
INVENTORY_FIELDS = ("units_under_construction", "unabsorbed_units")
TRACT_CONSTRUCTION_FIELDS = frozenset((*START_FIELDS[:-1], *INVENTORY_FIELDS))
GEOGRAPHY_HEADER = ("geoid", "csd_2016", "csd_2021", "ctadj", "same_boundary")
DISCREPANCY_HEADER = (
    "level", "geoid", "year", "month", "metric", "tract_sum", "published_total", "difference",
)
TRACT_ID = re.compile(r"(?:532|535|537)[0-9]{4}\.[0-9]{2}")
Counts = dict[tuple[str, int], dict[str, int]]


def audited_rows(path: Path, digest: str, header: tuple[str, ...]):
    """Pin the complete reviewed release, including rows with measured zeroes."""
    data = path.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"{path.name} differs from the audited construction release")
    reader = csv.reader(data.decode("ascii").splitlines(), strict=True)
    if tuple(next(reader, ())) != header:
        raise ValueError(f"Invalid {path.name} header")
    for row in reader:
        if len(row) != len(header):
            raise ValueError(f"Invalid {path.name} row {reader.line_num}")
        yield row


@cache
def _legacy_matches() -> tuple[frozenset[str], frozenset[str]]:
    """An unadjusted population is insufficient evidence of an identical boundary."""
    eligible, identical = set(), set()
    for uid, old, new, adjusted, same in audited_rows(GEOGRAPHY_PATH, GEOGRAPHY_SHA256, GEOGRAPHY_HEADER):
        if old and old == new and adjusted == "0":
            eligible.add(uid)
            if same == "1":
                identical.add(uid)
    return frozenset(eligible), frozenset(identical)


def same_boundary(geoid: str) -> bool:
    """Whether this earlier tract also matches the 2021 digital footprint."""
    return geoid in _legacy_matches()[1]


def _read_counts(path: Path, digest: str, years: frozenset[int], fields: tuple[str, ...]) -> Counts:
    values: Counts = {}
    for uid, year, *raw in audited_rows(path, digest, ("geoid", "year", *fields)):
        if (not TRACT_ID.fullmatch(uid) or not year.isdigit() or int(year) not in years
                or any(not count.isdigit() for count in raw)):
            raise ValueError(f"Invalid construction observation for {uid}/{year}")
        key = uid, int(year)
        counts = list(map(int, raw))
        if key in values or sum(counts[:4]) != counts[4]:
            raise ValueError(f"Duplicate or inconsistent starts for {uid}/{year}")
        values[key] = dict(zip(fields, counts, strict=True))
    return values


def load_tract_construction(path: Path = TRACT_CONSTRUCTION_PATH) -> Counts:
    """Annual starts by type and the two December inventory counts, never a monthly sum."""
    rows = _read_counts(path, TRACT_CONSTRUCTION_SHA256, TRACT_CONSTRUCTION_YEARS, START_FIELDS + INVENTORY_FIELDS)
    if len({uid for uid, _ in rows}) != 1338 or len(rows) != 1338 * len(TRACT_CONSTRUCTION_YEARS):
        raise ValueError("Incomplete 2023–25 CMHC construction coverage")
    return rows


def load_legacy_starts(path: Path = LEGACY_STARTS_PATH) -> Counts:
    """Published starts and December inventories on eligible 2016 tract identifiers."""
    rows = _read_counts(path, LEGACY_STARTS_SHA256, LEGACY_START_YEARS, START_FIELDS + INVENTORY_FIELDS)
    expected, _ = _legacy_matches()
    if {uid for uid, _ in rows} != expected or len(rows) != len(expected) * len(LEGACY_START_YEARS):
        raise ValueError("Incomplete or incompatible 2018–22 CMHC starts coverage")
    return rows


@cache
def monthly_inventory_discrepancies() -> frozenset[tuple[str, str, int, int, str, int, int, int]]:
    """Keep the two published series intact. Difference is tract sum minus area total."""
    records, seen = set(), set()
    for level, uid, year, month, metric, total, published, difference in audited_rows(
            DISCREPANCY_PATH, DISCREPANCY_SHA256, DISCREPANCY_HEADER):
        key = level, uid, int(year), int(month), metric
        counts = int(total), int(published), int(difference)
        if (key in seen or not uid.isdigit() or len(uid) != {"CMA": 3, "CSD": 7}.get(level)
                or key[2] not in TRACT_CONSTRUCTION_YEARS or not 1 <= key[3] <= 12
                or metric not in INVENTORY_FIELDS or min(counts[:2]) < 0
                or counts[2] == 0 or counts[2] != counts[0] - counts[1]):
            raise ValueError(f"Invalid inventory control difference for {key}")
        seen.add(key)
        records.add((*key, *counts))
    return frozenset(records)


@cache
def _december_index():
    # Reused for all map features, including hundreds sharing a municipality.
    # The only cache keys come from the reviewed source, never request input.
    index = {}
    for row in sorted(monthly_inventory_discrepancies()):
        if row[3] == 12:
            index.setdefault((row[1], row[2]), []).append(row)
    return index


def inventory_discrepancies(geoid: str, year: int) -> list[dict[str, str | int]]:
    """December differences for the specified municipality or metro, never another period."""
    if (type(year) is not int or year not in TRACT_CONSTRUCTION_YEARS
            or not isinstance(geoid, str) or len(geoid) not in (3, 7) or not geoid.isdigit()):
        return []
    return [
        dict(zip(DISCREPANCY_HEADER, row, strict=True))
        for row in _december_index().get((geoid, year), ())
    ]
