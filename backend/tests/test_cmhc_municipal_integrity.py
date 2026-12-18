"""Direct municipal RMS and construction contracts using offline responses."""
from dataclasses import replace
import json

import pytest

from etl import load_cmhc as cmhc


def monthly_year():
    return [cmhc.ScssMonthlyRow(2025, month, month) for month in range(1, 13)]


def test_starts_export_requires_one_unambiguous_annual_total():
    header = ("Starts by Dwelling Type\nJanuary - December 2025 Intended Markets - All\n"
              "Single,Semi-Detached,Row,Apartment,All,\n")
    row = '544,44,261,"9,712","10,561",\n'
    source = "\nSource,CMHC Starts and Completions Survey\n"
    assert cmhc.parse_scss_starts_csv(header + row + source) == cmhc.ScssStartsRow(544, 44, 261, 9712, 10561)
    for bad in ("", row * 2, "544,44,261,9712,10561,0,\n", "1,2,3\n"):
        with pytest.raises(ValueError, match="one annual"):
            cmhc.parse_scss_starts_csv(header + bad + source)


def test_reporting_period_validates_frequency_and_final_month_independently():
    quarter = "January 2018 to 2026 Q3 Intended Markets - All"
    assert cmhc.historical_period_end(quarter, 2018, quarterly=True) == (2026, 9)
    with pytest.raises(ValueError, match="reporting period"):
        cmhc.historical_period_end(quarter, 2018, quarterly=False)
    with pytest.raises(ValueError, match="reporting period"):
        cmhc.historical_period_end(quarter.replace("2026 Q3", "2017 Q4"), 2018, quarterly=True)


@pytest.mark.parametrize("quarterly", [False, True])
def test_starts_histories_require_a_full_year_and_preserve_every_dwelling_type(quarterly):
    periods = [f"2025/Q{i}" for i in range(1, 5)] if quarterly else [
        f"{name} 2025" for name in cmhc._MONTH_ABBREVS
    ]
    text = "".join(f"{period},1,2,3,4,10,\n" for period in periods)
    observations = cmhc.parse_scss_historical_csv(text, check_totals_for=(2025,))
    n = len(periods)
    assert cmhc._sum_starts_for_year(observations, 2025) == cmhc.ScssStartsRow(n, n * 2, n * 3, n * 4, n * 10)
    assert cmhc._sum_starts_for_year(observations[:-1], 2025) is None
    assert cmhc._sum_starts_for_year(observations[:-1] + observations[:1], 2025) is None


def test_municipal_refresh_uses_one_history_per_series_and_respects_survey_scope(monkeypatch):
    calls = []

    def fetch(uid, table, year, **kwargs):
        calls.append((uid, table))
        assert year == 2024 and kwargs == {"month": 1, "ytd": False}
        return "".join(f"{y}/Q{q},1,2,3,4,10,\n" for y in [2024, 2025] for q in range(1, 5))

    monkeypatch.setattr(cmhc, "fetch_scss_csv", fetch)
    monkeypatch.setattr(cmhc, "REQUEST_DELAY", 0)
    rows = cmhc.fetch_scss_for_municipality("3518039", [2024, 2025])
    assert calls == [("3518039", table) for table in ("1.2.1", "1.2.2", "1.2.3")]
    for values in rows.values():
        assert values["housing_starts_total"] == values["housing_completions"] == 40
        assert values["housing_starts_apartment"] == 16
        assert values["units_under_construction"] == 10 and values["unabsorbed_units"] is None


