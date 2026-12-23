"""Compute transit accessibility scores from GTFS feeds for GTA census tracts.

Downloads GTFS static feeds from the listed GTA transit agencies, parses stop-route relationships, loads
stops into a temporary PostGIS table, and performs a spatial join to count unique
active routes with stops inside or within 800m of each tract. Results are normalized
to a 0-100 score using decile clamping and written to the metrics table.

Usage:
  python etl/load_transit.py                     # full run (download + compute)
  python etl/load_transit.py --skip-download      # reuse cached GTFS zips
  python etl/load_transit.py --generate-csv       # write CSV instead of DB
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import csv
import hashlib
import io
import json
import math
import os
import sys
import time
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.request import urlopen
from zoneinfo import ZoneInfo

from sqlalchemy import text

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from etl.transit_calendar import SERVICE_TIMEZONE, scheduled_closures, select_service_week, service_calendar_policy

GTFS_CACHE_DIR = PROJECT_ROOT / "app" / "data" / "gtfs_cache"

GTFS_FEEDS: dict[str, str] = {
    "ttc": "https://ckan0.cf.opendata.inter.prod-toronto.ca/dataset/7795b45e-e65a-4465-81fc-c36b9dfff169/resource/cfb6b2b8-6191-41e3-bda1-b175c51148cb/download/TTC%20Routes%20and%20Schedules%20Data.zip",
    "miway": "https://www.miapp.ca/GTFS/google_transit.zip",
    "go_transit": "https://assets.metrolinx.com/raw/upload/Documents/Metrolinx/Open%20Data/GO-GTFS.zip",
    # City of Brampton Open Data item; the former brampton.ca ZIP URL is retired.
    "brampton": "https://www.arcgis.com/sharing/rest/content/items/a355aabd5a8c490186bdce559c9c75fb/data",
    "durham": "https://maps.durham.ca/OpenDataGTFS/GTFS_Durham_TXT.zip",
    "up_express": "https://assets.metrolinx.com/raw/upload/Documents/Metrolinx/Open%20Data/UP-GTFS.zip",
    "oakville": "https://www.arcgis.com/sharing/rest/content/items/d78a1c1ad6a940009de8b68839a8f606/data",
    # Town of Milton catalogue, item 6d91cda9496043a395710d0a73a7699f.
    "milton": "https://metrolinx.tmix.se/gtfs/gtfs-milton.zip",
    # Public archive of the agency's official timetable. See docs/phase5-transit.md.
    "yrt": "https://files.mobilitydatabase.org/mdb-728/latest.zip",
}

AGENCY_NAMES = {
    "ttc": "TTC",
    "miway": "MiWay",
    "go_transit": "GO Transit",
    "brampton": "Brampton Transit",
    "durham": "Durham Region Transit",
    "up_express": "UP Express",
    "oakville": "Oakville Transit",
    "milton": "Milton Transit",
    "yrt": "York Region Transit",
}

BUFFER_METERS = 800
MIN_AGENCIES = len(GTFS_FEEDS)
DEFAULT_CACHE_MAX_AGE_HOURS = 24.0
MAX_FEED_BYTES = 128 * 1024 * 1024
MAX_EXPANDED_BYTES = 2 * 1024 * 1024 * 1024
METHOD_VERSION = "routes-within-800m-service-week-v4"
CANONICAL_SCORES_PATH = PROJECT_ROOT / "app" / "data" / "transit_scores.csv"
CANONICAL_MANIFEST_PATH = PROJECT_ROOT / "app" / "data" / "transit_manifest.json"
CANONICAL_ROUTES_PATH = PROJECT_ROOT / "app" / "data" / "transit_routes.geojson"

# Known publication lag at the December 2026 change of timetables. Never
# extend this window without checking the provider, calendar and file again.
YRT_DECEMBER_SHA256 = "2dea1c9295dd32835956530217e0b4b6c837ce6a23092014e7b63e28e9e9a09e"
GO_DECEMBER_SHA256 = "37c384b14ae41f7bb6f7f18d456f619ab54a2a35921c7cd9034990babca71c7b"
AWAITING_TIMETABLE = 76


def awaiting_yrt(path: Path, reference: date) -> bool:
    return (date(2026, 12, 20) <= reference <= date(2027, 1, 3)
            and path.is_file() and _sha256(path) == YRT_DECEMBER_SHA256)


def checked_service_week(paths: dict[str, Path], reference: date, *, exact: bool):
    # In the reviewed GO feed, 44 public routes have different IDs on the two
    # sides of January 2. Use one whole seven-day window still containing the
    # reference date. An explicit date, different file or missing day must fail.
    if (not exact and date(2026, 12, 27) <= reference <= date(2027, 1, 1)
            and "go_transit" in paths and _sha256(paths["go_transit"]) == GO_DECEMBER_SHA256):
        return select_service_week(paths, date(2026, 12, 26), exact=True)
    return select_service_week(paths, reference, exact=exact)


def download_feed(
    agency: str,
    url: str,
    *,
    force: bool = False,
    max_age_hours: float = DEFAULT_CACHE_MAX_AGE_HOURS,
) -> tuple[Path, bool]:
    """Download a GTFS feed. Returns (path, success)."""
    GTFS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    dest = GTFS_CACHE_DIR / f"{agency}.zip"
    if dest.exists() and not force:
        age_hours = (time.time() - dest.stat().st_mtime) / 3600
        if 0 <= age_hours <= max_age_hours and zipfile.is_zipfile(dest):
            print(f"  [cache hit] {agency} ({age_hours:.1f}h old)")
            return dest, True
        print(f"  [cache stale] {agency} ({age_hours:.1f}h old); refreshing")
    print(f"  Downloading {agency} GTFS feed...")
    # Validate network responses before replacing a previously usable ZIP.
    # Never offer the old file for scoring when a required fresh download failed.
    for attempt in range(3):
        try:
            with TemporaryDirectory(dir=GTFS_CACHE_DIR) as stage:
                temporary = Path(stage) / dest.name
                with urlopen(url, timeout=60) as resp, temporary.open("wb") as out:
                    while chunk := resp.read(1024 * 1024):
                        if out.tell() + len(chunk) > MAX_FEED_BYTES:
                            raise ValueError("GTFS download exceeds review limit")
                        out.write(chunk)
                with zipfile.ZipFile(temporary) as archive:
                    names = {n.split("/")[-1] for n in archive.namelist()}
                    required = {"agency.txt", "routes.txt", "stops.txt", "trips.txt", "stop_times.txt", "shapes.txt"}
                    if required - names or not {"calendar.txt", "calendar_dates.txt"} & names:
                        raise ValueError("Incomplete GTFS archive")
                    if sum(member.file_size for member in archive.infolist()) > MAX_EXPANDED_BYTES:
                        raise ValueError("Expanded GTFS archive exceeds review limit")
                    if archive.testzip() is not None:
                        raise ValueError("Corrupt GTFS archive")
                temporary.replace(dest)
            print(f"  [ok] {agency} ({dest.stat().st_size / 1024:.0f} KB)")
            return dest, True
        except (OSError, ValueError, zipfile.BadZipFile, RuntimeError) as error:
            transient = (error.code in {408, 429, 500, 502, 503, 504} if isinstance(error, HTTPError)
                         else isinstance(error, (URLError, TimeoutError, ConnectionError)))
            if not transient or attempt == 2:
                print(f"  [FAIL] {agency}: {error}", file=sys.stderr)
                return dest, False
            time.sleep(2 ** attempt)
    return dest, False


def parse_gtfs_stop_routes(
    zip_path: Path, active_services: set[str] | None = None,
) -> dict[tuple[float, float], set[str]]:
    """Parse a GTFS zip and return {(lat, lon): set_of_route_ids}."""
    if not zip_path.exists() or zip_path.stat().st_size == 0:
        return {}

    try:
        zf = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile:
        print(f"  [skip] Bad zip: {zip_path.name}")
        return {}

    agency_tag = zip_path.stem
    with zf:
        names = {n.split("/")[-1]: n for n in zf.namelist()}
        if not {"stops.txt", "trips.txt", "stop_times.txt"} <= names.keys():
            return {}

        def rows(name):
            with zf.open(names[name]) as raw:
                yield from csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))

        trip_to_route: dict[str, str] = {}
        for trip in rows("trips.txt"):
            if active_services is None or trip["service_id"] in active_services:
                if trip["trip_id"] in trip_to_route:
                    raise ValueError(f"{agency_tag}: duplicate active trip ID")
                trip_to_route[trip["trip_id"]] = trip["route_id"]

        # A TTC feed can contain millions of stop times. Stream them, retaining
        # only eligible, deduplicated stop-route pairs and active trip IDs.
        stop_to_routes: dict[str, set[str]] = {}
        unserved = set(trip_to_route)
        for stop in rows("stop_times.txt"):
            tid = stop["trip_id"]
            rid = trip_to_route.get(tid)
            if not rid:
                continue
            pickup, drop_off = stop.get("pickup_type", ""), stop.get("drop_off_type", "")
            if pickup == drop_off == "1":
                continue  # Timing point. No passenger can board or alight here.
            if pickup not in {"", "0", "1", "2", "3"} or drop_off not in {"", "0", "1", "2", "3"}:
                raise ValueError(f"{agency_tag}: invalid pickup or drop-off restriction")
            unserved.discard(tid)
            stop_to_routes.setdefault(stop["stop_id"], set()).add(rid)
        if active_services is not None and unserved:
            raise ValueError(f"{agency_tag}: active trip missing passenger stops")
        stops_raw = list(rows("stops.txt"))

    result: dict[tuple[float, float], set[str]] = {}
    for s in stops_raw:
        sid = s.get("stop_id", "")
        lat_s = s.get("stop_lat", "")
        lon_s = s.get("stop_lon", "")
        if not lat_s or not lon_s:
            continue
        try:
            lat, lon = float(lat_s), float(lon_s)
        except ValueError:
            continue
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue
        routes = stop_to_routes.pop(sid, None)
        if not routes:
            continue
        tagged = {f"{agency_tag}:{r}" for r in routes}
        key = (round(lat, 6), round(lon, 6))
        result.setdefault(key, set()).update(tagged)

    if active_services is not None:
        active_routes = {f"{agency_tag}:{rid}" for rid in trip_to_route.values()}
        if stop_to_routes or active_routes != set().union(*result.values()):
            raise ValueError(f"{agency_tag}: active route missing valid stop coordinates")
    return result


def merge_stop_routes(
    all_feeds: dict[str, dict[tuple[float, float], set[str]]],
) -> dict[tuple[float, float], set[str]]:
    merged: dict[tuple[float, float], set[str]] = {}
    for stops in all_feeds.values():
        for coord, routes in stops.items():
            merged.setdefault(coord, set()).update(routes)
    return merged


def compute_scores_postgis(
    stop_routes: dict[tuple[float, float], set[str]],
    db_url: str,
) -> dict[str, tuple[int, float]]:
    """Use PostGIS spatial join to count unique routes per census tract.

    Returns {geoid: (route_count, score_0_100)}.
    """
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    engine = create_engine(db_url)

    with Session(engine) as db:
        db.execute(text("""
            CREATE TEMP TABLE _gtfs_stops (
                id SERIAL PRIMARY KEY,
                lat DOUBLE PRECISION NOT NULL,
                lon DOUBLE PRECISION NOT NULL,
                route_id TEXT NOT NULL,
                geom GEOMETRY(Point, 4326)
            ) ON COMMIT DROP
        """))

        rows = []
        for (lat, lon), routes in stop_routes.items():
            for route in routes:
                rows.append({"lat": lat, "lon": lon, "route_id": route})

        batch_size = 5000
        for i in range(0, len(rows), batch_size):
            batch = rows[i:i + batch_size]
            db.execute(
                text("""
                    INSERT INTO _gtfs_stops (lat, lon, route_id, geom)
                    VALUES (:lat, :lon, :route_id, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326))
                """),
                batch,
            )

        # Match the geography cast used by the metre-based distance query.
        # A geometry index cannot accelerate this geography expression.
        db.execute(text("CREATE INDEX ON _gtfs_stops USING GIST ((geom::geography))"))
        db.execute(text("ANALYZE _gtfs_stops"))

        result = db.execute(text("""
            SELECT g.geoid, COUNT(DISTINCT s.route_id) as route_count
            FROM geographies g
            LEFT JOIN _gtfs_stops s ON ST_DWithin(
                g.geom::geography,
                s.geom::geography,
                :buffer
            )
            WHERE g.type = 'census_tract' AND g.geom IS NOT NULL
            GROUP BY g.geoid
        """), {"buffer": BUFFER_METERS}).mappings().all()

        counts = {r["geoid"]: int(r["route_count"]) for r in result}

        db.commit()

    return normalize_route_counts(counts)


def normalize_route_counts(counts: dict[str, int]) -> dict[str, tuple[int, float]]:
    """Normalize route counts while retaining tracts with zero nearby routes."""
    if not counts:
        return {}

    values = sorted(counts.values())
    n = len(values)

    def percentile(sorted_vals: list[int], pct: float) -> float:
        k = (n - 1) * pct / 100.0
        f = math.floor(k)
        c = math.ceil(k)
        if f == c:
            return float(sorted_vals[int(k)])
        return sorted_vals[f] * (c - k) + sorted_vals[c] * (k - f)

    p10 = percentile(values, 10)
    p90 = percentile(values, 90)

    scores: dict[str, tuple[int, float]] = {}
    for geoid, count in counts.items():
        if p90 <= p10:
            score = 50.0
        else:
            score = max(0.0, min(100.0, (count - p10) / (p90 - p10) * 100))
        scores[geoid] = (count, round(score, 1))

    return scores


def write_csv(scores: dict[str, tuple[int, float]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f"{path.suffix}.tmp")
    with temporary.open("w", newline="", encoding="utf-8") as f:
        # Git checks packaged text out as LF. Hash those same bytes on every OS.
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["geoid", "transit_route_count", "transit_score"])
        for geoid in sorted(scores):
            count, score = scores[geoid]
            w.writerow([geoid, count, score])
    temporary.replace(path)
    print(f"Wrote {len(scores)} rows to {path}")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_manifest(
    path: Path,
    agencies_with_data: list[str],
    scores_path: Path,
    score_count: int,
    service_start: date,
    requested_start: date | None = None,
    routes: tuple[Path, int] | None = None,
) -> None:
    included = []
    for agency in agencies_with_data:
        feed = GTFS_CACHE_DIR / f"{agency}.zip"
        included.append(
            {
                "id": agency,
                "name": AGENCY_NAMES[agency],
                "feed_retrieved_at": (
                    datetime.fromtimestamp(feed.stat().st_mtime, UTC).isoformat()
                    if feed.exists()
                    else None
                ),
                "feed_sha256": _sha256(feed) if feed.exists() else None,
            }
        )
    missing = [
        {"id": agency, "name": AGENCY_NAMES[agency]}
        for agency in GTFS_FEEDS
        if agency not in agencies_with_data
    ]
    payload = {
        "schema_version": 1,
        "packaged_at": datetime.now(UTC).isoformat(),
        "coverage_status": "complete" if not missing else "partial",
        "method_version": METHOD_VERSION,
        "buffer_meters": BUFFER_METERS,
        "normalization": {
            "method": "linear-10th-to-90th-percentiles-clamped-0-100",
            "universe": "all-supported-census-tracts-including-zero-route-tracts",
        },
        "service_calendar_policy": service_calendar_policy(service_start),
        "included_agencies": included,
        "missing_agencies": missing,
        "artifacts": {
            scores_path.name: {
                "sha256": _sha256(scores_path),
                "tract_count": score_count,
            }
        },
        "notes": [
            "Scores count unique agency routes with a stop inside or within 800 metres of a census tract.",
            "The score does not measure service frequency or travel time.",
            "Only stops permitting pickup or drop-off count, including those requiring advance arrangements.",
            "Each trip must operate on at least one of seven consecutive Toronto service dates after calendar additions and removals. Reviewed closures contribute no trips.",
            "Coverage is relative to the configured agency list, not all transit operators in the GTA.",
        ],
    }
    if "milton" in agencies_with_data:
        payload["notes"].append("Contains information licensed under the Open Government Licence – Milton.")
        closures = scheduled_closures(GTFS_CACHE_DIR / "milton.zip", service_start)
        if closures:
            payload["scheduled_closures"] = {"milton": closures}
            payload["notes"].append(f"Holiday timetable. Milton Transit had no service on {', '.join(closures)}.")
    if "yrt" in agencies_with_data:
        payload["notes"].append(
            "Contains public transit Information made available under YRT's Open Data Licence."
        )
    if requested_start and requested_start != service_start:
        payload["notes"].append(
            f"The requested week starting {requested_start} crossed a timetable boundary. "
            f"The first service date moved to {service_start} to use a common schedule."
        )
    if routes is not None:
        routes_path, count = routes
        payload["artifacts"][routes_path.name] = {"sha256": _sha256(routes_path), "feature_count": count}
        payload["notes"].append(
            "The overlay shows the most common shape among active trip records per route. "
            "Scores use all active passenger stop-route relationships."
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f"{path.suffix}.tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")
    temporary.replace(path)


def update_db(scores: dict[str, tuple[int, float]], db_url: str) -> int:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    engine = create_engine(db_url)
    updated = 0
    with Session(engine) as db:
        for geoid, (count, score) in scores.items():
            r = db.execute(
                text("""
                    UPDATE metrics
                    SET transit_route_count = :count, transit_score = :score
                    WHERE geoid = :geoid AND year = 2021
                      AND EXISTS (SELECT 1 FROM geographies g
                                  WHERE g.geoid = metrics.geoid AND g.type = 'census_tract')
                """),
                {"count": count, "score": score, "geoid": geoid},
            )
            updated += r.rowcount
        db.commit()
    return updated


def main() -> None:
    parser = argparse.ArgumentParser(description="Load GTFS transit scores")
    parser.add_argument("--skip-download", action="store_true", help="Use cached GTFS zips")
    parser.add_argument("--refresh", action="store_true", help="Refresh feeds even when cache files are recent")
    parser.add_argument(
        "--review-timetables", action="store_true",
        help="For isolated refresh checks only. Exit 76 without writing a candidate during a verified schedule lag.",
    )
    parser.add_argument("--generate-csv", action="store_true", help="Write CSV instead of updating DB")
    parser.add_argument("--db-url", default=None, help="Database URL (default: from env/settings)")
    parser.add_argument("--output", type=Path, help="CSV output path (default: packaged transit_scores.csv)")
    parser.add_argument("--manifest-output", type=Path, help="Manifest output path")
    parser.add_argument("--routes-output", type=Path, help="Also regenerate route shapes from these exact feeds.")
    parser.add_argument(
        "--service-start", type=date.fromisoformat,
        help="Require an exact seven-day week beginning YYYY-MM-DD. Default fits all timetables near today in Toronto.",
    )
    parser.add_argument(
        "--allow-partial",
        action="store_true",
        help="Allow diagnostic CSV output with missing agencies; requires explicit noncanonical --output.",
    )
    args = parser.parse_args()
    if args.review_timetables and (not args.generate_csv or not args.refresh or args.skip_download
                                   or args.service_start or args.allow_partial):
        parser.error("Timetable review requires a fresh automatic CSV check of all agencies.")
    reference = args.service_start or datetime.now(ZoneInfo(SERVICE_TIMEZONE)).date()

    output_path = args.output or CANONICAL_SCORES_PATH
    if args.allow_partial:
        packaged = {path.resolve() for path in (
            CANONICAL_SCORES_PATH, CANONICAL_MANIFEST_PATH, CANONICAL_ROUTES_PATH,
        )}
        destinations = (output_path, args.manifest_output or output_path.with_suffix(".manifest.json"),
                        args.routes_output)
        if not args.generate_csv or any(path and path.resolve() in packaged for path in destinations):
            parser.error(
                "--allow-partial is diagnostic only and requires --generate-csv with an "
                "explicit noncanonical --output path and noncanonical manifest and route paths."
            )

    db_url = args.db_url or os.environ.get(
        "DATABASE_URL",
        "postgresql+psycopg://civicscope:civicscope@localhost:5432/civicscope",
    )

    print("=== GTFS Transit Scoring ===")

    if not args.skip_download:
        print("\n1. Downloading GTFS feeds...")
        failed_agencies: list[str] = []
        for agency, url in GTFS_FEEDS.items():
            _, ok = download_feed(agency, url, force=args.refresh)
            if not ok:
                failed_agencies.append(agency)
        if failed_agencies:
            print(f"\n  Failed agencies: {', '.join(failed_agencies)}", file=sys.stderr)
    else:
        print("\n1. Using cached GTFS feeds")
        failed_agencies = []

    print("\n2. Parsing stop-route relationships...")
    all_feeds: dict[str, dict[tuple[float, float], set[str]]] = {}
    paths = {
        agency: GTFS_CACHE_DIR / f"{agency}.zip" for agency in GTFS_FEEDS
        if agency not in failed_agencies and (GTFS_CACHE_DIR / f"{agency}.zip").is_file()
    }
    if not args.allow_partial and set(paths) != set(GTFS_FEEDS):
        raise ValueError(f"Missing required GTFS feeds: {', '.join(sorted(set(GTFS_FEEDS) - set(paths)))}")
    pending = args.review_timetables and "yrt" in paths and awaiting_yrt(paths["yrt"], reference)
    if pending:
        # Diagnose the other agencies in full. No partial candidate can leave
        # this code path and no omitted operator receives a zero-route score.
        del paths["yrt"]
    service_start, agency_services = checked_service_week(paths, reference, exact=args.service_start is not None)
    if reference != service_start:
        print(f"  Adjusting {reference} to fit the common schedule boundaries.")
    print(f"  Toronto service dates: {service_start} to {service_calendar_policy(service_start)['service_end_date']}")
    agencies_with_data: list[str] = []
    for agency in GTFS_FEEDS:
        if pending and agency == "yrt":
            print("  yrt: timetable ends December 19, 2026. Awaiting updated service dates.")
            continue
        stops = parse_gtfs_stop_routes(paths[agency], agency_services[agency]) if agency in paths else {}
        print(f"  {agency}: {len(stops)} stops")
        all_feeds[agency] = stops
        if stops:
            agencies_with_data.append(agency)

    # Fail-closed: require minimum agency coverage
    print(f"\n  Agencies with data: {len(agencies_with_data)}/{len(GTFS_FEEDS)}")
    if pending:
        if set(agencies_with_data) != set(GTFS_FEEDS) - {"yrt"}:
            raise ValueError("Incomplete transit coverage during timetable review")
    elif len(agencies_with_data) < MIN_AGENCIES:
        if args.allow_partial:
            print(
                f"WARNING: Only {len(agencies_with_data)} agencies produced data "
                f"(minimum {MIN_AGENCIES}) but --allow-partial was set; proceeding.",
                file=sys.stderr,
            )
        else:
            print(
                f"ABORTING: Only {len(agencies_with_data)} agencies produced data "
                f"(minimum {MIN_AGENCIES}). Re-run with --allow-partial to force. "
                f"No files were written.",
                file=sys.stderr,
            )
            sys.exit(1)

    merged = merge_stop_routes(all_feeds)
    total_routes = set()
    for routes in merged.values():
        total_routes.update(routes)
    print(f"\n  Merged: {len(merged)} unique stop locations, {len(total_routes)} unique routes")

    print("\n3. Computing transit scores via PostGIS spatial join...")
    scores = compute_scores_postgis(merged, db_url)
    if not scores:
        raise ValueError("No scores computed; transit refresh cannot succeed without tract coverage")

    if pending:
        from etl.transit_routes import route_features
        seed = json.loads((PROJECT_ROOT / "app/data/demo_seed.json").read_bytes())
        expected = {g["geoid"] for g in seed["geographies"] if g["type"] == "census_tract"}
        if set(scores) != expected:
            raise ValueError("Incomplete transit tract coverage during timetable review")
        for agency in agencies_with_data:
            features = route_features(agency, paths[agency], agency_services[agency])
            if len(features) != len(set().union(*all_feeds[agency].values())):
                raise ValueError(f"{agency} transit routes and stops differ during timetable review")
        print("Awaiting the next York Region Transit timetable. No candidate was written.")
        raise SystemExit(AWAITING_TIMETABLE)

    values = [s[0] for s in scores.values()]
    print(f"  Scored {len(scores)} tracts")
    print(f"  Route count range: {min(values)}-{max(values)}")
    print(f"  Median routes: {sorted(values)[len(values)//2]}")

    if args.generate_csv:
        manifest_path = args.manifest_output or (
            CANONICAL_MANIFEST_PATH
            if output_path.resolve() == CANONICAL_SCORES_PATH.resolve()
            else output_path.with_suffix(".manifest.json")
        )
        routes_path = args.routes_output
        if routes_path is None and output_path.resolve() == CANONICAL_SCORES_PATH.resolve():
            routes_path = CANONICAL_ROUTES_PATH
        # Finish parsing and validating every route before touching any output.
        # Rename within each filesystem, publishing the signature manifest last.
        destinations = [output_path, *([routes_path] if routes_path else []), manifest_path]
        if len({path.name.casefold() for path in destinations}) != len(destinations):
            parser.error("Transit artifacts require distinct filenames.")
        with ExitStack() as stack:
            staged = {}
            for path in destinations:
                path.parent.mkdir(parents=True, exist_ok=True)
                folder = stack.enter_context(TemporaryDirectory(dir=path.parent))
                staged[path] = Path(folder) / path.name
            write_csv(scores, staged[output_path])
            routes = None
            if routes_path:
                from etl.transit_routes import write_routes
                feature_count = write_routes(agencies_with_data, staged[routes_path], agency_services)
                routes = (staged[routes_path], feature_count)
            write_manifest(staged[manifest_path], agencies_with_data, staged[output_path], len(scores),
                           service_start, reference, routes)
            for path in destinations:
                staged[path].replace(path)
        print(f"Wrote transit provenance manifest to {manifest_path}")
    else:
        print("\n4. Updating metrics table...")
        updated = update_db(scores, db_url)
        print(f"  Updated {updated} metric rows")

    print("\nDone.")


if __name__ == "__main__":
    main()
