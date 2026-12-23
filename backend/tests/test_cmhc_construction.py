"""Offline acceptance tests for CMHC historical starts and inventory."""

import hashlib

import pytest

from app.services import cmhc_construction as service
from etl import cmhc_historical_geography as geography
from etl import verify_cmhc_construction as review


def inventory_fixture(table="1.2.3", *, level="CT"):
    """Tiny counts in a complete synthetic period to isolate the parser."""
    title, source = review.MONTHLY_TITLES[table]
    names = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    rows = [
        title + " by Dwelling Type",
        "January 2018 to December 2025 Intended Markets - All",
        ",Single,Semi-Detached,Row,Apartment,All,",
        *(f"{name} {year},0,0,0,0,0," for year in range(2018, 2026) for name in names),
        "",
    ]
    if level == "CT":
        rows.extend(["Notes", '"Note: Census Tract test"'])
    rows.append(f"Source,CMHC {source} Survey")
    return "\n".join(rows) + "\n"


@pytest.mark.parametrize("table", ["1.2.3", "1.2.4"])
def test_aligned_monthly_observations_preserve_zero_and_december_stock(table):
    raw = inventory_fixture(table)
    raw = raw.replace("Nov 2025,0,0,0,0,0,", "Nov 2025,0,0,0,15,15,")
    raw = raw.replace("Dec 2025,0,0,0,0,0,", 'Dec 2025,2,0,0,"3,270","3,272",')
    values = review.parse_inventory(raw, table, level="CT")
    assert values == (0,) * 34 + (15, 3272)
    stock = {("5350017.01", t): values for t in review.TABLES}
    assert review._december(stock, "5350017.01", 2025) == (3272, 3272)
    assert review._december(stock, "5350017.01", 2024) == (0, 0)
    with pytest.raises(ValueError, match="aggregate"):
        review.parse_inventory(raw, table, level="CSD")
    with pytest.raises(ValueError, match="tract"):
        review.parse_inventory(inventory_fixture(table, level="CMA"), table, level="CT")
    with pytest.raises(ValueError):
        review.parse_inventory(raw, "1.2.4" if table == "1.2.3" else "1.2.3", level="CT")


@pytest.mark.parametrize("before,after", [
    ("Under Construction", "Completed"),
    ("December 2025", "November 2025"),
    ("January 2018", "January 2019"),
    ("Intended Markets - All", "Intended Markets - Rental"),
    ("Row,Apartment", "Apartment,Row"),
    ("CMHC Starts and Completions", "CMHC Market Absorption"),
    ("Feb 2023", "Jan 2023"),
    ("Mar 2023", "2023/Q1"),
    ("Jan 2024,0,0,0,0,0,\n", ""),
    ("Jan 2024,0,0,0,0,0,", "Jan 2024,0,0,0,1,0,"),
    ("Jan 2024,0,0,0,0,0,", "Jan 2024,0,0,0,-1,-1,"),
    ("Jan 2024,0,0,0,0,0,", "Jan 2024,0,0,0,**,,"),
    ("Jan 2024,0,0,0,0,0,", "Jan 2024,0,0,0,0,0,1"),
    ("Nov 2025", "December 2025"),
    ("Jan 2019", "Jan 2018"),
])
def test_inventory_rejects_table_period_order_count_and_suppression_errors(before, after):
    with pytest.raises(ValueError):
        review.parse_inventory(inventory_fixture().replace(before, after), "1.2.3", level="CT")


def start_fixture():
    return (
        "Starts by Dwelling Type by Census Tract\n"
        "2023 Intended Markets - All\n"
        ",Single,Semi-Detached,Row,Apartment,All,\n"
        "0001.00,0,0,0,0,0,\n"
        '0017.01,0,0,0,"2,304","2,304",\n'
        ',0,0,0,"2,304","2,304",\n'
        '\nNotes\n"CMA, CA and CSD definitions are based on 2021 Census Geography Definitions"\n'
        "Source,CMHC Starts and Completions Survey\n"
    )


