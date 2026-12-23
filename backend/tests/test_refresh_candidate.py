"""Offline safety contracts for reviewed refreshes and source freshness."""
import json
import importlib.util
import subprocess
import sys
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.services import data_status
from etl import refresh_candidate as refresh
from etl import transit_routes
from etl.load_transit import GTFS_FEEDS, METHOD_VERSION
from etl.transit_calendar import service_calendar_policy


def put_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


@pytest.fixture
def artifact_dirs(tmp_path):
    before, after = tmp_path / "before", tmp_path / "after"
    seed = {"geographies": [{"geoid": "city", "type": "municipality"}, {"geoid": "tract", "type": "census_tract"}]}
    for directory in (before, after):
        directory.mkdir()
        put_json(directory / "demo_seed.json", seed)
        (directory / "statcan_ct_metrics.csv").write_text("geoid,year\ntract,2021\n")
        (directory / "transit_scores.csv").write_text("geoid,transit_route_count,transit_score\ntract,1,50.0\n")
        put_json(directory / "transit_routes.geojson", {"type": "FeatureCollection", "features": [
            {"properties": {"agency_id": agency}} for agency in GTFS_FEEDS
        ]})
        put_json(directory / "transit_manifest.json", {
            "coverage_status": "complete", "included_agencies": [{"id": agency} for agency in GTFS_FEEDS],
            "method_version": METHOD_VERSION,
            "service_calendar_policy": service_calendar_policy(datetime(2026, 12, 7).date()),
            "artifacts": {
                "transit_scores.csv": {"sha256": refresh.digest(directory / "transit_scores.csv"), "tract_count": 1},
                "transit_routes.geojson": {
                    "sha256": refresh.digest(directory / "transit_routes.geojson"), "feature_count": len(GTFS_FEEDS),
                },
            },
        })
    return before, after


def test_complete_transit_candidate_passes(artifact_dirs):
    refresh.validate_candidate("transit", *artifact_dirs)


@pytest.mark.parametrize("row", ["1,49.9", "1,nan", "-1,50.0", "9999,50.0", ",", "1.5,50.0"])
def test_rejects_transit_value_drift_even_with_a_matching_digest(artifact_dirs, row):
    before, after = artifact_dirs
    path = after / "transit_scores.csv"
    path.write_text(f"geoid,transit_route_count,transit_score\ntract,{row}\n")
    manifest = json.loads((after / "transit_manifest.json").read_bytes())
    manifest["artifacts"][path.name]["sha256"] = refresh.digest(path)
    put_json(after / "transit_manifest.json", manifest)
    with pytest.raises(ValueError, match="Transit"):
        refresh.validate_candidate("transit", before, after)


def test_cmhc_supported_cells_exclude_unpublished_years_and_keep_zero(tmp_path):
    path = tmp_path / "tracts.csv"
    path.write_text("geoid,year,housing_starts_total,housing_completions\n5350001.00,2022,1,0\n5350001.00,2023,2,\n")
    assert refresh.cmhc_tract_cells(path) == {
        ("5350001.00", 2022, "housing_starts_total"),
        ("5350001.00", 2022, "housing_completions"),
        ("5350001.00", 2023, "housing_starts_total"),
    }


def test_cmhc_candidate_cannot_drop_an_existing_tract_value(artifact_dirs):
    before, after = artifact_dirs
    for directory in (before, after):
        put_json(directory / "demo_seed.json", {"geographies": [
            {"geoid": "city", "name": "Toronto", "type": "municipality"},
            {"geoid": "5350001.00", "county": "Toronto", "type": "census_tract"},
        ]})
        years = [2023, 2024, 2025]
        put_json(directory / "cmhc_seed.json", {"metadata": {"years": [2022, *years]}, "metrics": [
            {"geoid": "city", "year": year, "rental_universe": 7,
             "housing_starts_total": 1 if year == 2022 else 2, "housing_completions": 0}
            for year in [2022, *years]
        ]})
        (directory / "cmhc_tract_zone_crosswalk.csv").write_text(
            "geoid,zone_code,zone_name,match_type\n5350001.00,01,South,direct\n"
        )
        (directory / "cmhc_zone_rms.csv").write_text("zone_name,year,vacancy_rate,average_rent_total,rental_universe\n"
            + "".join(f"South,{year},2,1750,7\n" for year in years))
        (directory / "cmhc_tract_rms.csv").write_text("geoid,year,rental_universe\n"
            + "".join(f"5350001.00,{year},7\n" for year in years))
        (directory / "cmhc_ct_metrics.csv").write_text(
            "geoid,year,housing_starts_total,housing_starts_total_source,housing_completions,housing_completions_source\n"
            "5350001.00,2022,1,official,0,official\n"
            + "".join(f"5350001.00,{year},2,official,0,official\n" for year in years)
        )
    refresh.validate_candidate("cmhc", before, after)
    rental_file = after / "cmhc_tract_rms.csv"
    original = rental_file.read_text()
    rental_file.write_text(original.replace("2025,7", "2025,6"))
    with pytest.raises(ValueError, match="do not reconcile"):
        refresh.validate_candidate("cmhc", before, after)
    rental_file.write_text(original)
    construction = after / "cmhc_ct_metrics.csv"
    original = construction.read_text()
    for bad_count in (0, 2):
        construction.write_text(original.replace("2022,1,official", f"2022,{bad_count},official"))
        with pytest.raises(ValueError, match="construction totals do not reconcile"):
            refresh.validate_candidate("cmhc", before, after)
    construction.write_text(original.replace("2023,2,official,0", "2023,2,official,1"))
    with pytest.raises(ValueError, match="construction totals do not reconcile"):
        refresh.validate_candidate("cmhc", before, after)
    construction.write_text(original.replace("2023,2,official", "2023,2,estimated_parent"))
    with pytest.raises(ValueError, match="Missing direct CMHC tract"):
        refresh.validate_candidate("cmhc", before, after)
    construction.write_text(original.replace("2023,2,official", "2023,,"))
    with pytest.raises(ValueError, match="removed 1 supported CMHC tract cells"):
        refresh.validate_candidate("cmhc", before, after)


