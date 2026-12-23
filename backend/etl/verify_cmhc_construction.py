"""CMHC construction review for releases and refresh checks.

Without --cache, check the packaged release, optionally against live metro
controls. With --cache, build a new candidate separately from application
data. Reuse the directory to resume an interrupted download. For a new
vintage, start with an empty cache. See docs/phase5-construction.md.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import time
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path

from app.services.cmhc_construction import (
    DATA, DISCREPANCY_HEADER, DISCREPANCY_PATH, GEOGRAPHY_HEADER, GEOGRAPHY_PATH, GEOGRAPHY_SHA256,
    INVENTORY_FIELDS, monthly_inventory_discrepancies,
    LEGACY_START_YEARS, LEGACY_STARTS_PATH, START_FIELDS, TRACT_CONSTRUCTION_PATH,
    TRACT_CONSTRUCTION_YEARS, TRACT_ID, audited_rows, load_legacy_starts, load_tract_construction,
)
from etl.cmhc_geography import (
    CMA_PREFIX, OUTSIDE_CONSTRUCTION_ROSTER, check_cma_directory, check_csd_directory,
    verify_construction_ids,
)
from etl.cmhc_historical_geography import verify_old_ids
from etl.load_cmhc import (
    SEED_PATH, TABLE_SCSS_STARTS, TABLE_SCSS_UNABSORBED, TABLE_SCSS_UNDER_CONSTRUCTION,
    fetch_export_csv, fetch_scss_csv, historical_period_end, parse_scss_historical_csv,
    parse_scss_starts_csv,
)
from etl.load_cmhc_tracts import _fetch, _to_int, _validate_annual_export
from etl.verify_cmhc_completions import (
    MONTHS, SNAPSHOT, SNAPSHOT_SHA256, YEARS, _fetch_directory, municipal_assignments,
    tract_directory,
)

CONTROLS = DATA / "cmhc_start_controls_20261223.csv"
INVENTORY = DATA / "cmhc_inventory_20261223.csv"
CONTROL_SHA256 = "b52e14362a2fccbe42215fcc8c6fdd76bfcf90953bec584fece8b71744f502ae"
INVENTORY_SHA256 = "9e85e58551a5430d0907bad71ae5f8fee34bd0317c2de6beeba6caddd7418820"
CONTROL_HEADER = ("geoid", "year", *START_FIELDS, *INVENTORY_FIELDS)
INVENTORY_HEADER = ("level", "geoid", "cmhc_layer_id", "table",
                    *(f"{year}-{month:02d}" for year, month in MONTHS))
TABLES = (TABLE_SCSS_UNDER_CONSTRUCTION, TABLE_SCSS_UNABSORBED)
MARKET_CONTROL = "1.9.3"
MONTHLY_TITLES = {
    TABLE_SCSS_UNDER_CONSTRUCTION: ("Historical Under Construction Inventory", "Starts and Completions"),
    TABLE_SCSS_UNABSORBED: ("Historical Inventory of Completed and Unabsorbed Homeowner "
                           "and Condominium Units", "Market Absorption"),
}
EARLY_TABLES = {
    TABLE_SCSS_UNDER_CONSTRUCTION: ("1.1.3.11", "Under Construction Inventory"),
    TABLE_SCSS_UNABSORBED: ("1.1.4.9", "Inventory of Completed and Unabsorbed Homeowner and Condominium Units"),
}
ALL_YEARS = tuple(sorted(TRACT_CONSTRUCTION_YEARS | LEGACY_START_YEARS))
LAYER_TYPES = {"CT": "7", "CSD": "4", "CMA": "3"}
Starts = dict[tuple[str, int], tuple[int, ...]]
Stock = dict[tuple[str, str], tuple[int, ...]]


def parse_inventory(text: str, table: str, *, level: str) -> tuple[int, ...]:
    """Read the monthly series exactly, retaining a reported zero and rejecting a gap."""
    title, source = MONTHLY_TITLES[table]
    lines = text.splitlines()
    if (len(lines) < 4 or not lines[0].strip().endswith(title + " by Dwelling Type")
            or lines[2] != ",Single,Semi-Detached,Row,Apartment,All,"
            or lines[-1] != f"Source,CMHC {source} Survey"):
        raise ValueError(f"Unexpected CMHC inventory table, scope or period for {table}")
    history = parse_scss_historical_csv(text, check_totals_for=YEARS)
    # The tract export includes a geocoding disclaimer. The area totals do
    # not. Require both the complete period and the correct scope.
    end = historical_period_end(lines[1], 2018, quarterly=False)
    count = 12 * (end[0] - 2018) + end[1]
    if (level not in LAYER_TYPES or end < MONTHS[-1] or len(history) != count or len(lines) < count + 5
            or lines[3 + count] != ""
            or any((r.year, r.month, r.period_months) != (2018 + i // 12, 1 + i % 12, 1)
                   for i, r in enumerate(history))):
        raise ValueError(f"Invalid inventory history for {level}/{table}")
    notes = lines[count + 4:-1]
    if level == "CT":
        if len(notes) != 2 or notes[0] != "Notes" or "Census Tract" not in notes[1]:
            raise ValueError("Missing CMHC tract inventory note")
    elif notes:
        raise ValueError("Unexpected tract note in an aggregate inventory export")
    rows = [r for r in history if r.year in YEARS]
    if (tuple((r.year, r.month) for r in rows) != MONTHS
            or any(r.period_months != 1 or r.total is None for r in rows)):
        raise ValueError(f"Incomplete or misaligned monthly inventory for {table}")
    return tuple(r.total for r in rows)


def _sum(rows) -> tuple[int, ...]:
    return tuple(map(sum, zip(*rows, strict=True)))


def parse_annual(text: str, year: int, breakdown: str, measure: str = "Starts") -> dict[str, tuple[int, ...]]:
    """Validate every component of the summary, including the Ontario control row."""
    _validate_annual_export(text, measure, breakdown, year, f"{year} {measure} by {breakdown}")
    lines = text.splitlines()
    if (lines[-1] != "Source,CMHC Starts and Completions Survey"
            or lines.count("Notes") != 1 or lines.count("") != 1
            or lines.index("") + 1 != lines.index("Notes")
            or any(not line.startswith('"') for line in lines[lines.index("Notes") + 1:-1])):
        raise ValueError("Unexpected notes or trailing CMHC construction records")
    named, summary = {}, None
    for row in csv.reader(lines[3:], strict=True):
        if not row or row == ["Notes"]:
            break
        if summary is not None:
            raise ValueError("Additional construction observations following the summary")
        counts = tuple(_to_int(value) for value in row[1:6])
        if row[0]:
            named[row[0]] = counts
        else:
            summary = counts
    if not named or _sum(named.values()) != summary:
        raise ValueError(f"CMHC annual {breakdown} category sums differ from the summary")
    return named


def parse_city(text: str, year: int) -> tuple[int, ...]:
    lines = text.splitlines()
    if (len(lines) != 6 or lines[4] != "" or not lines[0].strip().endswith("Starts by Dwelling Type")
            or lines[1] != f"January - December {year} Intended Markets - All"
            or lines[2] != "Single,Semi-Detached,Row,Apartment,All,"
            or lines[-1] != "Source,CMHC Starts and Completions Survey"):
        raise ValueError("Invalid municipal start control")
    row = parse_scss_starts_csv(text)
    counts = tuple(asdict(row).values())
    if None in counts or sum(counts[:4]) != counts[4]:
        raise ValueError("Incomplete or inconsistent municipal start control")
    return counts


def _historical_scope(parents):
    old, current, eligible, seen = {}, {}, set(), set()
    for uid, earlier, today, adjusted, same in audited_rows(GEOGRAPHY_PATH, GEOGRAPHY_SHA256, GEOGRAPHY_HEADER):
        if (uid in seen or not TRACT_ID.fullmatch(uid)
                or (earlier and (len(earlier) != 7 or not earlier.isdigit()))
                or today != parents.get(uid, "") or not (earlier or today)
                or adjusted not in ({"0", "1"} if today else {""})
                or same not in {"0", "1"}):
            raise ValueError(f"Invalid CMHC tract correspondence for {uid}")
        seen.add(uid)
        if today:
            current[uid] = today
        if earlier:
            old[uid] = earlier
        if today and earlier == today and adjusted == "0":
            eligible.add(uid)
        elif same == "1":
            raise ValueError(f"Ineligible historical match for {uid}")
    if current != parents:
        raise ValueError("Incomplete mapped tract correspondence")
    for cma, prefix in CMA_PREFIX.items():
        verify_old_ids(cma, {uid for uid in old if uid.startswith(prefix)})
    return old, eligible


def _layers() -> dict[str, tuple[str, str]]:
    """Bind inventory to the audited monthly completion roster and complete layer IDs."""
    header = ("level", "geoid", "cmhc_layer_id", *INVENTORY_HEADER[4:])
    return {uid: (level, layer) for level, uid, layer, *_ in audited_rows(SNAPSHOT, SNAPSHOT_SHA256, header)}


def _verify_aggregates(rows, controls, groups, measure):
    """Check every field/period independently. Opposite errors must not cancel."""
    totals = defaultdict(list)
    for uid, area in groups.items():
        totals[area].append(rows[uid])
    if totals.keys() != controls.keys():
        raise ValueError(f"Missing {measure} control area")
    for area, observations in totals.items():
        result = _sum(observations)
        if result != controls[area]:
            raise ValueError(f"{measure} disagree for {area}: {result} versus {controls[area]}")


def _check_annual_roster(rows, year, parents, old, measure):
    """Reconcile each full historical roster before selecting IDs for the map."""
    cities = set(parents.values())
    metros = set(CMA_PREFIX.values())
    if not (cities | metros) <= rows.keys():
        raise ValueError(f"Missing CMHC annual controls for {year}")
    tracts = rows.keys() - cities - metros
    if not all(TRACT_ID.fullmatch(uid) for uid in tracts):
        raise ValueError(f"Unexpected {year} construction identifier")
    for cma, prefix in CMA_PREFIX.items():
        ids = {uid for uid in tracts if uid.startswith(prefix)}
        if year in LEGACY_START_YEARS:
            omitted = {prefix + code for code in OUTSIDE_CONSTRUCTION_ROSTER.get(cma, ())}
            if omitted & ids:
                raise ValueError(f"Unreviewed construction row for {year}")
            verify_old_ids(cma, ids | omitted)
        else:
            verify_construction_ids(cma, {uid[3:] for uid in ids})
    _verify_aggregates(rows, {m: rows[m] for m in metros},
                       {uid: uid[:3] for uid in tracts}, f"{year} metro {measure}")
    groups = parents
    if year in LEGACY_START_YEARS:
        groups = {uid: city for uid, city in old.items() if city in cities}
    _verify_aggregates(rows, {c: rows[c] for c in cities}, groups, f"{year} municipal {measure}")


def verify_starts(starts: Starts, parents, old, eligible) -> None:
    """Validate every published type, then compare the chosen rows to the app's headlines."""
    target = set()
    for year in ALL_YEARS:
        selected = eligible if year in LEGACY_START_YEARS else parents.keys()
        annual = {uid: counts for (uid, y), counts in starts.items() if y == year}
        if any(len(v) != 5 or any(type(q) is not int or q < 0 for q in v)
               or sum(v[:4]) != v[4] for v in annual.values()):
            raise ValueError(f"Invalid starts breakdown for {year}")
        _check_annual_roster(annual, year, parents, old, "starts")
        target.update((uid, year) for uid in selected)

    if {y for _, y in starts} != set(ALL_YEARS):
        raise ValueError("Incorrect CMHC starts years")
    checked = set()
    with (DATA / "cmhc_ct_metrics.csv").open(encoding="ascii", newline="") as stream:
        for row in csv.DictReader(stream, strict=True):
            key = row["geoid"], int(row["year"])
            if key in target:
                if (key in checked or row["housing_starts_total_source"] != "official"
                        or str(starts[key][4]) != row["housing_starts_total"]):
                    raise ValueError(f"Breakdown disagrees with the published headline for {key}")
                checked.add(key)
    if checked != target:
        raise ValueError("Missing headline starts for reviewed tracts")


