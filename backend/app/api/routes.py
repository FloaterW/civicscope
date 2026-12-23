from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Any, Literal, Mapping

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import Text, cast, func, or_
from sqlalchemy.orm import Session, load_only

from app.db.session import get_db
from app.models import CmhcMetric, CmhcTractMetric, Geography, Metric
from app.schemas.responses import GeographiesListResponse, GeographyResponse
from app.services.cmhc_allocations import (
    INVENTORY,
    START_TYPES,
    CMHC_COUNT_METRICS,
    CMHC_REAL_TRACT_METRICS,
    TRACT_RENTALS,
    build_tract_count_allocations,
)
from app.services.cmhc_construction import inventory_discrepancies
from app.services.cmhc_rentals import (
    TRACT_RENTAL_YEARS, load_tract_zone_crosswalk, load_zone_rms, reconcile_zone_counts,
)
from app.services.cmhc_rms import (
    BEDROOMS, RENTAL_YEARS, RENT_FIELDS, RmsRow, apply_rentals, municipal_rental, municipal_rentals,
)
from app.services.construction_sources import set_construction_sources
from app.services import population
from app.services.geojson import compact_geometry
from app.services.map_boundaries import area_signature, map_boundary, matching_display
from app.services.metric_calculations import (
    CMHC_METRICS,
    TRANSIT_METRICS,
    VALID_METRICS,
    build_metric_quality,
    is_cmhc_metric,
    is_low_denominator_growth,
    metric_value,
    normalize_metric_name,
    resolve_rent_burden,
)
from app.services.postgis import load_postgis_map_geometries
from app.services.summary import build_summary
from app.services.transit_provenance import (
    load_transit_manifest,
    load_transit_routes,
    transit_data_quality,
    transit_data_source,
)

router = APIRouter(prefix="/api", tags=["civic data"])


@router.get("/data-status")
def data_status(detail: Literal["standard", "extended"] = "standard", db: Session = Depends(get_db)):
    from app.services.data_status import build_data_status
    return JSONResponse(build_data_status(db, extended=detail == "extended"), headers={"Cache-Control": "no-store"})

DEFAULT_GEOGRAPHY_TYPE = "municipality"
SUPPORTED_GEOGRAPHY_TYPES = {"municipality", "census_tract"}

def _geojson_response(request: Request, body: bytes) -> Response:
    # Weak validators are shared by compressed and identity encodings. Compare
    # the current content, never just a year or a deployment version.
    tag = '"' + hashlib.sha256(body).hexdigest() + '"'
    headers = {"ETag": f"W/{tag}", "Vary": "Accept-Encoding"}
    validators = request.headers.get("if-none-match", "").split(",")
    if any(candidate.strip().removeprefix("W/") in {tag, "*"} for candidate in validators):
        return Response(status_code=304, headers=headers)
    return Response(content=body, media_type="application/json", headers=headers)


_transit_build_lock = Lock()


def _route_bytes(detail: str) -> bytes:
    # lru_cache can run the first load more than once during a burst. Only
    # one request should materialize the full transit geometry at a time.
    with _transit_build_lock:
        return _encoded_routes(detail)


@lru_cache(maxsize=2)
def _encoded_routes(detail: str) -> bytes:
    # The overlay and manifest are immutable packaged files for this process.
    payload = load_transit_routes()
    payload["metadata"] = load_transit_manifest()
    if detail == "display":
        payload["features"] = [
            {**feature, "geometry": compact_geometry(feature["geometry"], tolerance=0.00008, precision=5)}
            for feature in payload["features"]
        ]
    return JSONResponse(payload).body


@lru_cache(maxsize=2)
def _previous_transit_display(revision: str) -> bytes:
    # Earlier clients reject the entire collection on one unknown
    # category. Project the display only, leaving the shared files untouched.
    accepted = {"ttc_subway", "ttc_other", "go_transit", "miway", "brampton", "durham_rt"}
    if revision == "shared-boundaries-20261218":
        accepted |= {"oakville", "up_express"}
    payload = json.loads(_route_bytes("display"))
    features = [
        feature for feature in payload["features"]
        if feature["properties"]["transit_category"] in accepted
    ]
    names = {feature["properties"]["agency"] for feature in features}
    source = payload["metadata"]
    agencies = source["included_agencies"]
    payload["features"] = features
    payload["metadata"] = {
        "coverage_status": "partial",
        "packaged_at": source.get("packaged_at"),
        "service_calendar_policy": source.get("service_calendar_policy"),
        "included_agencies": [agency for agency in agencies if agency["name"] in names],
        "excluded_agencies": [agency["id"] for agency in agencies if agency["name"] not in names],
        "feature_count": len(features),
        "notes": [
            "This display covers the operators supported by your dashboard version. "
            "Reload the dashboard for all operators. Tract scores use the full service snapshot."
        ],
    }
    return JSONResponse(payload).body


@router.get("/transit-routes")
def get_transit_routes(request: Request, detail: Literal["full", "display"] = "full") -> Response:
    revision = request.query_params.get("data_revision")
    if detail == "display" and revision in ("cmhc-transit-20261213", "shared-boundaries-20261218"):
        return _geojson_response(request, _previous_transit_display(revision))
    return _geojson_response(request, _route_bytes(detail))

# Survey-zone rates apply only to tracts. Municipal figures come directly from
# the CMHC census subdivision table, including any suppression or missing rows.
_DATA_DIR = Path(__file__).resolve().parent.parent / "data"

