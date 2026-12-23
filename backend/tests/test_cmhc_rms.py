"""Cross-check the rental release and each source shown to readers."""

import csv
import io
import json
from collections import Counter
from dataclasses import FrozenInstanceError

import pytest

from app.services import cmhc_rms as rms
from etl import verify_cmhc_rms as survey


def _apply(city, year, tract=None):
    row = rms.municipal_rental(city, year)
    result = {field: getattr(row, field) for field in rms.RENT_FIELDS}
    result.update(year=2025, rental_year=year, rental_universe=row.rental_universe)
    rms.apply_rentals(result, city, tract)
    return result


def test_release_reconciles_every_zone_and_city_and_includes_only_verified_periods():
    release = survey.verify_release()
    assert release["municipal_rows"] == 225
    assert release["tract_rows"] == 2890
    assert release["zone_rows"] == 136
    assert release["same_sample_changes"] == {
        "published": 115, "not_significant": 27, "suppressed": 74, "no_row": 9,
    }
    expected = {
        "2023": (716, 174, 198, 67, 179, 189, 91),
        "2024": (722, 163, 196, 61, 169, 178, 86),
        "2025": (725, 170, 187, 69, 171, 171, 82),
        "2026": (727, 164, 197, 66, 173, 184, 79),
    }
    for year, counts in release["direct_tract_coverage"].items():
        assert tuple(counts[k] for k in ("rental_universe", *rms.RENT_FIELDS)) == expected[year]
    cities = rms.municipal_rentals(2026)
    assert len(cities) == 25
    assert sum(row.rental_universe or 0 for row in cities.values()) == 370874
    assert sum(row.average_rent_total is not None for row in cities.values()) == 19
    assert sum(row.vacancy_rate is not None for row in cities.values()) == 16
    assert all(
        row.housing_starts_total is row.housing_completions is row.units_under_construction is None
        for row in cities.values()
    )
    assert not rms.municipal_rentals(2027)
    assert rms.tract_rental("5350004.00", 2022) is None
    assert not cities.pop("3519049").rms_surveyed
    assert len(rms.municipal_rentals(2026)) == 25
    with pytest.raises(FrozenInstanceError):
        cities["3520005"].vacancy_rate = 0


def test_observations_all_fields_against_the_raw_release_columns():
    """Check the lookup at all 1,338 locations including survey omissions and measured zeroes."""
    with rms.PATH.open(encoding="utf-8", newline="") as file:
        records = {
            (r["level"], r["area"], int(r["year"])): r
            for r in csv.DictReader(file, strict=True)
        }
    zones = rms.reviewed_zones()
    parents = survey._parents()
    source_counts = Counter()
    for year in rms.DIRECT_YEARS:
        for uid, parent in parents.items():
            direct = records.get(("census_tract", uid, year), {})
            zone = records["survey_zone", zones[uid], year]
            city = records["municipality", parent, year]
            actual = _apply(parent, year, uid)
            assert actual["survey_zone"] == zones[uid]
            assert actual["rental_universe"] == (int(direct["rental_universe"]) if direct else None)
            assert actual["rental_universe_source"] == ("official" if direct else None)
            assert actual[rms.CHANGE] is actual["same_sample_rent_change_status"] is None
            assert actual["rms_suppressed"] == sorted(
                field for field in rms.RENT_FIELDS if direct.get(field) == "**"
            )
            selected = (("official", direct), ("survey_zone", zone), ("inherited_municipality", city))
            grades = {}
            for field in rms.RENT_FIELDS:
                expected_value = source = None
                for scope, row in selected:
                    if row.get(field) not in (None, "", "**"):
                        expected_value, source = float(row[field]), scope
                        grades[field] = row[f"{field}_grade"]
                        break
                assert actual[field] == expected_value
                assert actual[f"{field}_source"] == source
                source_counts[year, field, source] += 1
            assert actual["rms_grades"] == grades
            assert actual["rms_cautions"] == sorted(f for f, g in grades.items() if g == "D")
    assert source_counts[2023, "vacancy_rate", "inherited_municipality"] == 38
    assert source_counts[2026, "average_rent_total", "survey_zone"] == 1128
    assert source_counts[2026, "average_rent_total", None] == 13


