"""Service-day, source-identity and release checks for the nine-operator network."""
from datetime import UTC, date, datetime, timedelta
import hashlib
import json
import subprocess
import sys
import zipfile

import pytest

from etl import load_transit as load
from etl import refresh_candidate as candidate
from etl import transit_routes
from etl.transit_calendar import scheduled_closures, select_service_week


def _feed(folder, agency, dates, *, operator=None, first=None, last=None):
    path = folder / f"{agency}.zip"
    given = load.AGENCY_NAMES[agency] if operator is None else operator
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("agency.txt", f"agency_name,agency_timezone\n{given},America/Toronto\n")
        z.writestr("feed_info.txt", "feed_start_date,feed_end_date\n"
                   f"{first or min(dates):%Y%m%d},{last or max(dates):%Y%m%d}\n")
        z.writestr("calendar_dates.txt", "service_id,date,exception_type\n"
                   + "".join(f"a,{day:%Y%m%d},1\n" for day in dates))
        z.writestr("trips.txt", "route_id,trip_id,service_id,shape_id\n1,1,a,s\n")
        z.writestr("routes.txt", "route_id,route_type,route_short_name\n1,3,22\n")
        z.writestr("stops.txt", "stop_id,stop_lat,stop_lon\nA,43.7,-79.4\n")
        z.writestr("stop_times.txt", "trip_id,stop_id\n1,A\n")
        z.writestr("shapes.txt", "shape_id,shape_pt_sequence,shape_pt_lat,shape_pt_lon\n"
                   "s,1,43.7,-79.4\ns,2,43.8,-79.5\n")
    return path


def _dates(start):
    return [start + timedelta(days=offset) for offset in range(7)]


def test_milton_holidays_have_no_synthetic_trips_and_stay_visible(tmp_path, monkeypatch):
    week = _dates(date(2026, 12, 23))
    closed = week[2:4]
    path = _feed(tmp_path, "milton", [d for d in week if d not in closed])
    first, active = select_service_week({"milton": path}, week[0], exact=True)
    assert active == {"milton": {"a"}}
    assert scheduled_closures(path, first) == ["2026-12-25", "2026-12-26"]
    monkeypatch.setattr(load, "GTFS_CACHE_DIR", tmp_path)
    scores = tmp_path / "scores.csv"
    manifest = tmp_path / "manifest.json"
    load.write_csv({"tract": (1, 50)}, scores)
    load.write_manifest(manifest, ["milton"], scores, 1, first)
    data = json.loads(manifest.read_bytes())
    assert data["scheduled_closures"] == {"milton": ["2026-12-25", "2026-12-26"]}
    assert data["coverage_status"] == "partial"
    assert "Holiday timetable" in " ".join(data["notes"])

    # A future special service published for a holiday must remain eligible.
    _feed(tmp_path, "milton", week)
    assert scheduled_closures(path, first) == []
    assert select_service_week({"milton": path}, first, exact=True)[1] == active


@pytest.mark.parametrize("agency,omitted", [("milton", 1), ("milton", 6), ("yrt", 2), ("ttc", 3)])
def test_only_explicit_milton_closures_fill_service_calendar(tmp_path, agency, omitted):
    week = _dates(date(2026, 12, 23))
    path = _feed(tmp_path, agency, [d for i, d in enumerate(week) if i != omitted])
    with pytest.raises(ValueError, match="every service date"):
        select_service_week({agency: path}, week[0], exact=True)


def test_milton_closures_cannot_extend_feed_boundaries(tmp_path):
    week = _dates(date(2026, 12, 20))
    path = _feed(tmp_path, "milton", week[:5])
    with pytest.raises(ValueError, match="every service date"):
        select_service_week({"milton": path}, week[0], exact=True)
    _feed(tmp_path, "milton", week[:5], last=week[-1])
    assert select_service_week({"milton": path}, week[0], exact=True)[1] == {"milton": {"a"}}


@pytest.mark.parametrize("agency", ["milton", "yrt"])
def test_provider_and_published_dates_must_match_the_timetable(tmp_path, agency):
    week = _dates(date(2026, 12, 13))
    path = _feed(tmp_path, agency, week, operator="Different transit system")
    with pytest.raises(ValueError, match="Wrong GTFS operator"):
        select_service_week({agency: path}, week[0])
    _feed(tmp_path, agency, week, first=week[1])
    with pytest.raises(ValueError, match="outside published"):
        select_service_week({agency: path}, week[0])


