"""Prevent schedule-version IDs from silently inflating route counts."""
import csv
import io
import zipfile

import pytest

from etl.transit_calendar import validate_route_identity_periods


def feed(tmp_path, *, second=None, calendar=None, exceptions=None, trips=None):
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
    feed(tmp_path, exceptions=[exception("old", "20261127"), exception("new", "20261130")])
    monkeypatch.setattr(load_transit, "GTFS_CACHE_DIR", tmp_path)
    monkeypatch.setattr(load_transit, "GTFS_FEEDS", {"go_transit": "https://example.invalid/feed.zip"})
    monkeypatch.setattr(load_transit, "compute_scores_postgis", lambda *args: pytest.fail("Must hold before scoring"))
    destination = tmp_path / "scores.csv"
    monkeypatch.setattr(sys, "argv", ["load_transit", "--skip-download", "--generate-csv", "--output", str(destination)])
    with pytest.raises(ValueError, match="schedule-version routes"):
        load_transit.main()
    assert not destination.exists()
