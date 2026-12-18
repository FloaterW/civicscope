"""Audit historical monthly CMHC completions for 2023–25, HMIP table 1.2.2.

The annual breakdown is archived for these years. A full review retrieves
one monthly history per covered construction layer, with a resumable cache.
Routine candidate refreshes replay the reviewed monthly observations and
check the three independent metropolitan histories for revisions.
"""

import argparse
import csv
import hashlib
import io
import json
import re
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

from etl.cmhc_geography import (
    CMA_PREFIX, CSD_DIRECTORY, OUTSIDE_CONSTRUCTION_ROSTER, TRACT_LAYER,
    check_cma_directory, verify_construction_ids, verify_tract_ids,
)
from etl.load_cmhc import (
    TABLE_SCSS_COMPLETIONS, fetch_export_csv, fetch_scss_csv, historical_period_end, parse_scss_historical_csv,
)

YEARS = (2023, 2024, 2025)
MONTHS = tuple((year, month) for year in YEARS for month in range(1, 13))
HEADER = ("level", "geoid", "cmhc_layer_id", *(f"{year}-{month:02d}" for year, month in MONTHS))
SNAPSHOT = Path(__file__).resolve().parents[1] / "app/data/cmhc_completions_20261218.csv"
GEOGRAPHIES = SNAPSHOT.with_name("demo_seed.json")
SNAPSHOT_SHA256 = "2ae998016443d6df203a9c5db34cdc14dc0fc0c72f4a5029d1e9e43d67945164"
REVIEWED_LAYER_YEAR = "2026"


def parse_months(text: str) -> tuple[int, ...]:
    lines = text.splitlines()
    if (len(lines) < 4 or not lines[0].strip().endswith("Historical Completions by Dwelling Type")
            or historical_period_end(lines[1], 2018, quarterly=False) < MONTHS[-1]
            or lines[2] != ",Single,Semi-Detached,Row,Apartment,All,"
            or "Source,CMHC Starts and Completions Survey" not in lines):
        raise ValueError("Unexpected CMHC historical completions table, period or scope")
    months = {}
    for row in parse_scss_historical_csv(text, check_totals_for=YEARS):
        if row.year not in YEARS:
            continue
        period = row.year, row.month
        if row.period_months != 1 or period in months or row.total is None:
            raise ValueError(f"Invalid CMHC monthly completion observation for {period}")
        months[period] = row.total
    if months.keys() != set(MONTHS):
        raise ValueError("Incomplete monthly completion history")
    return tuple(months[month] for month in MONTHS)


def fetch_history(layer_id: str, *, metro: bool) -> str:
    return fetch_export_csv({
        "TableId": TABLE_SCSS_COMPLETIONS, "GeographyId": layer_id,
        "GeographyTypeId": "3" if metro else "7", "DisplayAs": "Table",
        "Ytd": "False", "Survey": "Scss", "ForTimePeriod.Year": "2018",
        "ForTimePeriod.Month": "1", "ExportType": "csv",
    })


def tract_directory(cma: str, payload: dict) -> dict[str, str]:
    if "error" in payload or payload.get("exceededTransferLimit") or not payload.get("features"):
        raise ValueError(f"Missing or truncated CMHC tract directory for {cma}")
    layers = {}
    for feature in payload["features"]:
        row = feature["attributes"]
        short = row["sgc_census_tract_cde"]
        neighbourhood = row["neighbourhood_cde"]
        layer = row["census_tract_geographic_layer_id"]
        if (row["metropolitan_major_area_cde"] != cma or row["sgc_cma_ca_cde"] != CMA_PREFIX[cma]
                or row["current_geography_year_cde"] != REVIEWED_LAYER_YEAR
                or not re.fullmatch(r"\d{4}\.\d{2}", short or "")
                or not re.fullmatch(r"\d{3}", neighbourhood or "")
                or layer != cma + neighbourhood + short or short in layers):
            raise ValueError(f"Unexpected CMHC tract assignment for {cma}/{short}")
        layers[short] = layer
    verify_tract_ids(cma, layers)
    return layers


