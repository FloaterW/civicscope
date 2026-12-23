"""Statistics Canada CSD checks, including revision, unit and year guardrails."""
import csv
import io
import json
from zipfile import ZipFile

import pytest

from app.services import population
from etl import verify_population as verify


def source_rows():
    return [
        dict(DGUID="2021A00053520005", GEO="Toronto (C), Ontario", REF_DATE=str(year),
             VECTOR="v101", VALUE=str(year + 1000), UOM="Persons", SCALAR_FACTOR="units",
             DECIMALS="0", STATUS="", SYMBOL="", TERMINATED="")
        for year in population.YEARS
    ]


def package(rows, revision="preliminary postcensal for 2025"):
    buf, body = io.BytesIO(), io.StringIO()
    writer = csv.DictWriter(body, fieldnames=rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)
    with ZipFile(buf, "w") as archive:
        archive.writestr("17100155_MetaData.csv",
                         "Population estimates, July 1, by census subdivision, 2021 boundaries " + revision)
        archive.writestr("17100155.csv", body.getvalue())
    return buf.getvalue()


def series():
    return [{"status": "SUCCESS", "object": {
        "responseStatusCode": 0, "productId": 17100155, "vectorId": 101,
        "vectorDataPoint": [
            {"refPerRaw": f"{year}-07-01", "value": year + 1000, "statusCode": 0, "symbolCode": 0,
             "scalarFactorCode": 0, "decimals": 0}
            for year in reversed(population.YEARS)
        ],
    }}]


def test_replay_both_endpoints(monkeypatch, tmp_path):
    monkeypatch.setattr(verify, "municipalities", lambda: {"3520005": "Toronto"})
    result = verify.checked_csv(package(source_rows()), json.dumps(series()).encode())
    assert result.decode().splitlines() == [
        "geoid,name,vector,2018,2019,2020,2021,2022,2023,2024,2025",
        "3520005,Toronto,v101,3018,3019,3020,3021,3022,3023,3024,3025",
    ]
    changed = tmp_path / "changed.csv"
    changed.write_bytes(result)
    with pytest.raises(ValueError, match="differ"):
        population.load_population_estimates(changed)


@pytest.mark.parametrize("change", [
    {"GEO": "Another (C), Ontario"}, {"DGUID": "2016A00053520005"}, {"VECTOR": "v102"},
    {"STATUS": "x"}, {"SYMBOL": "E"}, {"TERMINATED": "t"}, {"SCALAR_FACTOR": "thousands"},
    {"DECIMALS": "2"}, {"UOM": "Households"}, {"VALUE": "-3"}, {"VALUE": ""},
])
def test_reject_wrong_geography_or_units(change):
    rows = source_rows()
    rows[0].update(change)
    with pytest.raises(ValueError):
        verify.extract(package(rows), {"3520005": "Toronto"})


def test_reject_revision_and_duplicates():
    rows, areas = source_rows(), {"3520005": "Toronto"}
    for bad in (package(rows, "revised"), package(rows[1:]), package(rows + [rows[-1]])):
        with pytest.raises(ValueError):
            verify.extract(bad, areas)


@pytest.mark.parametrize("change", [
    {"refPerRaw": "2025-06-30"}, {"refPerRaw": "2024-07-01"}, {"value": 1},
    {"statusCode": 4}, {"scalarFactorCode": 3}, {"symbolCode": 1}, {"decimals": 1},
])
def test_reject_inconsistent_vectors(change):
    response = series()
    response[0]["object"]["vectorDataPoint"][0].update(change)
    rows = verify.extract(package(source_rows()), {"3520005": "Toronto"})
    with pytest.raises(ValueError, match="mismatch"):
        verify.reconcile(rows, response)
    with pytest.raises(ValueError, match="Incomplete"):
        verify.reconcile(rows, [])


def test_all_observations_across_api(client):
    with population.FILE.open(encoding="utf-8", newline="") as stream:
        expected = {r["geoid"]: {str(year): int(r[str(year)]) for year in population.YEARS}
                    for r in csv.DictReader(stream)}
    assert set(expected) == set(verify.municipalities())
    assert len(expected) == 25
    assert expected["3520005"]["2025"] == 3_271_830
    areas = client.get("/api/geographies?type=municipality").json()
    assert {a["geoid"]: a["metrics"]["population_estimates"] for a in areas["items"]} == expected
    assert areas["year"] == 2021
    for year in population.YEARS:
        params = {"metric": "population_estimate", "type": "municipality", "year": year}
        metrics = client.get("/api/metrics", params=params).json()
        layer = client.get("/api/map-data", params={**params, "detail": "display"}).json()
        assert layer["metadata"]["year"] == metrics["year"] == year
        assert layer["metadata"]["population_years"] == list(population.YEARS)
        assert "17-10-0155-01" in layer["metadata"]["source"]
        assert layer["metadata"]["cmhc_year"] == 2025
        totals = {uid: values[str(year)] for uid, values in expected.items()}
        assert {a["geoid"]: a["value"] for a in metrics["items"]} == totals
        assert len(layer["features"]) == 25
        for item in layer["features"]:
            feature = item["properties"]
            m = feature["metrics"]
            assert feature["value"] == m["population_estimate"] == totals[feature["geoid"]]
            assert m["population_estimate_year"] == year
            assert m["year"] == 2021
            assert m["population_estimates"] == expected[feature["geoid"]]
        assert layer["metadata"]["domain"] == {"min": min(totals.values()), "max": max(totals.values())}

    compare = client.get("/api/compare?type=municipality&ids=3520005").json()["items"][0]["metrics"]
    assert compare["population"] == 2_794_356
    assert compare["population_estimate_year"] == 2025
    assert compare["population_estimates"] == expected["3520005"]
    for route in ("metrics", "map-data"):
        for params in ({"year": 2017}, {"year": 2026}, {"type": "census_tract"}):
            assert client.get("/api/" + route, params={"metric": "population_estimate", **params}).status_code == 422
    tract = client.get("/api/geographies?type=census_tract&limit=1").json()["items"][0]["metrics"]
    assert tract["population_estimates"] is None and tract["population_estimate"] is None
