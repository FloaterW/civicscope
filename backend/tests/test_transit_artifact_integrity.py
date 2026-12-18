"""Exercise export through candidate validation and deployment hash verification."""

import csv
from datetime import UTC, datetime
import json
import sys
import zipfile

import pytest

from app.services.refresh_provenance import packaged_digest, verified_sources
from etl import load_transit, refresh_candidate, transit_routes


@pytest.mark.parametrize("flag,filename", [
    ("--output", "transit_scores.csv"),
    ("--manifest-output", "transit_manifest.json"),
    ("--routes-output", "transit_routes.geojson"),
    ("--routes-output", "transit_manifest.json"),
    ("--output", "transit_routes.geojson"),
])
def test_partial_refresh_cannot_target_any_packaged_file(
    tmp_path, monkeypatch, capsys, flag, filename,
):
    packaged = load_transit.CANONICAL_SCORES_PATH.parent
    args = ["load_transit", "--generate-csv", "--allow-partial"]
    if flag != "--output":
        args.extend(["--output", str(tmp_path / "diagnostic.csv")])
    args.extend([flag, str(packaged / "subdir" / ".." / filename)])
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setattr(load_transit, "download_feed", lambda *a, **kw: pytest.fail("Unsafe output"))
    with pytest.raises(SystemExit) as error:
        load_transit.main()
    assert error.value.code == 2
    assert "diagnostic only" in capsys.readouterr().err


def test_packaged_transit_includes_all_configured_agencies_and_verifiable_artifacts():
    directory = load_transit.CANONICAL_SCORES_PATH.parent
    refresh_candidate.validate_candidate("transit", directory, directory)
    assert "transit" in verified_sources(directory)
    manifest = json.loads(load_transit.CANONICAL_MANIFEST_PATH.read_bytes())
    for agency in manifest["included_agencies"]:
        assert datetime.fromisoformat(agency["feed_retrieved_at"]).tzinfo
        assert len(bytes.fromhex(agency["feed_sha256"])) == 32
    features = json.loads((directory / "transit_routes.geojson").read_bytes())["features"]
    assert manifest["artifacts"]["transit_routes.geojson"]["feature_count"] == len(features)
    assert manifest["artifacts"]["transit_scores.csv"]["tract_count"] == 1338
    for feature in features:
        assert feature["geometry"]["type"] == "LineString"
        assert len(feature["geometry"]["coordinates"]) > 1


def test_generated_transit_candidate_hashes_survive_lf_checkout(tmp_path, monkeypatch):
    cache, candidate, checkout = (tmp_path / name for name in ("feeds", "candidate", "checkout"))
    for folder in (cache, candidate, checkout):
        folder.mkdir()
    feed = cache / "ttc.zip"
    with zipfile.ZipFile(feed, "w") as archive:
        for name, contents in {
            "agency.txt": "agency_timezone\nAmerica/Toronto\n",
            "routes.txt": "route_id,route_type,route_short_name\nr1,3,10\n",
            "trips.txt": "trip_id,route_id,shape_id,service_id\nt1,r1,s1,weekday\n",
            "calendar.txt": (
                "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
                "weekday,1,1,1,1,1,1,1,20261207,20261213\n"
            ),
            "stop_times.txt": "trip_id,stop_id\nt1,stop1\n",
            "stops.txt": "stop_id,stop_lat,stop_lon\nstop1,43.7,-79.4\n",
            "shapes.txt": "shape_id,shape_pt_lon,shape_pt_lat,shape_pt_sequence\ns1,-79.4,43.7,0\ns1,-79.3,43.8,1\n",
        }.items():
            archive.writestr(name, contents)
    monkeypatch.setattr(load_transit, "GTFS_FEEDS", {"ttc": "https://example.invalid/feed.zip"})
    monkeypatch.setattr(load_transit, "GTFS_CACHE_DIR", cache)
    monkeypatch.setattr(transit_routes, "GTFS_CACHE_DIR", cache)
    monkeypatch.setattr(load_transit, "MIN_AGENCIES", 1)
    monkeypatch.setattr(load_transit, "download_feed", lambda *args, **kwargs: (feed, True))
    monkeypatch.setattr(load_transit, "compute_scores_postgis", lambda *args: {
        "tract-a": (0, 0.0), "tract-b": (1, 100.0),
    })
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    monkeypatch.setattr(sys, "argv", [
        "load_transit", "--generate-csv", "--service-start", "2026-12-07",
        "--output", str(candidate / "transit_scores.csv"),
        "--manifest-output", str(candidate / "transit_manifest.json"),
        "--routes-output", str(candidate / "transit_routes.geojson"),
    ])
    load_transit.main()
    with (candidate / "transit_scores.csv").open(newline="", encoding="utf-8") as handle:
        assert list(csv.DictReader(handle)) == [
            {"geoid": "tract-a", "transit_route_count": "0", "transit_score": "0.0"},
            {"geoid": "tract-b", "transit_route_count": "1", "transit_score": "100.0"},
        ]
    names = refresh_candidate.ARTIFACTS["transit"]
    evidence = {"sources": {"transit": {
        "last_checked_at": datetime.now(UTC).isoformat(),
        "artifacts": {name: {"sha256": refresh_candidate.digest(candidate / name)} for name in names},
    }}}
    (candidate / "refresh_manifest.json").write_bytes(json.dumps(evidence).encode())
    for name in (*names, "refresh_manifest.json"):
        raw = (candidate / name).read_bytes()
        assert b"\r\n" not in raw
        # Simulate the repository's `* text=auto eol=lf` checkout policy.
        (checkout / name).write_bytes(raw.replace(b"\r\n", b"\n"))
    seed = {"geographies": [{"geoid": geoid, "type": "census_tract"} for geoid in ("tract-a", "tract-b")]}
    for folder in (candidate, checkout):
        (folder / "demo_seed.json").write_bytes(json.dumps(seed).encode())
    refresh_candidate.validate_candidate("transit", candidate, checkout)
    manifest = json.loads((checkout / "transit_manifest.json").read_bytes())
    assert manifest["method_version"] == "routes-within-800m-service-week-v4"
    assert manifest["normalization"]["universe"] == "all-supported-census-tracts-including-zero-route-tracts"
    assert manifest["service_calendar_policy"] == {
        "method": "active-trips-over-seven-service-dates", "calendar_filtering": True,
        "service_reference_date": "2026-12-07", "service_end_date": "2026-12-13",
        "timezone": "America/Toronto", "days": 7,
    }
    for name in names:
        assert evidence["sources"]["transit"]["artifacts"][name]["sha256"] == packaged_digest(checkout / name)
    assert manifest["artifacts"]["transit_scores.csv"]["sha256"] == packaged_digest(checkout / "transit_scores.csv")
    assert "transit" in verified_sources(checkout)

    # A bad shape late in the run must leave every existing file unchanged.
    previous = {name: (candidate / name).read_bytes() for name in names}
    monkeypatch.setattr(load_transit, "compute_scores_postgis", lambda *_: {"tract-a": (9, 45.0)})

    def broken_shape(*_):
        raise ValueError("Invalid shape")

    monkeypatch.setattr(transit_routes, "write_routes", broken_shape)
    with pytest.raises(ValueError, match="Invalid shape"):
        load_transit.main()
    assert previous == {name: (candidate / name).read_bytes() for name in names}
