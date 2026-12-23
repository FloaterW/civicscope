"""Record a reviewed, unchanged candidate without replacing published data.

The output is a review artifact, not an automatic production promotion.
"""
import argparse
import csv
import json
from datetime import datetime, UTC
from pathlib import Path

from etl.refresh_candidate import SUPPLEMENT_CHECKS, digest
from app.services.refresh_provenance import ARTIFACTS, SUPPLEMENTAL, packaged_digest

CHECKABLE = ARTIFACTS | SUPPLEMENTAL
SCOPES = {name: scope for group in SUPPLEMENT_CHECKS.values() for name, (_, scope) in group.items()}


def equivalent(name, published, candidate):
    if published.read_bytes() == candidate.read_bytes():
        return True
    if name == "cmhc_seed.json":
        left, right = [json.loads(p.read_text(encoding="utf-8")) for p in (published, candidate)]
        # Fetch times differ on every run. Coverage and all other fields must agree.
        for value in (left, right):
            value["metadata"].pop("fetched_at", None)
            value["metrics"] = sorted(value["metrics"], key=lambda row: (row["geoid"], row["year"]))
        return left == right
    if name.endswith(".csv"):
        def rows(path):
            with path.open(encoding="utf-8", newline="") as handle:
                reader = csv.DictReader(handle)
                return reader.fieldnames, sorted(json.dumps(row, sort_keys=True) for row in reader)
        return rows(published) == rows(candidate)
    return False


def record_check(source, published, candidate):
    evidence = json.loads((candidate / "refresh_manifest.json").read_text(encoding="utf-8"))["sources"][source]
    timestamp = datetime.fromisoformat(evidence["last_checked_at"].replace("Z", "+00:00"))
    if timestamp.tzinfo is None or timestamp > datetime.now(UTC):
        raise ValueError("Candidate needs a valid, non-future source check timestamp")
    existing = published / "refresh_manifest.json"
    manifest = json.loads(existing.read_text(encoding="utf-8")) if existing.exists() else {"schema_version": 1, "sources": {}}
    previous = manifest["sources"].get(source, {})
    if previous.get("last_checked_at"):
        prior = datetime.fromisoformat(previous["last_checked_at"].replace("Z", "+00:00"))
        if prior.tzinfo is None or timestamp < prior:
            raise ValueError("Source check cannot replace newer or undated evidence")
    artifacts = {}
    for name in CHECKABLE[source]:
        actual = digest(candidate / name)
        if evidence["artifacts"][name]["sha256"] != actual:
            raise ValueError(f"Candidate hash mismatch: {name}")
        pair = {"sha256": packaged_digest(published / name), "candidate_sha256": actual}
        # The original Census bulk seed and SDMX candidate have different
        # provenance. Reuse a reviewed equivalence only for that exact pair,
        # never by ignoring provenance fields or trusting the incoming manifest.
        repeated = name == "demo_seed.json" and previous.get("artifacts", {}).get(name) == pair
        if not repeated and not equivalent(name, published / name, candidate / name):
            raise ValueError(f"Candidate changes published data: {name}; review and promote data separately")
        artifacts[name] = pair
    entry = {"last_checked_at": evidence["last_checked_at"], "artifacts": artifacts}
    # A source is promoted only by an explicit request for that series. The
    # other checks in the same bundle do not change its verification date.
    if source in SCOPES:
        if evidence.get("check_scope") != SCOPES[source]:
            raise ValueError("Missing or incorrect supplemental verification scope")
        entry["check_scope"] = SCOPES[source]
    if "correction_snapshot" in previous:
        if any(previous["artifacts"][name]["sha256"] != pair["sha256"] for name, pair in artifacts.items()):
            raise ValueError("Published artifacts changed since the correction snapshot")
        entry["correction_snapshot"] = previous["correction_snapshot"]
    manifest["sources"][source] = entry
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=CHECKABLE, required=True)
    parser.add_argument("--published", type=Path, default=Path("app/data"))
    parser.add_argument("--candidate", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(record_check(args.source, args.published, args.candidate), indent=2))