def _december(stock: Stock, uid: str, year: int) -> tuple[int, ...]:
    index = MONTHS.index((year, 12))
    return tuple(stock[uid, table][index] for table in TABLES)


def stock_differences(stock: Stock, layers, parents):
    """Compare every period to its separately published area total, retaining the sign."""
    if stock.keys() != {(uid, t) for uid in layers for t in TABLES}:
        raise ValueError("Incomplete CMHC inventory roster")
    if any(len(counts) != len(MONTHS) or any(type(v) is not int or v < 0 for v in counts)
           for counts in stock.values()):
        raise ValueError("Incomplete or invalid CMHC monthly counts")
    members = defaultdict(list)
    for uid, (level, _) in layers.items():
        if level == "CT":
            members["CMA", uid[:3]].append(uid)
    for uid, city in parents.items():
        members["CSD", city].append(uid)
    if set(members) != {(level, uid) for uid, (level, _) in layers.items() if level != "CT"}:
        raise ValueError("Inconsistent CMHC monthly control roster")
    differences = set()
    for (level, uid), tracts in members.items():
        for table, name in zip(TABLES, INVENTORY_FIELDS, strict=True):
            totals = _sum(stock[tract, table] for tract in tracts)
            for (year, month), total, control in zip(MONTHS, totals, stock[uid, table], strict=True):
                if total != control:
                    differences.add((level, uid, year, month, name, total, control, total - control))
    return differences