@pytest.mark.parametrize("fault", [
    "partial", "agency", "omitted_agency", "overlay", "missing_tract", "duplicate_tract",
    "hash", "geographies", "missing_artifact", "missing_policy", "incomplete_week", "unfiltered",
    "wrong_feature_count", "wrong_tract_count",
])
def test_rejects_invalid_transit_candidate(artifact_dirs, fault):
    before, after = artifact_dirs
    manifest = json.loads((after / "transit_manifest.json").read_text())
    if fault == "partial":
        manifest["coverage_status"] = "partial"
    elif fault == "agency":
        manifest["included_agencies"].append({"id": "miway"})
    elif fault == "omitted_agency":
        manifest["included_agencies"].pop()
    elif fault == "overlay":
        path = after / "transit_routes.geojson"
        overlay = json.loads(path.read_text())
        overlay["features"].pop()
        put_json(path, overlay)
        manifest["artifacts"][path.name]["sha256"] = refresh.digest(path)
    elif fault == "missing_policy":
        del manifest["service_calendar_policy"]
    elif fault == "incomplete_week":
        manifest["service_calendar_policy"]["service_end_date"] = "2026-12-12"
    elif fault == "unfiltered":
        manifest["service_calendar_policy"]["calendar_filtering"] = False
    elif fault == "missing_tract":
        (after / "transit_scores.csv").write_text("geoid,transit_score\n")
    elif fault == "duplicate_tract":
        (after / "transit_scores.csv").write_text("geoid,transit_score\ntract,42\ntract,42\n")
    elif fault == "hash":
        manifest["artifacts"]["transit_routes.geojson"]["sha256"] = "incorrect"
    elif fault == "wrong_feature_count":
        manifest["artifacts"]["transit_routes.geojson"]["feature_count"] += 1
    elif fault == "wrong_tract_count":
        manifest["artifacts"]["transit_scores.csv"]["tract_count"] += 1
    elif fault == "geographies":
        put_json(after / "demo_seed.json", {"geographies": []})
    else:
        (after / "transit_routes.geojson").unlink()
    put_json(after / "transit_manifest.json", manifest)
    with pytest.raises(ValueError):
        refresh.validate_candidate("transit", before, after)


@pytest.fixture
def isolated_root(tmp_path, artifact_dirs, monkeypatch):
    import shutil
    root = tmp_path / "root"
    shutil.copytree(artifact_dirs[0], root / "app" / "data")
    (root / "app/data/statcan_population.csv").write_text("sample\n")
    (root / "etl").mkdir()
    (root / "alembic").mkdir()
    (root / "alembic.ini").write_text("[alembic]\n")
    monkeypatch.setattr(refresh, "ROOT", root)
    return root


def test_existing_destination_is_untouched(isolated_root, tmp_path, monkeypatch):
    output = tmp_path / "candidate"
    output.mkdir()
    sentinel = output / "keep.txt"
    sentinel.write_text("existing")
    run = MagicMock()
    monkeypatch.setattr(refresh.subprocess, "run", run)
    with pytest.raises(ValueError, match="existing"):
        refresh.refresh("census", output)
    assert sentinel.read_text() == "existing"
    run.assert_not_called()


def test_failed_etl_never_changes_canonical_data_or_creates_output(isolated_root, tmp_path, monkeypatch):
    canonical = isolated_root / "app/data/demo_seed.json"
    original = canonical.read_bytes()
    def fail(*args, **kwargs):
        (kwargs["cwd"] / "app/data/demo_seed.json").write_text("broken candidate")
        raise subprocess.CalledProcessError(1, args[0])
    monkeypatch.setattr(refresh.subprocess, "run", fail)
    output = tmp_path / "candidate"
    with pytest.raises(subprocess.CalledProcessError):
        refresh.refresh("census", output)
    assert canonical.read_bytes() == original
    assert not output.exists()