def test_tract_suppression_and_fallback_are_independent_by_bedroom_and_year():
    old = _apply("3520005", 2025, "5350004.00")
    assert (old["average_rent_total"], old["vacancy_rate"]) == (1460, 1.5)
    assert (old["rms_grades"]["average_rent_total"], old["rms_grades"]["vacancy_rate"]) == ("B", "A")
    latest = _apply("3520005", 2026, "5350004.00")
    assert (latest["year"], latest["rental_year"]) == (2025, 2026)
    assert (latest["rental_universe"], latest["average_rent_total"], latest["vacancy_rate"]) == (2659, 1502, 3.2)
    assert latest["average_rent_1br_source"] == latest["average_rent_2br_source"] == "official"
    assert latest["average_rent_3br_plus"] == 2343
    assert latest["average_rent_3br_plus_source"] == "inherited_municipality"
    assert latest["rms_suppressed"] == ["average_rent_3br_plus"]
    zone = _apply("3520005", 2023, "5350004.00")
    assert zone["average_rent_3br_plus_source"] == "survey_zone"
    assert zone["average_rent_3br_plus"] == 2880
    absent = _apply("3519036", 2026, "5350400.16")
    assert absent["rms_suppressed"] == []
    assert absent["rental_universe"] is absent["rental_universe_source"] is None
    assert absent["average_rent_total_source"] == "survey_zone"
    assert absent["rms_cautions"] == ["vacancy_rate"]
    earlier = _apply("3520005", 2022, "5350004.00")
    assert earlier["average_rent_total_source"] == "inherited_municipality"
    assert earlier["rms_suppressed"] == []


def test_measured_zero_and_suppressed_or_unpublished_changes():
    zero = _apply("3518013", 2023, "5320009.05")
    assert zero["vacancy_rate"] == 0 and zero["vacancy_rate_source"] == "official"
    assert zero["rms_grades"]["vacancy_rate"] in ("A", "B", "C", "D")
    toronto = _apply("3520005", 2026)
    assert toronto["average_rent_total"] == 1906 < _apply("3520005", 2025)["average_rent_total"]
    assert toronto[rms.CHANGE] == 1.0
    assert toronto["rms_grades"][rms.CHANGE] == "A"
    assert toronto["same_sample_rent_change_status"] == "published"
    assert _apply("3518039", 2021)[rms.CHANGE] == -8.1
    assert rms.CHANGE in _apply("3519038", 2026)["rms_cautions"]
    for city, status in (("3519036", "not_significant"), ("3519049", None), ("3518013", "suppressed")):
        result = _apply(city, 2026)
        assert result[rms.CHANGE] is None
        assert rms.CHANGE not in result["rms_grades"]
        assert result["same_sample_rent_change_status"] == status


def test_changed_values_do_not_acquire_an_official_grade_or_different_tract():
    row = _apply("3520005", 2026)
    row["average_rent_total"] = 1234
    rms.apply_rentals(row, "3520005")
    assert row["average_rent_total"] == 1234
    assert "average_rent_total" not in row["rms_grades"]
    assert row[rms.CHANGE] is row["same_sample_rent_change_status"] is None
    with pytest.raises(ValueError, match="another municipality"):
        _apply("3518013", 2025, "5350004.00")
    stale = _apply("3520005", 2023, "5350004.00")
    stale["rental_year"] = 2026
    rms.apply_rentals(stale, "3520005", "5350004.00")
    assert stale["average_rent_3br_plus"] == 2343
    assert stale["average_rent_3br_plus_source"] == "inherited_municipality"