def test_independent_starts_control_rejects_component_changes_with_matching_totals(monkeypatch, tmp_path):
    path = tmp_path / "seed.json"
    row = cmhc.CmhcRow("3520005", 2025, housing_starts_total=10, housing_starts_single=1,
                       housing_starts_semi=2, housing_starts_row=3, housing_starts_apartment=4)
    cmhc.write_seed([row], [2025], output_path=path)
    monkeypatch.setattr(cmhc, "ALL_GTA_GEOIDS", {row.geoid: "Toronto"})
    monkeypatch.setattr(cmhc, "check_csd_directory", lambda: None)
    monkeypatch.setattr(cmhc, "REQUEST_DELAY", 0)
    monkeypatch.setattr(cmhc, "fetch_export_csv", lambda params: (
        "Starts by Dwelling Type\nJanuary - December 2025 Intended Markets - All\n"
        "Single,Semi-Detached,Row,Apartment,All,\n1,2,3,4,10,\n\nSource,CMHC Starts and Completions Survey\n"
    ))
    original = path.read_bytes()
    assert cmhc.verify_annual_starts(path) == 1
    assert path.read_bytes() == original
    seed = json.loads(original)
    seed["metrics"][0].update(housing_starts_single=2, housing_starts_semi=1)
    path.write_text(json.dumps(seed), encoding="utf-8")
    with pytest.raises(ValueError, match="municipal|verification failed"):
        cmhc.verify_annual_starts(path)


def test_annual_completions_include_all_months_and_ignore_other_years():
    rows = monthly_year() + [cmhc.ScssMonthlyRow(2024, 1, 999)]
    assert cmhc._sum_completions_for_year(rows, 2025) == 78
    assert cmhc._sum_completions_for_year([replace(row, total=0) for row in rows], 2025) == 0


@pytest.mark.parametrize("invalid", ["missing", "duplicate", "duplicate_replaces_missing", "suppressed", "negative", "bad_month", "fractional"])
def test_invalid_annual_completions_remain_missing_and_fail_actual_coverage_gate(invalid):
    rows = monthly_year()
    if invalid == "missing":
        rows.pop()
    elif invalid == "duplicate":
        rows.append(rows[0])
    elif invalid == "duplicate_replaces_missing":
        rows[-1] = rows[0]
    elif invalid == "suppressed":
        rows[0].total = None
    elif invalid == "negative":
        rows[0].total = -1
    elif invalid == "fractional":
        rows[0].total = 1.5
    else:
        rows[0].month = 13
    total = cmhc._sum_completions_for_year(rows, 2025)
    assert total is None
    metric = cmhc.CmhcRow("3520005", 2025, average_rent_total=2000,
                          housing_starts_total=10, housing_completions=total)
    with pytest.raises(ValueError, match="housing_completions coverage"):
        cmhc.validate_seed_coverage([metric], {"3520005"}, [2025])


def test_quarterly_releases_keep_zero_and_use_final_snapshot_only():
    raw = (
        "2018/Q1,4,0,0,0,4,\n2018/Q2,0,0,0,0,0,\n"
        "2018/Q3,0,0,0,0,0,\n2018/Q4,3,0,0,0,3,\n"
    )
    rows = cmhc.parse_scss_historical_csv(raw)
    assert [r.month for r in rows] == [3, 6, 9, 12]
    assert cmhc._sum_completions_for_year(rows, 2018) == 7
    assert cmhc._dec_snapshot_for_year(rows, 2018) == 3
    assert cmhc._dec_snapshot_for_year(rows[:-1], 2018) is None
    assert cmhc._dec_snapshot_for_year(rows + [rows[-1]], 2018) is None


@pytest.mark.parametrize("fault", ["missing", "duplicate", "suppressed", "mixed"])
def test_four_distinct_quarters_required(fault):
    rows = [cmhc.ScssMonthlyRow(2025, q * 3, 9, 3) for q in range(1, 5)]
    if fault == "missing":
        rows.pop()
    elif fault == "duplicate":
        rows[-1] = rows[0]
    elif fault == "suppressed":
        rows[-1].total = None
    else:
        rows[-1].period_months = 1
    assert cmhc._sum_completions_for_year(rows, 2025) is None


@pytest.mark.parametrize("raw", ["1.99", "-5", "NaN", "inf", "1,2"])
def test_ambiguous_counts_cannot_be_truncated_to_a_number(raw):
    with pytest.raises(ValueError):
        cmhc.parse_scss_historical_csv(f"2025/Q1,1,0,0,0,{raw},\n")