def verify_stock(stock: Stock, layers, parents, *, cache: Path | None = None) -> None:
    """A new, revised or resolved discrepancy must be reviewed even if its delta is unchanged."""
    observed = stock_differences(stock, layers, parents)
    if cache is not None:
        _snapshot(cache, DISCREPANCY_PATH, DISCREPANCY_HEADER, sorted(observed))
    audited = monthly_inventory_discrepancies()
    if observed != audited:
        raise ValueError(
            f"Monthly CMHC inventory controls changed. Review {sorted(observed ^ audited)[:3]}"
        )


def verify_intended_market(text: str, by_type: str) -> None:
    """Corroborate all 96 reviewed area totals from a second breakdown (HMIP 1.9.3)."""
    lines, reference = text.splitlines(), by_type.splitlines()
    end = 3 + len(ALL_YEARS) * 12
    if (len(lines) < end + 2 or len(lines) != len(reference)
            or not lines[0].strip().endswith("Historical Under Construction Inventory by Intended Market")
            or lines[1] != reference[1].removesuffix(" Intended Markets - All") + " Dwelling Types - All"
            or lines[2] != ",Unknown,Homeowner,Rental,Condo,Co-Op,All,"
            or lines[-1] != "Source,CMHC Starts and Completions Survey"):
        raise ValueError("Unexpected CMHC inventory by intended market")
    # The matching dwelling-type series has already passed complete date,
    # scope, row count and source validation above. Compare the exact labels.
    markets = csv.reader(lines[3:end], strict=True)
    dwellings = csv.reader(reference[3:end], strict=True)
    for row, expected in zip(markets, dwellings, strict=True):
        if len(row) != 8 or row[7] or row[0] != expected[0]:
            raise ValueError("Misaligned CMHC intended market control")
        counts = tuple(map(_to_int, row[1:7]))
        if (None in counts or min(counts) < 0 or sum(counts[:-1]) != counts[-1]
                or counts[-1] != _to_int(expected[5])):
            raise ValueError(f"CMHC intended market control disagrees in {row[0]}")


