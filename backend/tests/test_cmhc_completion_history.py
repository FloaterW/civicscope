"""Offline controls for the replacement CMHC monthly completion series."""

import csv
import hashlib
import json
from pathlib import Path

import pytest

from etl import load_cmhc_tracts as scss
from etl import verify_cmhc_completions as history
from etl.cmhc_geography import CMA_PREFIX

DATA = Path(__file__).resolve().parents[1] / "app/data"


def sample():
    months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    return (
        "Historical Completions by Dwelling Type\n"
        "January 2018 to November 2026 Intended Markets - All\n"
        ",Single,Semi-Detached,Row,Apartment,All,\n"
        + "".join(f"{month} {year},0,0,0,0,0,\n" for year in history.YEARS for month in months)
        + "\nSource,CMHC Starts and Completions Survey\n"
    )


def test_full_monthly_series_keeps_real_zero_and_thousands():
    text = sample().replace("Dec 2025,0,0,0,0,0,", 'Dec 2025,1,0,0,"2,303","2,304",')
    assert history.parse_months(text) == (0,) * 35 + (2304,)


@pytest.mark.parametrize("before,after", [
    ("Completions", "Starts"), ("2018 to", "2019 to"), ("Markets - All", "Markets - Rental"),
    ("November 2026", "November 2025"), ("November 2026", "NotAMonth 2026"),
    ("November 2026", "2026 Q3"),
    ("Row,Apartment", "Apartment,Row"), ("Source,CMHC", "Source,Other"),
    ("Feb 2023", "Jan 2023"), ("Jan 2023", "2023/Q1"), ("Jan 2023", "New 2023"),
    ("Mar 2024,0,0,0,0,0,\n", ""), ("Mar 2024,0,0,0,0,0,", "Mar 2024,0,0,0,0,**,"),
    ("May 2024,0,0,0,0,0,", "May 2024,0,0,0,1,0,"),
    ("Dec 2025,0,0,0,0,0,", "Dec 2025,0,0,0,-1,-1,"),
])
def test_header_period_frequency_or_component_errors_stop_the_monthly_import(before, after):
    with pytest.raises(ValueError):
        history.parse_months(sample().replace(before, after))


@pytest.mark.parametrize("fault", ["wrong_year", "wrong_layer", "wrong_prefix", "duplicate", "truncated", "partial"])
def test_bad_tract_directory_cannot_create_a_layer_request(fault):
    row = {
        "metropolitan_major_area_cde": "1250", "sgc_cma_ca_cde": "532", "sgc_census_tract_cde": "0001.00",
        "neighbourhood_cde": "001", "census_tract_geographic_layer_id": "12500010001.00",
        "current_geography_year_cde": "2026",
    }
    features = [{"attributes": row}]
    if fault == "wrong_year":
        row["current_geography_year_cde"] = "2011"
    elif fault == "wrong_layer":
        row["census_tract_geographic_layer_id"] = "12500020001.00"
    elif fault == "wrong_prefix":
        row["sgc_cma_ca_cde"] = "535"
    elif fault == "duplicate":
        features *= 2
    with pytest.raises(ValueError):
        history.tract_directory("1250", {"features": features, "exceededTransferLimit": fault == "truncated"})


def test_cancelling_monthly_errors_cannot_hide_behind_a_valid_annual_total(monkeypatch):
    monkeypatch.setattr(history, "verify_construction_ids", lambda _cma, _ids: None)
    observed = (9, 11) + (0,) * 34
    control = (10, 10) + (0,) * 34
    with pytest.raises(ValueError, match="sum to 9"):
        history.reconcile_months("1250", {"0001.00": observed}, control)


def test_cached_replay_cannot_overwrite_packaged_observations():
    with pytest.raises(ValueError, match="separate from packaged data"):
        history.collect(DATA, offline=True)