CMHC_ZONE_RATE_METRICS = frozenset(RENT_FIELDS)
RENTAL_METRICS = (CMHC_METRICS - CMHC_COUNT_METRICS) | {"rental_universe"}
# Only the October survey is available for this period. The full-year
# municipal table stays authoritative for all completed calendar years.
SURVEY_ONLY_YEAR = RENTAL_YEARS[-1]
CMHC_SOURCE_FIELDS = {
    "housing_starts_total": "starts_source",
    "housing_completions": "completions_source",
    "rental_universe": "rental_universe_source",
    "average_rent_total": "average_rent_total_source",
    "vacancy_rate": "vacancy_rate_source",
    **{field: f"{field}_source" for field in (*BEDROOMS, *START_TYPES, *INVENTORY)},
}


def _load_zone_rms() -> dict[tuple[str, int], dict[str, float | None]]:
    return load_zone_rms(_DATA_DIR / "cmhc_zone_rms.csv")


TRACT_ZONE_CROSSWALK = load_tract_zone_crosswalk(_DATA_DIR / "cmhc_tract_zone_crosswalk.csv")
ZONE_RMS = _load_zone_rms()
reconcile_zone_counts(TRACT_ZONE_CROSSWALK, ZONE_RMS, TRACT_RENTALS)


def load_real_tract_cmhc(db: Session, year: int) -> dict[str, CmhcTractMetric]:
    """Map tract geoid -> real CMHC SCSS row for a given year (may be empty)."""
    return {
        row.geoid: row
        for row in db.query(CmhcTractMetric).filter(CmhcTractMetric.year == year).all()
    }


def real_tract_count(
    real_row: CmhcTractMetric | None, metric_key: str
) -> int | None:
    if real_row is None or metric_key not in CMHC_REAL_TRACT_METRICS:
        return None
    return getattr(real_row, metric_key, None)


def resolve_year(db: Session, year: int | None) -> int:
    if year is not None:
        return year
    latest_year = db.query(func.max(Metric.year)).scalar()
    if latest_year is None:
        raise HTTPException(status_code=404, detail="No metrics have been loaded.")
    return int(latest_year)


MAX_IDS = 500


def parse_ids(ids: str | None) -> list[str]:
    if not ids:
        return []
    items = list(dict.fromkeys(item.strip() for item in ids.split(",") if item.strip()))
    if len(items) > MAX_IDS:
        raise HTTPException(status_code=400, detail=f"Too many IDs (max {MAX_IDS}).")
    return items


def normalize_geography_type(geography_type: str | None) -> str | None:
    if geography_type is None:
        return None
    normalized = geography_type.strip().lower()
    if normalized not in SUPPORTED_GEOGRAPHY_TYPES:
        raise HTTPException(status_code=400, detail=f"Unsupported geography type: {geography_type}")
    return normalized


def serialize_metric(metric: Metric, *, estimate_year: int = population.LATEST) -> dict[str, Any]:
    estimates = population.ESTIMATES.get(metric.geoid)
    rent_burden_value, _ = resolve_rent_burden(
        metric.median_rent, metric.median_income, metric.rent_burden_pct
    )
    return {
        "year": metric.year,
        "median_income": metric.median_income,
        "median_rent": metric.median_rent,
        "population": metric.population,
        "population_estimates": estimates,
        "population_estimate": estimates.get(estimate_year) if estimates else None,
        "population_estimate_year": estimate_year if estimates else None,
        "previous_population": metric.previous_population,
        "population_growth_pct": metric_value("population_growth_pct", metric),
        "renter_households": metric.renter_households,
        # Effective value: official when published, otherwise a labeled estimate.
        # Provenance is exposed per-field in ``data_quality`` below.
        "rent_burden_pct": rent_burden_value,
        "rent_to_income_ratio": metric_value("rent_to_income_ratio", metric),
        "affordability_index": metric.affordability_index,
        "dwellings_total": metric.dwellings_total,
        "dwellings_single_detached": metric.dwellings_single_detached,
        "dwellings_semi_detached": metric.dwellings_semi_detached,
        "dwellings_row_house": metric.dwellings_row_house,
        "dwellings_apt_duplex": metric.dwellings_apt_duplex,
        "dwellings_apt_low_rise": metric.dwellings_apt_low_rise,
        "dwellings_apt_high_rise": metric.dwellings_apt_high_rise,
        "owner_households": metric.owner_households,
        "tenure_renter_households": metric.tenure_renter_households,
        "transit_route_count": metric.transit_route_count,
        "transit_score": metric.transit_score,
        "data_quality": build_metric_quality(metric),
    }


def serialize_geography(
    geography: Geography,
    metric: Metric | None = None,
    *,
    include_geometry: bool = True,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": geography.id,
        "geoid": geography.geoid,
        "name": geography.name,
        "type": geography.type,
        "county": geography.county,
        "state": geography.state,
        "bbox": geography.bbox,
        "geometry_source": geography.geometry_source,
    }
    if include_geometry:
        payload["geometry"] = map_boundary(geography.geometry)
    if metric is not None:
        payload["metrics"] = serialize_metric(metric)
    return payload


def resolve_cmhc_year(db: Session, year: int | None, *, required: bool = True) -> int | None:
    if year is not None:
        return year
    latest_year = db.query(func.max(CmhcMetric.year)).scalar()
    if latest_year is None:
        if required:
            raise HTTPException(status_code=404, detail="No CMHC metrics have been loaded.")
        return None
    return int(latest_year)


def available_cmhc_years(db: Session) -> list[int]:
    """Complete calendar years only. Rental years have a separate catalog."""
    query = db.query(CmhcMetric.year).distinct()
    years = sorted(row[0] for row in query.all())
    return years


