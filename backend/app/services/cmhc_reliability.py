"""CMHC Rental Market Survey observations marked grade D (use with caution).

The frozen evidence covers just the fields and geographies CivicScope displays.
A new survey or a revised flag needs source review before publication.
"""
import csv
import hashlib
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "data/cmhc_rms_cautions.csv"
SHA256 = "54528c73684141c4ace131803cb748a7ce30d446e747e1519c9b4af87038586b"


def _read_review():
    contents = PATH.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(contents).hexdigest() != SHA256:
        raise ValueError("CMHC rental caution flags differ from the reviewed records")
    index = {}
    for row in csv.DictReader(contents.decode("utf-8").splitlines(), strict=True):
        area = row["geoid"] or row["zone_name"]
        fields = index.setdefault((row["level"], area, int(row["year"])), {})
        if row["field"] in fields or row["grade"] != "d":
            raise ValueError("Invalid CMHC rental caution")
        fields[row["field"]] = float(row["value"])
    return index


REVIEWED = _read_review()


def check_cautions(level: str, area: str, year: int, observations: dict) -> None:
    """Reject changes in grade D observations, even if the value is unchanged."""
    if observations != REVIEWED.get((level, area, year), {}):
        raise ValueError(f"Review CMHC rental reliability for {level} {area} in {year}")


def caution_fields(municipality: str, result: dict) -> list[str]:
    """Only apply a warning to the same location, year, field and observed value."""
    fields = []
    for level, area in (("municipality", municipality), ("survey_zone", result["survey_zone"])):
        for field, value in REVIEWED.get((level, area, result["year"]), {}).items():
            source = result.get(f"{field}_source", result["other_rms_source"])
            if (source == "survey_zone") == (level == "survey_zone") and result[field] == value:
                fields.append(field)
    return sorted(fields)
