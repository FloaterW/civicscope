"""Annual CMHC series using the same geography, allocation and source rules as compare."""

from collections import defaultdict
from typing import Annotated, Literal, Self

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.orm import Session, load_only

from app.api.routes import (
    CMHC_SOURCE_FIELDS, SURVEY_ONLY_YEAR, TRACT_ZONE_CROSSWALK, resolve_year, serialize_cmhc_metric,
)
from app.db.session import get_db
from app.models import CmhcMetric, CmhcTractMetric, Geography, Metric
from app.services.cmhc_allocations import (
    CMHC_REAL_TRACT_METRICS, INVENTORY, START_TYPES, build_tract_count_allocations,
)
from app.services.cmhc_rms import (
    CHANGE, MEASURES, RENT_FIELDS, RENTAL_YEARS, ChangeStatus, Grade, municipal_rentals,
)

router = APIRouter(prefix="/api", tags=["civic data"])

# Keep gaps in either survey. A new October release does not imply a full
# year of construction. Older clients reject unrecognized historical periods.
HISTORY_YEARS = RENTAL_YEARS
CONSTRUCTION_YEARS = tuple(y for y in HISTORY_YEARS if y < SURVEY_ONLY_YEAR)
GeographyType = Literal["municipality", "census_tract"]
CountSource = Literal["official", "estimated_parent", "estimated"]
RentalSource = Literal["official", "municipality", "survey_zone", "inherited_municipality"]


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
    construction_boundary_match: bool | None = None
    rms_cautions: tuple[Literal["vacancy_rate", "average_rent_total", "same_sample_rent_change_pct"], ...] = ()
    rms_grades: dict[str, Grade] = Field(default_factory=dict)
    rms_suppressed: tuple[Literal["vacancy_rate", "average_rent_total"], ...] = ()
    same_sample_rent_change_pct: float | None = None
    same_sample_rent_change_status: ChangeStatus | None = None


Count = Annotated[int, Field(ge=0)]
Rent = Annotated[float, Field(ge=0)]
RentalMeasure = Literal[*RENT_FIELDS]
GradedMeasure = Literal[*MEASURES]


class InventoryDiscrepancy(BaseModel):
    """The separately published December totals, in the map's own units and sign."""

    model_config = ConfigDict(strict=True, extra="forbid")

    level: Literal["CSD", "CMA"]
    geoid: str
    year: int
    month: Literal[12]
    metric: Literal["units_under_construction", "unabsorbed_units"]
    tract_sum: Count
    published_total: Count
    difference: int

    @model_validator(mode="after")
    def validate_difference(self) -> Self:
        size = 7 if self.level == "CSD" else 3
        if len(self.geoid) != size or not self.geoid.isascii() or not self.geoid.isdigit():
            raise ValueError("Invalid CMHC control geography")
        if not self.difference or self.tract_sum - self.published_total != self.difference:
            raise ValueError("Inconsistent CMHC inventory difference")
        return self


class ExtendedHistoryObservation(HistoryObservation):
    """Full source detail is opt-in. Never coerce suppressed cells or fractional counts."""

    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    housing_starts_total: Count | None = None
    housing_completions: Count | None = None
    vacancy_rate: Annotated[float, Field(ge=0, le=100)] | None = None
    average_rent_total: Rent | None = None
    rental_universe: Count | None = None
    rental_universe_source: Literal["official", "estimated"] | None = None
    average_rent_bachelor: Rent | None = None
    average_rent_1br: Rent | None = None
    average_rent_2br: Rent | None = None
    average_rent_3br_plus: Rent | None = None
    average_rent_bachelor_source: RentalSource | None = None
    average_rent_1br_source: RentalSource | None = None
    average_rent_2br_source: RentalSource | None = None
    average_rent_3br_plus_source: RentalSource | None = None
    housing_starts_single: Count | None = None
    housing_starts_semi: Count | None = None
    housing_starts_row: Count | None = None
    housing_starts_apartment: Count | None = None
    housing_starts_single_source: Literal["official"] | None = None
    housing_starts_semi_source: Literal["official"] | None = None
    housing_starts_row_source: Literal["official"] | None = None
    housing_starts_apartment_source: Literal["official"] | None = None
    units_under_construction: Count | None = None
    unabsorbed_units: Count | None = None
    units_under_construction_source: Literal["official"] | None = None
    unabsorbed_units_source: Literal["official"] | None = None
    inventory_discrepancies: list[InventoryDiscrepancy] = Field(default_factory=list)
    rms_cautions: list[GradedMeasure] = Field(default_factory=list)
    rms_grades: dict[GradedMeasure, Grade] = Field(default_factory=dict)
    rms_suppressed: list[RentalMeasure] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_observations(self) -> Self:
        if self.year not in HISTORY_YEARS:
            raise ValueError("Unknown CMHC history year")
        for field, source in CMHC_SOURCE_FIELDS.items():
            if (getattr(self, field) is None) != (getattr(self, source) is None):
                raise ValueError(f"Inconsistent source for {field}")
        parts = [getattr(self, key) for key in START_TYPES]
        if any(n is not None for n in parts) and (
            None in parts or self.starts_source != "official" or sum(parts) != self.housing_starts_total
        ):
            raise ValueError("Starts by type disagree with the published headline")
        if self.year == SURVEY_ONLY_YEAR and (
            self.housing_starts_total is not None or self.housing_completions is not None
            or any(getattr(self, key) is not None for key in INVENTORY)
            or self.inventory_discrepancies or self.construction_boundary_match is not None
        ):
            raise ValueError("Construction counts are unavailable for this survey year")
        if any(d.year != self.year for d in self.inventory_discrepancies):
            raise ValueError("Inventory disclosure belongs to a different year")
        if self.rms_cautions != sorted(k for k, grade in self.rms_grades.items() if grade == "D"):
            raise ValueError("CMHC cautions disagree with reliability grades")
        if any(getattr(self, field) is None for field in self.rms_grades):
            raise ValueError("CMHC reliability grade without a published measure")
        if (self.same_sample_rent_change_status == "published") != (self.same_sample_rent_change_pct is not None):
            raise ValueError("Inconsistent same-building change status")
        return self


