"""Read-only verification of the packaged CMHC survey-zone crosswalk and rates.

Run `python -m etl.verify_cmhc_zones` from backend. No database, seed or
pilot output is written. Tract-level rental counts are diagnostic inputs only.
"""

import csv
import json
from collections import Counter
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

from etl.cmhc_geography import CMA_PREFIX, TRACT_LAYER, check_cma_directory
from etl.load_cmhc import fetch_rms_summary_csv, parse_rms_summary_csv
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
    if "error" in payload or payload.get("exceededTransferLimit"):
        raise ValueError("CMHC zone assignments are incomplete")
    result = {}
    for record in payload["features"]:
        row = record["attributes"]
        if row["metropolitan_major_area_cde"] != cma or row["sgc_cma_ca_cde"] != CMA_PREFIX[cma]:
            raise ValueError(f"Inconsistent CMHC area for {cma}")
        short = row["sgc_census_tract_cde"]
        zone = row["survey_zone_cde"], row["survey_zone_current_nm_en"]
        if not short or short in result or not all(zone):
            raise ValueError(f"Missing or duplicate tract assignment in {cma}")
        result[short] = zone
    return result


def reconcile_zones(year, assignments, universe, summary):
    if not universe["totals_reconcile"]:
        raise ValueError("Missing or inconsistent census-tract universe totals")
    if summary.splitlines()[1:2] != [f"October {year} Row / Apartment Bedroom Type - Total"]:
        raise ValueError("Wrong RMS zone period or dwelling type")
    totals = Counter()
    for short, fields in universe["tracts"].items():
        if short not in assignments or fields["Total"]["value"] is None:
            raise ValueError(f"Cannot verify zone for {short}")
        totals[assignments[short][1]] += fields["Total"]["value"]
    zones = parse_rms_summary_csv(summary)
    rates = {zone.zone_name: zone for zone in zones}
    if (not rates or len(zones) != len(rates)
            or dict(totals) != {name: zone.rental_universe for name, zone in rates.items()}):
        raise ValueError(f"Survey zones do not reconcile for {year}")
    return rates


def verify():
    check_cma_directory()
    tracts = {g["geoid"] for g in json.loads((DATA / "demo_seed.json").read_bytes())["geographies"]
              if g["type"] == "census_tract"}
    assignments, rates = {}, {}
    for cma, prefix in CMA_PREFIX.items():
        directory = zone_assignments(cma, fetch_directory(cma))
        assignments.update({prefix + k: v for k, v in directory.items() if prefix + k in tracts})
        for year in (2024, 2025):
            universe = parse_universe(fetch_universe(cma, year).decode("cp1252"), year)
            published = reconcile_zones(year, directory, universe, fetch_rms_summary_csv(year, cma=cma))
            for zone, row in published.items():
                if (zone, year) in rates:
                    raise ValueError(f"Ambiguous zone name {zone}")
                rates[zone, year] = row.vacancy_rate, row.average_rent, row.rental_universe

    def rows(name):
        with (DATA / name).open(encoding="utf-8", newline="") as stream:
            return list(csv.DictReader(stream))

    crosswalk = rows("cmhc_tract_zone_crosswalk.csv")
    if (set(assignments) != tracts or len(crosswalk) != len(tracts)
            or assignments != {r["geoid"]: (r["zone_code"], r["zone_name"]) for r in crosswalk}):
        raise ValueError("Packaged survey-zone assignment differs from CMHC")
    zones = {name for _, name in assignments.values()}
    observations = rows("cmhc_zone_rms.csv")
    expected = {(name, y): rates[name, y] for name in zones for y in (2024, 2025)}
    actual = {
        (r["zone_name"], int(r["year"])): tuple(float(r[k]) if r[k] else None
                                                for k in ("vacancy_rate", "average_rent_total", "rental_universe"))
        for r in observations
    }
    if len(actual) != len(observations) or expected != actual:
        raise ValueError("Packaged zone observations differ from CMHC")
    return {"matched_tracts": len(tracts), "zone_years_verified": len(rates), "zone_years_used": len(actual)}


if __name__ == "__main__":
    print(verify())
