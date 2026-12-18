"""Interpret Statistics Canada's Census Profile CL_FLAG before numeric parsing."""
import math


def observation_value(row):
    # 1 unavailable, 2 not applicable, 3 caution, 4 unreliable,
    # 5 revised, 6 confidential, 7 revised/caution, O missing.
    # Withhold caution values until the application can carry their flag.
    # Genuine unflagged zeros and revised published figures remain numbers.
    flag = str(row.get("FLAG") or "").strip()
    return row.get("OBS_VALUE") if flag in ("", "5", "r") else None


def add_observation(record, field, row, *, require_flags=True):
    """Refuse to let an ambiguous SDMX observation silently replace a value."""
    if field in record:
        raise ValueError(f"Duplicate Census observation for {record['geoid']} {field}")
    if require_flags and row.get("FLAG") is None:
        raise ValueError("Census row omitted FLAG")
    if any(key in row and row[key] != expected for key, expected in (
        ("TIME_PERIOD", "2021"), ("GENDER", "1"), ("STATISTIC", "1")
    )):
        raise ValueError("Expected total-count observations for the 2021 Census")
    value = observation_value(row)
    if value not in (None, "", "..", "x", "F"):
        number = float(str(value).replace(",", "").replace("%", ""))
        if not math.isfinite(number) or number < 0 or (field == "rent_burden_pct" and number > 100):
            raise ValueError(f"Invalid Census value for {record['geoid']} {field}")
        if field not in ("median_income", "median_rent", "rent_burden_pct") and not number.is_integer():
            raise ValueError(f"Non-integer Census count for {record['geoid']} {field}")
    record[field] = value