def cmhc_rows(db: Session, year: int | None) -> dict[str, CmhcMetric | RmsRow]:
    if year == SURVEY_ONLY_YEAR:
        return municipal_rentals(year)
    return {row.geoid: row for row in db.query(CmhcMetric).filter(CmhcMetric.year == year).all()}


def serialize_cmhc_metric(
    cmhc: CmhcMetric | RmsRow,
    *,
    tract_inherited: bool = False,
    allocated_counts: Mapping[str, int | None] | None = None,
    real_tract: "CmhcTractMetric | None" = None,
    zone_name: str | None = None,
    tract_geoid: str | None = None,
    latest_rentals: bool = False,
) -> dict[str, Any]:
    """Serialize a CmhcMetric row to a dict.

    When ``tract_inherited`` is True the row is a municipality-level record
    being attached to a census tract. ``allocated_counts`` contains the
    conservative largest-remainder allocation computed for all sibling tracts.

    Rates and rents use the most local published source per field. Direct
    tract values precede wider-area figures. The October survey can be
    newer than the most recent complete year of construction.

    Reviewed construction data replaces allocations per metric. Rental stock
    uses published tract values in reviewed years, preserving omitted rows.
    """

    def _alloc(metric_key: str, val: int | None) -> int | None:
        if not tract_inherited or val is None:
            return val
        if allocated_counts is None:
            return None
        return allocated_counts.get(metric_key)

    def _count_with_source(metric_key: str, allocated_val: int | None) -> tuple[int | None, str]:
        if real_tract is not None:
            real = getattr(real_tract, metric_key, None)
            if real is not None:
                stored = getattr(real_tract, f"{metric_key}_source", None) or "official"
                return real, stored
        if not tract_inherited:
            return allocated_val, "official"
        return allocated_val, "estimated"

    starts, starts_source = _count_with_source(
        "housing_starts_total", _alloc("housing_starts_total", cmhc.housing_starts_total)
    )
    completions, completions_source = _count_with_source(
        "housing_completions", _alloc("housing_completions", cmhc.housing_completions)
    )
    rms = (municipal_rental(cmhc.geoid, SURVEY_ONLY_YEAR) if latest_rentals else None) or cmhc
    if tract_inherited and rms.year in TRACT_RENTAL_YEARS:
        stock = (allocated_counts or {}).get("rental_universe")
        stock_source = "official"
    else:
        stock = _alloc("rental_universe", rms.rental_universe)
        stock_source = "estimated" if tract_inherited else "official"

    zone_name = zone_name if tract_inherited else None
    zone_data = ZONE_RMS.get((zone_name, rms.year)) if zone_name else None
    vacancy = zone_data["vacancy_rate"] if zone_data and zone_data["vacancy_rate"] is not None else rms.vacancy_rate
    avg_rent = zone_data["average_rent_total"] if zone_data and zone_data["average_rent_total"] is not None else rms.average_rent_total

    def _rms_source(zone_value_available: bool) -> str:
        if tract_inherited:
            return "survey_zone" if zone_value_available else "inherited_municipality"
        return "municipality"

    result: dict[str, Any] = {
        "year": cmhc.year,
        "rental_year": rms.year,
        "construction_year": None if isinstance(cmhc, RmsRow) else cmhc.year,
        "construction_boundary_match": None,
        "inventory_discrepancies": inventory_discrepancies(cmhc.geoid, cmhc.year),
        "vacancy_rate": vacancy,
        "average_rent_total": avg_rent,
        "average_rent_bachelor": rms.average_rent_bachelor,
        "average_rent_1br": rms.average_rent_1br,
        "average_rent_2br": rms.average_rent_2br,
        "average_rent_3br_plus": rms.average_rent_3br_plus,
        "turnover_rate": rms.turnover_rate,
        "availability_rate": rms.availability_rate,
        "rental_universe": stock,
        "rental_universe_source": stock_source,
        "housing_starts_total": starts,
        "housing_starts_single": _alloc("housing_starts_single", cmhc.housing_starts_single),
        "housing_starts_semi": _alloc("housing_starts_semi", cmhc.housing_starts_semi),
        "housing_starts_row": _alloc("housing_starts_row", cmhc.housing_starts_row),
        "housing_starts_apartment": _alloc(
            "housing_starts_apartment", cmhc.housing_starts_apartment
        ),
        "housing_completions": completions,
        "units_under_construction": _alloc(
            "units_under_construction", cmhc.units_under_construction
        ),
        "unabsorbed_units": _alloc("unabsorbed_units", cmhc.unabsorbed_units),
        "rms_surveyed": rms.rms_surveyed,
        "starts_source": starts_source,
        "completions_source": completions_source,
        "survey_zone": zone_name,
        "vacancy_rate_source": _rms_source(
            bool(zone_data and zone_data["vacancy_rate"] is not None)
        ),
        "average_rent_total_source": _rms_source(
            bool(zone_data and zone_data["average_rent_total"] is not None)
        ),
        "other_rms_source": _rms_source(False),
    }
    set_construction_sources(result, tract_inherited, tract_geoid)
    apply_rentals(result, cmhc.geoid, tract_geoid if tract_inherited else None)
    # A suppressed field has no observation to attribute. Keep the same
    # per-field contract in the map, comparison and historical series.
    for field, source in CMHC_SOURCE_FIELDS.items():
        if result[field] is None:
            result[source] = None
    result["allocated"] = any(
        result[CMHC_SOURCE_FIELDS[key]] in ("estimated", "estimated_parent")
        for key in CMHC_COUNT_METRICS
    )
    return result