@pytest.mark.parametrize("field,raw,grade", [
    ("average_rent_total", "0", "A"),
    ("average_rent_1br", "1200.75", "B"),
    ("average_rent_1br", "1200", ""),
    ("vacancy_rate", "++", ""),
    ("vacancy_rate", "101", "A"),
    ("vacancy_rate", "0", "X"),
    ("vacancy_rate", "-0.1", "A"),
    ("vacancy_rate", "**", "D"),
    (rms.CHANGE, "++", "A"),
    (rms.CHANGE, "-101", "C"),
    (rms.CHANGE, "nan", "D"),
])
def test_reject_malformed_observations(field, raw, grade):
    with pytest.raises(ValueError):
        rms.read_measure(field, raw, grade)


def test_release_rejects_modified_or_duplicate_source_rows(tmp_path, monkeypatch):
    original = rms.PATH.read_bytes().replace(b"\r\n", b"\n")
    duplicate = original + original.splitlines()[1] + b"\n"
    with pytest.raises(ValueError, match="Duplicate"):
        rms.parse_observations(duplicate)
    altered = original.replace(b"5320001.00,3518013,2023,436", b"5320001.00,3518013,2023,435")
    with pytest.raises(ValueError, match="zone stock"):
        survey.validate(altered)
    path = tmp_path / "rms.csv"
    path.write_bytes(altered)
    monkeypatch.setattr(rms, "PATH", path)
    with pytest.raises(ValueError, match="reviewed"):
        survey.verify_release()


def _example_reports():
    """Minimal synthetic CMHC exports. Every summary is independent."""
    rows = {
        "1": ["**", "", "**", "", "**", "", "**", "", "0.0", "d ", ""],
        "11": ["1,200", "a ", "1,400", "b ", "1,600", "c ", "**", "", "1,420", "a ", ""],
        "12": ["**", "", "1.1", "b ", "2.1", "c ", "**", "", "++", "", ""],
        "31": ["0.0", "d ", "**", "", "1,420", "a ", "1,370", "b ", "++", "", "100", ""],
        "26": ["10", "40", "50", "**", "100", ""],
    }
    reports = {}
    for key, cells in rows.items():
        csv_data = io.StringIO()
        writer = csv.writer(csv_data)
        writer.writerow([f" - {survey.TITLES[key]} by Census Subdivision"])
        writer.writerow(["October 2026 Row / Apartment" + (" Bedroom Type - Total" if key == "31" else "")])
        writer.writerow(survey.HEADERS[key])
        writer.writerow(["Example (T)", *cells])
        writer.writerow(["", *cells])
        writer.writerow(["Notes"])
        writer.writerow(["Reliability grades a \u2014 Excellent, b \u2014 Very good, c \u2014 Good, d \u2014 Poor"])
        writer.writerow(["** Data suppressed"])
        writer.writerow(["++ Change is not statistically significant"])
        if key == "12":
            writer.writerow(["Change is from a fixed sample (existing structures only)"])
        writer.writerow(["CMA, CA and CSD definitions are based on 2021 Census Geography Definitions"])
        writer.writerow(["Source", "CMHC Rental Market Survey"])
        reports[f"2.1.{key}.4"] = csv_data.getvalue()
    return reports


def test_independent_controls_and_reviewed_csd_label():
    reports = _example_reports()
    row = survey._table(lambda code, *_: reports[code], "2270", 2026, "4")["Example (T)"]
    assert row.vacancy == ("0.0", "D")
    assert row.change == ("++", "")
    assert row.bedrooms[-1] == ("**", "")
    assert row.stock == 100
    assert survey._city_labels("2270", 2025)["Richmond Hill (T)"] == "3519038"
    assert survey._city_labels("2270", 2026)["Richmond Hill (CY)"] == "3519038"
    assert "Richmond Hill (T)" not in survey._city_labels("2270", 2026)


