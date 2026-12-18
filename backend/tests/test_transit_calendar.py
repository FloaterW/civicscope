"""Prevent schedule-version IDs from silently inflating route counts."""
import csv
from datetime import date
import io
import zipfile

import pytest

from etl.transit_calendar import select_service_week, validate_route_identity_periods


def feed(tmp_path, *, second=None, calendar=None, exceptions=None, trips=None, zone="America/Toronto"):
    routes = [
        {"route_id": "09261126-ST", "agency_id": "GO", "route_short_name": "ST",
         "route_long_name": "Stouffville", "route_type": "2"},
        {"route_id": "11260127-ST", "agency_id": "GO", "route_short_name": "ST",
         "route_long_name": "Stouffville", "route_type": "2", **(second or {})},
    ]
    records = {
        "routes.txt": routes,
        "trips.txt": trips or [
            {"route_id": routes[0]["route_id"], "trip_id": "old", "service_id": "old"},
            {"route_id": routes[1]["route_id"], "trip_id": "new", "service_id": "new"},
        ],
    }
    if zone:
        records["agency.txt"] = [{"agency_timezone": zone}]
    if calendar is not None:
        records["calendar.txt"] = calendar
    if exceptions is not None:
        records["calendar_dates.txt"] = exceptions
    path = tmp_path / "go_transit.zip"
    with zipfile.ZipFile(path, "w") as archive:
        for name, rows in records.items():
            if not rows:
                continue
            text = io.StringIO(newline="")
            writer = csv.DictWriter(text, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
            archive.writestr(name, text.getvalue())
    return path


def exception(service, day, kind="1"):
    return {"service_id": service, "date": day, "exception_type": kind}


def weekly(service, start, end, days=range(7)):
    names = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
    return {"service_id": service, **{name: str(int(i in days)) for i, name in enumerate(names)},
            "start_date": start, "end_date": end}


def test_nov30_go_schedule_versions_are_held_without_mutating_input(tmp_path):
    # Reduced exact Nov30 pattern: the previous ID operates November27 only;
    # the new ID starts November30, despite identical public route identities.
    path = feed(tmp_path, exceptions=[exception("old", "20261127"), exception("new", "20261130")])
    before = path.read_bytes()
    with pytest.raises(ValueError, match="schedule-version routes.*go_transit"):
        validate_route_identity_periods(path)
    assert path.read_bytes() == before


@pytest.mark.parametrize("second", [
    {"agency_id": "Other"}, {"route_short_name": "RH"},
    {"route_long_name": "Stouffville branch"}, {"route_type": "3"},
])
def test_distinct_public_route_identities_are_not_merged_or_rejected(tmp_path, second):
    validate_route_identity_periods(feed(tmp_path, second=second))


def test_concurrent_branches_with_identical_public_names_remain_valid(tmp_path):
    path = feed(tmp_path, exceptions=[exception("old", "20261130"), exception("new", "20261130")])
    validate_route_identity_periods(path)


def test_weekday_weekend_variants_in_same_window_remain_valid(tmp_path):
    path = feed(tmp_path, calendar=[weekly("old", "20261123", "20261206", range(5)),
                                    weekly("new", "20261123", "20261206", (5, 6))])
    validate_route_identity_periods(path)


def test_calendar_exceptions_remove_apparent_window_overlap(tmp_path):
    path = feed(tmp_path, calendar=[weekly("old", "20261127", "20261130"),
                                    weekly("new", "20261130", "20261201")],
                exceptions=[exception("old", "20261130", "2")])
    with pytest.raises(ValueError, match="disjoint service windows"):
        validate_route_identity_periods(path)


@pytest.mark.parametrize("exceptions", [None, [exception("old", "20261127")],
    [exception("old", "20261127"), exception("new", "20261130", "2")],
    [exception("old", "20261127"), exception("new", "20261130", "invalid")]])
def test_ambiguous_identity_requires_valid_nonempty_calendar_evidence(tmp_path, exceptions):
    with pytest.raises(ValueError):
        validate_route_identity_periods(feed(tmp_path, exceptions=exceptions))


def test_duplicate_calendar_exception_is_rejected(tmp_path):
    row = exception("old", "20261127")
    with pytest.raises(ValueError, match="duplicate GTFS calendar exception"):
        validate_route_identity_periods(feed(tmp_path, exceptions=[row, row, exception("new", "20261130")]))


def test_main_holds_ambiguous_feed_before_scoring_or_writing(tmp_path, monkeypatch):
    from etl import load_transit
    import sys
    feed(tmp_path, calendar=[weekly("old", "20261127", "20261129"),
                             weekly("new", "20261130", "20261203")])
    monkeypatch.setattr(load_transit, "GTFS_CACHE_DIR", tmp_path)
    monkeypatch.setattr(load_transit, "GTFS_FEEDS", {"go_transit": "https://example.invalid/feed.zip"})
    monkeypatch.setattr(load_transit, "compute_scores_postgis", lambda *args: pytest.fail("Must hold before scoring"))
    destination = tmp_path / "scores.csv"
    monkeypatch.setattr(sys, "argv", ["load_transit", "--skip-download", "--service-start", "2026-11-27",
                                      "--generate-csv", "--output", str(destination)])
    with pytest.raises(ValueError, match="schedule-version routes"):
        load_transit.main()
    assert not destination.exists()


def test_service_week_ignores_expired_schedule_and_keeps_current_id(tmp_path):
    path = feed(tmp_path, calendar=[weekly("old", "20261127", "20261127"),
                                    weekly("new", "20261130", "20261206")])
    assert validate_route_identity_periods(path, date(2026, 11, 30)) == {"new"}


def test_exception_only_service_week_and_inclusive_sunday(tmp_path):
    path = feed(tmp_path, second={"route_short_name": "Other"},
                exceptions=[exception("old", f"202612{day:02d}") for day in range(7, 13)]
                + [exception("new", "20261213"), exception("old", "20261214")])
    assert validate_route_identity_periods(path, date(2026, 12, 7)) == {"old", "new"}


def test_only_operating_dates_affect_both_stops_and_shapes(tmp_path):
    from etl.load_transit import parse_gtfs_stop_routes
    from etl.transit_routes import route_features

    path = feed(tmp_path, second={"route_short_name": "Active"},
                calendar=[weekly("old", "20261213", "20261214"), weekly("new", "20261207", "20261213")],
                exceptions=[exception("old", "20261213", "2")],
                trips=[{"route_id": "09261126-ST", "trip_id": "old", "service_id": "old", "shape_id": "s1"},
                       {"route_id": "11260127-ST", "trip_id": "new", "service_id": "new", "shape_id": "s2"}])
    with zipfile.ZipFile(path, "a") as archive:
        archive.writestr("stops.txt", "stop_id,stop_lat,stop_lon\nx,43.7,-79.4\ny,43.7,-79.6\n")
        archive.writestr("stop_times.txt", "trip_id,stop_id\nold,x\nnew,y\n")
        archive.writestr("shapes.txt", "shape_id,shape_pt_lon,shape_pt_lat,shape_pt_sequence\n"
                         "s2,-79.6,43.7,0\ns2,-79.5,43.7,1\n")
    active = validate_route_identity_periods(path, date(2026, 12, 7))
    assert active == {"new"}
    assert parse_gtfs_stop_routes(path, active) == {(43.7, -79.6): {"go_transit:11260127-ST"}}
    features = route_features("go_transit", path, active)
    assert [feature["properties"]["route_name"] for feature in features] == ["Active"]


def test_selected_service_week_rejects_truncated_feed(tmp_path):
    path = feed(tmp_path, calendar=[weekly("old", "20261207", "20261212"),
                                    weekly("new", "20261207", "20261212")])
    with pytest.raises(ValueError, match="every service date"):
        validate_route_identity_periods(path, date(2026, 12, 7))


def test_reference_week_is_independent_of_last_calendar_row(tmp_path):
    path = feed(tmp_path, calendar=[weekly("new", "20261201", "20261231"),
                                    weekly("old", "20261101", "20261130")])
    assert validate_route_identity_periods(path, date(2026, 12, 7)) == {"new"}
    assert validate_route_identity_periods(path, date(2026, 11, 7)) == {"old"}


@pytest.mark.parametrize("zone", ["America/Toronto", "America/New_York", "America/Vancouver", None])
def test_service_week_requires_compatible_local_dates(tmp_path, zone):
    path = feed(tmp_path, zone=zone, calendar=[
        weekly("old", "20261207", "20261213"), weekly("new", "20261207", "20261213"),
    ])
    if zone in {"America/Vancouver", None}:
        with pytest.raises(ValueError, match="timezone"):
            validate_route_identity_periods(path, date(2026, 12, 7))
    else:
        assert validate_route_identity_periods(path, date(2026, 12, 7)) == {"old", "new"}


def test_incomplete_stop_or_route_coverage_holds_active_service(tmp_path):
    from etl.load_transit import parse_gtfs_stop_routes
    from etl.transit_routes import route_features

    path = feed(tmp_path, second={"route_short_name": "Other"})
    with zipfile.ZipFile(path, "a") as archive:
        archive.writestr("stops.txt", "stop_id,stop_lat,stop_lon\nx,43.7,-79.4\n")
        archive.writestr("stop_times.txt", "trip_id,stop_id\nold,x\nnew,y\n")
    with pytest.raises(ValueError, match="active route missing valid stop"):
        parse_gtfs_stop_routes(path, {"old", "new"})
    with pytest.raises(ValueError, match="active route missing representative shape"):
        route_features("go_transit", path, {"old", "new"})


def scheduled_feed(tmp_path, agency, first, last, exceptions=None):
    return feed(
        tmp_path, calendar=[weekly("old", first, last), weekly("new", first, last)],
        exceptions=exceptions,
    ).rename(tmp_path / f"{agency}.zip")


def test_common_week_handles_ttc_replacement_timetable_without_moving_explicit_dates(tmp_path):
    feeds = {
        "ttc": scheduled_feed(tmp_path, "ttc", "20261220", "20270102"),
        "miway": scheduled_feed(tmp_path, "miway", "20261201", "20270131",
                                [exception("old", f"202612{day}", "2") for day in range(20, 27)]),
    }
    start, selected = select_service_week(feeds, date(2026, 12, 14))
    assert start == date(2026, 12, 20)
    assert selected == {"ttc": {"old", "new"}, "miway": {"new"}}
    with pytest.raises(ValueError, match="ttc does not cover every service date"):
        select_service_week(feeds, date(2026, 12, 14), exact=True)


def test_common_week_defaults_to_today_and_can_end_on_final_service_day(tmp_path):
    path = scheduled_feed(tmp_path, "ttc", "20261201", "20261221")
    assert select_service_week({"ttc": path}, date(2026, 12, 14))[0] == date(2026, 12, 14)
    assert select_service_week({"ttc": path}, date(2026, 12, 21))[0] == date(2026, 12, 15)


@pytest.mark.parametrize("first,last", [
    ("20261101", "20261213"),  # An entirely past week.
    ("20261221", "20270101"),  # Starts a full week ahead.
    ("20261214", "20261219"),  # Only six days of overlapping service.
])
def test_common_week_rejects_stale_distant_or_short_feeds(tmp_path, first, last):
    feeds = {
        "ttc": scheduled_feed(tmp_path, "ttc", first, last),
        "miway": scheduled_feed(tmp_path, "miway", "20261201", "20270131"),
    }
    with pytest.raises(ValueError, match="No complete shared GTFS service week"):
        select_service_week(feeds, date(2026, 12, 14))


def test_common_week_does_not_hide_an_interior_gap_or_ambiguity(tmp_path):
    path = scheduled_feed(tmp_path, "ttc", "20261201", "20261231",
                          [exception(service, "20261216", "2") for service in ["old", "new"]])
    with pytest.raises(ValueError, match="No complete shared GTFS service week"):
        select_service_week({"ttc": path}, date(2026, 12, 14))
    go = feed(tmp_path, calendar=[weekly("old", "20261201", "20261215"), weekly("new", "20261216", "20261231")])
    with pytest.raises(ValueError, match="schedule-version routes"):
        select_service_week({"go_transit": go}, date(2026, 12, 14))


def test_no_boarding_and_no_alighting_is_a_timing_point_not_a_passenger_stop(tmp_path):
    from etl.load_transit import parse_gtfs_stop_routes

    path = feed(tmp_path)
    with zipfile.ZipFile(path, "a") as archive:
        archive.writestr("stops.txt", "stop_id,stop_lat,stop_lon\nx,43,-79\ny,44,-79\nz,45,-79\nq,46,-79\n")
        archive.writestr("stop_times.txt", "trip_id,stop_id,pickup_type,drop_off_type\n"
                         "old,x,1,1\nold,y,0,1\nold,z,1,0\nold,q,2,2\nnew,x,1,1\n")
    expected = {"go_transit:09261126-ST"}
    assert parse_gtfs_stop_routes(path, {"old"}) == {
        (44, -79): expected, (45, -79): expected, (46, -79): expected,
    }
    with pytest.raises(ValueError, match="active trip missing passenger stops"):
        parse_gtfs_stop_routes(path, {"new"})
