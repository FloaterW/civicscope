"""Rebuild the historical construction crosswalk from Statistics Canada releases.

Requires the verified extracts listed in docs/phase5-construction.md and
pyogrio for this one-off boundary review. Production uses only the signed-off
CSV and does not need a GIS runtime for this lookup.
"""

import argparse
import csv
import hashlib
import io
import zipfile
from pathlib import Path

from app.services.cmhc_construction import DATA, GEOGRAPHY_HEADER, GEOGRAPHY_PATH
from etl.cmhc_geography import CMA_PREFIX, verify_tract_ids
from etl.verify_cmhc_completions import municipal_assignments

# Digital boundary files all use NAD83 / Statistics Canada Lambert, in metres.
FILES = {
    "lct_000a16a_e.zip": "2e48356c87b8d5821b11ccd2aa94f9244365374d58ee96cd1690e749a4d85cf2",
    "lct_000a21a_e.zip": "6546216274f1f4979c7692aa55e3130961878340f7170a9461051e417013920b",
    "lcsd000a16a_e.zip": "1bc5638e964d07c289fcdb34553dc593dd16600ec01db16d202c1df28682dd1b",
    "2021_92-150-X_eng.zip": "37ffd61b1c4b4c8772498d52cb96e177b5da41312cc4d22cbe2b06e1bf7f0e83",
    "98100014-eng.zip": "5aeaf500722b90fbc4261ca642fc03d8b355e73396b90197985f81415e4d534f",
}
# Includes the one reserve omitted by the CMHC construction survey.
ROSTERS_2016 = {
    "2270": "96d9cd6538057d92ac4d92362ced9f580e9bffa2ef362448123743ff1c7cc38b",
    "1250": "920dfb5f559336511e915ee153252811080897a2369e1802e16722e1c3bd4396",
    "0610": "a27cdae913f665ca131d07ee635f25e09a6f29f2717a14dbce7d809bc333831b",
}


def verify_old_ids(area: str, uids: set[str]) -> None:
    digest = hashlib.sha256(",".join(sorted(uids)).encode("ascii")).hexdigest()
    if digest != ROSTERS_2016[area]:
        raise ValueError(f"Incorrect 2016 tract roster for CMHC {area}")


def _adjustments(folder: Path, current: set[str], parents: dict[str, str]) -> dict[str, str]:
    """Verify the Census adjustment flags against Table 98-10-0014, and check all CSDs."""
    flags, municipal = {}, {}
    with zipfile.ZipFile(folder / "2021_92-150-X_eng.zip") as archive:
        with archive.open("2021_92-150-X_eng/CT.csv") as stream:
            for row in csv.DictReader(io.TextIOWrapper(stream, encoding="cp1252")):
                uid = row["CTuid"]
                if uid in current:
                    if (row["CTdguid"] != "2021S0507" + uid or row["CTadj"] not in {"0", "1"}
                            or uid in flags):
                        raise ValueError(f"Invalid GeoSuite tract {uid}")
                    flags[uid] = row["CTadj"]
        reference, = (n for n in archive.namelist() if "/CSD CT Reference list " in n)
        with archive.open(reference) as stream:
            for row in csv.DictReader(io.TextIOWrapper(stream, encoding="cp1252")):
                uid = row["CMAUID_RMRIDU"] + row["CTNAME_SRNOM"]
                if uid in current:
                    if uid in municipal:
                        raise ValueError(f"Ambiguous municipality for {uid}")
                    municipal[uid] = row["CSDUID_SDRIDU"]
    scope = set(parents.values())
    if (municipal.keys() != current
            or {k: v for k, v in municipal.items() if v in scope} != parents):
        raise ValueError("GeoSuite assignments disagree with the mapped municipalities")
    revised = {}
    with zipfile.ZipFile(folder / "98100014-eng.zip") as archive, archive.open("98100014.csv") as stream:
        rows = csv.reader(io.TextIOWrapper(stream, encoding="utf-8-sig"), strict=True)
        header = next(rows)
        if "Population, 2016" not in header[6] or header[7] != "Symbols":
            raise ValueError("Census count table columns changed")
        for row in rows:
            if len(row) > 7 and row[1] in current:
                uid = row[1]
                if row[2] != "2021S0507" + uid or row[7] not in {"r", ""} or uid in revised:
                    raise ValueError(f"Invalid revised count for {uid}")
                revised[uid] = "1" if row[7] == "r" else "0"
    if flags.keys() != current or flags != revised:
        raise ValueError("GeoSuite and Statistics Canada count flags disagree")
    return flags


def _polygons(path: Path, *, cities=False):
    import pyogrio.raw
    import shapely

    columns = ["CSDUID", "CMAUID"] if cities else ["CTUID"]
    info, _, shapes, attributes = pyogrio.raw.read(str(path), columns=columns)
    if list(info["fields"]) != columns:
        raise ValueError(f"Unexpected Census columns in {path.name}")
    result = {}
    for i, uid in enumerate(attributes[0]):
        area = attributes[1][i] if cities else uid[:3]
        if area in CMA_PREFIX.values():
            polygon = shapely.from_wkb(shapes[i])
            if uid in result or not polygon.is_valid or polygon.area <= 0:
                raise ValueError(f"Invalid census boundary {uid}")
            result[uid] = polygon
    return result


def build(folder: Path) -> Path:
    """Use Census IDs and parentage to match records, independently compare footprints."""
    folder = folder.resolve()
    if folder.is_relative_to(DATA.resolve()):
        raise ValueError("Rebuild boundaries outside packaged data")
    for name, digest in FILES.items():
        if hashlib.sha256((folder / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Unreviewed Statistics Canada input {name}")

    import shapely

    old = _polygons(folder / "lct_000a16a_e.zip")
    current = _polygons(folder / "lct_000a21a_e.zip")
    for cma, prefix in CMA_PREFIX.items():
        verify_old_ids(cma, {uid for uid in old if uid.startswith(prefix)})
        verify_tract_ids(cma, {uid[3:] for uid in current if uid.startswith(prefix)})
    parents = municipal_assignments()
    flags = _adjustments(folder, set(current), parents)
    cities = _polygons(folder / "lcsd000a16a_e.zip", cities=True)
    ids = list(cities)
    index = shapely.STRtree(list(cities.values()))
    old_parents = {}
    for uid, tract in old.items():
        # A representative point can be misleading near water or a changed border.
        matches = [ids[i] for i in index.query(tract)
                   if tract.intersection(cities[ids[i]]).area / tract.area > 0.999999]
        if len(matches) != 1:
            raise ValueError(f"Missing or ambiguous historical municipality for {uid}")
        old_parents[uid] = matches[0]

    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(GEOGRAPHY_HEADER)
    for uid in sorted(set(old) | parents.keys()):
        earlier, present = old_parents.get(uid, ""), parents.get(uid, "")
        adjusted = flags[uid] if present else ""
        # Match on the same 1 mm grid as the Census service's XY tolerance.
        # Population flags alone cannot detect shifts involving unoccupied land.
        same = bool(present and earlier == present and adjusted == "0"
                    and shapely.set_precision(old[uid], 0.001).equals(
                        shapely.set_precision(current[uid], 0.001)))
        writer.writerow((uid, earlier, present, adjusted, int(same)))
    target = folder / GEOGRAPHY_PATH.name
    staged = target.with_suffix(".csv.tmp")
    staged.write_bytes(output.getvalue().encode("ascii"))
    staged.replace(target)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    result = build(parser.parse_args().inputs)
    print(result, hashlib.sha256(result.read_bytes()).hexdigest())