def joined_records(
    db: Session,
    year: int,
    ids: list[str] | None = None,
    geography_type: str | None = None,
    include_geometry: bool = True,
):
    query = (
        db.query(Geography, Metric)
        .join(Metric, Geography.geoid == Metric.geoid)
        .filter(Metric.year == year)
    )
    if not include_geometry:
        query = query.options(
            load_only(
                Geography.id,
                Geography.geoid,
                Geography.name,
                Geography.type,
                Geography.county,
                Geography.state,
                Geography.bbox,
                Geography.geometry_source,
            )
        )
    if geography_type:
        query = query.filter(Geography.type == geography_type)
    if ids:
        query = query.filter(Geography.geoid.in_(ids))
    return query.all()


@router.get("/geographies", response_model=GeographiesListResponse)
def list_geographies(
    search: str | None = Query(default=None, min_length=1),
    geography_type: str | None = Query(default=DEFAULT_GEOGRAPHY_TYPE, alias="type"),
    limit: int = Query(default=50, ge=1, le=200),
    year: int | None = Query(default=None, ge=1900, le=2100),
    db: Session = Depends(get_db),
):
    metric_year = resolve_year(db, year)
    normalized_type = normalize_geography_type(geography_type)
    query = db.query(Geography)

    if search is not None:
        term = search.strip()
        # Treat punctuation as input, including SQL LIKE wildcards. A blank
        # search differs from omitting the filter to list all geographies.
        query = query.filter(
            or_(
                Geography.name.icontains(term, autoescape=True),
                Geography.county.icontains(term, autoescape=True),
                Geography.geoid.icontains(term, autoescape=True),
            ) if term else False
        )
    if normalized_type:
        query = query.filter(Geography.type == normalized_type)

    query = query.options(
        load_only(
            Geography.id,
            Geography.geoid,
            Geography.name,
            Geography.type,
            Geography.county,
            Geography.state,
            Geography.bbox,
            Geography.geometry_source,
        )
    )
    geographies = query.order_by(Geography.name).limit(limit).all()
    geoid_set = [g.geoid for g in geographies]
    metrics = {
        m.geoid: m
        for m in db.query(Metric)
        .filter(Metric.year == metric_year, Metric.geoid.in_(geoid_set))
        .all()
    } if geoid_set else {}
    return {
        "year": metric_year,
        "items": [
            serialize_geography(
                geography,
                metrics.get(geography.geoid),
                include_geometry=False,
            )
            for geography in geographies
        ],
    }


@router.get("/geographies/{geography_id}", response_model=GeographyResponse)
def get_geography(
    geography_id: str,
    year: int | None = Query(default=None, ge=1900, le=2100),
    db: Session = Depends(get_db),
):
    metric_year = resolve_year(db, year)
    geography = db.query(Geography).filter(Geography.geoid == geography_id).first()
    # The legacy database-ID fallback is a PostgreSQL INTEGER, not an arbitrary
    # Unicode or unbounded integer. GEOIDs (including tract decimals) win first.
    if (
        geography is None
        and geography_id.isascii()
        and geography_id.isdecimal()
        and len(geography_id) <= 10
        and 0 < int(geography_id) <= 2_147_483_647
    ):
        geography = geography or db.query(Geography).filter(Geography.id == int(geography_id)).first()
    if geography is None:
        raise HTTPException(status_code=404, detail="Geography not found.")
    metric = (
        db.query(Metric)
        .filter(Metric.geoid == geography.geoid, Metric.year == metric_year)
        .first()
    )
    return serialize_geography(geography, metric)


@router.get("/metrics")
def list_metric_values(
    metric: str = Query(default="rent_burden_pct"),
    geography_type: str | None = Query(default=DEFAULT_GEOGRAPHY_TYPE, alias="type"),
    year: int | None = Query(default=None, ge=1900, le=2100),
    db: Session = Depends(get_db),
):
    metric_key = normalize_metric_name(metric)
    if metric_key not in VALID_METRICS:
        raise HTTPException(status_code=400, detail=f"Unsupported metric: {metric}")
    if is_cmhc_metric(metric_key):
        raise HTTPException(
            status_code=400,
            detail=f"CMHC metric '{metric_key}' is not available on this endpoint. Use /api/map-data instead.",
        )
    normalized_type = normalize_geography_type(geography_type)
    if metric_key == "population_estimate":
        estimate_year = population.LATEST if year is None else year
        if normalized_type != "municipality" or estimate_year not in population.YEARS:
            raise HTTPException(422, "Choose a municipality and a published population estimate year.")
    metric_year = resolve_year(db, None if metric_key == "population_estimate" else year)
    records = joined_records(db, metric_year, geography_type=normalized_type, include_geometry=False)
    return {
        "metric": metric_key,
        "year": estimate_year if metric_key == "population_estimate" else metric_year,
        "items": [
            {
                "geoid": geography.geoid,
                "name": geography.name,
                "type": geography.type,
                "county": geography.county,
                "value": (population.ESTIMATES.get(geography.geoid, {}).get(estimate_year)
                          if metric_key == "population_estimate" else metric_value(metric_key, row)),
            }
            for geography, row in records
        ],
    }