def test_city_reconciliation_rejects_offsetting_errors_and_unpublished_tracts():
    parents = {"5350001.00": "3520005", "5350400.16": "3519036"}
    first, second = (1, 2) + (0,) * 34, (2, 1) + (0,) * 34
    observations = {"2270": {"0001.00": first, "0400.16": second}}
    controls = {"3520005": first, "3519036": second}
    history.reconcile_city_months(observations, controls, parents)
    with pytest.raises(ValueError, match="sum to"):
        history.reconcile_city_months(observations, {"3520005": second, "3519036": first}, parents)
    with pytest.raises(ValueError, match="municipal controls"):
        history.reconcile_city_months(observations, {"3520005": first}, parents)
    del observations["2270"]["0001.00"]
    with pytest.raises(ValueError, match="5350001.00"):
        history.reconcile_city_months(observations, controls, parents)


def test_absent_reserve_is_excluded_from_construction_only_and_never_invented():
    with pytest.raises(ValueError, match="Review the CMHC construction roster"):
        history.reconcile_months("2270", {"0476.01": (0,) * 36}, (0,) * 36)
    with pytest.raises(ValueError, match="2021 Census tract directory"):
        history.reconcile_months("2270", {"0476.02": (0,) * 36}, (0,) * 36)


@pytest.mark.parametrize("failure", ["http", "empty", "missing_month", "suppressed"])
def test_bad_tract_response_does_not_overwrite_review_or_cache(tmp_path, monkeypatch, failure):
    previous = tmp_path / history.SNAPSHOT.name
    previous.write_text("previous review", encoding="ascii")
    monkeypatch.setattr(history, "CMA_PREFIX", {"2270": "535"})
    monkeypatch.setattr(history, "check_cma_directory", lambda: None)
    monkeypatch.setattr(history, "_fetch_directory", lambda _: b"{}")
    monkeypatch.setattr(history, "tract_directory", lambda *_: {
        "0476.01": "outside", "0476.02": "in_scope",
    })
    monkeypatch.setattr(history.time, "sleep", lambda *_: None)

    def fetch(layer, *, metro):
        if metro:
            return sample()
        assert layer == "in_scope"
        if failure == "http":
            raise OSError("remote failure")
        if failure == "empty":
            return ""
        if failure == "missing_month":
            return sample().replace("Jan 2023,0,0,0,0,0,\n", "")
        return sample().replace("Jan 2023,0,0,0,0,0,", "Jan 2023,0,0,0,0,**,")

    monkeypatch.setattr(history, "fetch_history", fetch)
    with pytest.raises((ValueError, OSError)):
        history.collect(tmp_path)
    assert previous.read_text(encoding="ascii") == "previous review"
    assert (tmp_path / "1.2.2_2270.csv").is_file()
    assert not (tmp_path / "1.2.2_in_scope.csv").exists()


def test_diagnostic_annual_subsets_cannot_replace_the_full_release():
    with pytest.raises(ValueError, match="Partial years"):
        scss.generate_csv([2025], scss.CANONICAL_OUTPUT)


@pytest.mark.parametrize("bad", ['"1,2"', '"3.5"', '6x', '$2', '1e3'])
def test_truncated_or_malformed_annual_counts_are_never_coerced_to_integers(bad):
    with pytest.raises(ValueError, match="construction count"):
        scss.parse_ct_table(f",All,\n0001.00,{bad},\n")


def test_conflicting_provincial_controls_are_rejected():
    with pytest.raises(ValueError, match="disagree"):
        scss.parse_published_total(",All,\nOntario,20,\n,21,\n")