def _market_samples(stock: Stock, parents) -> set[str]:
    """Select one prominent tract in each affected area for a second-source layout check."""
    cities = {
        row[1] for row in monthly_inventory_discrepancies()
        if row[0] == "CSD" and row[4] == "units_under_construction"
    }
    # The cumulative count is only a sample-selection weight, never a value to display.
    return {
        min((uid for uid, parent in parents.items() if parent == city),
            key=lambda uid: (-sum(stock[uid, TABLE_SCSS_UNDER_CONSTRUCTION]), uid))
        for city in cities
    }


def _early_decembers(text: str, table: str, level: str) -> dict[int, tuple[int, ...]]:
    """Annual tract exports still exist in 2018–22. Check against monthly CSD/CMA records."""
    parse_inventory(text, table, level=level)
    years = tuple(sorted(LEGACY_START_YEARS))
    rows = parse_scss_historical_csv(text, check_totals_for=years)
    return {r.year: (*r.dwelling_counts, r.total) for r in rows if r.year in years and r.month == 12}


def _collect_early_stock(cache, layers, parents, old, offline):
    series = {}
    for table, (code, measure) in EARLY_TABLES.items():
        controls = {}
        for uid, (level, layer) in layers.items():
            if level != "CT":
                # The same raw histories were already cached for 2023–25.
                text = (cache / f"{table}_{layer}.csv").read_text(encoding="cp1252")
                controls[uid] = _early_decembers(text, table, level)
        for year in sorted(LEGACY_START_YEARS):
            records = {uid: values[year] for uid, values in controls.items()}
            for cma, prefix in CMA_PREFIX.items():
                rows = _get(
                    cache / f"{code}-{cma}-{year}.csv", offline,
                    lambda: _fetch(code, cma, year),
                    lambda text: parse_annual(text, year, "Census Tract", measure),
                )
                records.update({prefix + short: values for short, values in rows.items()})
            _check_annual_roster(records, year, parents, old, measure)
            for uid, values in records.items():
                series.setdefault((uid, year), {})[table] = values[-1]
    return {key: tuple(row[table] for table in TABLES) for key, row in series.items()}


