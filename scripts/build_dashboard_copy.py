"""Rebuild or check the dashboard's dated copy using only packaged public data.

Run in a fresh Python 3.12 process with backend/requirements-dev.txt installed.
The default is read-only. Use --write after reviewing a source release.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "frontend" / "public" / "published"
MANIFEST = ROOT / "frontend" / "data" / "published.json"


def encode(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(",", ":")).encode()


def build_layer(get, level, count):
    def layer(metric, **params):
        return get("map-data", type=level, detail="display", metric=metric, **params)

    base = layer("rent_burden_pct", latest_rentals="true")
    years = base["metadata"]["rental_years"]
    construction = base["metadata"]["available_years"]
    ids = [feature["properties"]["geoid"] for feature in base["features"]]
    if (len(ids) != count or len(set(ids)) != count or years != list(range(2018, 2027))
            or construction != years[:-1] or base["metadata"]["cmhc_year"] != construction[-1]):
        raise ValueError(f"Review the new area or year coverage for {level}")
    # The app repaints all metrics from the same per-year catalog. Keep just
    # one copy of the boundaries, Census observations and transit scores.
    annual = {}
    for year in years:
        data = layer("vacancy_rate", year=year)
        rows = {f["properties"]["geoid"]: f["properties"]["cmhc_metrics"] for f in data["features"]}
        summary = get("summary", type=level, year=year)
        if (set(rows) != set(ids) or data["metadata"]["cmhc_year"] != year
                or summary["region_count"] != count
                or any(not row or row["year"] != year or row["rental_year"] != year
                       or row["construction_year"] != (year if year in construction else None)
                       for row in rows.values())):
            raise ValueError(f"Incomplete data for {level} in {year}")
        annual[year] = {"metadata": data["metadata"], "summary": summary, "rows": rows}

    # The default profile combines the last completed calendar year with
    # the most recent October survey. Check every field against its own year.
    for feature in base["features"]:
        props = feature["properties"]
        latest = props["cmhc_metrics"]
        for field, value in latest.items():
            construction_field = (field in ("year", "allocated", "starts_source", "completions_source",
                                            "inventory_discrepancies")
                                  or field.startswith(("construction_", "housing_", "units_", "unabsorbed_")))
            period = construction[-1] if construction_field else years[-1]
            if annual[period]["rows"][props["geoid"]][field] != value:
                raise ValueError(f"Inconsistent {field} for {props['geoid']} in {period}")
    defaults = [item["geoid"] for item in get("compare", type=level)["items"]]
    return {"base": base, "years": annual, "defaults": defaults}


def build(db: Path, *, write: bool = False):
    # Set these before loading application settings. Never open a configured
    # database or connect to a running API, including when run in CI.
    os.environ.update(APP_ENV="test", DATABASE_URL=f"sqlite:///{db.as_posix()}",
                      SEED_ON_STARTUP="true", FORCE_RESEED="false", RATE_LIMIT="1000/minute")
    sys.path.insert(0, str(ROOT / "backend"))
    from fastapi.testclient import TestClient

    from app.db.session import engine
    from app.main import create_app
    from etl.display_boundaries import check_display_boundaries

    if engine.url.get_backend_name() != "sqlite" or Path(engine.url.database).resolve() != db.resolve():
        raise RuntimeError("A fresh isolated SQLite database is required")

    try:
        check_display_boundaries(write=write)
        with TestClient(create_app(), follow_redirects=False) as client:
            def get(endpoint, **params):
                response = client.get(f"/api/{endpoint}", params=params)
                response.raise_for_status()
                return response.json()

            files = {
                level: encode(build_layer(get, level, count))
                for level, count in [("municipality", 25), ("census_tract", 1338)]
            }
            files["transit"] = encode(get("transit-routes", detail="display"))
            # Live freshness and database load times would be misleading in a
            # frozen copy. Show observation and packaging dates only.
            sources = [
                {key: source[key] for key in ("source", "observation_year", "packaged_at", "coverage")}
                for source in get("data-status", detail="extended")["sources"]
            ]
            return files, sources
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="replace the checked-in copy")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        files, sources = build(Path(tmp) / "published.db", write=args.write)

    today = datetime.now(UTC).date()
    if args.write:
        PUBLIC.mkdir(parents=True, exist_ok=True)
        published = today
    else:
        saved = json.loads(MANIFEST.read_text(encoding="utf-8"))
        published = date.fromisoformat(saved["published"])
        if published > today:
            raise ValueError("The publication date is in the future")

    manifest = {"published": published.isoformat(), "sources": sources, "files": {}}
    for name, raw in files.items():
        path = PUBLIC / f"{name}.json.gz"
        manifest["files"][name] = {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}
        if args.write:
            path.write_bytes(gzip.compress(raw, compresslevel=9, mtime=0))
        # Compare decoded content across platforms and zlib versions.
        if gzip.decompress(path.read_bytes()) != raw:
            raise ValueError(f"Stale {path.name}. Review data and run {Path(__file__).name} --write")
        print(f"{name}: {len(raw):,} bytes verified, {path.stat().st_size:,} compressed")

    if args.write:
        MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    if json.loads(MANIFEST.read_text(encoding="utf-8")) != manifest:
        raise ValueError("Published data manifest does not match the packaged data")
    if {p.name for p in PUBLIC.iterdir()} != {f"{name}.json.gz" for name in files}:
        raise ValueError("Review unexpected files in the published data folder")


if __name__ == "__main__":
    main()