@router.get("/summary")
def get_summary(
    ids: str | None = Query(default=None, description="Comma-separated GEOIDs."),
    geography_type: str | None = Query(default=DEFAULT_GEOGRAPHY_TYPE, alias="type"),
    year: int | None = Query(default=None, ge=1900, le=2100),
    db: Session = Depends(get_db),
):
    # Census data year is always latest (2021); the year param only affects CMHC.
    metric_year = resolve_year(db, None)
    id_list = parse_ids(ids)
    normalized_type = normalize_geography_type(geography_type)
    records = joined_records(db, metric_year, id_list, normalized_type, include_geometry=False)
    if id_list and not records:
        raise HTTPException(status_code=404, detail="No selected geographies were found.")

    cmhc_year = resolve_cmhc_year(db, year, required=False)
    # Summary statistics use the published municipal series. A selection
    # of tracts contributes each distinct parent municipality once.
    cmhc_query = db.query(CmhcMetric).filter(CmhcMetric.year == cmhc_year)
    cmhc_query = cmhc_query.join(Geography, Geography.geoid == CmhcMetric.geoid).filter(
        Geography.type == "municipality"
    )
    if normalized_type == "census_tract":
        # The full layer also needs this scope. Brock and Scugog have municipal
        # observations but no Census tracts. Resolve only the rows actually
        # returned, including when mixed or unresolvable IDs are supplied.
        parent_names = {area.county for area, _ in records if area.county}
        cmhc_query = cmhc_query.filter(Geography.name.in_(parent_names))
    elif id_list:
        cmhc_query = cmhc_query.filter(CmhcMetric.geoid.in_(id_list))
    if cmhc_year == SURVEY_ONLY_YEAR:
        municipal = municipal_rentals(cmhc_year)
        scope = (
            {geoid for geoid, in db.query(Geography.geoid)
             .filter(Geography.type == "municipality", Geography.name.in_(parent_names))}
            if normalized_type == "census_tract" else {area.geoid for area, _ in records}
        )
        cmhc_records = [row for geoid, row in municipal.items() if geoid in scope]
    else:
        cmhc_records = cmhc_query.all()

    summary = build_summary(records, metric_year, cmhc_records=cmhc_records)
    if normalized_type == "census_tract" and records:
        summary["notes"].append(
            "CMHC aggregates include each represented parent municipality once. "
            "Brock and Scugog are available only on the municipal layer."
        )
    return summary


@router.get("/compare")
def compare_geographies(
    latest_rentals: bool = Query(default=False),
    ids: str | None = Query(default=None, description="Comma-separated GEOIDs."),
    geography_type: str | None = Query(default=DEFAULT_GEOGRAPHY_TYPE, alias="type"),
    year: int | None = Query(default=None, ge=1900, le=2100),
    db: Session = Depends(get_db),
):
    # Census data year is always latest (2021); the year param only affects CMHC.
    metric_year = resolve_year(db, None)
    id_list = parse_ids(ids)
    normalized_type = normalize_geography_type(geography_type)
    records = joined_records(db, metric_year, id_list, normalized_type, include_geometry=False)

    if id_list:
        record_by_geoid = {geography.geoid: (geography, metric) for geography, metric in records}
        ordered_records = [record_by_geoid[geoid] for geoid in id_list if geoid in record_by_geoid]
    else:
        ordered_records = sorted(records, key=lambda item: item[1].population or 0, reverse=True)[:6]

    cmhc_year = resolve_cmhc_year(db, year, required=False)
    cmhc_by_geoid = cmhc_rows(db, cmhc_year)
    # Build name-to-geoid lookup for census tract CMHC inheritance.
    municipality_name_to_geoid: dict[str, str] = {}
    tract_count_allocations: dict[str, dict[str, int | None]] = {}
    real_tract_cmhc: dict[str, CmhcTractMetric] = {}
    if normalized_type == "census_tract":
        municipality_name_to_geoid = {
            name: geoid
            for geoid, name in db.query(Geography.geoid, Geography.name)
            .filter(Geography.type == "municipality")
            .all()
        }
        # Shares must be computed over ALL tracts (the full municipal renter
        # denominator), not just the selected `records` -- otherwise a single
        # selected tract gets share == 1.0 and is handed the whole municipal
        # total instead of its proportional allocation.
        all_tract_records = joined_records(
            db, metric_year, geography_type="census_tract", include_geometry=False
        )
        # Real published CMHC tract values for this year (same as the map uses)
        # so compare and map agree per tract instead of diverging.
        if cmhc_year is not None:
            real_tract_cmhc = load_real_tract_cmhc(db, cmhc_year)
        tract_count_allocations = build_tract_count_allocations(
            all_tract_records,
            municipality_name_to_geoid,
            cmhc_by_geoid,
            real_tract_cmhc,
        )

    items = []
    for geography, metric in ordered_records:
        item: dict[str, Any] = {
            "geoid": geography.geoid,
            "name": geography.name,
            "type": geography.type,
            "county": geography.county,
            "metrics": serialize_metric(metric),
        }
        # Census tracts inherit CMHC data from parent municipality
        if normalized_type == "census_tract" and geography.county:
            parent_geoid = municipality_name_to_geoid.get(geography.county)
            cmhc_row = cmhc_by_geoid.get(parent_geoid) if parent_geoid else None
            is_tract_inherited = cmhc_row is not None
        else:
            cmhc_row = cmhc_by_geoid.get(geography.geoid)
            is_tract_inherited = False
        allocated_counts = (
            tract_count_allocations.get(geography.geoid) if is_tract_inherited else None
        )
        zone = TRACT_ZONE_CROSSWALK.get(geography.geoid) if is_tract_inherited else None
        if cmhc_row:
            item["cmhc_metrics"] = serialize_cmhc_metric(
                cmhc_row,
                tract_inherited=is_tract_inherited,
                allocated_counts=allocated_counts,
                real_tract=real_tract_cmhc.get(geography.geoid),
                zone_name=zone,
                tract_geoid=geography.geoid if is_tract_inherited else None,
                latest_rentals=latest_rentals and year is None,
            )
        else:
            item["cmhc_metrics"] = None
        items.append(item)

    result: dict[str, Any] = {
        "year": metric_year,
        "items": items,
    }
    if cmhc_by_geoid:
        result["cmhc_year"] = cmhc_year
    return result


