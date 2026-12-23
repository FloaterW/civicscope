import os

import pytest
from sqlalchemy import create_engine, text


POSTGIS_TEST_DATABASE_URL = os.getenv("POSTGIS_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not POSTGIS_TEST_DATABASE_URL,
    reason="POSTGIS_TEST_DATABASE_URL is required for PostGIS integration tests",
)


@pytest.fixture(scope="module")
def postgis_engine():
    engine = create_engine(POSTGIS_TEST_DATABASE_URL)
    try:
        yield engine
    finally:
        engine.dispose()


def test_postgis_extension_and_geometry_column(postgis_engine):
    with postgis_engine.connect() as connection:
        version = connection.execute(text("SELECT PostGIS_Version()")).scalar_one()
        geom_type = connection.execute(
            text(
                """
                SELECT type
                FROM geometry_columns
                WHERE f_table_name = 'geographies' AND f_geometry_column = 'geom'
                """
            )
        ).scalar_one()

    assert version
    assert geom_type == "GEOMETRY"


def test_seeded_geographies_have_valid_postgis_geometry(postgis_engine):
    with postgis_engine.connect() as connection:
        row_count, invalid_count, missing_count = connection.execute(
            text(
                """
                SELECT
                    COUNT(*),
                    COUNT(*) FILTER (WHERE geom IS NOT NULL AND NOT ST_IsValid(geom)),
                    COUNT(*) FILTER (WHERE geom IS NULL)
                FROM geographies
                """
            )
        ).one()

    assert row_count > 0
    assert invalid_count == 0
    assert missing_count == 0


def test_all_postgis_export_boundaries_are_valid_after_simplification_and_rounding(postgis_engine):
    from sqlalchemy.orm import Session
    from app.services.postgis import load_postgis_map_geometries
    from test_map_delivery import assert_area_shapes, assert_shared_edges

    with Session(postgis_engine) as session:
        for level, count in (("municipality", 25), ("census_tract", 1338)):
            layers = {}
            for detail in ("display", "full"):
                shapes = load_postgis_map_geometries(session, geography_type=level, detail=detail, year=2021)
                assert_area_shapes(shapes, count)
                layers[detail] = shapes
            assert_shared_edges(layers["full"], layers["display"], level)


def test_postgis_changed_geometry_cannot_reuse_packaged_neighbours(postgis_engine):
    from sqlalchemy.orm import Session
    from app.services.postgis import load_postgis_map_geometries

    with Session(postgis_engine) as session:
        def read(detail):
            return load_postgis_map_geometries(
                session, geography_type="municipality", detail=detail, year=2021,
            )

        before = read("display")
        session.execute(text(
            "UPDATE geographies SET geom = ST_Translate(geom, 0.001, 0) WHERE geoid = '3520005'"
        ))
        after = read("display")
        assert after == read("full")
        assert after["3524002"] != before["3524002"]
        session.rollback()
        assert read("display") == before


def test_full_packaged_seed_populates_application_datasets(postgis_engine):
    with postgis_engine.connect() as connection:
        geography_count = connection.execute(text("SELECT COUNT(*) FROM geographies")).scalar_one()
        metric_count = connection.execute(text("SELECT COUNT(*) FROM metrics")).scalar_one()
        cmhc_count = connection.execute(text("SELECT COUNT(*) FROM cmhc_metrics")).scalar_one()
        cmhc_tract_count = connection.execute(
            text("SELECT COUNT(*) FROM cmhc_tract_metrics")
        ).scalar_one()
        transit_count = connection.execute(
            text("SELECT COUNT(*) FROM metrics WHERE transit_score IS NOT NULL")
        ).scalar_one()

    assert geography_count > 0
    assert metric_count > 0
    assert cmhc_count > 0
    assert cmhc_tract_count > 0
    assert transit_count > 0


def test_transit_migration_roundtrip_on_postgres(postgis_engine):
    from test_transit_migration import check_transit_roundtrip

    with postgis_engine.connect() as connection:
        # The disposable tables are local to this rolled-back transaction.
        check_transit_roundtrip(connection)


def test_cmhc_history_on_packaged_postgis_data(postgis_engine):
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import Session

    from app.db.session import get_db
    from app.main import create_app

    def local_db():
        with Session(postgis_engine) as db:
            yield db

    app = create_app(auto_initialize=False)
    app.dependency_overrides[get_db] = local_db
    with TestClient(app) as client:
        municipal = client.get("/api/history?type=municipality&ids=3520005,3519038")
        tracts = client.get("/api/history?type=census_tract&ids=5320001.00,5370201.00,5350017.01")
    assert municipal.status_code == tracts.status_code == 200
    assert municipal.json()["years"] == tracts.json()["years"] == list(range(2018, 2027))
    assert municipal.json()["construction_years"] == tracts.json()["construction_years"] == list(range(2018, 2026))
    toronto, richmond_hill = (item["observations"] for item in municipal.json()["items"])
    assert toronto[-2]["housing_starts_total"] == 10561
    assert toronto[-1]["housing_starts_total"] is None
    assert toronto[-1]["same_sample_rent_change_pct"] == 1.0
    assert richmond_hill[-1]["survey_zone"] is None
    assert richmond_hill[-2]["average_rent_total"] == 1726
    assert richmond_hill[-1]["average_rent_total"] == 1812
    assert richmond_hill[-1]["average_rent_total_source"] == "municipality"
    oshawa, burlington, central = (item["observations"] for item in tracts.json()["items"])
    assert (oshawa[-2]["housing_starts_total"], oshawa[-2]["average_rent_total"]) == (6, 1743)
    assert (burlington[-2]["housing_starts_total"], burlington[-2]["average_rent_total"]) == (0, 1977)
    assert central[4]["starts_source"] == "estimated_parent"
    assert central[5]["starts_source"] == "official"
    assert (central[-2]["housing_completions"], central[-2]["completions_source"]) == (206, "official")
    for area in (oshawa, burlington, central):
        assert area[-1]["housing_completions"] is area[-1]["completions_source"] is None


def test_transit_spatial_index_preserves_counts_and_zero_service_tracts(postgis_engine):
    from etl.load_transit import compute_scores_postgis, normalize_route_counts

    stops = {
        (43.65, -79.38): {"test:shared", "test:second"},
        (43.6501, -79.3801): {"test:shared"},
        (0.0, 0.0): {"test:outside"},
    }
    # Independently calculate the baseline with a tiny unindexed VALUES table.
    with postgis_engine.connect() as connection:
        rows = connection.execute(text("""
            WITH stops(lat, lon, route_id) AS (VALUES
                (43.65, -79.38, 'test:shared'),
                (43.65, -79.38, 'test:second'),
                (43.6501, -79.3801, 'test:shared'),
                (0.0, 0.0, 'test:outside')
            )
            SELECT g.geoid, COUNT(DISTINCT s.route_id) AS route_count
            FROM geographies g
            LEFT JOIN stops s ON ST_DWithin(
                g.geom::geography,
                ST_SetSRID(ST_MakePoint(s.lon, s.lat), 4326)::geography,
                800
            )
            WHERE g.type = 'census_tract' AND g.geom IS NOT NULL
            GROUP BY g.geoid
        """)).mappings().all()
    expected = {row["geoid"]: int(row["route_count"]) for row in rows}
    assert 0 in expected.values()
    assert 2 in expected.values()
    assert max(expected.values()) == 2  # Shared route is counted once.
    assert compute_scores_postgis(stops, POSTGIS_TEST_DATABASE_URL) == normalize_route_counts(expected)
