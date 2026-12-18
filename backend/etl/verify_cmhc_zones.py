"""Reconcile CMHC rental stock against each metro, zone and municipality.

Run ``python -m etl.verify_cmhc_zones`` from backend for a read-only check.
Use --generate-csv only to prepare a reviewed refresh candidate.
"""

import argparse
import csv
import io
import json
import re
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

from app.services.cmhc_reliability import check_cautions
from app.services.cmhc_rentals import (
    TRACT_RENTAL_YEARS, load_tract_rentals, load_tract_zone_crosswalk, load_zone_rms, reconcile_zone_counts,
)
from etl.cmhc_geography import CMA_PREFIX, TRACT_LAYER, check_cma_directory, verify_tract_ids
from etl.load_cmhc import REQUEST_DELAY, TOTAL, fetch_rms_summary_csv, parse_survey_table
from etl.pilot_cmhc_rms_tracts import fetch_universe, parse_universe

DATA = Path(__file__).resolve().parents[1] / "app/data"


def fetch_directory(cma):
    params = urlencode({
        "where": f"metropolitan_major_area_cde = '{cma}'",
        "outFields": "metropolitan_major_area_cde,sgc_cma_ca_cde,sgc_census_tract_cde,"
                     "survey_zone_cde,survey_zone_current_nm_en",
        "returnGeometry": "false", "f": "json",
    })
    with urlopen(f"{TRACT_LAYER}?{params}", timeout=60) as response:
        return json.load(response)


def zone_assignments(cma, payload):
    if "error" in payload or payload.get("exceededTransferLimit") or not payload.get("features"):
        raise ValueError("CMHC zone assignments are incomplete")
    result = {}
    for record in payload["features"]:
        row = record["attributes"]
        if row["metropolitan_major_area_cde"] != cma or row["sgc_cma_ca_cde"] != CMA_PREFIX[cma]:
            raise ValueError(f"Inconsistent CMHC area for {cma}")
        short = row["sgc_census_tract_cde"]
        zone = row["survey_zone_cde"], row["survey_zone_current_nm_en"]
        if not re.fullmatch(r"\d{4}\.\d{2}", short or "") or short in result or not all(zone):
            raise ValueError(f"Missing or duplicate tract assignment in {cma}")
        result[short] = zone
    return result


def reconcile_zones(year, assignments, universe, summary):
    if not universe["totals_reconcile"]:
        raise ValueError("Missing or inconsistent census-tract universe totals")
    totals = Counter()
    for short, fields in universe["tracts"].items():
        if short not in assignments or fields["Total"]["value"] is None:
            raise ValueError(f"Cannot verify zone for {short}")
        totals[assignments[short][1]] += fields["Total"]["value"]
    rates = parse_survey_table(summary, "zone", year, TOTAL, by_zone=True)
    if dict(totals) != {name: zone.rental_universe for name, zone in rates.items()}:
        raise ValueError(f"Survey zones do not reconcile for {year}")
    return rates


def reconcile_municipalities(geographies, metrics, observations):
    """Check every in-scope tract against its actual city, including no-data areas."""
    cities = {g["name"]: g["geoid"] for g in geographies if g["type"] == "municipality"}
    parents = {g["geoid"]: cities[g["county"]] for g in geographies if g["type"] == "census_tract"}
    totals = Counter()
    for (geoid, year), count in observations.items():
        if geoid not in parents or year not in TRACT_RENTAL_YEARS:
            raise ValueError(f"Unexpected tract rental observation for {geoid}/{year}")
        totals[parents[geoid], year] += count
    # Scugog and Brock have no tracts in the three metropolitan areas.
    # A city with no published RMS figure must not acquire a synthetic zero.
    covered = set(parents.values())
    expected = {
        (row["geoid"], row["year"]): row["rental_universe"]
        for row in metrics if row["geoid"] in covered and row["year"] in TRACT_RENTAL_YEARS
    }
    if len(expected) != len(covered) * len(TRACT_RENTAL_YEARS):
        raise ValueError("Missing CMHC municipal year during tract reconciliation")
    mismatches = [key for key, value in expected.items() if value != totals.get(key)]
    if mismatches:
        raise ValueError(f"Tract rental totals do not reconcile with municipalities {mismatches}")