def sample_table(bedroom=cmhc.TOTAL):
    return (
        " — Rental Market Statistics Summary by Census Subdivision\n"
        f"October 2025 Row / Apartment {bedroom}\n"
        ",Vacancy Rate (%),,Availability Rate (%),,Average Rent ($),,Median Rent ($),,% Change,,Units,\n"
        'Clarington (MU),**,,**,,"1,525",a ,**,,**,,100,\n'
        'Oshawa (CY),0.0,d ,**,,"1,700",b ,**,,**,,200,\n'
        "Whitby (T),2.6,c ,**,,**,,**,,**,,300,\n"
        ',2.5,b ,**,,"1,681",a ,**,,**,,600,\n'
        '\nNotes\n"CMA, CA and CSD definitions are based on 2021 Census Geography Definitions"\n'
        "Source,CMHC Rental Market Survey\n"
    )


def test_exact_municipal_data_preserves_zero_and_suppression_independently():
    rows = cmhc.parse_csd_summary(sample_table(), "1250", 2025, cmhc.TOTAL)
    assert rows["Clarington (MU)"].average_rent == 1525
    assert rows["Clarington (MU)"].vacancy_rate is None
    assert rows["Oshawa (CY)"].vacancy_rate == 0.0
    assert rows["Oshawa (CY)"].flagged_totals() == {"vacancy_rate": 0.0}
    assert rows["Whitby (T)"].average_rent is None
    assert rows["Whitby (T)"].rental_universe == 300


@pytest.mark.parametrize("target,replacement", [
    ("Census Subdivision", "Zone"), ("October 2025", "October 2024"),
    ("October", "January"), ("Row / Apartment", "Row"), ("2021 Census", "2016 Census"),
    ("Source,CMHC", "Source,Other"),
    ("2.6,c", "2.6,z"), ("0.0,d", "0.0,"), ("(MU),**,,", "(MU),**,b,"),
    ("Bedroom Type - Total", "1 Bedroom"), ("Vacancy Rate (%)", "Vacancy"),
    ("Oshawa (CY)", "Oshawa (T)"), ("Whitby (T)", "Oshawa (CY)"),
    (",,600,", ",,599,"), (",,100,", ",,**,"), (",,100,", ",,100.9,"),
    ('"1,525"', '"-12"'), ("0.0,d", "120.4,d"), ("2.6,c", "nan,c"),
    ("Whitby (T),2.6,c ,**,,**,,**,,**,,300,\n", ""),
])
def test_wrong_source_month_geography_names_totals_or_values_are_rejected(target, replacement):
    with pytest.raises(ValueError):
        cmhc.parse_csd_summary(sample_table().replace(target, replacement), "1250", 2025, cmhc.TOTAL)


@pytest.mark.parametrize("fault", ["missing", "duplicate", "wrong_code", "swapped", "truncated", "error"])
def test_each_csd_uid_name_and_centre_must_match(fault):
    from etl.cmhc_geography import CSD_DIRECTORY, verify_csd_directory

    rows = [{"attributes": {
        "CSDUID": uid, "province_current_nm_en": "Ontario",
        "metropolitan_major_area_cde": code, "census_subdivision_current_nm": name,
    }} for uid, (code, name, _) in CSD_DIRECTORY.items()]
    payload = {"features": rows}
    verify_csd_directory(payload)
    if fault == "missing":
        rows.pop()
    elif fault == "duplicate":
        rows.append(rows[0])
    elif fault == "wrong_code":
        rows[0]["attributes"]["metropolitan_major_area_cde"] = "2240"
    elif fault == "swapped":
        rows[0]["attributes"]["census_subdivision_current_nm"] = "Ajax"
    elif fault == "truncated":
        payload["exceededTransferLimit"] = True
    else:
        payload["error"] = {"code": 500}
    with pytest.raises(ValueError):
        verify_csd_directory(payload)


