"""Statistics Canada 17-10-0155-01. July estimates and Census counts are different series."""
import csv
from pathlib import Path

from app.services.refresh_provenance import packaged_digest

YEARS = tuple(range(2018, 2026))
LATEST = YEARS[-1]
FILE = Path(__file__).resolve().parents[1] / "data/statcan_population.csv"
SHA256 = "3cc97f6f320b0ff366d5d7cee7dce4f6b567013fedf35f43a46f49cf525fe1f5"
SOURCE = "https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid=1710015501"


def load_population_estimates(path: Path = FILE) -> dict[str, dict[int, int]]:
    if packaged_digest(path) != SHA256:
        raise ValueError("Municipal population estimates differ from the reviewed release")
    with path.open(encoding="utf-8", newline="") as source:
        return {
            row["geoid"]: {year: int(row[str(year)]) for year in YEARS}
            for row in csv.DictReader(source, strict=True)
        }


ESTIMATES = load_population_estimates()
