"""Acquire CMHC census-tract Starts & Completions (SCSS) data from HMIP.

Replaces the renter-share allocation estimate with CMHC's published census-tract
values for the metrics/years where they exist. Each (CMA, metric, year) slice is
validated: the sum of the census-tract "All" column must equal CMHC's published
CMA total, otherwise the slice is rejected. Parser tests use a committed fixture
of real CMHC rows (tests/fixtures/cmhc_ct_starts_sample.csv).

HMIP request: POST .../TableMapChart/ExportTable, form-encoded with TableId,
GeographyId (CMA METCODE), GeographyTypeId=3, ForTimePeriod.Year, Frequency=Annual,
exportType=csv. Returns a latin1 multi-section CSV. CT tables use the ".11"
breakdown suffix; CMHC returns short CT ids (e.g. "0001.00") that map to our CTUID
by prepending the CMA prefix.

For 2023–25 completions the annual table is archived. Use separately reviewed
monthly histories from 1.2.2, reconciled for every month across the full CMA.

Usage:
  python etl/load_cmhc_tracts.py --self-test          # offline parser test
  python etl/load_cmhc_tracts.py --generate-csv [--years 2018 ... ]  # live pull
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from etl.cmhc_geography import CMA_PREFIX, check_cma_directory, verify_construction_ids
from etl.verify_cmhc_completions import YEARS as MONTHLY_COMPLETION_YEARS, reviewed_annual_counts

HMIP_EXPORT = "https://www03.cmhc-schl.gc.ca/hmip-pimh/en/TableMapChart/ExportTable"
CANONICAL_OUTPUT = PROJECT_ROOT / "app/data/cmhc_ct_metrics.csv"
RELEASE_YEARS = tuple(range(2018, 2026))

# metric -> (census-tract table code, published-CMA-total table code for the
# validation gate). Both verified: CT sum equals the published total.
METRICS = {
    "housing_starts_total": ("1.1.1.11", "1.1.1.3"),
    "housing_completions": ("1.1.2.11", "1.1.2.3"),
}

_CT_SHORT = re.compile(r"^\d{4}\.\d{2}$")


def _to_int(cell: str) -> int | None:
    v = (cell or "").strip()
    if v.lower() in ("", "**", "x", "n/a", "-", "--", ".."):
        return None
    if not re.fullmatch(r"-?(?:\d+|\d{1,3}(?:,\d{3})+)", v):
        raise ValueError(f"Invalid CMHC construction count {v!r}")
    return int(v.replace(",", ""))


def parse_ct_table(text: str) -> dict[str, int]:
    """Parse a CMHC CT ExportTable CSV -> {short_ct_id: All_value}.

    Picks the "All" column from the dwelling-type header row. Suppressed/blank
    cells are skipped (absent), not coerced to zero.
    """
    reader = csv.reader(io.StringIO(text), strict=True)
    header: list[str] | None = None
    all_idx: int | None = None
    out: dict[str, int] = {}
    seen: set[str] = set()
    for row in reader:
        if not row:
            continue
        first = row[0].strip()
        if header is None and first == "" and "All" in [c.strip() for c in row]:
            header = [c.strip() for c in row]
            all_idx = header.index("All")
            continue
        if all_idx is not None and _CT_SHORT.match(first):
            if first in seen or len(row) <= all_idx:
                raise ValueError(f"Duplicate or truncated CMHC tract {first}")
            seen.add(first)
            val = _to_int(row[all_idx])
            if val is not None:
                if val < 0:
                    raise ValueError(f"Negative CMHC count for tract {first}")
                out[first] = val
    return out


def parse_published_total(text: str) -> int | None:
    """Sum the 'All' column of a published CMA/centres table (validation gate).

    The province/centres table lists named rows; the total is the blank-named
    summary row, or the sum of the named rows. We sum named rows and also accept
    the explicit summary row when present.
    """
    reader = csv.reader(io.StringIO(text), strict=True)
    header: list[str] | None = None
    all_idx: int | None = None
    named_sum = 0
    named_rows = 0
    summary: int | None = None
    for row in reader:
        if not row:
            continue
        first = row[0].strip()
        if header is None and first == "" and "All" in [c.strip() for c in row]:
            header = [c.strip() for c in row]
            all_idx = header.index("All")
            continue
        if all_idx is None or len(row) <= all_idx:
            continue
        val = _to_int(row[all_idx])
        if val is None:
            continue
        if first == "":  # the blank-named summary/total row
            if summary is not None:
                raise ValueError("Duplicate CMHC provincial summary")
            summary = val
        elif first not in ("Source", "Notes"):
            named_sum += val
            named_rows += 1
    if summary is not None:
        if named_rows and summary != named_sum:
            raise ValueError("CMHC named rows disagree with the published total")
        return summary
    # ``named_rows`` distinguishes a genuine zero total from "no parseable rows":
    # only return a number when we actually saw at least one named data row, so
    # the caller can treat None as "could not validate" rather than "zero".
    return named_sum if (all_idx is not None and named_rows) else None


def _fetch(table_id: str, cma_id: str, year: int) -> str:
    body = urlencode(
        {
            "TableId": table_id,
            "GeographyId": cma_id,
            "GeographyTypeId": "3",
            "ForTimePeriod.Year": str(year),
            "Frequency": "Annual",
            "exportType": "csv",
        }
    ).encode()
    req = Request(HMIP_EXPORT, data=body, headers={"User-Agent": "civicscope-etl/1.0"})
    for attempt in range(3):
        try:
            with urlopen(req, timeout=90) as resp:
                return resp.read().decode("latin1")
        except (URLError, TimeoutError, ConnectionError) as exc:
            if isinstance(exc, HTTPError) and exc.code not in (429, 500, 502, 503, 504):
                raise
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
    raise AssertionError("unreachable")


def _validate_annual_export(data: str, measure: str, breakdown: str, year: int, context: str) -> int:
    """Cross-check the table, period, dwelling columns, and named Ontario control."""
    lines = data.splitlines()
    vintage = 2016 if year < 2021 else 2021
    if (len(lines) < 5 or f"{measure} by Dwelling Type by {breakdown}" not in lines[0]
            or lines[1].strip() != f"{year} Intended Markets - All"
            or lines[2] != ",Single,Semi-Detached,Row,Apartment,All,"
            or f'"CMA, CA and CSD definitions are based on {vintage} Census Geography Definitions"' not in lines
            or lines.count("Source,CMHC Starts and Completions Survey") != 1):
        raise ValueError(f"Unexpected CMHC table, source or period ({context})")
    seen = set()
    summary = None
    for row in csv.reader(lines[3:], strict=True):
        if not row or row == ["Notes"]:
            break
        name = row[0].strip()
        if name in seen or len(row) != 7 or row[-1]:
            raise ValueError(f"Duplicate or truncated CMHC construction row ({context})")
        if name and breakdown == "Census Tract" and not _CT_SHORT.fullmatch(name):
            raise ValueError(f"Unexpected CMHC tract ID ({context})")
        if name and breakdown == "Provinces" and name != "Ontario":
            raise ValueError(f"Expected Ontario construction figures ({context})")
        seen.add(name)
        single, semi, terraced, apartments, count = (_to_int(field) for field in row[1:6])
        components = (single, semi, terraced, apartments)
        if None in components or any(value < 0 for value in components) or sum(components) != count:
            raise ValueError(f"CMHC dwelling counts disagree for {name or 'total'} ({context})")
        if not name:
            summary = count
    if summary is None or (breakdown == "Provinces" and "Ontario" not in seen):
        raise ValueError(f"Missing CMHC construction control ({context})")
    return summary


def fetch_validated_slice(metric: str, cma_id: str, year: int) -> dict[str, int] | None:
    """Fetch one (metric, CMA, year) census-tract slice, gated on validation.

    Returns {short_ct_id: value} (CMHC's own short ids, e.g. "0001.00") only if
    the CT sum equals the published CMA total. Returns None when the slice is
    empty and raises ValueError on an archived series, a validation mismatch or
    an unparseable published total (never silently writes bad data).
    """
    if cma_id not in CMA_PREFIX:
        raise ValueError(f"Unsupported CMHC area {cma_id}")
    ct_code, total_code = METRICS[metric]
    response = _fetch(ct_code, cma_id, year)
    context = f"metric={metric}, CMA={cma_id}, year={year}, table={ct_code}"
    if "this data series is now archived" in response.lower():
        raise ValueError(
            f"CMHC archived series ({context}). Existing packaged data must be retained; "
            "verify an official replacement before refreshing this slice."
        )
    if "<html" in response.lower() or "<!doctype html" in response.lower():
        raise ValueError(f"CMHC returned HTML instead of CSV ({context}).")
    ct_rows = parse_ct_table(response)
    if not ct_rows:
        print(f"CMHC empty or unparseable tract slice ({context})", file=sys.stderr)
        return None  # Empty is not proof that a series has never been published.
    ct_sum = sum(ct_rows.values())
    total_response = _fetch(total_code, cma_id, year)
    measure = "Starts" if metric == "housing_starts_total" else "Completions"
    tract_summary = _validate_annual_export(response, measure, "Census Tract", year, context)
    _validate_annual_export(total_response, measure, "Provinces", year, context)
    published = parse_published_total(total_response)
    if published is None:
        # CT rows exist but the published total could not be parsed (e.g. an
        # HTML/stub gateway response). Refuse to write data we cannot validate.
        raise ValueError(
            f"VALIDATION ABORTED {metric} CMA {cma_id} {year}: CT table has "
            f"{len(ct_rows)} rows but the published CMA total could not be parsed."
        )
    if ct_sum != published or tract_summary != published:
        raise ValueError(
            f"VALIDATION FAILED {metric} CMA {cma_id} {year}: "
            f"CT sum {ct_sum}, summary {tract_summary}, published total {published}"
        )
    return ct_rows


def _parent_short(short_id: str) -> str:
    """CMHC's pre-split parent tract for a 2021 short id: 0003.01 -> 0003.00.

    StatCan preserves the integer part when a tract splits, so the 2016 parent
    of every 2021 child shares its integer tract number with a ``.00`` suffix.
    """
    return short_id.split(".")[0] + ".00"


def resolve_cma_slice(
    cmhc_short: dict[str, int],
    our_ctuids: list[str],
    prefix: str,
    renter: dict[str, int],
) -> dict[str, tuple[int, str]]:
    """Resolve our 2021 tracts in one CMA against CMHC's published tract values.

    Returns {our_ctuid: (value, source)} for every tract that resolves to real
    or parent-derived CMHC data. ``source`` is:
      * "official"        - exact same-CMA CMHC value, OR a CMHC *parent* tract
                            that recorded 0 (so every 2021 child is a real 0).
      * "estimated_parent"- the CMHC parent tract recorded a non-zero total that
                            we allocate among its 2021 children by renter share
                            (a better estimate than the municipal allocation, but
                            still an estimate — labelled distinctly, not official).
    Tracts that resolve to neither are omitted (the API keeps the municipal
    allocation estimate for them).
    """
    resolved: dict[str, tuple[int, str]] = {}
    by_parent: dict[str, list[str]] = {}
    for full in sorted(our_ctuids):
        if not full.startswith(prefix):
            raise ValueError(f"Tract {full} does not belong to CMA {prefix}")
        short = full[len(prefix):]
        if short in cmhc_short:
            resolved[full] = (cmhc_short[short], "official")  # exact 2021 match
        else:
            parent = _parent_short(short)
            if parent in cmhc_short:
                by_parent.setdefault(parent, []).append(full)

    for parent, siblings in by_parent.items():
        parent_value = cmhc_short[parent]
        if parent_value == 0:
            # CMHC measured zero starts/completions in the whole parent tract, so
            # every 2021 child genuinely had zero. Real, official, no allocation.
            for s in siblings:
                resolved[s] = (0, "official")
            continue
        # Allocate the real parent total among siblings by renter share, using
        # largest-remainder so the children sum back to the parent total exactly.
        weights = {s: max(renter.get(s, 0) or 0, 0) for s in siblings}
        total_w = sum(weights.values())
        if total_w <= 0:
            base, rem = divmod(parent_value, len(siblings))
            for i, s in enumerate(sorted(siblings)):
                resolved[s] = (base + (1 if i < rem else 0), "estimated_parent")
            continue
        raw = {s: parent_value * weights[s] / total_w for s in siblings}
        alloc = {s: int(raw[s]) for s in siblings}
        remainder = parent_value - sum(alloc.values())
        for s in sorted(siblings, key=lambda s: raw[s] - alloc[s], reverse=True)[:remainder]:
            alloc[s] += 1
        for s in siblings:
            resolved[s] = (alloc[s], "estimated_parent")
    return resolved


def _load_seed_tracts() -> tuple[set[str], dict[str, int]]:
    """Return (our census-tract geoids, {geoid: renter_households}) from the seed."""
    seed = json.loads((PROJECT_ROOT / "app" / "data" / "demo_seed.json").read_text(encoding="utf-8"))
    geoids: set[str] = set()
    renter: dict[str, int] = {}
    for g in seed["geographies"]:
        if g.get("type") != "census_tract":
            continue
        geoids.add(g["geoid"])
        metrics = g.get("metrics") or []
        if metrics:
            latest = sorted(metrics, key=lambda r: r.get("year", 0))[-1]
            if latest.get("renter_households") is not None:
                renter[g["geoid"]] = int(latest["renter_households"])
    return geoids, renter


# CSV/DB source values, most-to-least authoritative:
#   official          - real CMHC census-tract value (or a parent that recorded 0)
#   estimated_parent  - allocated from a real CMHC parent tract (split estimate)
# (A tract absent from this file keeps the API's municipal allocation, "estimated".)
SOURCE_COLUMNS = {m: f"{m}_source" for m in METRICS}
ANNUAL_COLUMNS = ["geoid", "year", *(field for metric in METRICS for field in (metric, SOURCE_COLUMNS[metric]))]
MIN_TRACT_COVERAGE_PCT = 90.0


def reconcile_municipal_counts(path: Path, geographies: list[dict], metrics: list[dict]) -> None:
    """Check direct totals and require a non-negative residual on earlier boundaries."""
    cities = {g["name"]: g["geoid"] for g in geographies if g["type"] == "municipality"}
    parents = {g["geoid"]: cities[g["county"]] for g in geographies if g["type"] == "census_tract"}
    expected = {(geoid, year) for geoid in parents for year in MONTHLY_COMPLETION_YEARS}
    seen = set()
    totals = Counter()
    matched = Counter()
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if reader.fieldnames != ANNUAL_COLUMNS:
            raise ValueError("Unexpected CMHC annual construction header")
        for row in reader:
            if None in row or None in row.values():
                raise ValueError("Unexpected CMHC annual construction row shape")
            geoid, year = row["geoid"], int(row["year"])
            key = geoid, year
            if key in seen or geoid not in parents or year not in RELEASE_YEARS:
                raise ValueError(f"Unexpected or duplicate CMHC construction row for {key}")
            seen.add(key)
            matched[parents[geoid], year] += 1
            for metric, column in SOURCE_COLUMNS.items():
                source, value = row[column], row[metric]
                if not value.isdecimal() or source not in {"official", "estimated_parent"}:
                    raise ValueError(f"Invalid CMHC tract {metric} or source for {key}")
                if key in expected and source != "official":
                    raise ValueError(f"Missing direct CMHC tract {metric} for {key}")
                totals[parents[geoid], year, metric] += int(value)
    if not expected or expected - seen:
        raise ValueError("Incomplete CMHC construction coverage under 2021 boundaries")

    # Brock and Scugog are outside the three metropolitan tract rosters.
    covered = Counter(parents.values())
    years = {year for _, year in seen}
    controls = {}
    for row in metrics:
        if row["geoid"] not in covered or row["year"] not in years:
            continue
        for metric in METRICS:
            key = row["geoid"], row["year"], metric
            if key in controls or type(row.get(metric)) is not int:
                raise ValueError(f"Missing or duplicate CMHC municipal construction control for {key}")
            controls[key] = row[metric]
    if len(controls) != len(covered) * len(years) * len(METRICS):
        raise ValueError("Missing CMHC municipal construction control")
    failed = []
    for key, published in controls.items():
        city, year, _ = key
        residual = published - totals[key]
        if residual < 0 or (residual > 0 and matched[city, year] == covered[city]):
            failed.append(key)
    if failed:
        raise ValueError(f"Tract construction totals do not reconcile with municipalities {failed[:5]}")


def validate_generation_coverage(
    all_tracts: set[str],
    covered_tracts: set[str],
    skipped_slices: list[tuple[str, str, int]],
    expected_slice_count: int,
    *,
    allow_partial: bool = False,
) -> dict[str, Any]:
    coverage_pct = 100 * len(covered_tracts) / len(all_tracts) if all_tracts else 0.0
    problems = []
    if skipped_slices:
        details = ", ".join(f"{metric}/CMA {cma}/{year}" for metric, cma, year in skipped_slices)
        problems.append(f"{len(skipped_slices)}/{expected_slice_count} missing metric slices: {details}")
    if coverage_pct < MIN_TRACT_COVERAGE_PCT:
        problems.append(
            f"tract coverage {coverage_pct:.1f}% is below {MIN_TRACT_COVERAGE_PCT:.1f}%"
        )
    if problems and not allow_partial:
        raise ValueError(
            "CMHC tract refresh failed coverage validation: " + "; ".join(problems)
            + ". Re-run with --allow-partial only for diagnostic output."
        )
    return {
        "coverage_pct": round(coverage_pct, 1),
        "expected_slices": expected_slice_count,
        "skipped_empty_slices": len(skipped_slices),
        "missing_slices": [{"metric": m, "cma": c, "year": y} for m, c, y in skipped_slices],
        "partial": bool(problems),
    }


def generate_csv(
    years: list[int], output: Path, *, allow_partial: bool = False,
    metric_years: dict[str, list[int]] | None = None,
) -> dict[str, Any]:
    requested_years = metric_years if metric_years is not None else {m: years for m in METRICS}
    if set(requested_years) != set(METRICS) or any(not values for values in requested_years.values()):
        raise ValueError("Every CMHC metric requires explicit nonempty supported years")
    if output.resolve() == CANONICAL_OUTPUT.resolve() and (
        allow_partial or any(set(coverage) != set(RELEASE_YEARS) for coverage in requested_years.values())
    ):
        raise ValueError("Partial years cannot replace the packaged CMHC tract data. Set a different --output.")
    our, renter = _load_seed_tracts()
    our_by_prefix: dict[str, list[str]] = {}
    for geoid in our:
        our_by_prefix.setdefault(geoid[:3], []).append(geoid)

    # rows[(geoid, year)][metric] = (value, source)
    rows: dict[tuple[str, int], dict[str, tuple[int, str]]] = {}
    validated, skipped_empty = [], []
    counts = {"official": 0, "estimated_parent": 0}
    monthly = None
    for metric in METRICS:
        for cma_id, prefix in CMA_PREFIX.items():
            our_in_cma = our_by_prefix.get(prefix, [])
            for year in sorted(set(requested_years[metric])):
                if metric == "housing_completions" and year in MONTHLY_COMPLETION_YEARS:
                    if monthly is None:
                        monthly = reviewed_annual_counts()
                    sl = monthly[cma_id][year]
                else:
                    sl = fetch_validated_slice(metric, cma_id, year)
                if sl is None:
                    skipped_empty.append((metric, cma_id, year))
                    continue
                validated.append((metric, cma_id, year))
                resolved = resolve_cma_slice(sl, our_in_cma, prefix, renter)
                # Coverage across all years can hide an entire wrong CMA or
                # year. Guard the observed minimum direct-match coverage in
                # 2018-22. Both 2023–25 series must match every 2021 ID directly.
                exact = {prefix + short for short in sl}
                min_coverage = {"535": 0.90, "532": 0.83, "537": 0.85}[prefix]
                if not allow_partial and (
                    not our_in_cma
                    or len(exact.intersection(our_in_cma)) < min_coverage * len(our_in_cma)
                    or (year >= 2023 and not exact.issuperset(our_in_cma))
                ):
                    raise ValueError(f"Insufficient CMHC tract matches for {metric}/CMA {cma_id}/{year}")
                if year in MONTHLY_COMPLETION_YEARS:
                    verify_construction_ids(cma_id, sl)
                for geoid, (val, source) in resolved.items():
                    rows.setdefault((geoid, year), {})[metric] = (val, source)
                    counts[source] += 1

    covered = {g for (g, _y) in rows}
    expected_slice_count = len(CMA_PREFIX) * sum(len(set(values)) for values in requested_years.values())
    coverage = validate_generation_coverage(
        our,
        covered,
        skipped_empty,
        expected_slice_count,
        allow_partial=allow_partial,
    )

    temporary_output = output.with_suffix(f"{output.suffix}.tmp")
    with temporary_output.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(ANNUAL_COLUMNS)
        for (geoid, year), metrics in sorted(rows.items()):
            cells: list[Any] = [geoid, year]
            for m in METRICS:
                val, source = metrics.get(m, (None, None))
                cells += ["" if val is None else val, source or ""]
            w.writerow(cells)
    if output.resolve() == CANONICAL_OUTPUT.resolve():
        data = CANONICAL_OUTPUT.parent
        reconcile_municipal_counts(
            temporary_output,
            json.loads((data / "demo_seed.json").read_bytes())["geographies"],
            json.loads((data / "cmhc_seed.json").read_bytes())["metrics"],
        )
    temporary_output.replace(output)

    return {
        "output": str(output),
        "data_rows": len(rows),
        "tracts_covered": len(covered),
        "coverage_pct": coverage["coverage_pct"],
        "expected_slices": coverage["expected_slices"],
        "validated_slices": len(validated),
        "skipped_empty_slices": len(skipped_empty),
        "partial": coverage["partial"],
        "metric_value_counts": counts,
        "years": years,
        "metric_years": requested_years,
    }


def _self_test() -> None:
    fixture = PROJECT_ROOT / "tests" / "fixtures" / "cmhc_ct_starts_sample.csv"
    text = fixture.read_text(encoding="latin1")
    parsed = parse_ct_table(text)
    # The fixture is REAL CMHC data: 0017.01 = 2,304 (comma-formatted), 0005.00 = 410.
    assert parsed["0017.01"] == 2304, parsed.get("0017.01")
    assert parsed["0005.00"] == 410, parsed.get("0005.00")
    assert parsed["0001.00"] == 0  # zero is a real value, kept
    print("self-test OK:", {k: parsed[k] for k in ("0001.00", "0005.00", "0017.01")})


def main() -> None:
    p = argparse.ArgumentParser(description="Load real CMHC census-tract SCSS data.")
    p.add_argument("--self-test", action="store_true", help="Offline parser test against the real fixture.")
    p.add_argument("--generate-csv", action="store_true")
    p.add_argument("--years", type=int, nargs="+")
    p.add_argument("--starts-years", type=int, nargs="+")
    p.add_argument("--completions-years", type=int, nargs="+")
    p.add_argument("--output", type=Path, default=CANONICAL_OUTPUT)
    p.add_argument(
        "--allow-partial",
        action="store_true",
        help="Allow diagnostic CSV output that fails coverage validation.",
    )
    args = p.parse_args()

    if args.self_test:
        _self_test()
        return
    if args.generate_csv:
        if args.allow_partial and args.output.resolve() == CANONICAL_OUTPUT.resolve():
            p.error(
                "--allow-partial requires an explicit noncanonical --output path; "
                "partial diagnostics cannot replace the packaged CSV."
            )
        print("Fetching + validating real CMHC census-tract SCSS data from HMIP...", file=sys.stderr)
        if bool(args.starts_years) != bool(args.completions_years):
            p.error("Provide both --starts-years and --completions-years, or neither")
        metric_years = {
            "housing_starts_total": args.starts_years,
            "housing_completions": args.completions_years,
        } if args.starts_years else None
        if args.years is None and metric_years is None:
            metric_years = {metric: list(RELEASE_YEARS) for metric in METRICS}
        years = args.years or sorted(set().union(*metric_years.values()))
        check_cma_directory()
        report = generate_csv(years, args.output, allow_partial=args.allow_partial, metric_years=metric_years)
        print(json.dumps(report, indent=2))
        return
    p.error("--self-test or --generate-csv required")


if __name__ == "__main__":
    main()