def configure_mock_loader(monkeypatch, *, bad_type=None, new_caution=False):
    def response(year, *, cma, by_csd, bedroom):
        assert cma == "1250" and by_csd and year == 2025
        raw = sample_table(bedroom)
        if not new_caution:
            # The reviewed 2025 Oshawa vacancy has no grade D flag.
            raw = raw.replace("0.0,d", "0.0,b")
        if bedroom != cmhc.TOTAL:
            raw = raw.replace(",,100,", ",,25,").replace(",,200,", ",,50,")
            raw = raw.replace(",,300,", ",,75,").replace(",,600,", ",,150,")
            raw = raw.replace('"1,700"', '"1,950"')
            if bedroom == "Studio":
                raw = raw.replace('"1,950",b ,', "**,,")
            if bedroom == bad_type:
                raw = raw.replace(",,50,", ",,49,").replace(",,150,", ",,149,")
        return raw

    monkeypatch.setattr(cmhc, "RMS_LABELS", {"1250": cmhc.RMS_LABELS["1250"]})
    monkeypatch.setattr(cmhc, "check_csd_directory", lambda: None)
    monkeypatch.setattr(cmhc, "fetch_rms_summary_csv", response)
    monkeypatch.setattr(cmhc, "REQUEST_DELAY", 0)


def test_grade_change_requires_review_even_for_zero_vacancy(monkeypatch):
    configure_mock_loader(monkeypatch, new_caution=True)
    with pytest.raises(ValueError, match="Review CMHC rental reliability"):
        cmhc.fetch_csd_rents_for_year(2025)


def test_each_room_type_uses_the_published_csd_rent_even_when_zone_weights_differ(monkeypatch):
    configure_mock_loader(monkeypatch)
    rows = {row.geoid: row for row in cmhc.fetch_csd_rents_for_year(2025)}
    assert set(rows) == {"3518009", "3518013", "3518017"}
    assert rows["3518013"].rms_surveyed
    assert rows["3518013"].rental_universe == 200
    assert rows["3518013"].average_rent_total == 1700
    assert rows["3518013"].average_rent_2br == 1950
    assert rows["3518013"].average_rent_bachelor is None


@pytest.mark.parametrize("bad_type", cmhc.BEDROOM_TYPES)
def test_mismatched_bedroom_stock_aborts_before_seed_write(tmp_path, monkeypatch, bad_type):
    configure_mock_loader(monkeypatch, bad_type=bad_type)
    output = tmp_path / "candidate.json"
    output.write_text("previous candidate")
    with pytest.raises(ValueError, match="Bedroom counts"):
        cmhc.update_seed([2025], output_path=output)
    assert output.read_text() == "previous candidate"


def test_update_seed_rejects_missing_surveyed_municipality(tmp_path, monkeypatch):
    output = tmp_path / "candidate.json"
    monkeypatch.setattr(cmhc, "check_csd_directory", lambda: None)
    monkeypatch.setattr(cmhc, "fetch_csd_rents_for_year", lambda _: [])
    monkeypatch.setattr(cmhc, "fetch_scss_all_municipalities", lambda _: {
        uid: {2025: {"housing_starts_total": 10, "housing_completions": 20}}
        for uid in cmhc.ALL_GTA_GEOIDS
    })
    with pytest.raises(ValueError, match="24 surveyed rows missing RMS values"):
        cmhc.update_seed([2025], output_path=output)
    assert not output.exists()


def test_update_seed_never_overwrites_full_package_with_diagnostic_subset():
    with pytest.raises(ValueError, match="noncanonical"):
        cmhc.update_seed([2025])


def test_seed_json_has_portable_lf_bytes_before_provenance_hashing(tmp_path):
    output = tmp_path / "cmhc.json"
    cmhc.write_seed([cmhc.CmhcRow("3520005", 2025)], [2025], output_path=output)
    assert b"\r\n" not in output.read_bytes()
    assert output.read_bytes().endswith(b"\n")
