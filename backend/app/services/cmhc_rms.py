"""Reviewed CMHC Rental Market Survey observations.

The October survey is available independently of year-end construction.
The existing municipal series remains the source for earlier municipal
values. This snapshot adds their grades, the same-sample changes, direct
tract values, bedroom-specific zone context and the latest survey.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass
from functools import lru_cache
from math import isfinite
from pathlib import Path
from types import MappingProxyType
from typing import Any, ClassVar, Literal, Mapping

from app.services.cmhc_rentals import TRACT_ID, load_tract_zone_crosswalk

RENTAL_YEARS = tuple(range(2018, 2027))
DIRECT_YEARS = tuple(range(2023, 2027))
PATH = Path(__file__).resolve().parents[1] / "data/cmhc_rms_observations.csv"
SHA256 = "06a8aa3243e6a00476dc7dc74c425de01c134ffd53b979dcd8324f333db16cf9"
CROSSWALK_SHA256 = "2c650f708f30b34feb6a407f411bdc10b21656c3b75fad3d6d5a892963cd967a"
BEDROOMS = ("average_rent_bachelor", "average_rent_1br", "average_rent_2br", "average_rent_3br_plus")
RENT_FIELDS = ("vacancy_rate", "average_rent_total", *BEDROOMS)
CHANGE = "same_sample_rent_change_pct"
MEASURES = (*RENT_FIELDS, CHANGE)
HEADER = (
    "level", "area", "municipality", "year", "rental_universe",
    *(column for field in MEASURES for column in (field, f"{field}_grade")),
)
ChangeStatus = Literal["published", "not_significant", "suppressed"]
Grade = Literal["A", "B", "C", "D"]


@dataclass(frozen=True, slots=True)
class RmsRow:
    geoid: str
    year: int
    municipality: str
    rental_universe: int | None = None
    vacancy_rate: float | None = None
    average_rent_total: int | None = None
    average_rent_bachelor: int | None = None
    average_rent_1br: int | None = None
    average_rent_2br: int | None = None
    average_rent_3br_plus: int | None = None
    same_sample_rent_change_pct: float | None = None
    same_sample_rent_change_status: ChangeStatus | None = None
    grades: tuple[tuple[str, Grade], ...] = ()
    suppressed: tuple[str, ...] = ()

    @property
    def rms_surveyed(self) -> bool:
        return self.rental_universe is not None

    # Match the read-only CmhcMetric interface without manufacturing a
    # calendar year or assigning zero to any field outside this survey.
    turnover_rate: ClassVar[None] = None
    availability_rate: ClassVar[None] = None
    housing_starts_total: ClassVar[None] = None
    housing_starts_single: ClassVar[None] = None
    housing_starts_semi: ClassVar[None] = None
    housing_starts_row: ClassVar[None] = None
    housing_starts_apartment: ClassVar[None] = None
    housing_completions: ClassVar[None] = None
    units_under_construction: ClassVar[None] = None
    unabsorbed_units: ClassVar[None] = None


def read_measure(field: str, value: str, grade: str) -> int | float | None:
    """A suppressed estimate or a non-significant change has no grade."""
    if value == "**" or (field == CHANGE and value == "++"):
        if grade:
            raise ValueError(f"Unexpected grade for {field} {value}")
        return None
    if grade not in ("A", "B", "C", "D"):
        raise ValueError(f"Missing or invalid grade for {field}")
    if field in ("vacancy_rate", CHANGE):
        if re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", value):
            number = float(value)
            if isfinite(number) and (number >= -100 if field == CHANGE else 0 <= number <= 100):
                return number
    elif field in RENT_FIELDS and re.fullmatch(r"[1-9][0-9]*", value):
        return int(value)
    raise ValueError(f"Invalid CMHC {field} observation {value!r}")


def _parse_row(fields: list[str]) -> tuple[str, RmsRow]:
    if len(fields) != len(HEADER):
        raise ValueError("Incorrect number of CMHC rental columns")
    level, area, municipality, year, units = fields[:5]
    if (not re.fullmatch(r"[0-9]{4}", year) or int(year) not in RENTAL_YEARS
            or (level != "municipality" and int(year) not in DIRECT_YEARS)):
        raise ValueError("Invalid CMHC rental period")
    if level == "municipality":
        valid = area == municipality and re.fullmatch(r"35[0-9]{5}", area)
    elif level == "census_tract":
        valid = TRACT_ID.fullmatch(area) and re.fullmatch(r"35[0-9]{5}", municipality)
    elif level == "survey_zone":
        valid = not municipality and area and area == area.strip()
    else:
        valid = False
    if not valid:
        raise ValueError(f"Invalid CMHC rental geography {level} {area!r}")
    if level == "municipality" and not any(fields[4:]):
        # A municipality with no published survey row has no observations.
        return level, RmsRow(area, int(year), municipality)
    if not re.fullmatch(r"[1-9][0-9]*", units):
        raise ValueError("Missing or invalid CMHC rental stock")
    values, grades, suppressed = {}, [], []
    for field, raw, grade in zip(MEASURES, fields[5::2], fields[6::2], strict=True):
        if field == CHANGE and level != "municipality":
            if raw or grade:
                raise ValueError("Same-sample change is only available for municipalities")
            continue
        values[field] = read_measure(field, raw, grade)
        if grade:
            grades.append((field, grade))
        if field == CHANGE:
            values["same_sample_rent_change_status"] = {
                "++": "not_significant", "**": "suppressed"
            }.get(raw, "published")
        elif raw == "**":
            suppressed.append(field)
    return level, RmsRow(
        area, int(year), municipality, int(units),
        grades=tuple(grades), suppressed=tuple(suppressed), **values,
    )


Key = tuple[str, str, int]


def parse_observations(data: bytes) -> dict[Key, RmsRow]:
    reader = csv.reader(io.StringIO(data.decode("utf-8")), strict=True)
    if tuple(next(reader, [])) != HEADER:
        raise ValueError("Invalid CMHC rental observation header")
    observations = {}
    for fields in reader:
        level, row = _parse_row(fields)
        key = level, row.geoid, row.year
        if key in observations:
            raise ValueError(f"Duplicate CMHC rental observation {key}")
        observations[key] = row
    if not observations:
        raise ValueError("Empty CMHC rental observations")
    return observations


@lru_cache(maxsize=1)
def _observations() -> dict[Key, RmsRow]:
    data = PATH.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("CMHC observations differ from the reviewed rental release")
    return parse_observations(data)


@lru_cache(maxsize=1)
def reviewed_zones() -> Mapping[str, str]:
    path = PATH.with_name("cmhc_tract_zone_crosswalk.csv")
    if hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest() != CROSSWALK_SHA256:
        raise ValueError("Review CMHC survey-zone assignments with the rental release")
    return MappingProxyType(load_tract_zone_crosswalk(path))


def tract_rental(geoid: str, year: int) -> RmsRow | None:
    """An omitted tract has no published count, even when a zone rent exists."""
    return _observations().get(("census_tract", geoid, year))


def municipal_rental(geoid: str, year: int) -> RmsRow | None:
    return _observations().get(("municipality", geoid, year))


@lru_cache(maxsize=len(RENTAL_YEARS))
def _cities(year: int) -> dict[str, RmsRow]:
    return {
        area: row for (level, area, period), row in _observations().items()
        if level == "municipality" and year == period
    }


def municipal_rentals(year: int) -> dict[str, RmsRow]:
    """Each caller can safely merge a cached year's observations with its own rows."""
    return _cities(year).copy()