def _fetch_directory(cma: str) -> bytes:
    params = urlencode({
        "where": f"metropolitan_major_area_cde = '{cma}'",
        "outFields": "sgc_cma_ca_cde,sgc_census_tract_cde,metropolitan_major_area_cde,"
                     "neighbourhood_cde,census_tract_geographic_layer_id,current_geography_year_cde",
        "returnGeometry": "false", "f": "json",
    })
    with urlopen(f"{TRACT_LAYER}?{params}", timeout=70) as response:
        return response.read()


def reconcile_months(cma, histories, metro):
    """Each of the 36 months must reconcile before computing annual totals."""
    verify_construction_ids(cma, histories)
    for index, period in enumerate(MONTHS):
        total = sum(values[index] for values in histories.values())
        if total != metro[index]:
            raise ValueError(f"CMHC completions {cma} {period} sum to {total}, expected {metro[index]}")
    return {
        year: {short: sum(values[i * 12:i * 12 + 12]) for short, values in histories.items()}
        for i, year in enumerate(YEARS)
    }


def municipal_assignments() -> dict[str, str]:
    """Use the same complete set of tract parents that the dashboard serves."""
    cities = {name: uid for uid, (code, name, _) in CSD_DIRECTORY.items() if code in CMA_PREFIX}
    parents = {}
    for row in json.loads(GEOGRAPHIES.read_bytes())["geographies"]:
        if row["type"] != "census_tract":
            continue
        geoid = row["geoid"]
        city = cities.get(row["county"])
        if not city or geoid in parents or geoid[:3] != CMA_PREFIX[CSD_DIRECTORY[city][0]]:
            raise ValueError(f"Unexpected CMHC monthly tract parent for {geoid}")
        parents[geoid] = city
    if set(parents.values()) != set(cities.values()):
        raise ValueError("Missing CMHC monthly municipality coverage")
    return parents


def reconcile_city_months(histories, controls, parents):
    """Opposing monthly errors in two cities could cancel in a metro total."""
    if controls.keys() != set(parents.values()):
        raise ValueError("Missing independent CMHC municipal controls")
    totals = {city: [0] * len(MONTHS) for city in controls}
    for geoid, city in parents.items():
        cma = CSD_DIRECTORY[city][0]
        values = histories[cma].get(geoid[3:])
        if values is None:
            raise ValueError(f"Missing monthly CMHC observations for {geoid}")
        for i, value in enumerate(values):
            totals[city][i] += value
    for city, counts in totals.items():
        for period, count, control in zip(MONTHS, counts, controls[city], strict=True):
            if count != control:
                raise ValueError(f"CMHC completions {city} {period} sum to {count}, expected {control}")


