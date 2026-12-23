"""Refresh an isolated copy; export validated candidates, never write the live DB."""
import argparse
import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.refresh_provenance import ARTIFACTS, SUPPLEMENTAL


# These comparison steps use published controls or an independent bulk file.
# A weekly comparison is narrower than a full historical source replay.
SUPPLEMENT_CHECKS = {
    "census": {
        "population": (("etl.verify_population",), "All July estimates against the table and WDS vectors"),
    },
    "cmhc": {
        "rental_survey": (("etl.verify_cmhc_rms", "--live", "--latest"),
                          "Latest October survey and geography checks, packaged history validation"),
        "construction": (("etl.verify_cmhc_construction", "--check-live"),
                         "Metro controls, affected municipalities and packaged tract consistency"),
    },
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cmhc_tract_cells(path):
    """Nonempty supported cells, including genuine zeros, not a year cross-product."""
    cells = set()
    seen = set()
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            key = row["geoid"], int(row["year"])
            if key in seen:
                raise ValueError(f"Duplicate CMHC tract year {key}")
            seen.add(key)
            for metric in ("housing_starts_total", "housing_completions"):
                value = row.get(metric, "").strip()
                if value:
                    if not value.isdigit():
                        raise ValueError(f"Invalid CMHC tract count: {metric}")
                    cells.add((*key, metric))
    if not cells or {cell[2] for cell in cells} != {"housing_starts_total", "housing_completions"}:
        raise ValueError("CMHC tract baseline must include both supported metrics")
    return cells


def validate_candidate(source, before, after):
    seed = json.loads((after / "demo_seed.json").read_text(encoding="utf-8"))
    baseline = json.loads((before / "demo_seed.json").read_text(encoding="utf-8"))
    geoids = {g["geoid"] for g in seed["geographies"]}
    if len(geoids) != len(seed["geographies"]):
        raise ValueError("Candidate contains duplicate geographies")
    if geoids != {g["geoid"] for g in baseline["geographies"]}:
        raise ValueError("Candidate changed the supported geography set")
    for name in ARTIFACTS[source]:
        if not (after / name).is_file() or (after / name).stat().st_size == 0:
            raise ValueError(f"Missing candidate artifact: {name}")
    if source == "census":
        tracts = {g["geoid"] for g in seed["geographies"] if g["type"] == "census_tract"}
        with (after / "statcan_ct_metrics.csv").open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        if len(rows) != len(tracts) or {row["geoid"] for row in rows} != tracts or any(row["year"] != "2021" for row in rows):
            raise ValueError("Census CSV must cover every supported tract exactly once in 2021")
    if source == "cmhc":
        from app.services.cmhc_rentals import load_tract_rentals
        from etl.load_cmhc_tracts import reconcile_municipal_counts
        from etl.verify_cmhc_zones import validate_rental_files

        old = json.loads((before / "cmhc_seed.json").read_text(encoding="utf-8"))
        new = json.loads((after / "cmhc_seed.json").read_text(encoding="utf-8"))
        if not set(old["metadata"]["years"]).issubset(new["metadata"]["years"]):
            raise ValueError("Candidate removed supported CMHC years")
        if new["metadata"].get("coverage", {}).get("partial"):
            raise ValueError("Partial CMHC refresh cannot be published")
        missing = cmhc_tract_cells(before / "cmhc_ct_metrics.csv") - cmhc_tract_cells(after / "cmhc_ct_metrics.csv")
        if missing:
            raise ValueError(f"Candidate removed {len(missing)} supported CMHC tract cells")
        reconcile_municipal_counts(after / "cmhc_ct_metrics.csv", seed["geographies"], new["metrics"])
        rentals = validate_rental_files(after, seed["geographies"], new["metrics"])
        lost = load_tract_rentals(before / "cmhc_tract_rms.csv").keys() - rentals.keys()
        if lost:
            raise ValueError(f"Candidate removed {len(lost)} published CMHC tract rental observations")
    if source == "transit":
        from etl.load_transit import GTFS_FEEDS, METHOD_VERSION, normalize_route_counts
        from etl.transit_calendar import service_calendar_policy

        manifest = json.loads((after / "transit_manifest.json").read_text(encoding="utf-8"))
        included = [agency["id"] for agency in manifest["included_agencies"]]
        if (manifest.get("coverage_status") != "complete" or manifest.get("missing_agencies")
                or sorted(included) != sorted(GTFS_FEEDS)):
            raise ValueError("Incomplete transit agency coverage")
        policy = manifest.get("service_calendar_policy")
        if not isinstance(policy, dict) or not isinstance(policy.get("service_reference_date"), str):
            raise ValueError("Missing transit service week")
        start = date.fromisoformat(policy["service_reference_date"])
        if manifest.get("method_version") != METHOD_VERSION or policy != service_calendar_policy(start):
            raise ValueError("Incorrect transit service week or scoring method")
        with (after / "transit_scores.csv").open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        tracts = {g["geoid"] for g in seed["geographies"] if g["type"] == "census_tract"}
        if {row["geoid"] for row in rows} != tracts or len(rows) != len(tracts):
            raise ValueError("Transit refresh must cover every supported tract exactly once")
        routes = json.loads((after / "transit_routes.geojson").read_text(encoding="utf-8"))
        agencies = {f["properties"]["agency_id"] for f in routes["features"]}
        if agencies != set(included):
            raise ValueError("Transit scores and overlay have different agency coverage")
        artifacts = manifest["artifacts"]
        if (artifacts["transit_scores.csv"].get("tract_count") != len(rows)
                or artifacts["transit_routes.geojson"].get("feature_count") != len(routes["features"])):
            raise ValueError("Transit manifest does not match its tract or route counts")
        try:
            pairs = {row["geoid"]: (int(row["transit_route_count"]), float(row["transit_score"])) for row in rows}
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("Transit refresh requires a count and score for each tract") from error
        counts = {geoid: pair[0] for geoid, pair in pairs.items()}
        if (any(count < 0 or count > len(routes["features"]) for count in counts.values())
                or pairs != normalize_route_counts(counts)):
            raise ValueError("Transit route counts or normalized scores are inconsistent")
        for name in ("transit_scores.csv", "transit_routes.geojson"):
            if manifest["artifacts"][name]["sha256"] != digest(after / name):
                raise ValueError(f"Manifest hash mismatch: {name}")


def retain_transit_inputs(after, candidate):
    """Keep the exact public GTFS archives used by this isolated computation."""
    from etl.load_transit import GTFS_FEEDS

    manifest = json.loads((after / "transit_manifest.json").read_text(encoding="utf-8"))
    evidence = {}
    destination = candidate / "source-inputs"
    destination.mkdir()
    for agency in manifest["included_agencies"]:
        name = agency["id"]
        if name not in GTFS_FEEDS:
            raise ValueError("Unexpected transit agency in source evidence")
        source = after / "gtfs_cache" / f"{name}.zip"
        if not source.is_file() or digest(source) != agency.get("feed_sha256"):
            raise ValueError(f"Exact GTFS input is missing or changed: {name}")
        shutil.copy2(source, destination / source.name)
        evidence[f"source-inputs/{source.name}"] = {
            "sha256": digest(source), "source_url": GTFS_FEEDS[name],
            "retrieved_at": agency.get("feed_retrieved_at"),
        }
    return evidence


def save_diagnostics(destination, state, stage):
    """Publish bounded metadata only; never copy subprocess logs, env or bodies."""
    if destination is None:
        return
    events = stage / "refresh-events.jsonl"
    records = []
    if events.exists():
        # Only our bounded retry helper writes this file. Restrict its fields as
        # a second boundary before uploading it alongside the run summary.
        allowed = {"at", "dataset", "request_sha256", "attempt", "outcome", "error_type",
                   "http_status", "retry_delay_seconds", "bytes"}
        for line in events.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            records.append({key: value for key, value in record.items() if key in allowed})
    state["finished_at"] = datetime.now(UTC).isoformat()
    state["staged_artifacts"] = {
        name: {"sha256": digest(stage / "app/data" / name), "bytes": (stage / "app/data" / name).stat().st_size}
        for name in ARTIFACTS[state["source"]] if (stage / "app/data" / name).is_file()
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".diagnostics-", dir=destination.parent) as temporary:
        content = Path(temporary) / "data"
        content.mkdir()
        (content / "refresh-diagnostics.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        (content / "fetch-events.json").write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
        content.rename(destination)


def refresh(source, output, diagnostics=None):
    if output.exists():
        raise ValueError("Use a new candidate directory; existing data will not be overwritten")
    if diagnostics is not None and (diagnostics.exists() or diagnostics.resolve().is_relative_to(output.resolve())
                                    or output.resolve().is_relative_to(diagnostics.resolve())):
        raise ValueError("Use a new diagnostics directory separate from the candidate")
    with tempfile.TemporaryDirectory(prefix="civicscope-refresh-") as temporary:
        stage = Path(temporary) / "backend"
        # Copy only application inputs/code. Never copy .env files or databases.
        for directory in ("app", "etl", "alembic"):
            shutil.copytree(ROOT / directory, stage / directory, ignore=shutil.ignore_patterns("__pycache__", "gtfs_cache", "*.db", "*.log"))
        shutil.copy2(ROOT / "alembic.ini", stage / "alembic.ini")
        env = dict(os.environ)
        env.update(APP_ENV="development", DATABASE_URL=f"sqlite:///{stage / 'refresh.db'}", SEED_ON_STARTUP="false",
                   REFRESH_DIAGNOSTICS_FILE=str(stage / "refresh-events.jsonl"))
        state = {"source": source, "started_at": datetime.now(UTC).isoformat(), "status": "running", "steps": [],
                 "note": "Staged hashes are diagnostic only; failed or unreviewed candidates must not be promoted."}
        def run(*args, transit=False):
            process_env = dict(env)
            if transit:
                # This URL must target the disposable PostGIS service provisioned
                # by the workflow, never the production connection string.
                url = os.environ.get("REFRESH_POSTGIS_URL", "")
                parsed = urlsplit(url)
                if parsed.scheme != "postgresql+psycopg" or parsed.hostname != "127.0.0.1" or parsed.username != "refresh" or parsed.path != "/refresh":
                    raise ValueError("Transit requires a disposable local REFRESH_POSTGIS_URL")
                process_env["DATABASE_URL"] = url
            step = {"command": args[1] if args[0] == "-m" else args[0], "status": "running"}
            state["steps"].append(step)
            try:
                subprocess.run([sys.executable, *args], cwd=stage, env=process_env, check=True, timeout=3600)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
                step.update(status="failed", error_type=type(error).__name__)
                if isinstance(error, subprocess.CalledProcessError):
                    step["exit_code"] = error.returncode
                raise
            else:
                step["status"] = "success"
        try:
            if source == "census":
                run("etl/load_census.py", "--update-seed")
                run("etl/load_tract_census.py", "--generate-csv", "--update-seed")
            elif source == "cmhc":
                run("etl/load_cmhc.py", "--update-seed")
                cells = cmhc_tract_cells(ROOT / "app/data/cmhc_ct_metrics.csv")
                starts = sorted({str(year) for _, year, metric in cells if metric == "housing_starts_total"})
                completions = sorted({str(year) for _, year, metric in cells if metric == "housing_completions"})
                years = sorted(set(starts + completions))
                run("etl/load_cmhc_tracts.py", "--generate-csv", "--years", *years,
                    "--starts-years", *starts, "--completions-years", *completions)
                run("-m", "etl.verify_cmhc_zones", "--generate-csv")
            else:
                run("-m", "alembic", "upgrade", "head", transit=True)
                run("etl/seed_demo_data.py", transit=True)
                try:
                    run("etl/load_transit.py", "--refresh", "--review-timetables", "--generate-csv",
                        "--routes-output", str(stage / "app/data/transit_routes.geojson"), transit=True)
                except subprocess.CalledProcessError as error:
                    from zoneinfo import ZoneInfo
                    from etl.load_transit import AWAITING_TIMETABLE, SERVICE_TIMEZONE, awaiting_yrt

                    archive = stage / "app/data/gtfs_cache/yrt.zip"
                    if (error.returncode != AWAITING_TIMETABLE
                            or not awaiting_yrt(archive, datetime.now(ZoneInfo(SERVICE_TIMEZONE)).date())):
                        raise
                    state["steps"][-1].update(status="awaiting-timetable")
                    state["steps"][-1].pop("error_type", None)
                    state.update(status="awaiting-timetable", phase="agency-calendar", agency="yrt",
                                 feed_sha256=digest(archive), service_end_date="2026-12-19",
                                 note="The York Region schedule ended December 19. No new candidate was produced.")
                    return "awaiting-timetable"
            checked = {}
            for series, (command, scope) in SUPPLEMENT_CHECKS.get(source, {}).items():
                run("-m", *command)
                checked[series] = {"last_checked_at": datetime.now(UTC).isoformat(), "check_scope": scope}

            before, after = ROOT / "app/data", stage / "app/data"
            state["phase"] = "validation"
            validate_candidate(source, before, after)
            manifest_path = before / "refresh_manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {"schema_version": 1, "sources": {}}
            checked[source] = {"last_checked_at": datetime.now(UTC).isoformat()}
            release_files = set()
            for series, check in checked.items():
                names = (ARTIFACTS | SUPPLEMENTAL)[series]
                release_files.update(names)
                manifest["sources"][series] = {
                    **check, "artifacts": {
                        name: {"sha256": digest(after / name), "changed": digest(before / name) != digest(after / name)}
                        for name in names
                    },
                }
            output.parent.mkdir(parents=True, exist_ok=True)
            state["phase"] = "candidate-export"
            with tempfile.TemporaryDirectory(prefix=".candidate-", dir=output.parent) as publishing:
                candidate = Path(publishing) / "data"
                candidate.mkdir()
                for name in sorted(release_files):
                    shutil.copy2(after / name, candidate / name)
                if source == "transit":
                    evidence = retain_transit_inputs(after, candidate)
                    (candidate / "source-inputs.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
                (candidate / "refresh_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
                candidate.rename(output)
            state.update(status="validated-candidate", phase="complete")
            print(f"Validated {source} candidate saved to {output}. Independent review is required before promotion.")
        except Exception as error:
            state.update(status="failed", error_type=type(error).__name__)
            raise
        finally:
            try:
                save_diagnostics(diagnostics, state, stage)
            except Exception as diagnostic_error:
                if state["status"] != "failed":
                    raise
                # Keep the original ETL/validation exception as the failure.
                # Do not print potentially sensitive filesystem/error details.
                print(f"Unable to retain refresh diagnostics: {type(diagnostic_error).__name__}", file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", choices=ARTIFACTS, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--diagnostics-output", type=Path, help="New directory for sanitized success/failure evidence")
    args = parser.parse_args()
    outcome = refresh(args.source, args.output.resolve(), args.diagnostics_output.resolve() if args.diagnostics_output else None)
    if outcome == "awaiting-timetable":
        print("::warning title=Transit refresh held::Waiting for York Region service dates after December 19. "
              "The other eight feeds were checked. No candidate was generated or published.")
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as handle:
                handle.write("transit_pending=true\n")
        else:
            from etl.load_transit import AWAITING_TIMETABLE
            raise SystemExit(AWAITING_TIMETABLE)