def test_annual_control_checks_each_type_even_when_both_headlines_agree():
    sample = start_fixture()
    assert review.parse_annual(sample, 2023, "Census Tract") == {
        "0001.00": (0, 0, 0, 0, 0), "0017.01": (0, 0, 0, 2304, 2304),
    }
    shifted = sample.replace('0017.01,0,0,0,"2,304"', '0017.01,0,0,"2,304",0')
    with pytest.raises(ValueError, match="category sums"):
        review.parse_annual(shifted, 2023, "Census Tract")
    with pytest.raises(ValueError):
        review.parse_annual(sample.replace("2021 Census", "2016 Census"), 2023, "Census Tract")
    with pytest.raises(ValueError):
        review.parse_annual(sample + "0001.00,0,0,0,0,0,\n", 2023, "Census Tract")
    with pytest.raises(ValueError):
        review.parse_annual(sample.replace("0001.00", "0017.01"), 2023, "Census Tract")
    with pytest.raises(ValueError):
        review.parse_annual(sample.replace("0001.00,0", "0001.00,**"), 2023, "Census Tract")


def test_annual_municipal_control_requires_complete_year():
    sample = (
        "Starts by Dwelling Type\nJanuary - December 2023 Intended Markets - All\n"
        'Single,Semi-Detached,Row,Apartment,All,\n10,16,0,0,26,\n\n'
        "Source,CMHC Starts and Completions Survey\n"
    )
    assert review.parse_city(sample, 2023) == (10, 16, 0, 0, 26)
    for invalid in ("October", "November", "December 2024"):
        with pytest.raises(ValueError):
            review.parse_city(sample.replace("December", invalid), 2023)
    for invalid in ("**", "27", "-1"):
        with pytest.raises(ValueError):
            review.parse_city(sample.replace("26,", invalid + ","), 2023)


def test_aggregate_check_catches_offsetting_tract_errors_and_missing_controls():
    rows = {"u": (3, 9), "v": (1, 7)}
    groups = {"u": "a", "v": "b"}
    review._verify_aggregates(rows, {"m": (4, 16)}, {"u": "m", "v": "m"}, "metro")
    with pytest.raises(ValueError, match="disagree"):
        review._verify_aggregates(rows, {"a": (4, 8), "b": (0, 8)}, groups, "municipal")
    with pytest.raises(ValueError, match="Missing"):
        review._verify_aggregates(rows, {"a": (3, 9)}, groups, "municipal")


def test_invalid_export_cannot_enter_the_cache_or_replace_a_release(tmp_path, monkeypatch):
    monkeypatch.setattr(review.time, "sleep", lambda _: None)
    target = tmp_path / "raw.csv"

    def parse(text):
        return review.parse_inventory(text, "1.2.3", level="CT")

    def no_download():
        pytest.fail("unexpected network request")

    with pytest.raises(ValueError):
        review._get(target, False, lambda: "<html>error</html>", parse)
    assert not target.exists()
    with pytest.raises(FileNotFoundError):
        review._get(target, True, no_download, parse)
    first = review._get(target, False, inventory_fixture, parse)
    assert first == review._get(target, True, no_download, parse)
    assert first == review._get(target, False, no_download, parse)
    with pytest.raises(ValueError, match="separate"):
        review.collect(service.DATA, offline=True)
    with pytest.raises(ValueError, match="outside"):
        geography.build(service.DATA)


def test_monthly_requests_use_unambiguous_geographic_scope(monkeypatch):
    calls = []
    monkeypatch.setattr(review, "fetch_export_csv", lambda params: calls.append(params))
    for level, uid in [("CT", "22700500001.00"), ("CMA", "0610"), ("CSD", "3519036")]:
        review.fetch_monthly(level, uid, "1.2.4")
    assert [r["GeographyId"] for r in calls] == ["22700500001.00", "0610", "3519036"]
    assert [r["GeographyTypeId"] for r in calls] == ["7", "3", "4"]
    assert all(r["Ytd"] == "False" and r["ForTimePeriod.Month"] == "1" and
               r["ForTimePeriod.Year"] == "2018" and r["TableId"] == "1.2.4" for r in calls)


def test_adjusted_populations_and_revised_digital_footprints_are_separate():
    _, selected = review._historical_scope(review.municipal_assignments())
    assert len(selected) == 1194
    assert "5350194.01" not in selected  # Same identifier, officially adjusted.
    assert "5350017.01" not in selected  # Split tract.
    assert "5350004.00" in selected and not service.same_boundary("5350004.00")
    assert service.same_boundary("5350065.01")
    assert not service.same_boundary("5350194.01")
    assert not service.same_boundary("9999999.99")
    assert sum(map(service.same_boundary, selected)) == 340
    with pytest.raises(ValueError, match="2016 tract roster"):
        geography.verify_old_ids("1250", {"5320001.00"})