def _verify_seed(starts: Starts, inventory, cities: set[str]) -> None:
    checked = set()
    for row in json.loads(SEED_PATH.read_bytes())["metrics"]:
        uid, year = row["geoid"], row["year"]
        if uid not in cities or year not in ALL_YEARS:
            continue
        key = uid, year
        if key in checked or tuple(row[k] for k in START_FIELDS) != starts[key]:
            raise ValueError(f"CMHC municipal starts differ from the seed for {key}")
        if tuple(row[k] for k in INVENTORY_FIELDS) != inventory[key]:
            raise ValueError(f"CMHC municipal December counts differ from the seed for {key}")
        checked.add(key)
    if len(checked) != len(cities) * len(ALL_YEARS):
        raise ValueError("Incomplete municipal seed controls")


def fetch_monthly(level: str, layer: str, table: str) -> str:
    return fetch_export_csv({
        "TableId": table, "GeographyId": layer, "GeographyTypeId": LAYER_TYPES[level],
        "DisplayAs": "Table", "Ytd": "False", "Survey": "Scss",
        "ForTimePeriod.Year": "2018", "ForTimePeriod.Month": "1", "ExportType": "csv",
    })


def _live_controls(starts, stock, inventory):
    check_cma_directory()
    check_csd_directory()
    # Spot-check the CSD histories affected by a disclosed difference as well.
    for uid, name in sorted({(r[1], r[4]) for r in monthly_inventory_discrepancies() if r[0] == "CSD"}):
        table = TABLES[INVENTORY_FIELDS.index(name)]
        text = fetch_monthly("CSD", uid, table)
        if parse_inventory(text, table, level="CSD") != stock[uid, table]:
            raise ValueError(f"CMHC revised {table} municipal inventory for {uid}. Run a full review.")
        time.sleep(0.5)
        if table == TABLE_SCSS_UNDER_CONSTRUCTION:
            verify_intended_market(fetch_monthly("CSD", uid, MARKET_CONTROL), text)
            time.sleep(0.5)
    for cma, prefix in CMA_PREFIX.items():
        for i, table in enumerate(TABLES):
            text = fetch_monthly("CMA", cma, table)
            earlier = _early_decembers(text, table, "CMA")
            if (parse_inventory(text, table, level="CMA") != stock[prefix, table]
                    or any(row[-1] != inventory[prefix, year][i] for year, row in earlier.items())):
                raise ValueError(f"CMHC revised {table} metro inventory for {cma}. Run a full review.")
            time.sleep(0.5)
        for year in ALL_YEARS:
            control = parse_annual(_fetch("1.1.1.3", cma, year), year, "Provinces")
            if control["Ontario"] != starts[prefix, year]:
                raise ValueError(f"CMHC revised {year} metro starts for {cma}. Run a full review.")
            time.sleep(0.5)