def test_known_expiry_is_limited_to_exact_hash_and_dates(tmp_path, monkeypatch):
    path = tmp_path / "yrt.zip"
    assert not load.awaiting_yrt(path, date(2026, 12, 20))
    path.write_bytes(b"exact archived version")
    assert not load.awaiting_yrt(path, date(2026, 12, 20))
    monkeypatch.setattr(load, "YRT_DECEMBER_SHA256", load._sha256(path))
    for day in (date(2026, 12, 20), date(2027, 1, 3)):
        assert load.awaiting_yrt(path, day)
    for day in (date(2026, 12, 19), date(2027, 1, 4)):
        assert not load.awaiting_yrt(path, day)
    path.write_bytes(b"new or unknown stale version")
    assert not load.awaiting_yrt(path, date(2026, 12, 23))


def test_reviewed_go_boundary_substitutes_only_an_automatic_complete_week(tmp_path, monkeypatch):
    day = date(2026, 12, 28)
    dates = _dates(date(2026, 12, 26)) + [date(2027, 1, 2)]
    path = _feed(tmp_path, "go_transit", dates)
    feeds = {"go_transit": path}
    assert load.checked_service_week(feeds, day, exact=False)[0] == date(2026, 12, 27)
    monkeypatch.setattr(load, "GO_DECEMBER_SHA256", load._sha256(path))
    assert load.checked_service_week(feeds, day, exact=False)[0] == date(2026, 12, 26)
    with pytest.raises(ValueError, match="every service date"):
        load.checked_service_week(feeds, day, exact=True)
    feeds["ttc"] = _feed(tmp_path, "ttc", dates[1:])
    with pytest.raises(ValueError, match="every service date"):
        load.checked_service_week(feeds, day, exact=False)


class _Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 12, 23, 12, tzinfo=tz or UTC)


@pytest.mark.parametrize("fault", ["none", "unknown_schedule", "no_yrt", "other_feed", "no_shape", "missing_score"])
def test_deferred_source_review_never_writes_a_partial_candidate(tmp_path, monkeypatch, fault):
    cache = tmp_path / "cache"
    cache.mkdir()
    week = _dates(date(2026, 12, 23))
    york = _feed(cache, "yrt", _dates(date(2026, 12, 13)))
    _feed(cache, "ttc", week[:2] if fault == "other_feed" else week)
    for module in (load, transit_routes):
        monkeypatch.setattr(module, "GTFS_CACHE_DIR", cache)
    if fault != "unknown_schedule":
        monkeypatch.setattr(load, "YRT_DECEMBER_SHA256", load._sha256(york))
    monkeypatch.setattr(load, "GTFS_FEEDS", {"ttc": "local", "yrt": "local"})
    monkeypatch.setattr(load, "MIN_AGENCIES", 2)
    monkeypatch.setattr(load, "datetime", _Clock)
    monkeypatch.setattr(load, "download_feed", lambda name, *a, **kw: (
        cache / f"{name}.zip", not (name == "yrt" and fault == "no_yrt")
    ))
    if fault == "no_shape":
        monkeypatch.setattr(transit_routes, "route_features", lambda *a: [])
    seed = tmp_path / "app/data/demo_seed.json"
    seed.parent.mkdir(parents=True)
    seed.write_text(json.dumps({"geographies": [{"geoid": "tract", "type": "census_tract"}]}))
    monkeypatch.setattr(load, "PROJECT_ROOT", tmp_path)
    key = "different" if fault == "missing_score" else "tract"
    monkeypatch.setattr(load, "compute_scores_postgis", lambda *a: {key: (1, 50.0)})
    out = tmp_path / "candidate"
    args = ["check", "--refresh", "--review-timetables", "--generate-csv", "--output", str(out / "scores.csv")]
    monkeypatch.setattr(sys, "argv", args)
    if fault == "none":
        with pytest.raises(SystemExit) as exc:
            load.main()
        assert exc.value.code == load.AWAITING_TIMETABLE
        # The ordinary loader still requires service dates from every agency.
        args.remove("--review-timetables")
    with pytest.raises(ValueError):
        load.main()
    assert not out.exists()


