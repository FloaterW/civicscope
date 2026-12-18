"""Reviewed caution grades belong to individual observed fields."""
import json
from collections import Counter

import pytest

from app.api.routes import ZONE_RMS, serialize_cmhc_metric
from app.models import CmhcMetric
from app.services.cmhc_reliability import PATH, REVIEWED, check_cautions


def test_every_caution_matches_the_published_observation():
    records = json.loads(PATH.with_name("cmhc_seed.json").read_text(encoding="utf-8"))["metrics"]
    cities = {(row["geoid"], row["year"]): row for row in records}
    counts = Counter()
    for (level, scope, year), fields in REVIEWED.items():
        source = cities if level == "municipality" else ZONE_RMS
        published = {field: source[scope, year][field] for field in fields}
        assert published == fields
        check_cautions(level, scope, year, published)
        counts.update((level, field) for field in fields)
    assert counts == {
        ("municipality", "vacancy_rate"): 23, ("survey_zone", "vacancy_rate"): 4,
        ("municipality", "average_rent_total"): 4, ("municipality", "average_rent_1br"): 4,
        ("municipality", "average_rent_2br"): 8, ("municipality", "average_rent_bachelor"): 5,
    }
    with pytest.raises(ValueError, match="rental reliability"):
        check_cautions("municipality", "3518039", 2025, {})
    with pytest.raises(ValueError, match="rental reliability"):
        check_cautions("survey_zone", "Oakville", 2025, {"vacancy_rate": 3.4})


def test_caution_follows_actual_source_even_when_two_rates_are_identical():
    oakville = CmhcMetric(geoid="3524001", year=2025, vacancy_rate=3.3)
    assert serialize_cmhc_metric(oakville)["rms_cautions"] == ["vacancy_rate"]
    inherited = serialize_cmhc_metric(oakville, tract_inherited=True)
    assert inherited["rms_cautions"] == ["vacancy_rate"]
    independent = serialize_cmhc_metric(oakville, tract_inherited=True, zone_name="York")
    assert independent["vacancy_rate"] == 3.3
    assert independent["rms_cautions"] == []
    oakville.vacancy_rate = None
    assert serialize_cmhc_metric(oakville)["rms_cautions"] == []
    published = serialize_cmhc_metric(oakville, tract_inherited=True, zone_name="Oakville")
    assert published["rms_cautions"] == ["vacancy_rate"]


def test_suppressed_and_edited_values_cannot_inherit_a_caution():
    brock = CmhcMetric(geoid="3518039", year=2025, vacancy_rate=0.0)
    assert serialize_cmhc_metric(brock)["rms_cautions"] == ["vacancy_rate"]
    brock.vacancy_rate = 0.1
    assert serialize_cmhc_metric(brock)["rms_cautions"] == []
    city = CmhcMetric(geoid="3518017", year=2024, average_rent_2br=1650)
    observation = serialize_cmhc_metric(city, tract_inherited=True, zone_name="Whitby")
    assert observation["rms_cautions"] == ["average_rent_2br", "vacancy_rate"]