def apply_rentals(
    result: dict[str, Any], municipality: str, tract_geoid: str | None = None,
) -> None:
    """Resolve each metric separately. Keep only the actual source's grade.

    The caller supplies the current municipal row and any legacy zone
    overrides. A municipal average can differ from the reviewed data after
    a local edit. Never attach a published grade or change to such a value.
    """
    year = result.get("rental_year", result["year"])
    inherited = tract_geoid is not None or result.get("other_rms_source") == "inherited_municipality"
    city = municipal_rental(municipality, year)
    own = None if inherited else city
    zone = None
    if inherited:
        zone_name = result.get("survey_zone")
        if tract_geoid and year in DIRECT_YEARS:
            # Crosswalk validated against corresponding CMHC and Census IDs.
            zone_name = reviewed_zones().get(tract_geoid)
            result["survey_zone"] = zone_name
            own = tract_rental(tract_geoid, year)
            if own and own.municipality != municipality:
                raise ValueError(f"CMHC rental tract {tract_geoid} belongs to another municipality")
            # The observed tracts exhaust the municipal stock. No allocation
            # or implied zero is permitted for an omitted tract.
            result["rental_universe"] = own.rental_universe if own else None
            result["rental_universe_source"] = "official" if own else None
        if zone_name:
            zone = _observations().get(("survey_zone", zone_name, year))

    observed = {"municipality": city, "inherited_municipality": city, "survey_zone": zone, "official": own}
    grades = {}
    for field in RENT_FIELDS:
        source_key = f"{field}_source"
        value = result.get(field)
        source = result.get(source_key) or ("inherited_municipality" if inherited else "municipality")
        if inherited and source == "municipality":
            source = "inherited_municipality"
        if tract_geoid and year in DIRECT_YEARS:
            if own and getattr(own, field) is not None:
                value, source = getattr(own, field), "official"
            elif zone and getattr(zone, field) is not None:
                value, source = getattr(zone, field), "survey_zone"
            elif source in ("survey_zone", "official"):
                # The earlier zone/source may belong to a different year.
                value, source = getattr(city, field, None), "inherited_municipality"
        result[field] = value
        result[source_key] = source if value is not None else None
        row = observed.get(source)
        if value is not None and row and value == getattr(row, field):
            grades[field] = dict(row.grades)[field]

    result[CHANGE] = None
    result["same_sample_rent_change_status"] = None
    if (not inherited and city and city.rms_surveyed
            and result.get("rental_universe") == city.rental_universe
            and result["average_rent_total"] == city.average_rent_total):
        result[CHANGE] = city.same_sample_rent_change_pct
        result["same_sample_rent_change_status"] = city.same_sample_rent_change_status
        if result[CHANGE] is not None:
            grades[CHANGE] = dict(city.grades)[CHANGE]
    # A selected tract may have a suppressed rent and a visible zone rent.
    # An omitted tract has no survey row, so nothing is marked suppressed.
    result["rms_suppressed"] = sorted(
        field for field in (own.suppressed if own else ())
        if inherited or result[field] is None
    )
    result["rms_grades"] = grades
    result["rms_cautions"] = sorted(field for field, grade in grades.items() if grade == "D")