def verify_release(*, check_live: bool = False) -> dict[str, int]:
    """Replay all in-scope and control observations before optionally checking for revisions."""
    parents = municipal_assignments()
    old, eligible = _historical_scope(parents)
    current, legacy = load_tract_construction(), load_legacy_starts()
    starts = {key: tuple(row[f] for f in START_FIELDS)
              for dataset in (current, legacy) for key, row in dataset.items()}
    inventory = {key: tuple(row[f] for f in INVENTORY_FIELDS)
                 for dataset in (current, legacy) for key, row in dataset.items()}
    for uid, year, *raw in audited_rows(CONTROLS, CONTROL_SHA256, CONTROL_HEADER):
        key = uid, int(year)
        if key in starts or any(not v.isdigit() for v in raw):
            raise ValueError(f"Invalid or duplicate starts control for {key}")
        starts[key] = tuple(map(int, raw[:5]))
        inventory[key] = tuple(map(int, raw[5:]))
    verify_starts(starts, parents, old, eligible)
    layers = _layers()
    stock = {}
    for level, uid, layer, table, *raw in audited_rows(INVENTORY, INVENTORY_SHA256, INVENTORY_HEADER):
        if (layers.get(uid) != (level, layer) or (uid, table) in stock or table not in TABLES
                or any(not v.isdigit() for v in raw)):
            raise ValueError(f"Invalid or duplicate inventory history for {uid}/{table}")
        stock[uid, table] = tuple(map(int, raw))
    verify_stock(stock, layers, parents)
    _verify_seed(starts, inventory, set(parents.values()))
    for year in LEGACY_START_YEARS:
        data = {uid: counts for (uid, y), counts in inventory.items() if y == year}
        _check_annual_roster(data, year, parents, old, "year-end inventory")
    for (uid, year), counts in inventory.items():
        if year in YEARS and counts != _december(stock, uid, year):
            raise ValueError(f"Incorrect annual inventory for {uid}/{year}")
    if check_live:
        _live_controls(starts, stock, inventory)
    return {
        "tract_years": len(current), "legacy_tract_years": len(legacy),
        "monthly_tract_counts": sum(level == "CT" for level, _ in layers.values()) * len(TABLES) * len(MONTHS),
        "monthly_discrepancies": len(monthly_inventory_discrepancies()),
        "monthly_controls": sum(level != "CT" for level, _ in layers.values()) * len(TABLES) * len(MONTHS),
        "legacy_inventory_counts": sum(len(uid) == 10 and y in LEGACY_START_YEARS for uid, y in starts) * 2,
        "legacy_inventory_controls": sum(len(uid) != 10 and y in LEGACY_START_YEARS for uid, y in starts) * 2,
        "annual_control_counts": sum(len(uid) != 10 for uid, _ in starts) * len(START_FIELDS),
    }


def _get(path, offline, fetch, parse):
    """Never cache a failed export. An offline replay requires every raw file."""
    if path.is_file() or offline:
        return parse(path.read_text(encoding="cp1252"))
    time.sleep(0.5)
    text = fetch()
    result = parse(text)
    staged = path.with_suffix(".csv.tmp")
    staged.write_bytes(text.encode("cp1252"))
    staged.replace(path)
    return result


def _collect_starts(cache: Path, cities: set[str], offline: bool) -> Starts:
    starts = {}
    for year in ALL_YEARS:
        for cma, prefix in CMA_PREFIX.items():
            for table, name in [("1.1.1.11", "Census Tract"), ("1.1.1.3", "Provinces")]:
                observations = _get(
                    cache / f"{table}-{cma}-{year}.csv", offline,
                    lambda: _fetch(table, cma, year), lambda text: parse_annual(text, year, name),
                )
                for uid, counts in observations.items():
                    starts[prefix if uid == "Ontario" else prefix + uid, year] = counts
        for uid in sorted(cities):
            starts[uid, year] = _get(
                cache / f"1.1.1-{uid}-{year}.csv", offline,
                lambda: fetch_scss_csv(uid, TABLE_SCSS_STARTS, year),
                lambda text: parse_city(text, year),
            )
    return starts