@pytest.mark.parametrize("exit_code,changed,held", [
    (load.AWAITING_TIMETABLE, False, True),
    (load.AWAITING_TIMETABLE, True, False),
    (1, False, False),
])
def test_refresh_returns_only_diagnostics_for_a_verified_schedule_delay(
    tmp_path, monkeypatch, exit_code, changed, held,
):
    root = tmp_path / "backend"
    for name in ["app/data", "etl", "alembic"]:
        (root / name).mkdir(parents=True)
    (root / "alembic.ini").write_text("[alembic]\n")
    monkeypatch.setattr(candidate, "ROOT", root)
    monkeypatch.setattr(candidate, "datetime", _Clock)
    monkeypatch.setenv("REFRESH_POSTGIS_URL", "postgresql+psycopg://refresh@127.0.0.1/refresh")
    monkeypatch.setattr(load, "YRT_DECEMBER_SHA256", hashlib.sha256(b"expected").hexdigest())

    def simulate(args, **kwargs):
        if args[1] != "etl/load_transit.py":
            return
        assert "--review-timetables" in args and "--allow-partial" not in args
        archive = kwargs["cwd"] / "app/data/gtfs_cache/yrt.zip"
        archive.parent.mkdir()
        archive.write_bytes(b"changed" if changed else b"expected")
        raise subprocess.CalledProcessError(exit_code, args)

    monkeypatch.setattr(candidate.subprocess, "run", simulate)
    dest, diagnostics = tmp_path / "export", tmp_path / "diagnostics"
    if held:
        assert candidate.refresh("transit", dest, diagnostics) == "awaiting-timetable"
    else:
        with pytest.raises(subprocess.CalledProcessError):
            candidate.refresh("transit", dest, diagnostics)
    assert not dest.exists()
    state = json.loads((diagnostics / "refresh-diagnostics.json").read_bytes())
    assert state["status"] == ("awaiting-timetable" if held else "failed")
    assert state["steps"][-1]["status"] == state["status"]


@pytest.mark.parametrize("flags", [
    [], ["--refresh"], ["--refresh", "--generate-csv", "--service-start", "2026-12-13"],
    ["--refresh", "--generate-csv", "--allow-partial"], ["--refresh", "--generate-csv", "--skip-download"],
])
def test_timetable_hold_is_only_available_in_a_fresh_complete_review(monkeypatch, flags):
    monkeypatch.setattr(sys, "argv", ["load_transit", "--review-timetables", *flags])
    monkeypatch.setattr(load, "download_feed", lambda *a, **kw: pytest.fail("Unexpected download"))
    with pytest.raises(SystemExit) as exc:
        load.main()
    assert exc.value.code == 2


def test_yrt_uses_a_public_archive_and_keeps_licence_and_coverage_details():
    assert load.GTFS_FEEDS["yrt"] == "https://files.mobilitydatabase.org/mdb-728/latest.zip"
    manifest = json.loads(load.CANONICAL_MANIFEST_PATH.read_bytes())
    agencies = {a["id"]: a for a in manifest["included_agencies"]}
    assert agencies.keys() == load.GTFS_FEEDS.keys()
    assert agencies["yrt"]["name"] == "York Region Transit"
    assert agencies["milton"]["name"] == "Milton Transit"
    assert "Contains information licensed under the Open Government Licence – Milton." in manifest["notes"]
    assert "Contains public transit Information made available under YRT's Open Data Licence." in manifest["notes"]
    # Numeric evidence is pinned to the dated snapshot for revision 0019.
    if agencies["yrt"]["feed_sha256"] == load.YRT_DECEMBER_SHA256:
        assert manifest["service_calendar_policy"]["service_end_date"] <= "2026-12-19"


def test_agency_expansion_uses_independent_route_ids(tmp_path):
    dates = _dates(date(2026, 12, 13))
    feeds = {k: _feed(tmp_path, k, dates) for k in ("milton", "yrt")}
    week, active = select_service_week(feeds, dates[0], exact=True)
    assert week == dates[0]
    stops = load.merge_stop_routes({k: load.parse_gtfs_stop_routes(path, active[k]) for k, path in feeds.items()})
    assert stops == {(43.7, -79.4): {"milton:1", "yrt:1"}}
    for agency, path in feeds.items():
        feature, = transit_routes.route_features(agency, path, active[agency])
        assert feature["properties"]["transit_category"] == agency
        assert feature["properties"]["agency"] == load.AGENCY_NAMES[agency]
