"""Check the dashboard's maps and historical data against an isolated, seeded API.

Run only on a local QA instance with the test rate limit. The verifier always
uses loopback, sends only GET requests and does not follow redirects.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from http.client import HTTPConnection
from itertools import batched
from pathlib import Path
from urllib.parse import urlencode

from shapely.geometry import shape
from shapely.validation import explain_validity

DATA = Path(__file__).resolve().parents[1] / "backend" / "app" / "data"
YEARS = list(range(2018, 2026))
HISTORY = {
    "housing_starts_total": "starts_source",
    "housing_completions": "completions_source",
    "average_rent_total": "average_rent_total_source",
    "vacancy_rate": "vacancy_rate_source",
}
COUNT_FIELDS = (
    "housing_starts_total", "housing_completions", "units_under_construction",
    "unabsorbed_units", "rental_universe",
)


def check(actual, expected, context):
    if actual != expected:
        raise ValueError(f"{context}: got {str(actual)[:150]}, expected {str(expected)[:150]}")


def get(port, route, **params):
    connection = HTTPConnection("127.0.0.1", port, timeout=45)
    try:
        connection.request("GET", f"/api/{route}?{urlencode(params)}")
        response = connection.getresponse()
        check(response.status, 200, f"GET {route} {params}")
        return json.load(response)
    finally:
        connection.close()


def read_csv(filename):
    with (DATA / filename).open(encoding="utf-8-sig", newline="") as source:
        yield from csv.DictReader(source)


def verify(port):
    geographies = json.loads((DATA / "demo_seed.json").read_text(encoding="utf-8"))["geographies"]
    municipalities = {g["name"]: g["geoid"] for g in geographies if g["type"] == "municipality"}
    by_id = {g["geoid"]: g for g in geographies}
    check(len(by_id), len(geographies), "unique geography identifiers")
    check(len(municipalities), 25, "municipalities")
    municipal = {
        (row["geoid"], row["year"]): row
        for row in json.loads((DATA / "cmhc_seed.json").read_text(encoding="utf-8"))["metrics"]
    }
    inventory = {
        (row["geoid"], int(row["year"])): int(row["rental_universe"])
        for row in read_csv("cmhc_tract_rms.csv")
    }
    observations = {
        (row["geoid"], int(row["year"])): row for row in read_csv("cmhc_ct_metrics.csv")
    }
    transit = {row["geoid"]: row for row in read_csv("transit_scores.csv")}
    for level, count, population in (
        ("municipality", 25, 6_711_985), ("census_tract", 1_338, 6_677_837)
    ):
        ids = sorted(uid for uid, area in by_id.items() if area["type"] == level)
        check(len(ids), count, level)
        summary = get(port, "summary", type=level)
        check(summary["region_count"], count, level)
        check(summary["population"], population, level)
        annual = {}
        for year in YEARS:
            payload = get(port, "map-data", metric="housing_completions", type=level, year=year, detail="display")
            features = payload["features"]
            mapped = {f["properties"]["geoid"]: f["properties"] for f in features}
            check(len(features), count, (level, year))
            check(sorted(mapped), ids, (level, year, "map IDs"))
            for feature in features:
                boundary = feature["geometry"]
                uid = feature["properties"]["geoid"]
                if boundary["type"] not in {"Polygon", "MultiPolygon"} or not boundary.get("coordinates"):
                    raise ValueError(f"Missing polygon for {uid} in {year}")
                polygons = [boundary["coordinates"]] if boundary["type"] == "Polygon" else boundary["coordinates"]
                for rings in polygons:
                    if not rings or any(len(ring) < 4 or ring[0] != ring[-1] for ring in rings):
                        raise ValueError(f"Unclosed or incomplete polygon for {uid} in {year}")
                polygon = shape(boundary)
                if not polygon.is_valid or polygon.is_empty or polygon.area <= 0:
                    raise ValueError(f"Invalid polygon for {uid} in {year}: {explain_validity(polygon)}")
            check(sum(v["metrics"]["population"] for v in mapped.values()), population, (level, year))
            totals = defaultdict(Counter)
            for uid, row in mapped.items():
                key = uid, year
                cmhc = row["cmhc_metrics"]
                check(row["name"], by_id[uid]["name"], key)
                check(row["type"], level, key)
                check(cmhc["year"], year, key)
                check(row["value"], cmhc["housing_completions"], key)
                annual[key] = cmhc
                for field, source in HISTORY.items():
                    check(cmhc[field] is None, cmhc[source] is None, (key, source))
                if level == "municipality":
                    for field, expected in municipal[key].items():
                        if field != "geoid":
                            check(cmhc[field], expected, (key, field))
                    continue

                for field in ("transit_route_count", "transit_score"):
                    check(row["metrics"][field], float(transit[uid][field]), (key, field))
                if year >= 2023:
                    check(cmhc["rental_universe"], inventory.get(key), (key, "rental universe"))
                    source = "official" if key in inventory else None
                    check(cmhc["rental_universe_source"], source, (key, "rental count source"))
                published = observations.get(key, {})
                for field in ("housing_starts_total", "housing_completions"):
                    if year >= 2023:
                        check(published.get(f"{field}_source"), "official", (key, field, "full tract coverage"))
                        check(bool(published.get(field)), True, (key, field, "published count"))
                    if published.get(field):
                        check(cmhc[field], int(published[field]), (key, field))
                        check(cmhc[HISTORY[field]], published[f"{field}_source"], (key, field, "source"))
                parent = municipalities[row["county"]]
                for field in COUNT_FIELDS:
                    totals[parent][field] += cmhc[field] or 0

            if level == "census_tract":
                check(len(totals), 23, (year, "municipalities with tracts"))
                for parent, counts in totals.items():
                    for field, total in counts.items():
                        check(total, municipal[parent, year][field] or 0, (parent, year, field, "tract sum"))

            # Exercise the six-area limit in nonalphabetical order without
            # requesting every possible combination from the API.
            sample = ids[::len(ids) // 6][:6][::-1]
            comparison = get(port, "compare", type=level, year=year, ids=",".join(sample))["items"]
            check([item["geoid"] for item in comparison], sample, "comparison order")
            for item in comparison:
                for field in ("metrics", "cmhc_metrics"):
                    check(item[field], mapped[item["geoid"]][field], (item["geoid"], year, field))

        for batch in batched(reversed(ids), 6):
            history = get(port, "history", type=level, ids=",".join(batch))["items"]
            check([item["geoid"] for item in history], list(batch), "history order")
            for area in history:
                rows = area["observations"]
                check([r["year"] for r in rows], YEARS, area["geoid"])
                for row in rows:
                    key = area["geoid"], row["year"]
                    cautions = [field for field in annual[key]["rms_cautions"] if field in HISTORY]
                    check(row["rms_cautions"], cautions, (key, "historical rental cautions"))
                    for field in (*HISTORY, *HISTORY.values(), "survey_zone"):
                        check(row[field], annual[key][field], (key, field, "history versus map"))
        print(f"Verified {len(annual):,} {level} observations across {len(YEARS)} years.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    verify(parser.parse_args().port)
