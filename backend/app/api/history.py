"""Annual CMHC series using the same geography, allocation and source rules as compare."""

from collections import defaultdict
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session, load_only

from app.api.routes import TRACT_ZONE_CROSSWALK, resolve_year, serialize_cmhc_metric
from app.db.session import get_db
from app.models import CmhcMetric, CmhcTractMetric, Geography, Metric
from app.services.cmhc_allocations import CMHC_REAL_TRACT_METRICS, build_tract_count_allocations

router = APIRouter(prefix="/api", tags=["civic data"])

# Keep a slot even if an entire survey year is missing. Extend only after
# validating the next complete calendar year and October rental survey.
HISTORY_YEARS = tuple(range(2018, 2026))
GeographyType = Literal["municipality", "census_tract"]
CountSource = Literal["official", "estimated_parent", "estimated"]
RentalSource = Literal["municipality", "survey_zone", "inherited_municipality"]


class HistoryObservation(BaseModel):
    year: int
    housing_starts_total: int | None = None
    housing_completions: int | None = None
    vacancy_rate: float | None = None
    average_rent_total: float | None = None
    starts_source: CountSource | None = None
    completions_source: CountSource | None = None
    vacancy_rate_source: RentalSource | None = None
    average_rent_total_source: RentalSource | None = None
    survey_zone: str | None = None


class HistoryItem(BaseModel):
    geoid: str
    name: str
    type: GeographyType
    county: str | None
    observations: list[HistoryObservation]


class HistoryResponse(BaseModel):
    years: tuple[int, ...]
    items: list[HistoryItem]


def _tract_inputs(db: Session, counties: set[str], census_year: int):
    """Load all siblings for each requested municipality to conserve its totals."""
    parents = dict(
        db.query(Geography.name, Geography.geoid)
        .filter(Geography.type == "municipality", Geography.name.in_(counties))
        .all()
    )
    sibling_filters = (Geography.type == "census_tract", Geography.county.in_(counties))
    siblings = (
        db.query(Geography, Metric)
        .join(Metric, Metric.geoid == Geography.geoid)
        .filter(*sibling_filters, Metric.year == census_year)
        .options(
            load_only(Geography.geoid, Geography.county),
            load_only(Metric.renter_households),
        )
        .all()
    )
    published = defaultdict(dict)
    rows = (
        db.query(
            CmhcTractMetric.year,
            CmhcTractMetric.geoid,
            CmhcTractMetric.housing_starts_total,
            CmhcTractMetric.housing_starts_total_source,
            CmhcTractMetric.housing_completions,
            CmhcTractMetric.housing_completions_source,
        )
        .join(Geography, Geography.geoid == CmhcTractMetric.geoid)
        .filter(*sibling_filters, CmhcTractMetric.year.in_(HISTORY_YEARS))
    )
    for row in rows:
        published[row.year][row.geoid] = row
    return parents, siblings, published


@router.get("/history")
def cmhc_history(
    request: Request,
    ids: str = Query(
        max_length=65,
        pattern=r"^[0-9]{7}(?:\.[0-9]{2})?(?:,[0-9]{7}(?:\.[0-9]{2})?){0,5}$",
        description="One to six unique, comma-separated geography IDs in display order.",
    ),
    geography_type: GeographyType = Query(alias="type"),
    db: Session = Depends(get_db),
) -> HistoryResponse:
    """Return annual starts and completions and October rental observations."""
    ordered_ids = ids.split(",")
    if len(set(ordered_ids)) != len(ordered_ids) or any(
        len(request.query_params.getlist(key)) != 1 for key in ("type", "ids")
    ):
        raise HTTPException(422, "Provide one type and one list of unique geography IDs.")

    census_year = resolve_year(db, None)
    areas = (
        db.query(Geography.geoid, Geography.name, Geography.county)
        .join(Metric, Metric.geoid == Geography.geoid)
        .filter(
            Geography.type == geography_type,
            Geography.geoid.in_(ordered_ids),
            Metric.year == census_year,
        )
        .all()
    )
    if len(areas) != len(ordered_ids):
        raise HTTPException(404, "One or more geographies were not found at this level.")

    items = {
        area.geoid: HistoryItem(**area._mapping, type=geography_type, observations=[])
        for area in areas
    }
    tract = geography_type == "census_tract"
    parent_ids = ordered_ids
    if tract:
        counties = {area.county for area in areas if area.county}
        parents, siblings, published = _tract_inputs(db, counties, census_year)
        parent_ids = list(parents.values())

    municipal = defaultdict(dict)
    for row in db.query(CmhcMetric).filter(
        CmhcMetric.geoid.in_(parent_ids), CmhcMetric.year.in_(HISTORY_YEARS)
    ):
        municipal[row.year][row.geoid] = row

    for year in HISTORY_YEARS:
        if tract:
            allocations = build_tract_count_allocations(
                siblings, parents, municipal[year], published[year],
                metric_keys=CMHC_REAL_TRACT_METRICS,
            )
        for item in items.values():
            parent = parents.get(item.county) if tract else item.geoid
            cmhc = municipal[year].get(parent)
            if cmhc is None:
                item.observations.append(HistoryObservation(year=year))
                continue
            values = serialize_cmhc_metric(
                cmhc,
                tract_inherited=tract,
                allocated_counts=allocations.get(item.geoid) if tract else None,
                real_tract=published[year].get(item.geoid) if tract else None,
                zone_name=TRACT_ZONE_CROSSWALK.get(item.geoid) if tract else None,
            )
            for key, source in (
                ("housing_starts_total", "starts_source"),
                ("housing_completions", "completions_source"),
                ("average_rent_total", "average_rent_total_source"),
                ("vacancy_rate", "vacancy_rate_source"),
            ):
                if values[key] is None:
                    values[source] = None
            item.observations.append(HistoryObservation.model_validate(values))

    return HistoryResponse(years=HISTORY_YEARS, items=[items[key] for key in ordered_ids])