def reviewed_annual_counts(*, check_live: bool = True):
    """Validate the immutable observations and recheck the published controls."""
    content = SNAPSHOT.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(content).hexdigest() != SNAPSHOT_SHA256:
        raise ValueError("CMHC monthly completions differ from the audited release")
    reader = csv.reader(io.StringIO(content.decode("ascii")), strict=True)
    if tuple(next(reader)) != HEADER:
        raise ValueError("Unexpected CMHC monthly completion header")
    controls, cities, histories = {}, {}, {cma: {} for cma in CMA_PREFIX}
    for row in reader:
        if len(row) != len(HEADER):
            raise ValueError(f"Unexpected monthly CMHC row width on line {reader.line_num}")
        level, geoid, layer, *raw = row
        if any(not value.isdigit() for value in raw):
            raise ValueError(f"Invalid monthly completions for {geoid}")
        counts = tuple(map(int, raw))
        if level == "CSD" and geoid == layer and geoid in CSD_DIRECTORY and geoid not in cities:
            cities[geoid] = counts
            continue
        cma = layer[:4]
        if cma not in CMA_PREFIX:
            raise ValueError(f"Unexpected CMHC completion identity {geoid}")
        short = geoid[3:]
        if level == "CMA" and geoid == CMA_PREFIX[cma] and layer == cma and cma not in controls:
            controls[cma] = counts
        elif (level == "CT" and geoid[:3] == CMA_PREFIX[cma] and short not in histories[cma]
              and re.fullmatch(r"\d{4}\.\d{2}", short)
              and re.fullmatch(r"\d{3}", layer[4:7]) and layer[7:] == short):
            histories[cma][short] = counts
        else:
            raise ValueError(f"Unexpected or duplicate CMHC completion identity {geoid}")
    if controls.keys() != CMA_PREFIX.keys():
        raise ValueError("Missing independent CMHC metropolitan controls")
    result = {}
    for cma, metro in controls.items():
        result[cma] = reconcile_months(cma, histories[cma], metro)
    reconcile_city_months(histories, cities, municipal_assignments())
    for cma, metro in controls.items():
        if check_live and parse_months(fetch_history(cma, metro=True)) != metro:
            raise ValueError(f"CMHC revised monthly completions for {cma}. Run a new full review.")
    return result


def collect(cache: Path, *, offline: bool = False) -> Path:
    """Write a review candidate only. Fresh pulls should use an empty directory."""
    cache = cache.resolve()
    if cache.is_relative_to(SNAPSHOT.parent.resolve()):
        raise ValueError("Monthly completion research must be separate from packaged data")
    cache.mkdir(parents=True, exist_ok=True)
    if not offline:
        check_cma_directory()

    def observations(layer_id, *, metro=False, municipality=False):
        path = cache / f"{TABLE_SCSS_COMPLETIONS}_{layer_id}.csv"
        if path.is_file() or offline:
            return parse_months(path.read_text(encoding="cp1252"))
        if municipality:
            text = fetch_scss_csv(layer_id, TABLE_SCSS_COMPLETIONS, 2018, month=1, ytd=False)
        else:
            text = fetch_history(layer_id, metro=metro)
        parsed = parse_months(text)
        path.write_bytes(text.encode("cp1252"))
        time.sleep(0.5)
        return parsed

    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(HEADER)
    all_histories = {}
    for cma, prefix in CMA_PREFIX.items():
        path = cache / f"{cma}.json"
        raw = path.read_bytes() if path.is_file() or offline else _fetch_directory(cma)
        directory = tract_directory(cma, json.loads(raw))
        if not path.exists():
            path.write_bytes(raw)
        metro = observations(cma, metro=True)
        writer.writerow(("CMA", prefix, cma, *metro))
        histories = {}
        for short, layer in sorted(directory.items()):
            if short in OUTSIDE_CONSTRUCTION_ROSTER.get(cma, ()):
                continue
            histories[short] = observations(layer)
            writer.writerow(("CT", prefix + short, layer, *histories[short]))
        yearly = reconcile_months(cma, histories, metro)
        all_histories[cma] = histories
        print(cma, len(histories), {year: sum(rows.values()) for year, rows in yearly.items()})
    parents = municipal_assignments()
    cities = {}
    for uid in sorted(set(parents.values())):
        cities[uid] = observations(uid, municipality=True)
        writer.writerow(("CSD", uid, uid, *cities[uid]))
    reconcile_city_months(all_histories, cities, parents)
    target = cache / SNAPSHOT.name
    staged = target.with_suffix(".csv.tmp")
    staged.write_bytes(output.getvalue().encode("ascii"))
    staged.replace(target)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--offline", action="store_true", help="Replay cached raw exports without network access")
    candidate = parser.parse_args()
    result = collect(candidate.cache, offline=candidate.offline)
    print(result, hashlib.sha256(result.read_bytes()).hexdigest())