def test_validation_failure_never_creates_output(isolated_root, tmp_path, monkeypatch):
    monkeypatch.setattr(refresh.subprocess, "run", MagicMock())
    def reject(*args):
        raise ValueError("invalid artifact")
    monkeypatch.setattr(refresh, "validate_candidate", reject)
    output = tmp_path / "candidate"
    with pytest.raises(ValueError, match="invalid artifact"):
        refresh.refresh("census", output)
    assert not output.exists()


def test_failed_refresh_retains_sanitized_evidence_without_publishing(isolated_root, tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        Path(kwargs["env"]["REFRESH_DIAGNOSTICS_FILE"]).write_text(json.dumps({
            "dataset": "census-tracts", "attempt": 3, "outcome": "failed", "http_status": 503,
            "response_body": "sensitive response", "environment": "secret database URL",
        }) + "\n")
        raise subprocess.CalledProcessError(1, ["secret command"], stderr="sensitive response")
    monkeypatch.setattr(refresh.subprocess, "run", fail)
    output, evidence = tmp_path / "candidate", tmp_path / "diagnostics"
    with pytest.raises(subprocess.CalledProcessError):
        refresh.refresh("census", output, evidence)
    assert not output.exists()
    summary = json.loads((evidence / "refresh-diagnostics.json").read_text())
    assert summary["status"] == "failed"
    assert summary["steps"] == [{"command": "etl/load_census.py", "status": "failed", "error_type": "CalledProcessError", "exit_code": 1}]
    events = json.loads((evidence / "fetch-events.json").read_text())
    assert events == [{"dataset": "census-tracts", "attempt": 3, "outcome": "failed", "http_status": 503}]
    for path in evidence.iterdir():
        assert "sensitive" not in path.read_text()
        assert "secret" not in path.read_text()


def test_validated_candidate_and_success_evidence_are_separate(isolated_root, tmp_path, monkeypatch):
    run = MagicMock()
    monkeypatch.setattr(refresh.subprocess, "run", run)
    output, evidence = tmp_path / "candidate", tmp_path / "diagnostics"
    refresh.refresh("census", output, evidence)
    assert (output / "demo_seed.json").is_file()
    assert run.call_args.args[0][1:] == ["-m", "etl.verify_population"]
    manifest = json.loads((output / "refresh_manifest.json").read_bytes())["sources"]
    assert set(manifest) == {"census", "population"}
    assert manifest["population"]["check_scope"]
    name = "statcan_population.csv"
    assert manifest["population"]["artifacts"][name] == {
        "sha256": refresh.digest(output / name), "changed": False,
    }
    assert json.loads((evidence / "refresh-diagnostics.json").read_text())["status"] == "validated-candidate"
    assert not (output / "refresh-diagnostics.json").exists()


def test_failed_supplemental_check_prevents_release_of_primary_candidate(isolated_root, tmp_path, monkeypatch):
    failure = subprocess.CalledProcessError(1, ["etl.verify_population"])
    monkeypatch.setattr(refresh.subprocess, "run", MagicMock(side_effect=[None, None, failure]))
    output, evidence = tmp_path / "candidate", tmp_path / "diagnostics"
    with pytest.raises(subprocess.CalledProcessError):
        refresh.refresh("census", output, evidence)
    assert not output.exists()
    state = json.loads((evidence / "refresh-diagnostics.json").read_bytes())
    assert state["status"] == "failed"
    assert state["steps"][-1]["command"] == "etl.verify_population"
    assert state["steps"][-1]["status"] == "failed"


def test_diagnostic_failure_preserves_original_refresh_error(isolated_root, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(refresh.subprocess, "run", MagicMock(side_effect=subprocess.CalledProcessError(1, ["etl"])))
    monkeypatch.setattr(refresh, "save_diagnostics", MagicMock(side_effect=OSError("sensitive diagnostic path")))
    with pytest.raises(subprocess.CalledProcessError):
        refresh.refresh("census", tmp_path / "candidate", tmp_path / "diagnostics")
    assert capsys.readouterr().err == "Unable to retain refresh diagnostics: OSError\n"
    assert not (tmp_path / "candidate").exists()


@pytest.mark.parametrize("layout", ["inside", "ancestor", "same", "existing"])
def test_diagnostics_never_overlap_or_overwrite_candidate(isolated_root, tmp_path, monkeypatch, layout):
    output = tmp_path / "candidate"
    evidence = {"inside": output / "diagnostics", "ancestor": tmp_path, "same": output, "existing": tmp_path / "existing"}[layout]
    if layout == "existing":
        evidence.mkdir()
    run = MagicMock()
    monkeypatch.setattr(refresh.subprocess, "run", run)
    with pytest.raises(ValueError, match="diagnostics directory"):
        refresh.refresh("census", output, evidence)
    run.assert_not_called()


def test_transit_source_archives_are_preserved_exactly(tmp_path):
    after, candidate = tmp_path / "staged", tmp_path / "candidate"
    (after / "gtfs_cache").mkdir(parents=True)
    candidate.mkdir()
    original = after / "gtfs_cache/ttc.zip"
    original.write_bytes(b"exact upstream ZIP bytes")
    put_json(after / "transit_manifest.json", {"included_agencies": [{
        "id": "ttc", "feed_sha256": refresh.digest(original), "feed_retrieved_at": "2026-11-20T00:00:00Z",
    }]})
    evidence = refresh.retain_transit_inputs(after, candidate)
    assert (candidate / "source-inputs/ttc.zip").read_bytes() == original.read_bytes()
    assert evidence["source-inputs/ttc.zip"]["sha256"] == refresh.digest(original)
    # CI executes this file as a script, without pytest's backend import path.
    script_candidate = tmp_path / "script-candidate"
    script_candidate.mkdir()
    subprocess.run([
        sys.executable, "-I", "-c",
        "import runpy,sys; from pathlib import Path; module=runpy.run_path(sys.argv[1]); "
        "module['retain_transit_inputs'](Path(sys.argv[2]),Path(sys.argv[3]))",
        str(Path(refresh.__file__).resolve()), str(after), str(script_candidate),
    ], cwd=tmp_path, check=True, timeout=30)
    assert (script_candidate / "source-inputs/ttc.zip").read_bytes() == original.read_bytes()


@pytest.mark.parametrize("fault", ["missing", "changed", "unexpected"])
def test_transit_source_archive_integrity_blocks_candidate(tmp_path, fault):
    after, candidate = tmp_path / "staged", tmp_path / "candidate"
    (after / "gtfs_cache").mkdir(parents=True)
    candidate.mkdir()
    if fault == "changed":
        (after / "gtfs_cache/ttc.zip").write_bytes(b"changed")
    put_json(after / "transit_manifest.json", {"included_agencies": [{
        "id": "../outside" if fault == "unexpected" else "ttc", "feed_sha256": "not-the-hash",
    }]})
    with pytest.raises(ValueError, match="agency|missing or changed"):
        refresh.retain_transit_inputs(after, candidate)


@pytest.mark.parametrize("url", ["", "postgresql://user:127.0.0.1@remote.example/db", "postgresql://remote.example/127.0.0.1", "postgresql://127.0.0.1.evil.example/db"])
def test_transit_rejects_nonlocal_database_before_running_etl(isolated_root, tmp_path, monkeypatch, url):
    monkeypatch.setenv("REFRESH_POSTGIS_URL", url)
    run = MagicMock()
    monkeypatch.setattr(refresh.subprocess, "run", run)
    with pytest.raises(ValueError, match="local"):
        refresh.refresh("transit", tmp_path / "candidate")
    run.assert_not_called()


def test_publish_copy_failure_does_not_leave_partial_candidate(isolated_root, tmp_path, monkeypatch):
    monkeypatch.setattr(refresh.subprocess, "run", MagicMock())
    output = tmp_path / "candidate"
    original_copy = refresh.shutil.copy2
    def fail_publish(source, destination, *args, **kwargs):
        if str(destination).endswith("statcan_ct_metrics.csv"):
            raise OSError("disk full")
        return original_copy(source, destination, *args, **kwargs)
    monkeypatch.setattr(refresh.shutil, "copy2", fail_publish)
    with pytest.raises(OSError, match="disk full"):
        refresh.refresh("census", output)
    assert not output.exists()


def gtfs(path, *, missing=None, longitude="-79.4", points=2):
    contents = {
        "routes.txt": "route_id,route_type,route_short_name\nr1,3,10\n",
        "trips.txt": "route_id,shape_id\nr1,s1\nr1,s1\nr1,unused\n",
        "shapes.txt": "shape_id,shape_pt_lon,shape_pt_lat,shape_pt_sequence\n" + "".join(f"s1,{longitude},43.7,{i}\n" for i in range(points)),
    }
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in contents.items():
            if name != missing:
                archive.writestr("nested/" + name, content)


@pytest.mark.parametrize("missing", ["routes.txt", "trips.txt", "shapes.txt"])
def test_gtfs_requires_shape_inputs(tmp_path, missing):
    path = tmp_path / "ttc.zip"
    gtfs(path, missing=missing)
    with pytest.raises(ValueError, match="missing"):
        transit_routes.route_features("ttc", path)


@pytest.mark.parametrize("longitude", ["nan", "inf", "181", "-181"])
def test_gtfs_rejects_invalid_coordinates(tmp_path, longitude):
    path = tmp_path / "ttc.zip"
    gtfs(path, longitude=longitude)
    with pytest.raises(ValueError, match="invalid route coordinates"):
        transit_routes.route_features("ttc", path)


def test_gtfs_rejects_incomplete_shape(tmp_path):
    path = tmp_path / "ttc.zip"
    gtfs(path, points=1)
    with pytest.raises(ValueError, match="incomplete shape"):
        transit_routes.route_features("ttc", path)


def test_routes_use_exact_selected_cached_agencies(tmp_path, monkeypatch):
    monkeypatch.setattr(transit_routes, "GTFS_CACHE_DIR", tmp_path)
    for agency in ("ttc", "miway"):
        gtfs(tmp_path / f"{agency}.zip")
    output = tmp_path / "routes.geojson"
    assert transit_routes.write_routes(["ttc", "miway"], output) == 2
    features = json.loads(output.read_text())["features"]
    assert {f["properties"]["agency_id"] for f in features} == {"ttc", "miway"}
    assert all(len(f["geometry"]["coordinates"]) == 2 for f in features)


@pytest.mark.parametrize("checked,expected", [(None, "unknown"), (123, "unknown"), (["date"], "unknown"), ({"date": "2026-01-01"}, "unknown"), ("bad-date", "unknown"), ("2026-01-01", "unknown"), ("future", "unknown"), ("recent", "checked"), ("old", "overdue")])
def test_freshness_uses_verified_checks_not_observation_year(tmp_path, monkeypatch, checked, expected):
    if checked in ("future", "recent", "old"):
        days = {"future": 2, "recent": -1, "old": -200}[checked]
        checked = (datetime.now(UTC) + timedelta(days=days)).isoformat()
    put_json(tmp_path / "refresh_manifest.json", {"sources": {name: {"last_checked_at": checked} for name in ("census", "cmhc", "transit")}})
    monkeypatch.setattr(data_status, "files", lambda package: tmp_path)
    monkeypatch.setattr(data_status, "verified_sources", lambda directory: json.loads((directory / "refresh_manifest.json").read_text())["sources"])
    monkeypatch.setattr(data_status, "load_transit_manifest", lambda: {"packaged_at": "2026-09-01", "coverage_status": "complete"})
    db = MagicMock()
    db.query.return_value.scalar.side_effect = [2021, 2025]
    db.query.return_value.filter.return_value.scalar.return_value = None
    db.query.return_value.count.return_value = 1363
    result = data_status.build_data_status(db)
    assert [s["observation_year"] for s in result["sources"]] == [2021, 2025, None]
    assert all(s["check_status"] == expected for s in result["sources"])
    assert result["last_database_load_at"] is None
    if expected == "unknown":
        assert all(s["last_checked_at"] is None for s in result["sources"])


@pytest.fixture
def monitor():
    spec = importlib.util.spec_from_file_location("civicscope_monitor_test", Path(__file__).resolve().parents[2] / "scripts/monitor.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Both the December 18 and December 23 default municipal summaries use the
# latest complete construction year. The newer October-only survey does not.
MUNICIPAL_SUMMARY = {"population": 6_711_985, "housing_starts_total": 27_633, "housing_completions": 38_087}
SUMMARY_BYTES = json.dumps(MUNICIPAL_SUMMARY).encode()


def test_monitor_covers_all_refresh_jobs_and_their_supplemental_checks(monitor):
    assert monitor.SOURCE_GROUPS == {
        job: (job, *refresh.SUPPLEMENT_CHECKS.get(job, {})) for job in refresh.ARTIFACTS
    }
    assert set(monitor.SERIES) == set(refresh.ARTIFACTS) | set(refresh.SUPPLEMENTAL)


def test_monitor_recovers_cold_start_without_masking_retry(monitor, monkeypatch, tmp_path):
    responses = iter([TimeoutError("sleeping"), (b'{"status":"ok"}', 0.2), (b'CivicScope', 0.1),
                      (SUMMARY_BYTES, 0.1), (b'{"geography_count":1363}', 0.1), (json.dumps(archive_response()).encode(), 0.1)])
    def read(url):
        result = next(responses)
        if isinstance(result, Exception):
            raise result
        return result
    monkeypatch.setattr(monitor, "read", read)
    clock = iter([0.0, 60.0, 65.2])
    monkeypatch.setattr(monitor, "time", SimpleNamespace(monotonic=lambda: next(clock, 65.3), sleep=MagicMock()))
    results = monitor.check("https://api.example", "https://frontend.example")
    assert len(results) == 5
    assert results[0]["retried"] is True
    assert results[0]["slow"] and results[0]["total_seconds"] == 65.2
    assert results[0]["seconds"] == 0.2
    assert results[0]["first_failure"] == {"type": "TimeoutError", "seconds": 60.0}
    assert not any("error" in result for result in results)
    summary = tmp_path / "monitor.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    assert monitor.report(results) == 0
    assert "RECOVERED after retry in 65.2 seconds" in summary.read_text(encoding="utf-8")


def test_monitor_rejects_ambiguous_evidence_without_invalidating_other_sources(monitor):
    duplicate = {"source": "census", "check_status": "checked"}
    checks = monitor.source_checks({"sources": [
        duplicate, None, {"source": "cmhc", "check_status": "checked"}, duplicate,
        {"source": "transit", "check_status": "checked", "coverage": "unrecognized"},
    ]})
    assert {row["source"] for row in checks if monitor.source_verified(row)} == {"cmhc"}
    for rows in [None, {}, ["malformed"]]:
        assert all(row["status"] == "unknown" for row in monitor.source_checks({"sources": rows}))


def test_monitor_reports_persistent_invalid_content_and_continues(monitor, monkeypatch):
    def read(url):
        if url.endswith("/health"):
            return b'{"status":"degraded"}', 0.1
        if "summary" in url:
            return SUMMARY_BYTES, 0.1
        if "data-status" in url:
            return b'{"geography_count":1363}', 0.1
        if "trreb-archive" in url:
            return json.dumps(archive_response()).encode(), 0.1
        return b'CivicScope', 0.1
    monkeypatch.setattr(monitor, "read", read)
    monkeypatch.setattr(monitor.time, "sleep", MagicMock())
    results = monitor.check("https://api.example", "https://frontend.example")
    assert results[0]["check"] == "api_health"
    assert results[0]["error"] == "ValueError"
    assert results[0]["attempts"] == 2
    assert len(results) == 5
    assert all("error" not in result for result in results[1:])


def archive_response():
    return {"geoid": "3520005", "period": "2025", "preview_only": False,
            "source_sha256": "a" * 64, "archive_sha256": "b" * 64,
            "median_price": 855000, "sales": 23196, "property_days": 44}


def review_rows(status="checked", coverage="complete"):
    return [
        {"source": name, "check_status": status, "coverage": coverage if name == "transit" else None}
        for name in ("census", "cmhc", "transit", "population", "rental_survey", "construction")
    ]


def check_municipal_summary(monitor, monkeypatch, summary):
    responses = {
        "https://api.example/health": b'{"status":"ok"}',
        "https://frontend.example": b"CivicScope",
        "https://api.example/api/summary?type=municipality": summary,
        "https://api.example/api/data-status?detail=extended": json.dumps({
            "geography_count": 1363, "sources": review_rows(),
        }).encode(),
        "https://frontend.example/api/trreb-archive/resale/3520005?year=2025": json.dumps(archive_response()).encode(),
    }
    monkeypatch.setattr(monitor, "read", lambda url: (responses[url], 0.1))
    monkeypatch.setattr(monitor.time, "sleep", MagicMock())
    return monitor.check("https://api.example", "https://frontend.example")


def test_monitor_accepts_default_complete_year_summary_and_real_zeros(monitor, monkeypatch, client):
    current = client.get("/api/summary?type=municipality")
    zero = json.dumps({**MUNICIPAL_SUMMARY, "housing_starts_total": 0, "housing_completions": 0}).encode()
    for body in (current.content, SUMMARY_BYTES, zero):
        results = check_municipal_summary(monitor, monkeypatch, body)
        assert all("error" not in result and not result["retried"] for result in results)


@pytest.mark.parametrize("field", ["housing_starts_total", "housing_completions"])
@pytest.mark.parametrize("value", [None, False, -1, 2.5, "3", pytest.param(..., id="missing")])
def test_monitor_distinguishes_missing_construction_from_source_freshness(
    monitor, monkeypatch, tmp_path, field, value
):
    payload = MUNICIPAL_SUMMARY.copy()
    if value is ...:
        del payload[field]
    else:
        payload[field] = value

    output = tmp_path / "outputs"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    results = check_municipal_summary(monitor, monkeypatch, json.dumps(payload).encode())
    data = next(result for result in results if result["check"] == "data")
    assert data["error"] == "ValueError" and data["attempts"] == 2
    assert monitor.report(results) == 1
    outputs = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert outputs["freshness_result"] == "success"
    assert set(json.loads(outputs["source_results"]).values()) == {"success"}


@pytest.mark.parametrize("status,headers,expected_calls", [
    (429, {}, 1),
    (503, {"Retry-After": "90"}, 1),
    (503, {"retry-after": "Wed, 19 Dec 2029 15:30:00 GMT"}, 1),
    (503, {"x-render-routing": "hibernate-wake-error"}, 2),
])
def test_monitor_limits_outage_requests_without_clearing_freshness(
    monitor, monkeypatch, tmp_path, status, headers, expected_calls
):
    from urllib.error import HTTPError

    # The website shares the API's text prefix but has a different origin.
    api = "https://api.example"
    site = "https://api.example.test"
    health_url = api + "/health"
    archive_url = site + "/api/trreb-archive/resale/3520005?year=2025"
    calls = []

    def read(url):
        calls.append(url)
        if url == health_url:
            raise HTTPError(url, status, "private response", headers, None)
        if url == archive_url:
            return json.dumps(archive_response()).encode(), 0.1
        if url == site:
            return b"CivicScope", 0.1
        pytest.fail(f"Unexpected request while the API is paused: {url}")

    monkeypatch.setattr(monitor, "read", read)
    monkeypatch.setattr(monitor.time, "sleep", MagicMock())
    results = monitor.check(api, site)
    assert calls == [health_url] * expected_calls + [site, archive_url]
    assert monitor.time.sleep.call_count == expected_calls - 1
    assert "private" not in json.dumps(results)
    health, frontend, data, freshness, archive = results
    assert health["attempts"] == expected_calls and health["http_status"] == status
    assert all("error" not in row for row in (frontend, archive))
    for row in (data, freshness):
        assert row["attempts"] == 0 and row["deferred_by"] == "api_health"
        assert "http_status" not in row
    output, summary = tmp_path / "output", tmp_path / "summary"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert monitor.report(results) == 1
    values = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert values["freshness_result"] == "unknown"
    assert json.loads(values["source_results"]) == {name: "unknown" for name in monitor.SOURCES}
    assert json.loads(values["source_checks"]) == []
    assert f"HTTP {status}" in summary.read_text(encoding="utf-8")
    assert summary.read_text(encoding="utf-8").count("NOT CHECKED after api_health") == 2


def test_monitor_limited_website_does_not_block_api_on_another_port(monitor, monkeypatch):
    from urllib.error import HTTPError

    read = MagicMock(side_effect=[
        (b'{"status":"ok"}', 0.1),
        TimeoutError(),
        HTTPError("http://localhost:3000", 429, "private", {}, None),
        (SUMMARY_BYTES, 0.1),
        (b'{"geography_count":1363}', 0.1),
    ])
    monkeypatch.setattr(monitor, "read", read)
    monkeypatch.setattr(monitor.time, "sleep", MagicMock())
    results = monitor.check("http://localhost:8000", "http://localhost:3000")
    health, frontend, data, freshness, archive = results
    assert read.call_count == 5
    assert all("error" not in row for row in (health, data, freshness))
    assert frontend["attempts"] == 2 and frontend["first_failure"]["type"] == "TimeoutError"
    assert frontend["http_status"] == 429 and archive["deferred_by"] == "frontend"


def test_monitor_retries_one_failed_wake_then_checks_every_endpoint(monitor, monkeypatch):
    from urllib.error import HTTPError

    read = MagicMock(side_effect=[
        HTTPError("https://api.example/health", 503, "private", {"X-Render-Routing": "hibernate-wake-error"}, None),
        (b'{"status":"ok"}', 0.1),
        (b"CivicScope", 0.1),
        (SUMMARY_BYTES, 0.1),
        (b'{"geography_count":1363}', 0.1),
        (json.dumps(archive_response()).encode(), 0.1),
    ])
    monkeypatch.setattr(monitor, "read", read)
    monkeypatch.setattr(monitor.time, "sleep", MagicMock())
    results = monitor.check("https://api.example", "https://frontend.example")
    assert read.call_count == 6 and results[0]["first_failure"]["http_status"] == 503
    assert len(results) == 5 and all("error" not in result for result in results)


def test_monitor_preserves_http_status_without_sensitive_response(monitor, monkeypatch):
    from urllib.error import HTTPError
    def fail(url):
        raise HTTPError(url, 503, "do not log sensitive response", {}, None)
    monkeypatch.setattr(monitor, "read", fail)
    monkeypatch.setattr(monitor.time, "sleep", MagicMock())
    results = monitor.check("https://api.example", "https://frontend.example")
    assert all(result["http_status"] == 503 for result in results)
    assert "sensitive" not in json.dumps(results)


@pytest.mark.parametrize("status,expected", [("checked", "success"), ("overdue", "failure"), ("unknown", "failure")])
def test_monitor_reports_freshness_separately_from_availability(monitor, monkeypatch, tmp_path, status, expected):
    def read(url):
        payload = archive_response() if "trreb-archive" in url else {"status": "ok", **MUNICIPAL_SUMMARY, "geography_count": 1363,
            "sources": review_rows(status)}
        return (b"CivicScope" if url == "https://frontend.example" else json.dumps(payload).encode()), 0.1
    monkeypatch.setattr(monitor, "read", read)
    output = tmp_path / "outputs"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert monitor.report(monitor.check("https://api.example", "https://frontend.example")) == 0
    outputs = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert outputs["freshness_result"] == expected
    assert json.loads(outputs["source_results"]) == {name: expected for name in ("census", "cmhc", "transit")}


@pytest.mark.parametrize("coverage", [None, "partial", "unknown"])
def test_recent_partial_transit_keeps_only_its_source_incident_open(monitor, monkeypatch, tmp_path, coverage):
    def read(url):
        payload = archive_response() if "trreb-archive" in url else {
            "status": "ok", **MUNICIPAL_SUMMARY, "geography_count": 1363,
            "sources": review_rows(coverage=coverage),
        }
        return (b"CivicScope" if url == "https://frontend.example" else json.dumps(payload).encode()), 0.1

    monkeypatch.setattr(monitor, "read", read)
    output = tmp_path / "outputs"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert monitor.report(monitor.check("https://api.example", "https://frontend.example")) == 0
    results = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert results["freshness_result"] == "failure"
    assert json.loads(results["source_results"]) == {"census": "success", "cmhc": "success", "transit": "failure"}


@pytest.mark.parametrize("series,family", [
    ("census", "census"), ("population", "census"),
    ("cmhc", "cmhc"), ("rental_survey", "cmhc"), ("construction", "cmhc"),
    ("transit", "transit"),
])
@pytest.mark.parametrize("problem", ["overdue", "unknown", "missing", "duplicate"])
def test_monitor_requires_each_review_but_preserves_incident_keys(
    monitor, monkeypatch, tmp_path, series, family, problem
):
    rows = review_rows()
    bad = next(row for row in rows if row["source"] == series)
    if problem == "missing":
        rows.remove(bad)
    elif problem == "duplicate":
        rows.append(bad)
    else:
        bad["check_status"] = problem
    read = MagicMock(side_effect=[
        (b'{"status":"ok"}', 0.1), (b"CivicScope", 0.1), (SUMMARY_BYTES, 0.1),
        (json.dumps({"geography_count": 1363, "sources": rows}).encode(), 0.1),
        (json.dumps(archive_response()).encode(), 0.1),
    ])
    monkeypatch.setattr(monitor, "read", read)
    output, summary = tmp_path / "output", tmp_path / "summary"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    results = monitor.check("https://api.example", "https://frontend.example")
    assert read.call_args_list[3].args == ("https://api.example/api/data-status?detail=extended",)
    assert results[3]["freshness_warning"] is True
    assert monitor.report(results) == 0
    outputs = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert outputs["freshness_result"] == "failure"
    assert json.loads(outputs["source_results"]) == {
        name: "failure" if name == family else "success" for name in ("census", "cmhc", "transit")
    }
    checks = json.loads(outputs["source_checks"])
    assert checks == results[3]["source_checks"]
    assert {row["source"]: row["status"] for row in checks} == {
        row["source"]: ("overdue" if problem == "overdue" else "unknown")
        if row["source"] == series else "checked" for row in review_rows()
    }
    assert f"  - {series}: {'overdue' if problem == 'overdue' else 'unknown'}" in summary.read_text(encoding="utf-8")


def test_legacy_response_cannot_confirm_supplemental_recovery(monitor, monkeypatch, tmp_path):
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    checks = monitor.source_checks({"sources": review_rows()[:3]})
    assert monitor.report([{"check": "freshness", "source_checks": checks}]) == 0
    outputs = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert outputs["freshness_result"] == "failure"
    assert json.loads(outputs["source_results"]) == {
        "census": "failure", "cmhc": "failure", "transit": "success",
    }


def test_unavailable_freshness_cannot_close_existing_incident(monitor, monkeypatch, tmp_path):
    output = tmp_path / "outputs"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert monitor.report([{"check": "freshness", "error": "TimeoutError"}]) == 1
    outputs = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert outputs["freshness_result"] == "unknown"
    assert set(json.loads(outputs["source_results"]).values()) == {"unknown"}


def test_monitor_emits_each_sources_independent_result(monitor, monkeypatch, tmp_path):
    output = tmp_path / "outputs"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    results = [{"check": "freshness", "freshness_warning": True, "source_checks": [
        {"source": "census", "status": "checked"},
        {"source": "population", "status": "checked"},
        {"source": "cmhc", "status": "overdue"},
        {"source": "rental_survey", "status": "checked"},
        {"source": "construction", "status": "checked"},
        {"source": "transit", "status": "unknown"},
    ]}]
    assert monitor.report(results) == 0
    outputs = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert json.loads(outputs["source_results"]) == {"census": "success", "cmhc": "failure", "transit": "failure"}


@pytest.mark.parametrize("field,value", [("median_price", True), ("median_price", float("nan")), ("property_days", float("inf")), ("sales", True), ("preview_only", True), ("source_sha256", "bad-hash"), ("archive_sha256", "z" * 64)])
def test_archive_monitor_rejects_invalid_values(monitor, monkeypatch, field, value):
    payload = {**archive_response(), field: value}
    def read(url):
        data = payload if "trreb-archive" in url else {"status": "ok", **MUNICIPAL_SUMMARY, "geography_count": 1363}
        return (b"CivicScope" if url == "https://frontend.example" else json.dumps(data).encode()), 0.1
    monkeypatch.setattr(monitor, "read", read)
    monkeypatch.setattr(monitor.time, "sleep", MagicMock())
    results = monitor.check("https://api.example", "https://frontend.example")
    assert results[-1]["check"] == "trreb_archive"
    assert results[-1]["error"] == "ValueError"
