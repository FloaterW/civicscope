"""Bounded production smoke checks; reports warm-up separately from downtime."""
import argparse
import json
import math
import os
import re
import time
import urllib.request
from urllib.error import HTTPError
from urllib.parse import urlsplit

# Keep one incident per refresh job. A family can recover only once each
# independently reviewed series has current evidence in the deployed API.
SOURCE_GROUPS = {
    "census": ("census", "population"),
    "cmhc": ("cmhc", "rental_survey", "construction"),
    "transit": ("transit",),
}
SOURCES = tuple(SOURCE_GROUPS)
SERIES = tuple(name for members in SOURCE_GROUPS.values() for name in members)
EXPECTED_GEOGRAPHIES = 25 + 1338
SLOW_SECONDS = 5


def source_verified(entry):
    # A recent check of an incomplete snapshot cannot resolve the transit
    # incident. The service week is historical and need not include today.
    return entry.get("status") == "checked" and (
        entry.get("source") != "transit" or entry.get("coverage") == "complete"
    )


def source_checks(payload):
    """An absent or ambiguous source cannot clear its own alert."""
    rows = payload.get("sources")
    rows = rows if isinstance(rows, list) else []
    checks = []
    for name in SERIES:
        matches = [row for row in rows if isinstance(row, dict) and row.get("source") == name]
        record = matches[0] if len(matches) == 1 else {}
        status = record.get("check_status")
        coverage = record.get("coverage")
        checks.append({
            "source": name,
            "status": status if status in ("checked", "overdue") else "unknown",
            "coverage": coverage if coverage in ("complete", "partial", "unknown") else None,
        })
    return checks


def read(url):
    start = time.monotonic()
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "CivicScope-health-check"}), timeout=75) as response:
        body = response.read(2_000_001)
        if len(body) > 2_000_000:
            raise ValueError("Response exceeds monitor size limit")
        return body, time.monotonic() - start


def _pause_origin(error, attempt):
    # A single failed wake can recover on the normal retry. Once the gateway
    # confirms the failure, other paths on that service cannot reach the app.
    headers = {key.lower(): value for key, value in (error.headers or {}).items()}
    return (
        error.code == 429
        or bool(headers.get("retry-after"))
        or (attempt > 0 and error.code == 503 and headers.get("x-render-routing") == "hibernate-wake-error")
    )


def check(api, frontend):
    results = []
    paused = {}
    for label, url in [
        ("api_health", api + "/health"),
        ("frontend", frontend),
        ("data", api + "/api/summary?type=municipality"),
        ("freshness", api + "/api/data-status?detail=extended"),
        ("trreb_archive", frontend + "/api/trreb-archive/resale/3520005?year=2025"),
    ]:
        origin = urlsplit(url)[:2]
        if origin in paused:
            results.append({"check": label, "error": "Deferred", "attempts": 0, "deferred_by": paused[origin]})
            continue
        error = None
        http_status = None
        first_failure = None
        started = time.monotonic()
        for attempt in range(2):
            try:
                body, seconds = read(url)
                if label != "frontend":
                    payload = json.loads(body)
                    if not isinstance(payload, dict):
                        raise ValueError("Expected an API object")
                    if label == "api_health" and payload.get("status") != "ok":
                        raise ValueError("Database health is degraded")
                    if label == "data":
                        if type(payload.get("population")) is not int or payload["population"] <= 0:
                            raise ValueError("Summary has no population data")
                        # The default summary uses the latest complete year. A
                        # verified package alone cannot prove the DB was loaded.
                        for field in ("housing_starts_total", "housing_completions"):
                            if type(payload.get(field)) is not int or payload[field] < 0:
                                raise ValueError("Summary has invalid or missing construction totals")
                    if label == "freshness" and payload.get("geography_count") != EXPECTED_GEOGRAPHIES:
                        raise ValueError("Expected 25 municipalities and 1,338 tracts")
                    if label == "trreb_archive":
                        if (payload.get("geoid") != "3520005" or payload.get("period") != "2025"
                                or payload.get("preview_only") is not False
                                or any(not re.fullmatch("[0-9a-f]{64}", str(payload.get(key, "")))
                                       for key in ("source_sha256", "archive_sha256"))
                                or type(payload.get("median_price")) not in (int, float)
                                or not math.isfinite(payload["median_price"])
                                or payload["median_price"] <= 0
                                or type(payload.get("sales")) is not int or payload["sales"] < 0
                                or type(payload.get("property_days")) not in (int, float)
                                or not math.isfinite(payload["property_days"])
                                or payload["property_days"] < 0):
                            raise ValueError("Invalid public TRREB archive response")
                elif b"CivicScope" not in body:
                    raise ValueError("Frontend content is missing")
                elapsed = max(seconds, time.monotonic() - started)
                result = {"check": label, "seconds": round(seconds, 3), "retried": bool(attempt),
                          "slow": elapsed > SLOW_SECONDS, "total_seconds": round(elapsed, 3)}
                if first_failure:
                    result["first_failure"] = first_failure
                if label == "freshness":
                    result["source_checks"] = source_checks(payload)
                    result["freshness_warning"] = any(not source_verified(source) for source in result["source_checks"])
                results.append(result)
                error = None
                break
            except Exception as exc:
                error = type(exc).__name__
                http_status = exc.code if isinstance(exc, HTTPError) else None
                if isinstance(exc, HTTPError):
                    with exc:
                        if _pause_origin(exc, attempt):
                            paused[origin] = label
                if attempt == 0:
                    first_failure = {"type": error, "seconds": round(time.monotonic() - started, 3)}
                    if http_status is not None:
                        first_failure["http_status"] = http_status
                    if origin in paused:
                        break
                    time.sleep(5)
        if error:
            failure = {"check": label, "error": error, "attempts": attempt + 1, "total_seconds": round(time.monotonic() - started, 3)}
            failure["first_failure"] = first_failure
            if http_status is not None:
                failure["http_status"] = http_status
            results.append(failure)
    return results


