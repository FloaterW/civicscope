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
YEARS = list(range(2018, 2027))
CONSTRUCTION_YEARS = YEARS[:-1]
TYPES = ("housing_starts_single", "housing_starts_semi", "housing_starts_row", "housing_starts_apartment")
INVENTORY = ("units_under_construction", "unabsorbed_units")
RENTALS = ("average_rent_total", "vacancy_rate", "average_rent_bachelor",
           "average_rent_1br", "average_rent_2br", "average_rent_3br_plus")
CHANGE = "same_sample_rent_change_pct"
CHANGE_STATUS = "same_sample_rent_change_status"
HISTORY = {
    "housing_starts_total": "starts_source",
    "housing_completions": "completions_source",
    "average_rent_total": "average_rent_total_source",
    "vacancy_rate": "vacancy_rate_source",
}
EXTENDED_HISTORY = {
    **HISTORY,
    **{field: f"{field}_source" for field in ("rental_universe", *RENTALS[2:], *TYPES, *INVENTORY)},
}
HISTORY_METADATA = {
    "year", "survey_zone", "construction_boundary_match", "rms_cautions", "rms_suppressed",
    "rms_grades", CHANGE, CHANGE_STATUS,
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


def verify_survey(cmhc, level, uid, parent, year, surveys, zones):
    """Resolve from raw CSV cells, independent of API parsers and selectors."""
    tract = level == "census_tract"
    city = surveys["municipality", parent, year]
    local = surveys.get((level, uid, year), {})
    zone = surveys.get(("survey_zone", zones.get(uid), year), {})
    key = level, uid, year
    if tract and local:
        check(local["municipality"], parent, (key, "tract parent"))
    if not tract or year >= 2023:
        stock = local.get("rental_universe")
        check(cmhc["rental_universe"], int(stock) if stock else None, (key, "stock"))
        check(cmhc["rental_universe_source"], "official" if stock else None, (key, "stock source"))
    expected_grades = {}
    controls = ([("official", local), ("survey_zone", zone), ("inherited_municipality", city)]
                if tract else [("municipality", city)])
    for field in RENTALS:
        source = value = None
        for label, row in controls:
            if row.get(field) and row[field] != "**":
                source, value = label, float(row[field])
                expected_grades[field] = row[f"{field}_grade"]
                break
        check(cmhc[field], value, (key, field, "published value"))
        check(cmhc[f"{field}_source"], source, (key, field, "geographic scope"))
    raw = None if tract else city[CHANGE]
    status = {"++": "not_significant", "**": "suppressed"}.get(raw, "published" if raw else None)
    check(cmhc[CHANGE_STATUS], status, (key, "change status"))
    check(cmhc[CHANGE], float(raw) if status == "published" else None, (key, "change"))
    if status == "published":
        expected_grades[CHANGE] = city[f"{CHANGE}_grade"]
    check(cmhc["rms_grades"], expected_grades, (key, "reliability"))
    check(cmhc["rms_suppressed"], sorted(f for f in RENTALS if local.get(f) == "**"), (key, "suppression"))
    check(cmhc["rms_cautions"], sorted(k for k, v in expected_grades.items() if v == "D"), (key, "grade D"))


def verify_construction(cmhc, key, level, controls, identical):
    uid, year = key
    if year not in CONSTRUCTION_YEARS:
        for field in (*TYPES, *INVENTORY, "housing_completions", "housing_starts_total"):
            check(cmhc[field], None, (key, field, "incomplete year"))
        return
    if level == "census_tract":
        source = controls.get(key)
        if year < 2023:
            check(cmhc["construction_boundary_match"], uid in identical, (key, "boundary match"))
        elif not source:
            raise ValueError(f"Missing reviewed construction row for {key}")
        for field in (*TYPES, *INVENTORY):
            check(cmhc[field], int(source[field]) if source else None, (key, field, "tract count"))
            check(cmhc[f"{field}_source"], "official" if source else None, (key, field, "source"))
    parts = [cmhc[field] for field in TYPES]
    if any(n is not None for n in parts):
        check(sum(parts), cmhc["housing_starts_total"], (key, "dwelling breakdown"))


def historical_stock(geographies, municipalities, municipal):
    """Independently apportion earlier municipal stock with exact integer remainders."""
    weights = defaultdict(dict)
    for area in geographies:
        if area["type"] == "census_tract":
            census = max(area["metrics"], key=lambda row: row["year"])
            parent = municipalities[area["county"]]
            weights[parent][area["geoid"]] = census["renter_households"] or 0
    expected = {}
    for parent, members in weights.items():
        if not sum(members.values()):
            members = dict.fromkeys(members, 1)
        denominator = sum(members.values())
        for year in YEARS:
            if year >= 2023:
                continue
            total = municipal[parent, year]["rental_universe"]
            if total is None:
                expected.update({(uid, year): None for uid in members})
                continue
            shares = {uid: divmod(total * weight, denominator) for uid, weight in members.items()}
            remainder = total - sum(units for units, _ in shares.values())
            extra = set(sorted(shares, key=lambda uid: (-shares[uid][1], uid))[:remainder])
            expected.update({(uid, year): units + int(uid in extra) for uid, (units, _) in shares.items()})
    return expected


def verify_history(port, level, ids, annual, by_id, *, extended):
    """Both contracts must agree with the independently checked map for every period."""
    fields = EXTENDED_HISTORY if extended else HISTORY
    keys = HISTORY_METADATA | fields.keys() | set(fields.values())
    if extended:
        keys.add("inventory_discrepancies")
    params = {"detail": "extended"} if extended else {}
    for batch in batched(reversed(ids), 6):
        history = get(port, "history", type=level, ids=",".join(batch), **params)
        check(history["years"], YEARS, "history periods")
        check(history["construction_years"], CONSTRUCTION_YEARS, "history construction periods")
        check([item["geoid"] for item in history["items"]], list(batch), "history order")
        for area in history["items"]:
            uid = area["geoid"]
            for field in ("name", "type", "county"):
                check(area[field], by_id[uid][field], (uid, field, "history geography"))
            rows = area["observations"]
            check([row["year"] for row in rows], YEARS, (uid, "history years"))
            for row in rows:
                key = uid, row["year"]
                check(set(row), keys, (key, "extended" if extended else "standard", "response fields"))
                expected = {field: annual[key][field] for field in keys}
                if not extended:
                    for flags in ("rms_cautions", "rms_suppressed"):
                        expected[flags] = [f for f in expected[flags] if f in HISTORY or f == CHANGE]
                    expected["rms_grades"] = {
                        f: grade for f, grade in expected["rms_grades"].items() if f in HISTORY or f == CHANGE
                    }
                for field in keys:
                    check(row[field], expected[field], (key, field, "history versus map"))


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
    earlier_stock = historical_stock(geographies, municipalities, municipal)
    surveys = {(r["level"], r["area"], int(r["year"])): r for r in read_csv("cmhc_rms_observations.csv")}
    zones = {r["geoid"]: r["zone_name"] for r in read_csv("cmhc_tract_zone_crosswalk.csv")}
    populations = {r["geoid"]: {str(year): int(r[str(year)]) for year in CONSTRUCTION_YEARS}
                   for r in read_csv("statcan_population.csv")}
    controls = {(r["geoid"], int(r["year"])): r
                for file in ("cmhc_legacy_starts.csv", "cmhc_tract_construction.csv") for r in read_csv(file)}
    check(len(controls), 9984, "reviewed tract construction coverage")
    identical = {r["geoid"] for r in read_csv("cmhc_construction_geography_20261223.csv")
                 if r["same_boundary"] == "1" and r["csd_2016"] == r["csd_2021"] and r["ctadj"] == "0"}
    check(len(identical), 340, "unchanged tract boundaries")
    differences, notices = {}, defaultdict(list)
    for row in read_csv("cmhc_inventory_discrepancies_20261223.csv"):
        if row["level"] != "CSD" or int(row["month"]) != 12:
            continue
        record = {k: v if k in {"level", "geoid", "metric"} else int(v) for k, v in row.items()}
        key = record["geoid"], record["year"], record["metric"]
        if key in differences or not record["difference"]:
            raise ValueError(f"Invalid inventory control for {key}")
        check(record["difference"], record["tract_sum"] - record["published_total"], (key, "signed gap"))
        differences[key] = record["tract_sum"], record["published_total"]
        notices[key[:2]].append(record)
    check(len(differences), 9, "reviewed December inventory differences")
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
            metric = "housing_completions" if year in CONSTRUCTION_YEARS else "average_rent_total"
            payload = get(port, "map-data", metric=metric, type=level, year=year, detail="display")
            check(payload["metadata"]["rental_years"], YEARS, "survey periods")
            check(payload["metadata"]["available_years"], CONSTRUCTION_YEARS, "completed years")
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
                check(cmhc["rental_year"], year, (key, "rental period"))
                check(cmhc["construction_year"], year if year in CONSTRUCTION_YEARS else None, (key, "construction period"))
                check(row["value"], cmhc[metric], (key, "map colour"))
                check(row["metrics"]["population_estimates"], populations.get(uid), (key, "annual population"))
                parent = uid if level == "municipality" else municipalities[row["county"]]
                verify_survey(cmhc, level, uid, parent, year, surveys, zones)
                verify_construction(cmhc, key, level, controls, identical)
                check(cmhc["allocated"], any(cmhc.get(field) in ("estimated", "estimated_parent")
                                              for field in ("starts_source", "completions_source",
                                                            "rental_universe_source")), (key, "allocation flag"))
                check(cmhc["inventory_discrepancies"], notices.get((parent, year), []),
                      (key, "complete December inventory disclosure"))
                if level == "census_tract" and year < 2023:
                    expected = earlier_stock[key]
                    check(cmhc["rental_universe"], expected, (key, "historical stock"))
                    check(cmhc["rental_universe_source"], "estimated" if expected is not None else None,
                          (key, "historical stock source"))
                annual[key] = cmhc
                for field, source in EXTENDED_HISTORY.items():
                    check(cmhc[field] is None, cmhc[source] is None, (key, source))
                if level == "municipality":
                    for field, expected in municipal.get(key, {}).items():
                        if field != "geoid":
                            check(cmhc[field], expected, (key, field))
                    continue

                for field in ("transit_route_count", "transit_score"):
                    check(row["metrics"][field], float(transit[uid][field]), (key, field))

                published = observations.get(key, {})
                for field in ("housing_starts_total", "housing_completions"):
                    if 2023 <= year <= 2025:
                        check(published.get(f"{field}_source"), "official", (key, field, "full tract coverage"))
                        check(bool(published.get(field)), True, (key, field, "published count"))
                    if published.get(field):
                        check(cmhc[field], int(published[field]), (key, field))
                        check(cmhc[HISTORY[field]], published[f"{field}_source"], (key, field, "source"))
                for field in COUNT_FIELDS:
                    if field != "rental_universe" and year not in CONSTRUCTION_YEARS:
                        continue
                    # Historical inventory has deliberate unmatched gaps.
                    if field in INVENTORY and year < 2023:
                        continue
                    totals[parent][field] += cmhc[field] or 0

            if level == "census_tract":
                check(len(totals), 23, (year, "municipalities with tracts"))
                for parent, counts in totals.items():
                    for field, total in counts.items():
                        expected = (municipal[parent, year][field] if year in CONSTRUCTION_YEARS
                                    else surveys["municipality", parent, year][field])
                        checked = differences.get((parent, year, field))
                        if checked is None:
                            check(total, int(expected or 0), (parent, year, field, "tract sum"))
                        else:
                            check((total, int(expected or 0)), checked, (parent, year, field, "published difference"))

            # Compare accepts up to 500 IDs. Larger batches avoid repeating the
            # all-sibling allocation query once per small history request.
            for batch in batched(reversed(ids), 200):
                comparison = get(port, "compare", type=level, year=year, ids=",".join(batch))["items"]
                check([item["geoid"] for item in comparison], list(batch), "comparison order")
                for item in comparison:
                    for field in ("name", "type", "county", "metrics", "cmhc_metrics"):
                        check(item[field], mapped[item["geoid"]][field], (item["geoid"], year, field))

        for extended in (False, True):
            verify_history(port, level, ids, annual, by_id, extended=extended)
        print(f"Verified {len(annual):,} {level} observations across {len(YEARS)} years "
              "(map, comparison and both history contracts).", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    verify(parser.parse_args().port)
