import json
from datetime import UTC, datetime

import pytest

from app.services.refresh_provenance import ARTIFACTS, SUPPLEMENTAL, packaged_digest, verified_sources
from etl.record_source_check import record_check
from etl.refresh_candidate import digest


@pytest.fixture
def evidence(tmp_path):
    published, candidate = tmp_path / "published", tmp_path / "candidate"
    for folder in (published, candidate):
        folder.mkdir()
        (folder / "cmhc_seed.json").write_text(json.dumps({"metadata": {"source": "cmhc", "years": [2025]}, "metrics": [{"geoid": "city", "year": 2025, "rent": 1000}]}))
        (folder / "cmhc_ct_metrics.csv").write_text("geoid,year,value\ntract,2025,0\n")
        (folder / "cmhc_tract_zone_crosswalk.csv").write_text("geoid,zone_code,zone_name,match_type\ntract,01,South,direct\n")
        (folder / "cmhc_zone_rms.csv").write_text("zone_name,year,vacancy_rate,average_rent_total,rental_universe\nSouth,2025,1,1750,7\n")
        (folder / "cmhc_tract_rms.csv").write_text("geoid,year,rental_universe\ntract,2025,7\n")
    manifest = {"sources": {"cmhc": {
        "last_checked_at": datetime.now(UTC).isoformat(),
        "artifacts": {name: {"sha256": digest(candidate / name)} for name in ARTIFACTS["cmhc"]},
    }}}
    (candidate / "refresh_manifest.json").write_text(json.dumps(manifest))
    return published, candidate


def test_record_preserves_other_sources_and_does_not_write(evidence):
    published, candidate = evidence
    original = '{"sources":{"census":{"last_checked_at":null}}}'
    (published / "refresh_manifest.json").write_text(original)
    manifest = record_check("cmhc", published, candidate)
    assert "census" in manifest["sources"]
    assert (published / "refresh_manifest.json").read_text() == original
    (published / "refresh_manifest.json").write_text(json.dumps(manifest))
    assert set(verified_sources(published)) == {"cmhc"}


def test_repeated_census_pair_requires_both_reviewed_digests(tmp_path):
    published, candidate = tmp_path / "published", tmp_path / "candidate"
    for folder, source in [(published, "bulk"), (candidate, "sdmx")]:
        folder.mkdir()
        (folder / "demo_seed.json").write_text(json.dumps({
            "metadata": {"source": source}, "geographies": [{"geoid": "city", "population": 1}],
        }))
        (folder / "statcan_ct_metrics.csv").write_text("geoid,year,value\ntract,2021,2\n")
    names = ("demo_seed.json", "statcan_ct_metrics.csv")
    previous = {"last_checked_at": "2025-01-01T00:00:00Z", "artifacts": {
        name: {"sha256": packaged_digest(published / name), "candidate_sha256": digest(candidate / name)}
        for name in names
    }}
    path = published / "refresh_manifest.json"
    candidate_path = candidate / "refresh_manifest.json"
    recent = {"last_checked_at": datetime.now(UTC).isoformat(), "artifacts": {
        name: {"sha256": digest(candidate / name)} for name in names
    }}
    candidate_path.write_text(json.dumps({"sources": {"census": recent}}))
    with pytest.raises(ValueError, match="changes published data"):
        record_check("census", published, candidate)
    path.write_text(json.dumps({"sources": {"census": previous}}))
    updated = record_check("census", published, candidate)["sources"]["census"]
    assert updated["artifacts"] == previous["artifacts"]
    assert updated["last_checked_at"] == recent["last_checked_at"]
    for side in (published, candidate):
        seed = side / "demo_seed.json"
        original = seed.read_bytes()
        seed.write_bytes(original.replace(b'"population": 1', b'"population": 2'))
        recent["artifacts"]["demo_seed.json"]["sha256"] = digest(candidate / "demo_seed.json")
        candidate_path.write_text(json.dumps({"sources": {"census": recent}}))
        with pytest.raises(ValueError, match="changes published data"):
            record_check("census", published, candidate)
        seed.write_bytes(original)


def test_new_check_preserves_cmhc_correction_pointer_but_does_not_recycle_old_review(evidence):
    published, candidate = evidence
    old = record_check("cmhc", published, candidate)
    pointer = {"file": "correction.json", "sha256": "a" * 64}
    old["sources"]["cmhc"].update(correction_snapshot=pointer, review={"reviewed_at": "2025-01-01"})
    (published / "refresh_manifest.json").write_text(json.dumps(old))
    update = record_check("cmhc", published, candidate)["sources"]["cmhc"]
    assert update["correction_snapshot"] == pointer
    assert "review" not in update


def test_rejects_coverage_change_even_if_cmhc_values_match(evidence):
    published, candidate = evidence
    path = published / "cmhc_seed.json"
    seed = json.loads(path.read_text())
    seed["metadata"]["coverage"] = {"partial": True}
    path.write_text(json.dumps(seed))
    with pytest.raises(ValueError, match="changes published data"):
        record_check("cmhc", published, candidate)


def test_rejected_older_candidate_cannot_roll_back_source_date(evidence):
    published, candidate = evidence
    (published / "refresh_manifest.json").write_text((candidate / "refresh_manifest.json").read_text())
    path = candidate / "refresh_manifest.json"
    prior = json.loads(path.read_text())
    prior["sources"]["cmhc"]["last_checked_at"] = "2020-01-01T00:00:00Z"
    path.write_text(json.dumps(prior))
    with pytest.raises(ValueError, match="newer"):
        record_check("cmhc", published, candidate)