class HistoryItem(BaseModel):
    geoid: str
    name: str
    type: GeographyType
    county: str | None
    observations: list[HistoryObservation]


class HistoryResponse(BaseModel):
    years: tuple[int, ...]
    construction_years: tuple[int, ...] = CONSTRUCTION_YEARS
    items: list[HistoryItem]


class ExtendedHistoryItem(HistoryItem):
    observations: list[ExtendedHistoryObservation]


class ExtendedHistoryResponse(HistoryResponse):
    items: list[ExtendedHistoryItem]


def _observation(values: dict, extended: bool) -> HistoryObservation:
    if extended:
        # The map also carries unrelated measures and internal display flags.
        fields = ExtendedHistoryObservation.model_fields
        return ExtendedHistoryObservation.model_validate({key: values[key] for key in fields})
    visible = ("vacancy_rate", "average_rent_total", CHANGE)
    for key in ("rms_cautions", "rms_suppressed"):
        values[key] = [field for field in values[key] if field in visible]
    values["rms_grades"] = {key: grade for key, grade in values["rms_grades"].items() if key in visible}
    return HistoryObservation.model_validate(values)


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
        .filter(*sibling_filters, CmhcTractMetric.year.in_(CONSTRUCTION_YEARS))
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
    detail: Literal["standard", "extended"] = Query(
        default="standard", description="Include stock, bedroom rents, starts by type and December inventories.",
    ),
    db: Session = Depends(get_db),
) -> ExtendedHistoryResponse | HistoryResponse:
    """Return annual construction and October rental observations for up to six areas."""
    extended = detail == "extended"
    if len(request.query_params.getlist("detail")) > 1:
        raise HTTPException(422, "Provide a single history detail level.")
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

    item_type = ExtendedHistoryItem if extended else HistoryItem
    observation_type = ExtendedHistoryObservation if extended else HistoryObservation
    items = {
        area.geoid: item_type(**area._mapping, type=geography_type, observations=[])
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
        CmhcMetric.geoid.in_(parent_ids), CmhcMetric.year.in_(CONSTRUCTION_YEARS)
    ):
        municipal[row.year][row.geoid] = row

    years = (CONSTRUCTION_YEARS if request.query_params.get("data_revision") in {
        "shared-boundaries-20261218", "cmhc-transit-20261213"
    } else HISTORY_YEARS)
    if SURVEY_ONLY_YEAR in years:
        municipal[SURVEY_ONLY_YEAR] = municipal_rentals(SURVEY_ONLY_YEAR)
    for year in years:
        if tract:
            allocations = build_tract_count_allocations(
                siblings, parents, municipal[year], published[year],
                metric_keys=CMHC_REAL_TRACT_METRICS,
            )
        for item in items.values():
            parent = parents.get(item.county) if tract else item.geoid
            cmhc = municipal[year].get(parent)
            if cmhc is None:
                item.observations.append(observation_type(year=year))
                continue
            values = serialize_cmhc_metric(
                cmhc,
                tract_inherited=tract,
                tract_geoid=item.geoid if tract else None,
                allocated_counts=allocations.get(item.geoid) if tract else None,
                real_tract=published[year].get(item.geoid) if tract else None,
                zone_name=TRACT_ZONE_CROSSWALK.get(item.geoid) if tract else None,
            )
            item.observations.append(_observation(values, extended))

    response_type = ExtendedHistoryResponse if extended else HistoryResponse
    return response_type(years=years, items=[items[key] for key in ordered_ids])