def test_publication_endpoints_match_official_counts_and_verified_legacy_scope():
    current, early = service.load_tract_construction(), service.load_legacy_starts()
    assert len(current) == 4014 and len(early) == 5970 and current.keys().isdisjoint(early)
    assert all(set(r) == service.TRACT_CONSTRUCTION_FIELDS | {"housing_starts_total"}
               for r in current.values())
    assert all(set(r) == set(service.START_FIELDS + service.INVENTORY_FIELDS) for r in early.values())
    for rows in current, early:
        for counts in rows.values():
            assert sum(counts[key] for key in service.START_FIELDS[:4]) == counts["housing_starts_total"]
    assert tuple(current["5350805.04", 2023].values())[:5] == (10, 16, 0, 0, 26)
    assert current["5350017.01", 2023]["housing_starts_apartment"] == 2304
    assert current["5350017.01", 2025]["units_under_construction"] == 3272
    assert current["5350017.01", 2025]["unabsorbed_units"] == 17
    for uid in ("5320001.00", "5350400.16"):
        assert current[uid, 2025]["units_under_construction"] == current[uid, 2025]["unabsorbed_units"] == 0
    assert not any(current["5350400.16", 2025].values())
    assert early["5350065.01", 2022]["housing_starts_apartment"] == 1261
    assert early["5350004.00", 2022]["housing_starts_total"] == 0
    assert early["5320001.00", 2018]["units_under_construction"] == 22
    assert early["5320001.00", 2022]["units_under_construction"] == 60
    assert early["5320001.00", 2022]["unabsorbed_units"] == 0
    assert ("5350194.01", 2022) not in early and ("5350017.01", 2022) not in early


def test_replay_reconciles_all_types_all_months_and_both_geographies():
    assert review.verify_release() == {
        "tract_years": 4014, "legacy_tract_years": 5970, "monthly_tract_counts": 109656,
        "monthly_controls": 1872, "annual_control_counts": 1040, "monthly_discrepancies": 169,
        "legacy_inventory_counts": 14250, "legacy_inventory_controls": 260,
    }


@pytest.mark.parametrize("fault", ["duplicate", "negative", "missing", "wrong_sum", "missing_tract", "wrong_year"])
def test_invalid_counts_rejected_even_if_file_digest_is_updated(tmp_path, monkeypatch, fault):
    lines = service.TRACT_CONSTRUCTION_PATH.read_text(encoding="ascii").splitlines()
    fields = lines[1].split(",")
    if fault == "duplicate":
        lines.append(lines[1])
    if fault == "negative":
        fields[-1] = "-1"
    if fault == "missing":
        fields[-1] = ""
    if fault == "wrong_sum":
        fields[2] = str(int(fields[2]) + 1)
    if fault == "wrong_year":
        fields[1] = "2018"
    lines[1] = ",".join(fields)
    if fault == "missing_tract":
        del lines[1:4]
    bad = tmp_path / "construction.csv"
    raw = ("\n".join(lines) + "\n").encode("ascii")
    bad.write_bytes(raw)
    with pytest.raises(ValueError, match="audited"):
        service.load_tract_construction(bad)
    monkeypatch.setattr(service, "TRACT_CONSTRUCTION_SHA256", hashlib.sha256(raw).hexdigest())
    with pytest.raises(ValueError):
        service.load_tract_construction(bad)


def test_routine_checks_stop_if_live_control_is_revised(monkeypatch):
    monkeypatch.setattr(review, "check_cma_directory", lambda: None)
    monkeypatch.setattr(review, "check_csd_directory", lambda: None)
    monkeypatch.setattr(review, "fetch_monthly", lambda _level, _area, t: inventory_fixture(t, level="CMA"))
    with pytest.raises(ValueError, match="revised"):
        review.verify_release(check_live=True)


def test_disclosed_exceptions_keep_published_values_and_exact_scope():
    assert service.inventory_discrepancies("3520005", 2023) == [{
        "level": "CSD", "geoid": "3520005", "year": 2023, "month": 12,
        "metric": "units_under_construction", "tract_sum": 66151,
        "published_total": 66141, "difference": 10,
    }]
    assert service.inventory_discrepancies("3519038", 2024)[0]["difference"] == -88
    assert service.inventory_discrepancies("3519028", 2024)[0]["difference"] == -9
    assert service.inventory_discrepancies("3520005", 2025) == []
    # Brampton has discrepancies in January to November 2023 only.
    assert service.inventory_discrepancies("3521010", 2023) == []
    assert service.inventory_discrepancies("3520005", 2026) == []
    assert service.inventory_discrepancies("3520005", 2022) == []
    for area in ("", "synthetic", "5350017.01", "9999999", "abc", "999", None):
        assert service.inventory_discrepancies(area, 2023) == []
    result = service.inventory_discrepancies("3520005", 2023)
    result[0]["difference"] = 0
    assert service.inventory_discrepancies("3520005", 2023)[0]["difference"] == 10