@pytest.mark.parametrize("measure,source,substitution", [
    ("1", "0.0,d", "0.0,c"),
    ("1", "0.0,d", "1.0,d"),
    ("26", "Bedroom Type", "Wrong scope"),
    ("11", "October 2026", "October 2025"),
    ("31", "2021 Census", "2016 Census"),
    ("31", "Source,CMHC", "Source,Test"),
    ("31", "d \u2014 Poor", "d \u2014 Good"),
    ("11", "Data suppressed", "Data unavailable"),
    ("12", "not statistically significant", "statistically significant"),
    ("12", "fixed sample", "variable sample"),
    ("31", "Example (T)", "Another (T)"),
    ("11", "1,420", "1,415"),
    ("11", "1,420", "1,4,20"),
    ("31", '1,420",a', '1,420",d'),
    ("31", "++,", "10.5,"),
    ("12", "++,", "**,"),
    ("12", "++,", "2.7,d"),
    ("31", "100,", "101,"),
    ("26", "10,40,50", "10,39,50"),
])
def test_reject_revised_reports_and_malformed_geography(measure, source, substitution):
    reports = _example_reports()
    table = f"2.1.{measure}.4"
    assert source in reports[table]
    reports[table] = reports[table].replace(source, substitution, 1)
    with pytest.raises(ValueError):
        survey._table(lambda code, *_: reports[code], "2270", 2026, "4")


def test_latest_review_only_skips_duplicate_controls():
    reports = _example_reports()
    calls = []

    def fetch(table, *_):
        calls.append(table)
        return reports[table]

    snapshot = survey._table(fetch, "2270", 2026, "4", full=False)
    assert set(calls) == {"2.1.11.4", "2.1.12.4", "2.1.26.4", "2.1.31.4"}
    assert survey._table(fetch, "2270", 2026, "4") == snapshot
    assert "2.1.1.4" in calls


def test_bad_cache_and_candidate_paths_rejected_before_network(monkeypatch):
    for args in (["--latest"], ["--live", "--latest", "--output", "../out/test.csv"],
                 ["--live", "--cache", "../backend/app/data"], ["--live", "--output", str(rms.PATH)]):
        monkeypatch.setattr("sys.argv", ["verify_cmhc_rms", *args])
        with pytest.raises(SystemExit) as caught:
            survey.main()
        assert caught.value.code == 2


def test_review_requires_complete_and_distinct_archived_controls(tmp_path, monkeypatch):
    parents = survey._parents()
    legacy = json.loads((survey.DATA / "cmhc_seed.json").read_text(encoding="utf-8"))
    zones = (survey.DATA / "cmhc_zone_rms.csv").read_text(encoding="utf-8").splitlines()
    monkeypatch.setattr(survey, "DATA", tmp_path)
    monkeypatch.setattr(survey, "_parents", lambda: parents)
    seed_path = tmp_path / "cmhc_seed.json"
    seed_path.write_text(json.dumps(legacy), encoding="utf-8")
    (tmp_path / "cmhc_zone_rms.csv").write_text("\n".join(zones[:-1]), encoding="utf-8")
    with pytest.raises(ValueError, match="Incomplete archived CMHC rental zones"):
        survey.verify_release()
    legacy["metrics"][0] = legacy["metrics"][-1]
    seed_path.write_text(json.dumps(legacy), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate archived CMHC rental municipalities"):
        survey.verify_release()


@pytest.mark.parametrize("uid,error", [
    ("3520005", "Duplicate seed geography"),
    ("3599999", "Ambiguous municipal name"),
])
def test_reject_ambiguous_seed_before_matching_parent_names(tmp_path, monkeypatch, uid, error):
    monkeypatch.setattr(survey, "DATA", tmp_path)
    geographies = [
        {"geoid": key, "name": "Toronto", "type": "municipality"} for key in ("3520005", uid)
    ]
    (tmp_path / "demo_seed.json").write_text(json.dumps({"geographies": geographies}), encoding="utf-8")
    with pytest.raises(ValueError, match=error):
        survey._parents()