def test_reviewed_monthly_roster_and_all_annual_tract_counts_match_the_city_controls():
    checked = history.reviewed_annual_counts(check_live=False)
    assert {
        cma: [sum(values.values()) for values in by_year.values()]
        for cma, by_year in checked.items()
    } == {
        "2270": [43139, 42442, 36063], "1250": [2794, 2390, 1526], "0610": [3575, 3696, 1907],
    }
    assert all(len(checked[cma][year]) == count for cma, count in [
        ("2270", 1226), ("1250", 92), ("0610", 205),
    ] for year in history.YEARS)
    assert "0476.01" not in checked["2270"][2025]
    assert "0476.02" in checked["2270"][2025]
    annual = DATA / "cmhc_ct_metrics.csv"
    geographies = json.loads((DATA / "demo_seed.json").read_bytes())["geographies"]
    cities = json.loads((DATA / "cmhc_seed.json").read_bytes())["metrics"]
    scss.reconcile_municipal_counts(annual, geographies, cities)
    codes = {prefix: cma for cma, prefix in CMA_PREFIX.items()}
    published = 0
    with annual.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            year, geoid = int(row["year"]), row["geoid"]
            if year not in history.YEARS:
                continue
            assert row["housing_completions_source"] == "official"
            assert int(row["housing_completions"]) == checked[codes[geoid[:3]]][year][geoid[3:]]
            published += 1
    assert published == 4014
    review = json.loads((DATA / "refresh_manifest.json").read_bytes())["sources"]["cmhc"]["review"]
    assert review["monthly_snapshot_sha256"] == history.SNAPSHOT_SHA256


def test_live_metro_revisions_block_weekly_candidates(monkeypatch):
    calls = []

    def changed(layer_id, *, metro):
        calls.append((layer_id, metro))
        return sample()

    monkeypatch.setattr(history, "fetch_history", changed)
    with pytest.raises(ValueError, match="revised monthly completions"):
        history.reviewed_annual_counts()
    assert len(calls) == 1 and calls[0][1] is True and calls[0][0] in CMA_PREFIX


def test_corrupted_monthly_snapshot_stops_before_remote_requests(tmp_path, monkeypatch):
    path = tmp_path / "snapshot.csv"
    original = history.SNAPSHOT.read_bytes().replace(b"\r\n", b"\n")
    path.write_bytes(original + b"\n")
    monkeypatch.setattr(history, "SNAPSHOT", path)
    monkeypatch.setattr(history, "fetch_history", lambda *_args, **_kwargs: pytest.fail("unexpected network call"))
    with pytest.raises(ValueError, match="audited release"):
        history.reviewed_annual_counts()
    rows = original.decode("ascii").splitlines()
    path.write_text("\n".join(rows[:3] + rows[4:]) + "\n", encoding="ascii", newline="\n")
    monkeypatch.setattr(history, "SNAPSHOT_SHA256", hashlib.sha256(path.read_bytes()).hexdigest())
    with pytest.raises(ValueError, match="2021 Census tract directory"):
        history.reviewed_annual_counts(check_live=False)


def test_recent_annual_loader_uses_one_reviewed_monthly_snapshot_and_skips_archive(tmp_path, monkeypatch):
    calls, live = [], []
    data = history.reviewed_annual_counts(check_live=False)

    def monthly():
        calls.append(True)
        return data

    def annual(metric, cma, year):
        assert metric == "housing_starts_total"
        live.append((cma, year))
        return {short: 0 for short in data[cma][year]}

    monkeypatch.setattr(scss, "reviewed_annual_counts", monthly)
    monkeypatch.setattr(scss, "fetch_validated_slice", annual)
    report = scss.generate_csv(list(history.YEARS), tmp_path / "generated.csv")
    assert calls == [True] and len(live) == 9
    assert report["data_rows"] == 4014 and report["validated_slices"] == 18
    assert report["metric_value_counts"] == {"official": 8028, "estimated_parent": 0}
    assert report["partial"] is False


def test_weekly_completion_checks_use_exactly_three_live_histories(monkeypatch):
    with history.SNAPSHOT.open(encoding="ascii", newline="") as stream:
        observations = list(csv.reader(stream))[1:]
    assert len(observations) == 1523 + 3 + 23
    controls = {row[2]: row[3:] for row in observations if row[0] == "CMA"}
    calls = []

    def live(cma, *, metro):
        assert metro
        calls.append(cma)
        lines = sample().splitlines()
        for i, count in enumerate(controls[cma], 3):
            lines[i] = f"{lines[i].split(',')[0]},{count},0,0,0,{count},"
        return "\n".join(lines)

    monkeypatch.setattr(history, "fetch_history", live)
    assert history.reviewed_annual_counts() == history.reviewed_annual_counts(check_live=False)
    assert sorted(calls) == sorted(CMA_PREFIX)