async def reserve_map_capacity(request: Request):
    """Wait without occupying a thread or connection. Release on errors and cancellation too."""
    state = request.app.state
    slots = state.display_map_slots if request.query_params.get("detail") == "display" else state.full_map_slots
    async with slots:
        yield


@router.get("/map-data", dependencies=[Depends(reserve_map_capacity, scope="function")])
def get_map_data(
    request: Request,
    latest_rentals: bool = Query(default=False),
    metric: str = Query(default="rent_burden_pct"),
    geography_type: str | None = Query(default=DEFAULT_GEOGRAPHY_TYPE, alias="type"),
    detail: Literal["full", "display"] = Query(
        default="full",
        description="Display uses a shared simplified layer when available. Full returns current repaired boundaries.",
    ),
    year: int | None = Query(default=None, ge=1900, le=2100),
    db: Session = Depends(get_db),
):
    metric_key = normalize_metric_name(metric)
    if metric_key not in VALID_METRICS:
        raise HTTPException(status_code=400, detail=f"Unsupported metric: {metric}")
    normalized_type = normalize_geography_type(geography_type)
    cmhc = is_cmhc_metric(metric_key)
    estimate_year = population.LATEST if year is None else year
    is_estimate = metric_key == "population_estimate"
    if is_estimate and (normalized_type != "municipality" or estimate_year not in population.YEARS):
        raise HTTPException(422, "Choose a municipality and a published population estimate year.")

    # Census data is a single 2021 vintage, so the census metric join always
    # uses the latest census year regardless of the requested `year` (passing a
    # non-2021 year previously emptied the map). CMHC and July estimates
    # have independent periods.
    metric_year = resolve_year(db, None)
    geometries = load_postgis_map_geometries(
        db, year=metric_year, detail=detail, geography_type=normalized_type,
    )
    if detail == "display" and normalized_type and not geometries:
        # SQLite and databases without a spatial column still verify the
        # complete layer. Read JSON as text in batches so the ORM need not
        # decode every full polygon when the published layer matches.
        sources = (
            db.query(Geography.geoid, cast(Geography.geometry, Text))
            .join(Metric, Geography.geoid == Metric.geoid)
            .filter(Metric.year == metric_year, Geography.type == normalized_type)
            .yield_per(32)
        )
        geometries = matching_display(normalized_type, {
            geoid: area_signature(source) for geoid, source in sources
        })
    records = joined_records(
        db,
        metric_year,
        geography_type=normalized_type,
        include_geometry=not geometries,
    )

    # Always load CMHC data so the detail panel can display it regardless
    # of which metric the map is colored by.  When viewing a CMHC metric the
    # user-selected year is used; otherwise the latest available CMHC year.
    # CMHC is supplemental on Census/transit maps: its absence must not hide
    # otherwise available geography data. CMHC maps still require that source.
    cmhc_year = resolve_cmhc_year(db, year if cmhc else None, required=cmhc)
    if metric_key in RENTAL_METRICS and year is None and cmhc_year == SURVEY_ONLY_YEAR - 1:
        cmhc_year = SURVEY_ONLY_YEAR
    cmhc_by_geoid = cmhc_rows(db, cmhc_year)
    municipality_name_to_geoid: dict[str, str] = {}
    tract_count_allocations: dict[str, dict[str, int | None]] = {}
    real_tract_cmhc: dict[str, CmhcTractMetric] = {}
    if normalized_type == "census_tract":
        municipality_name_to_geoid = {
            name: geoid
            for geoid, name in db.query(Geography.geoid, Geography.name)
            .filter(Geography.type == "municipality")
            .all()
        }
        # Always load real tract values in CMHC tract mode (not just when the
        # mapped metric is starts/completions): the detail panel serializes the
        # full cmhc_metrics for every feature, so starts/completions must keep
        # their real "official" provenance regardless of which metric colours
        # the map.
        if cmhc_year is not None:
            real_tract_cmhc = load_real_tract_cmhc(db, cmhc_year)
        tract_count_allocations = build_tract_count_allocations(
            records,
            municipality_name_to_geoid,
            cmhc_by_geoid,
            real_tract_cmhc,
        )

    # Compute the map, its scale and its provenance from the same serialized
    # observations. A suppressed field cannot contribute to the source badge.
    values = []
    has_estimated_rent_burden = any(
        resolve_rent_burden(row.median_rent, row.median_income, row.rent_burden_pct)[1] == "estimated"
        for _, row in records
    )
    observed_sources: dict[str, set[str]] = {candidate: set() for candidate in CMHC_METRICS}
    features = []
    for geography, row in records:
        props: dict[str, Any] = {
            "id": geography.id,
            "geoid": geography.geoid,
            "name": geography.name,
            "type": geography.type,
            "county": geography.county,
            "state": geography.state,
            "bbox": geography.bbox,
            "geometry_source": geography.geometry_source,
            "metric": metric_key,
            "metrics": serialize_metric(row, estimate_year=estimate_year if is_estimate else population.LATEST),
        }
        if normalized_type == "census_tract" and geography.county:
            parent_geoid = municipality_name_to_geoid.get(geography.county)
            cmhc_row = cmhc_by_geoid.get(parent_geoid) if parent_geoid else None
            is_tract_inherited = cmhc_row is not None
        else:
            cmhc_row = cmhc_by_geoid.get(geography.geoid)
            is_tract_inherited = False
        allocated_counts = (
            tract_count_allocations.get(geography.geoid) if is_tract_inherited else None
        )
        zone = TRACT_ZONE_CROSSWALK.get(geography.geoid) if is_tract_inherited else None
        real_row = real_tract_cmhc.get(geography.geoid)
        if cmhc_row:
            metrics = serialize_cmhc_metric(
                cmhc_row,
                tract_inherited=is_tract_inherited,
                allocated_counts=allocated_counts,
                real_tract=real_row,
                zone_name=zone,
                tract_geoid=geography.geoid if is_tract_inherited else None,
                latest_rentals=latest_rentals and not cmhc,
            )
            props["cmhc_metrics"] = metrics
            for candidate in CMHC_METRICS:
                if metrics[candidate] is None:
                    continue
                source_field = CMHC_SOURCE_FIELDS.get(candidate)
                if source_field:
                    source = metrics[source_field]
                elif is_tract_inherited:
                    source = "estimated" if candidate in CMHC_COUNT_METRICS else "inherited_municipality"
                else:
                    source = "municipality"
                observed_sources[candidate].add(source)

        value = props.get("cmhc_metrics", {}).get(metric_key) if cmhc else metric_value(metric_key, row)
        if is_estimate:
            value = population.ESTIMATES.get(geography.geoid, {}).get(estimate_year)
        props["value"] = value
        # A very small 2016 denominator can flatten the growth scale. Keep
        # its actual value on the feature and exclude it only from the scale.
        if value is not None and not (
            metric_key == "population_growth_pct" and is_low_denominator_growth(row.previous_population)
        ):
            values.append(value)
        props["cmhc_year"] = cmhc_year
        geometry = geometries.get(geography.geoid)
        if geometry is None:
            geometry = map_boundary(geography.geometry)

        features.append(
            {
                "type": "Feature",
                "geometry": geometry,
                "properties": props,
            }
        )

    completed = available_cmhc_years(db)
    rental_years = sorted(set(completed) | ({SURVEY_ONLY_YEAR} if SURVEY_ONLY_YEAR - 1 in completed else set()))
    metadata: dict[str, Any] = {
        "metric": metric_key,
        "year": estimate_year if is_estimate else cmhc_year if cmhc else metric_year,
        "cmhc_year": cmhc_year,
        "domain": {"min": min(values) if values else None, "max": max(values) if values else None},
        "geography_type": normalized_type,
        "data_quality": data_quality(
            normalized_type, cmhc=cmhc, metric_key=metric_key, year=cmhc_year,
            has_estimated_rent_burden=has_estimated_rent_burden,
            metric_sources=observed_sources.get(metric_key),
        ),
        "source": map_data_source(normalized_type, cmhc=cmhc, metric_key=metric_key),
        "available_years": completed,
        "rental_years": rental_years,
        "population_years": list(population.YEARS) if normalized_type == "municipality" else [],
        # All non-CMHC metrics share one client-side map payload. Keep the small
        # transit manifest on every response so local metric repainting never
        # loses the coverage disclosure.
        "transit_snapshot": load_transit_manifest(),
        "metric_catalog": {
            candidate: {
                "data_quality": data_quality(
                    normalized_type,
                    cmhc=is_cmhc_metric(candidate),
                    metric_key=candidate,
                    year=cmhc_year,
                    has_estimated_rent_burden=has_estimated_rent_burden,
                    metric_sources=observed_sources.get(candidate),
                ),
                "source": map_data_source(
                    normalized_type,
                    cmhc=is_cmhc_metric(candidate),
                    metric_key=candidate,
                ),
            }
            for candidate in sorted(VALID_METRICS)
        },
    }

    # All values are already JSON primitives. Encode once, without a second
    # recursive conversion of every coordinate and metric by FastAPI.
    payload = {
        "type": "FeatureCollection",
        "metadata": metadata,
        "features": features,
    }
    return _geojson_response(request, JSONResponse(payload).body)