def _confirm_directories(cache, layers, offline):
    for cma, prefix in CMA_PREFIX.items():
        path = cache / f"{cma}.json"
        raw = path.read_bytes() if path.is_file() or offline else _fetch_directory(cma)
        directory = tract_directory(cma, json.loads(raw))
        reviewed = {prefix + code: ("CT", layer) for code, layer in directory.items()
                    if code not in OUTSIDE_CONSTRUCTION_ROSTER.get(cma, ())}
        if reviewed != {k: v for k, v in layers.items() if v[0] == "CT" and k.startswith(prefix)}:
            raise ValueError(f"CMHC {cma} construction layers changed, review the roster")
        if not path.is_file():
            path.write_bytes(raw)


def _snapshot(cache: Path, path: Path, header: tuple, rows) -> Path:
    result = cache / path.name
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    staged = result.with_suffix(".csv.tmp")
    staged.write_bytes(stream.getvalue().encode("ascii"))
    staged.replace(result)
    return result


def collect(cache: Path, *, offline: bool = False) -> list[Path]:
    """Write review candidates only after every roster, month and control reconciles."""
    cache = cache.resolve()
    if cache.is_relative_to(DATA.resolve()):
        raise ValueError("Use a cache separate from packaged data")
    cache.mkdir(parents=True, exist_ok=True)
    if not offline:
        check_cma_directory()
        check_csd_directory()
    parents = municipal_assignments()
    old, eligible = _historical_scope(parents)
    layers = _layers()
    _confirm_directories(cache, layers, offline)
    starts = _collect_starts(cache, set(parents.values()), offline)
    verify_starts(starts, parents, old, eligible)
    stock = {}
    for uid, (level, layer) in layers.items():
        for table in TABLES:
            stock[uid, table] = _get(
                cache / f"{table}_{layer}.csv", offline,
                lambda: fetch_monthly(level, layer, table),
                lambda text: parse_inventory(text, table, level=level),
            )
    verify_stock(stock, layers, parents, cache=cache)
    samples = _market_samples(stock, parents)
    for uid, (level, layer) in layers.items():
        if level != "CT" or uid in samples:
            by_type = (cache / f"{TABLE_SCSS_UNDER_CONSTRUCTION}_{layer}.csv").read_text(encoding="cp1252")
            _get(
                cache / f"{MARKET_CONTROL}_{layer}.csv", offline,
                lambda: fetch_monthly(level, layer, MARKET_CONTROL),
                lambda text: verify_intended_market(text, by_type),
            )
    inventory = _collect_early_stock(cache, layers, parents, old, offline)
    inventory.update({(uid, year): _december(stock, uid, year) for uid in layers for year in YEARS})
    _verify_seed(starts, inventory, set(parents.values()))
    current, legacy, controls = [], [], []
    for (uid, year), counts in sorted(starts.items()):
        row = uid, year, *counts, *inventory[uid, year]
        if year in YEARS and uid in parents:
            current.append(row)
        elif year in LEGACY_START_YEARS and uid in eligible:
            legacy.append(row)
        else:
            # Retain omitted tracts and independent CSD and CMA rows for offline checks.
            controls.append(row)
    histories = (
        (level, uid, layer, table, *stock[uid, table])
        for uid, (level, layer) in sorted(layers.items())
        for table in TABLES
    )
    return [
        _snapshot(cache, TRACT_CONSTRUCTION_PATH, CONTROL_HEADER, current),
        _snapshot(cache, LEGACY_STARTS_PATH, CONTROL_HEADER, legacy),
        _snapshot(cache, CONTROLS, CONTROL_HEADER, controls),
        _snapshot(cache, INVENTORY, INVENTORY_HEADER, histories),
        cache / DISCREPANCY_PATH.name,
    ]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, help="Collect and verify a separate candidate")
    parser.add_argument("--offline", action="store_true", help="Require all cached exports")
    parser.add_argument("--check-live", action="store_true", help="Recheck published metro controls")
    args = parser.parse_args()
    if (args.cache and args.check_live) or (not args.cache and args.offline):
        parser.error("Use --cache [--offline] to collect or --check-live to verify the release.")
    if args.cache:
        for candidate in collect(args.cache, offline=args.offline):
            print(candidate.name, hashlib.sha256(candidate.read_bytes()).hexdigest())
    else:
        print(verify_release(check_live=args.check_live))
