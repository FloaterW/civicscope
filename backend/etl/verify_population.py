"""Reconcile StatCan's CSD download and vector service before packaging annual estimates."""
import argparse
import csv
import hashlib
import io
import json
import re
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile

from app.services.population import FILE, LATEST, YEARS
from etl.http_retry import read_with_retry

TABLE = "17100155"
BULK = f"https://www150.statcan.gc.ca/n1/tbl/csv/{TABLE}-eng.zip"
VECTORS = "https://www150.statcan.gc.ca/t1/wds/rest/getDataFromVectorsAndLatestNPeriods"


def municipalities() -> dict[str, str]:
    seed = json.loads(FILE.with_name("demo_seed.json").read_text(encoding="utf-8"))
    areas = {a["geoid"]: a["name"] for a in seed["geographies"] if a["type"] == "municipality"}
    if len(areas) != 25:
        raise ValueError("Review the set of municipalities")
    return areas


def extract(archive: bytes, areas: dict[str, str]) -> dict[str, dict]:
    rows = {}
    with ZipFile(io.BytesIO(archive)) as z:
        metadata = z.read(f"{TABLE}_MetaData.csv").decode("utf-8-sig")
        if ("Population estimates, July 1, by census subdivision, 2021 boundaries" not in metadata
                or f"preliminary postcensal for {LATEST}" not in metadata):
            raise ValueError("Review updated StatCan geography, period or revision status")
        with z.open(f"{TABLE}.csv") as raw:
            for row in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"), strict=True):
                geoid = row["DGUID"].removeprefix("2021A0005")
                if geoid not in areas or row["DGUID"] != f"2021A0005{geoid}":
                    continue
                year = int(row["REF_DATE"])
                if year not in YEARS:
                    continue
                vector = row["VECTOR"]
                if (not re.fullmatch(re.escape(areas[geoid]) + r" \([A-Z]+\), Ontario", row["GEO"])
                        or not re.fullmatch(r"v[0-9]+", vector)
                        or any(row[k] for k in ("STATUS", "SYMBOL", "TERMINATED"))
                        or (row["UOM"], row["SCALAR_FACTOR"], row["DECIMALS"]) != ("Persons", "units", "0")
                        or not row["VALUE"].isdigit()):
                    raise ValueError(f"Invalid StatCan observation for {geoid} in {year}")
                area = rows.setdefault(geoid, {"geoid": geoid, "name": areas[geoid], "vector": vector})
                if vector != area["vector"] or year in area:
                    raise ValueError(f"Inconsistent or duplicate StatCan row for {geoid} in {year}")
                area[year] = int(row["VALUE"])
    if (set(rows) != set(areas) or len({a["vector"] for a in rows.values()}) != len(areas)
            or any(set(YEARS).difference(row) for row in rows.values())):
        raise ValueError("Incomplete population coverage or duplicate StatCan vectors")
    return rows


def reconcile(rows: dict, response: list) -> None:
    expected = {(int(row["vector"][1:]), year): row[year] for row in rows.values() for year in YEARS}
    seen = set()
    for entry in response:
        series = entry["object"]
        if (entry["status"] != "SUCCESS" or series["responseStatusCode"] != 0
                or str(series["productId"]) != TABLE):
            raise ValueError("Unexpected StatCan series")
        for point in series["vectorDataPoint"]:
            date = point["refPerRaw"]
            key = (series["vectorId"], int(date[:4]))
            if (date != f"{key[1]}-07-01" or key in seen or key not in expected
                    or point["value"] != expected[key]
                    or any(point[field] != 0 for field in ("statusCode", "symbolCode", "scalarFactorCode", "decimals"))):
                raise ValueError(f"StatCan vector mismatch at {key}")
            seen.add(key)
    if seen != expected.keys():
        raise ValueError("Incomplete StatCan vector confirmation")


def checked_csv(archive: bytes | None = None, vectors: bytes | None = None) -> bytes:
    def download(request: Request):
        request.add_header("User-Agent", "CivicScope/1.0 (public data validation; https://github.com/FloaterW/civicscope)")
        return read_with_retry(request, opener=urlopen, label="statcan-csd-estimates")
    rows = extract(archive if archive is not None else download(Request(BULK)), municipalities())
    if vectors is None:
        query = [{"vectorId": int(r["vector"][1:]), "latestN": len(YEARS)} for r in rows.values()]
        vectors = download(Request(VECTORS, data=json.dumps(query).encode(),
                                   headers={"Content-Type": "application/json"}))
    reconcile(rows, json.loads(vectors))
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=["geoid", "name", "vector", *YEARS], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows[geoid] for geoid in sorted(rows))
    return output.getvalue().encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="StatCan table ZIP, downloaded when omitted")
    parser.add_argument("--vectors", type=Path, help="Independent WDS response, downloaded when omitted")
    parser.add_argument("--candidate", type=Path, help="Write a new review file instead of checking the release")
    args = parser.parse_args()
    result = checked_csv(args.archive.read_bytes() if args.archive else None,
                         args.vectors.read_bytes() if args.vectors else None)
    if args.candidate:
        with args.candidate.open("xb") as target:
            target.write(result)
    elif result != FILE.read_bytes().replace(b"\r\n", b"\n"):
        raise ValueError("Population estimates changed. Review the release before publication.")
    print(f"Reconciled {len(YEARS)} annual observations for each municipality. SHA-256 {hashlib.sha256(result).hexdigest()}")


if __name__ == "__main__":
    main()