def report(results):
    """Separate availability from each source's independently recoverable incident."""
    availability_failed = any("error" in result for result in results)
    freshness = next((result for result in results if result["check"] == "freshness"), {})
    # An unavailable endpoint cannot establish recovery. A reachable endpoint
    # missing a review, including an old deployment, cannot vouch for it either.
    available = bool(freshness) and "error" not in freshness
    evidence = freshness.get("source_checks", []) if available else []
    checks = {entry["source"]: source_verified(entry) for entry in evidence}
    source_results = dict.fromkeys(SOURCES, "unknown")
    freshness_result = "unknown"
    if available:
        for name, members in SOURCE_GROUPS.items():
            source_results[name] = "success" if all(checks.get(member) for member in members) else "failure"
        freshness_result = "failure" if "failure" in source_results.values() else "success"
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as stream:
            stream.write(f"freshness_result={freshness_result}\n")
            stream.write(f"source_results={json.dumps(source_results, separators=(',', ':'))}\n")
            stream.write(f"source_checks={json.dumps(evidence, separators=(',', ':'))}\n")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as stream:
            stream.write("## CivicScope production checks\n\n")
            for result in results:
                if "deferred_by" in result:
                    stream.write(f"- {result['check']} — NOT CHECKED after {result['deferred_by']}\n")
                    continue
                if "error" in result:
                    state = f"FAILED (HTTP {result['http_status']})" if "http_status" in result else "FAILED"
                elif result.get("retried"):
                    state = "RECOVERED after retry"
                else:
                    state = "SLOW" if result.get("slow") else "OK"
                stream.write(f"- {result['check']} — {state} in {result.get('total_seconds', 0)} seconds total\n")
            stream.write(f"\nSource verification: {freshness_result}.\n")
            for name, state in source_results.items():
                stream.write(f"- {name}: {state}\n")
                for row in evidence:
                    if row["source"] in SOURCE_GROUPS[name]:
                        coverage = f" ({row.get('coverage') or 'unknown'} coverage)" if name == "transit" else ""
                        stream.write(f"  - {row['source']}: {row['status']}{coverage}\n")
    return int(availability_failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="https://civicscope.onrender.com")
    parser.add_argument("--frontend", default="https://civicscope-gold.vercel.app")
    args = parser.parse_args()
    results = check(args.api.rstrip("/"), args.frontend.rstrip("/"))
    print(json.dumps(results, indent=2))
    raise SystemExit(report(results))