def is_transit_metric(metric_key: str) -> bool:
    return metric_key in TRANSIT_METRICS


def cmhc_survey_name(metric_key: str | None) -> str:
    # The portal groups unabsorbed inventory with construction tables, but
    # CMHC attributes completed/unsold inventory to its Market Absorption Survey.
    if metric_key == "unabsorbed_units":
        return "CMHC Market Absorption Survey"
    if metric_key in CMHC_COUNT_METRICS and metric_key != "rental_universe":
        return "CMHC Starts & Completions Survey"
    return "CMHC Rental Market Survey"


def map_data_source(geography_type: str | None, cmhc: bool = False, metric_key: str | None = None) -> str:
    if metric_key == "population_estimate":
        return "Statistics Canada, July 1 population estimates on 2021 municipal boundaries. Table 17-10-0155-01."
    if metric_key and is_transit_metric(metric_key):
        return transit_data_source()
    if cmhc:
        return (
            f"{cmhc_survey_name(metric_key)} data "
            "from the Housing Market Information Portal."
        )
    if geography_type == "census_tract":
        return (
            "Statistics Canada 2021 census tract cartographic boundaries filtered to the GTA; "
            "tract metrics are official 2021 Census Profile values from Statistics Canada."
        )
    return (
        "GTA municipal metrics from the loaded database; packaged seed metrics use "
        "Statistics Canada 2021 Census Profile values."
    )