def test_changed_new_or_resolved_discrepancies_always_require_review(monkeypatch):
    layers = {"5350001.00": ("CT", "ct"), "535": ("CMA", "2270"), "3520005": ("CSD", "city")}
    parents = {"5350001.00": "3520005"}
    zeroes = (0,) * 36
    stock = {(uid, t): zeroes for uid in layers for t in review.TABLES}
    expected = {("CSD", "3520005", 2023, 1, "units_under_construction", 0, 1, -1)}
    monkeypatch.setattr(review, "monthly_inventory_discrepancies", lambda: expected)

    with pytest.raises(ValueError, match="controls changed"):  # Now resolved
        review.verify_stock(stock, layers, parents)
    stock["3520005", "1.2.3"] = (1,) + zeroes[1:]
    review.verify_stock(stock, layers, parents)
    stock["3520005", "1.2.4"] = (1,) + zeroes[1:]
    with pytest.raises(ValueError, match="controls changed"):  # Additional table
        review.verify_stock(stock, layers, parents)

    stock["3520005", "1.2.4"] = zeroes
    for uid in layers:
        stock[uid, "1.2.3"] = (stock[uid, "1.2.3"][0] + 1,) + zeroes[1:]
    with pytest.raises(ValueError, match="controls changed"):  # Same delta, revised observations
        review.verify_stock(stock, layers, parents)
    stock["3520005", "1.2.3"] = (None,) + zeroes[1:]
    with pytest.raises(ValueError, match="invalid"):
        review.verify_stock(stock, layers, parents)
    del stock["535", "1.2.3"]
    with pytest.raises(ValueError, match="roster"):
        review.verify_stock(stock, layers, parents)


def test_alternative_intended_market_breakdown_independently_confirms_controls():
    reference = inventory_fixture(level="CSD")
    market = (reference.replace("by Dwelling Type", "by Intended Market")
              .replace("Intended Markets - All", "Dwelling Types - All")
              .replace("Single,Semi-Detached,Row,Apartment", "Unknown,Homeowner,Rental,Condo,Co-Op")
              .replace(",0,0,0,0,0,", ",0,0,0,0,0,0,"))
    review.verify_intended_market(market, reference)
    for before, after in [
        ("December 2025", "November 2025"), ("Jan 2021", "Feb 2021"),
        ("Dec 2025,0,0,0,0,0,0,", "Dec 2025,0,0,0,1,0,1,"),
        ("Dec 2025,0,", "Dec 2025,**,"), ("Dec 2025,0,", "Dec 2025,1,"),
        ("Dwelling Types - All", "Dwelling Types - Single"), ("Rental,Condo", "Condo,Rental"),
    ]:
        with pytest.raises(ValueError):
            review.verify_intended_market(market.replace(before, after), reference)


def test_market_samples_cover_each_affected_city_with_stable_tie_breaks(monkeypatch):
    affected = {
        ("CSD", "a", 2023, 1, "units_under_construction", 3, 4, -1),
        ("CSD", "b", 2023, 12, "units_under_construction", 5, 4, 1),
        ("CSD", "c", 2024, 12, "unabsorbed_units", 6, 5, 1),
    }
    monkeypatch.setattr(review, "monthly_inventory_discrepancies", lambda: affected)
    parents = {"2": "a", "1": "a", "3": "b", "4": "b", "5": "c"}
    series = {"1": (1, 2), "2": (2, 1), "3": (1, 1), "4": (5, 0), "5": (9, 3)}
    counts = {(uid, "1.2.3"): months for uid, months in series.items()}
    assert review._market_samples(counts, parents) == {"1", "4"}


def test_reviewed_differences_cover_only_affected_areas_and_months():
    rows = service.monthly_inventory_discrepancies()
    assert {r[0] for r in rows} == {"CSD"}
    assert {r[4] for r in rows} == {"units_under_construction"}
    assert max(r[2:4] for r in rows) == (2025, 6)
    assert len({r[1] for r in rows}) == 10
    assert sum(r[3] == 12 for r in rows) == 9
    for year, month in review.MONTHS:
        # The municipal differences offset in every period. Area totals remain authoritative.
        assert sum(r[-1] for r in rows if r[2:4] == (year, month)) == 0
    assert all(r[5] - r[6] == r[7] != 0 for r in rows)