@pytest.mark.parametrize("artifact", ARTIFACTS["cmhc"])
def test_candidate_hash_mismatch_rejected(evidence, artifact):
    published, candidate = evidence
    (candidate / artifact).write_text("changed")
    with pytest.raises(ValueError, match="hash mismatch"):
        record_check("cmhc", published, candidate)


@pytest.mark.parametrize("replacement", ["geoid,year,value\ntract,2025,1\n", "geoid,year,value\ntract,2025,\n", "geoid,year,value\n"])
def test_changed_missing_or_suppressed_values_rejected(evidence, replacement):
    published, candidate = evidence
    (published / "cmhc_ct_metrics.csv").write_text(replacement)
    with pytest.raises(ValueError, match="changes published data"):
        record_check("cmhc", published, candidate)


@pytest.mark.parametrize("fault", ["missing", "malformed", "list", "no_hash", "changed"])
def test_unverified_packaged_data_stays_unknown(evidence, fault):
    published, candidate = evidence
    manifest = record_check("cmhc", published, candidate)
    if fault == "list":
        manifest = []
    elif fault == "no_hash":
        del manifest["sources"]["cmhc"]["artifacts"]
    elif fault == "changed":
        (published / "cmhc_ct_metrics.csv").write_text("changed")
    if fault != "missing":
        (published / "refresh_manifest.json").write_text("invalid json" if fault == "malformed" else json.dumps(manifest))
    assert verified_sources(published) == {}


def test_packaged_evidence_matches_all_release_artifacts():
    from importlib.resources import files
    assert set(verified_sources(files("app.data"))) == set(ARTIFACTS) | set(SUPPLEMENTAL)


@pytest.mark.parametrize("source", SUPPLEMENTAL)
def test_supplemental_source_needs_all_matching_artifacts(source, tmp_path):
    from importlib.resources import files
    data = files("app.data")
    for name in (*SUPPLEMENTAL[source], "refresh_manifest.json"):
        (tmp_path / name).write_bytes(data.joinpath(name).read_bytes())
    assert set(verified_sources(tmp_path)) == {source}
    for name in SUPPLEMENTAL[source]:
        file = tmp_path / name
        original = file.read_bytes()
        file.write_bytes(original + b"changed")
        verified_sources.cache_clear()
        assert source not in verified_sources(tmp_path)
        file.write_bytes(original)


def test_data_status_has_independent_periods_without_breaking_older_clients(client):
    standard = client.get("/api/data-status").json()
    assert [row["source"] for row in standard["sources"]] == ["census", "cmhc", "transit"]
    response = client.get("/api/data-status?detail=extended")
    assert response.headers["cache-control"] == "no-store"
    sources = {row["source"]: row for row in response.json()["sources"]}
    assert {name: row["observation_year"] for name, row in sources.items()} == {
        "census": 2021, "cmhc": 2025, "transit": None,
        "construction": 2025, "rental_survey": 2026, "population": 2025,
    }
    for name in SUPPLEMENTAL:
        assert sources[name]["last_checked_at"]
        assert sources[name]["check_status"] in {"checked", "overdue"}
    assert client.get("/api/data-status?detail=invalid").status_code == 422


@pytest.mark.parametrize("series", SUPPLEMENTAL)
def test_supplemental_verification_is_an_explicit_review_step(tmp_path, series):
    from etl.record_source_check import SCOPES
    published = tmp_path / "published"
    candidate = tmp_path / "candidate"
    for directory in (published, candidate):
        directory.mkdir()
        for name in SUPPLEMENTAL[series]:
            (directory / name).write_text("id,value\n1,0\n")
    previous = {"sources": {"cmhc": {"last_checked_at": "2025-10-01T00:00:00Z"}}}
    (published / "refresh_manifest.json").write_text(json.dumps(previous))
    entry = {
        "last_checked_at": datetime.now(UTC).isoformat(),
        "artifacts": {name: {"sha256": digest(candidate / name)} for name in SUPPLEMENTAL[series]},
    }
    path = candidate / "refresh_manifest.json"
    path.write_text(json.dumps({"sources": {series: entry}}))
    with pytest.raises(ValueError, match="scope"):
        record_check(series, published, candidate)
    entry["check_scope"] = SCOPES[series]
    path.write_text(json.dumps({"sources": {series: entry}}))
    result = record_check(series, published, candidate)
    assert result["sources"][series]["check_scope"] == SCOPES[series]
    assert result["sources"]["cmhc"] == previous["sources"]["cmhc"]
    assert json.loads((published / "refresh_manifest.json").read_bytes()) == previous
    (candidate / SUPPLEMENTAL[series][0]).write_text("id,value\n1,1\n")
    with pytest.raises(ValueError, match="hash mismatch"):
        record_check(series, published, candidate)


def test_hash_is_portable_across_checkout_line_endings(tmp_path):
    left, right = tmp_path / "lf", tmp_path / "crlf"
    left.write_bytes(b"a,b\n1,0\n")
    right.write_bytes(b"a,b\r\n1,0\r\n")
    assert packaged_digest(left) == packaged_digest(right)


def test_equivalent_metadata_does_not_hide_changed_values(evidence):
    published, candidate = evidence
    path = published / "cmhc_seed.json"
    value = json.loads(path.read_text())
    value["metadata"]["fetched_at"] = "old"
    path.write_text(json.dumps(value))
    assert record_check("cmhc", published, candidate)
    value["metrics"][0]["rent"] = 999
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError, match="changes published data"):
        record_check("cmhc", published, candidate)