def data_quality(
    geography_type: str | None,
    cmhc: bool = False,
    metric_key: str | None = None,
    year: int | None = None,
    has_estimated_rent_burden: bool = False,
    metric_sources: set[str] | None = None,
) -> dict[str, str]:
    if metric_key == "population_estimate":
        if geography_type != "municipality":
            return {"metric_status": "unavailable", "label": "Municipal data only",
                    "description": "No tract estimates are published in this series."}
        return {"metric_status": "official", "label": "Statistics Canada estimate",
                "description": "July 1 estimates adjust for Census coverage. The 2025 estimate is preliminary."}
    if cmhc and metric_sources is not None and not metric_sources:
        return {
            "metric_status": "unavailable",
            "label": "No CMHC tract values" if geography_type == "census_tract" else "No CMHC municipal values",
            "description": "No observations are available for this measure and year.",
        }
    if cmhc and geography_type == "census_tract":
        if (metric_key in CMHC_COUNT_METRICS and metric_key != "rental_universe"
                and year is not None and year < 2023 and metric_sources == {"official"}):
            return {
                "metric_status": "official",
                "label": "CMHC · 2016 tract boundaries",
                "description": (
                    "These historical counts use 2016 tracts. Only reviewed matches are shown. "
                    "Use the geography filter to require an identical boundary."
                ),
            }
        if metric_key in CMHC_COUNT_METRICS and metric_sources:
            if metric_sources == {"official"}:
                return {
                    "metric_status": "official",
                    "label": "Official CMHC tract values",
                    "description": (
                        "Available values for the selected year are published CMHC "
                        "census-tract counts. Tracts without a value show no data."
                    ),
                }
            if "official" not in metric_sources:
                return {
                    "metric_status": "estimated",
                    "label": "CMHC (estimated tract allocation)",
                    "description": (
                        "Available values for the selected year are estimated allocations "
                        "from CMHC parent-tract or municipal counts, not published counts "
                        "for each mapped tract. Tracts without a value show no data."
                    ),
                }
            return {
                "metric_status": "mixed",
                "label": "CMHC tract values (official + estimated)",
                "description": (
                    "Available values combine official CMHC tract counts with labeled "
                    "estimates allocated from CMHC parent-tract or municipal totals. "
                    "Tracts without either source show no data."
                ),
            }
        if metric_key is not None and metric_key in CMHC_COUNT_METRICS:
            return {
                "metric_status": "estimated",
                "label": "CMHC (estimated tract allocation)",
                "description": (
                    "The loaded tract data uses allocation estimates for this count. The "
                    "parent municipality's total is allocated by each tract's share of municipal "
                    "renter households, so values vary per tract."
                ),
            }
        if metric_key in CMHC_ZONE_RATE_METRICS and metric_sources and "official" in metric_sources:
            direct = metric_sources == {"official"}
            return {
                "metric_status": "official" if direct else "mixed",
                "label": "CMHC tract survey" if direct else "Tract and wider-area survey data",
                "description": (
                    "CMHC publishes survey estimates for individual tracts where the sample allows."
                    + ("" if direct else " Some values cover a survey zone or parent municipality.")
                ),
            }
        if metric_key in CMHC_ZONE_RATE_METRICS and metric_sources and "survey_zone" in metric_sources:
            if metric_sources == {"survey_zone"}:
                return {
                    "metric_status": "zone",
                    "label": "CMHC survey-zone values",
                    "description": (
                        "Each value represents a CMHC survey zone. Tracts in the same zone share "
                        "its published figure. Tracts without an observation show no data."
                    ),
                }
            return {
                "metric_status": "mixed",
                "label": "CMHC survey-zone values + municipal fallback",
                "description": (
                    "Some tracts show the published municipal figure where the survey zone "
                    "has no value. Each field identifies its source."
                ),
            }
        return {
            "metric_status": "estimated",
            "label": "CMHC municipal value (inherited)",
            "description": (
                "This series uses the parent municipality's published value for each tract. "
                "Missing or suppressed municipal figures remain unavailable."
            ),
        }
    if cmhc:
        survey = cmhc_survey_name(metric_key)
        return {
            "metric_status": "official",
            "label": survey,
            "description": (
                f"{survey} data "
                "from the Housing Market Information Portal."
            ),
        }
    if metric_key is not None and metric_key in TRANSIT_METRICS:
        if geography_type != "census_tract":
            return {
                "metric_status": "unavailable",
                "label": "Census tracts only",
                "description": "Transit access scores and nearby route counts are calculated for census tracts only.",
            }
        return transit_data_quality()
    if metric_key in {"affordability_index", "rent_to_income_ratio", "population_growth_pct"}:
        return {
            "metric_status": "derived",
            "label": "Derived from official Census values",
            "description": (
                "This indicator is calculated from published Statistics Canada 2021 "
                "Census Profile inputs; it is not a separately published Census measure."
            ),
        }
    if geography_type == "census_tract":
        if metric_key == "rent_burden_pct" and has_estimated_rent_burden:
            return {
                "metric_status": "mixed",
                "label": "Official + estimated tract metrics",
                "description": (
                    "Census tract geometries and metrics are official Statistics Canada 2021 "
                    "Census Profile values. Where Statistics Canada suppressed the "
                    "rent-burden value it is estimated from median rent and income and clearly "
                    "labeled; tracts without enough data show \"Not available\"."
                ),
            }
        return {
            "metric_status": "official",
            "label": "Official tract metrics",
            "description": (
                "Census tract geometries and metrics are official Statistics Canada 2021 "
                "Census Profile values. Suppressed values "
                "show as \"Not available\"; growth computed off a very small base is flagged."
            ),
        }
    return {
        "metric_status": "official",
        "label": "Official municipal metrics",
        "description": "Packaged municipal metrics use official Statistics Canada 2021 Census Profile values.",
    }