def _csv(header, rows):
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")


def build_artifacts(geographies, metrics):
    tracts = {g["geoid"] for g in geographies if g["type"] == "census_tract"}
    assignments, rates, observations = {}, {}, {}
    for cma, prefix in CMA_PREFIX.items():
        directory = zone_assignments(cma, fetch_directory(cma))
        verify_tract_ids(cma, directory)
        assignments.update({prefix + k: v for k, v in directory.items() if prefix + k in tracts})
        for year in TRACT_RENTAL_YEARS:
            universe = parse_universe(fetch_universe(cma, year).decode("cp1252"), year)
            time.sleep(REQUEST_DELAY)
            published = reconcile_zones(year, directory, universe, fetch_rms_summary_csv(year, cma=cma))
            time.sleep(REQUEST_DELAY)
            for zone, row in published.items():
                if (zone, year) in rates:
                    raise ValueError(f"Ambiguous zone name {zone}")
                rates[zone, year] = row
            for short, values in universe["tracts"].items():
                if prefix + short in tracts:
                    observations[prefix + short, year] = values["Total"]["value"]

    if set(assignments) != tracts:
        raise ValueError("Survey-zone crosswalk does not match the complete tract directory")
    reconcile_municipalities(geographies, metrics, observations)
    zones = {name for _, name in assignments.values()}
    used = [(name, y) for name in sorted(zones) for y in TRACT_RENTAL_YEARS]
    if not set(used).issubset(rates):
        raise ValueError("Missing CMHC zone or year")
    for name, year in used:
        check_cautions("survey_zone", name, year, rates[name, year].flagged_totals(zone=True))
    files = {
        "cmhc_tract_zone_crosswalk.csv": _csv(
            ("geoid", "zone_code", "zone_name", "match_type"),
            ((geoid, *assignments[geoid], "direct") for geoid in sorted(assignments)),
        ),
        "cmhc_zone_rms.csv": _csv(
            ("zone_name", "year", "vacancy_rate", "average_rent_total", "rental_universe"),
            ((name, year, row.vacancy_rate,
              float(row.average_rent) if row.average_rent is not None else None,
              float(row.rental_universe)) for name, year in used for row in (rates[name, year],)),
        ),
        "cmhc_tract_rms.csv": _csv(
            ("geoid", "year", "rental_universe"),
            ((geoid, year, count) for (geoid, year), count in sorted(observations.items())),
        ),
    }
    return files, {
        "matched_tracts": len(tracts), "zone_years_verified": len(rates),
        "zone_years_used": len(used), "published_tract_years": len(observations),
    }


def validate_rental_files(directory, geographies, metrics):
    """Recheck the staged files, independent of any network responses."""
    crosswalk = load_tract_zone_crosswalk(directory / "cmhc_tract_zone_crosswalk.csv")
    expected = {g["geoid"] for g in geographies if g["type"] == "census_tract"}
    if crosswalk.keys() != expected:
        raise ValueError("Incomplete CMHC tract crosswalk")
    zones = load_zone_rms(directory / "cmhc_zone_rms.csv")
    rentals = load_tract_rentals(directory / "cmhc_tract_rms.csv")
    reconcile_zone_counts(crosswalk, zones, rentals)
    reconcile_municipalities(geographies, metrics, rentals)
    return rentals


def verify(*, generate=False):
    check_cma_directory()
    files, report = build_artifacts(
        json.loads((DATA / "demo_seed.json").read_bytes())["geographies"],
        json.loads((DATA / "cmhc_seed.json").read_bytes())["metrics"],
    )
    for name, content in files.items():
        path = DATA / name
        if generate:
            temporary = path.with_suffix(".csv.tmp")
            temporary.write_bytes(content)
            temporary.replace(path)
        elif content != path.read_bytes().replace(b"\r\n", b"\n"):
            raise ValueError(f"Packaged {name} differs from the verified CMHC observations")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generate-csv", action="store_true")
    print(verify(generate=parser.parse_args().generate_csv))
