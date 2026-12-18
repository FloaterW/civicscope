"""Verify CMHC metro codes independently of the short tract IDs in HMIP exports."""
import hashlib
import json
from urllib.parse import urlencode
from urllib.request import urlopen


# CMHC METCODE and Statistics Canada CMA UID are separate identifiers.
# Leading zeros are significant. "Hamilton" includes Burlington.
CMAS = {
    "2270": ("535", "Toronto"),
    "1250": ("532", "Oshawa"),
    "0610": ("537", "Hamilton"),
}
CMA_PREFIX = {code: prefix for code, (prefix, _) in CMAS.items()}
TRACT_LAYER = (
    "https://geospatial.cmhc-schl.gc.ca/server/rest/services/"
    "CMHC_APPS/HMIP_CURRENT_CAWD/MapServer/0/query"
)
CSD_LAYER = TRACT_LAYER.replace("/0/query", "/3/query")

# Independent 2021 Statistics Canada digital boundary CTUID lists. An updated
# directory needs another boundary review before any new rows can be linked.
TRACT_ID_SHA256 = {
    "2270": "55356d8256c065de6cd7d4301b7279fa39af680e9ffb2ffbab57b939e2eb3a8f",
    "1250": "f0ec84bd3e11844064399983ddfd94f883abeb8d9c9d0f71f4b1f16c7f10644a",
    "0610": "861e35b4b05d810aeb18e25644f23d882403695b4c2f7bd6459ab07bc3653ca4",
}


def verify_tract_ids(cma, short_ids):
    ids = ",".join(sorted(CMA_PREFIX[cma] + short for short in short_ids))
    if hashlib.sha256(ids.encode("ascii")).hexdigest() != TRACT_ID_SHA256[cma]:
        raise ValueError(f"CMHC area {cma} no longer matches the 2021 Census tract directory")


# 5350476.01 is Chippewas of Georgina Island First Nation, CSD 3519076.
# It lies outside CivicScope, has no 2023–25 annual construction rows and
# has no usable monthly export. Only the construction roster omits it.
OUTSIDE_CONSTRUCTION_ROSTER = {"2270": frozenset({"0476.01"})}


def verify_construction_ids(cma, short_ids):
    """Check annual starts and monthly completions against the same roster."""
    excluded = OUTSIDE_CONSTRUCTION_ROSTER.get(cma, frozenset())
    if excluded.intersection(short_ids):
        raise ValueError(f"Review the CMHC construction roster for {cma}")
    verify_tract_ids(cma, set(short_ids).union(excluded))


# A CMHC centre code, census subdivision name, and HMIP CSV type suffix
# identify a published row. Municipal identifiers are verified independently
# against CMHC's boundary service before refreshing. Brock and Scugog have
# their own centre codes. King is in Toronto's area but has no 2018–25 row.
CSD_DIRECTORY = {
    "3518001": ("2270", "Pickering", "CY"),
    "3518005": ("2270", "Ajax", "T"),
    "3518009": ("1250", "Whitby", "T"),
    "3518013": ("1250", "Oshawa", "CY"),
    "3518017": ("1250", "Clarington", "MU"),
    "3518020": ("6552", "Scugog", "TP"),
    "3518029": ("2270", "Uxbridge", "TP"),
    "3518039": ("6048", "Brock", "TP"),
    "3519028": ("2270", "Vaughan", "CY"),
    "3519036": ("2270", "Markham", "CY"),
    "3519038": ("2270", "Richmond Hill", "T"),
    "3519044": ("2270", "Whitchurch-Stouffville", "T"),
    "3519046": ("2270", "Aurora", "T"),
    "3519048": ("2270", "Newmarket", "T"),
    "3519049": ("2270", "King", None),
    "3519054": ("2270", "East Gwillimbury", "T"),
    "3519070": ("2270", "Georgina", "T"),
    "3520005": ("2270", "Toronto", "C"),
    "3521005": ("2270", "Mississauga", "CY"),
    "3521010": ("2270", "Brampton", "CY"),
    "3521024": ("2270", "Caledon", "T"),
    "3524001": ("2270", "Oakville", "T"),
    "3524002": ("0610", "Burlington", "CY"),
    "3524009": ("2270", "Milton", "T"),
    "3524015": ("2270", "Halton Hills", "T"),
}


def verify_csd_directory(payload):
    if "error" in payload or payload.get("exceededTransferLimit") or not payload.get("features"):
        raise ValueError("CMHC municipal directory failed or was truncated")
    actual = {}
    for feature in payload["features"]:
        row = feature["attributes"]
        uid = row["CSDUID"]
        if uid in actual or row["province_current_nm_en"] != "Ontario":
            raise ValueError(f"Ambiguous or non-Ontario CMHC municipality {uid}")
        actual[uid] = row["metropolitan_major_area_cde"], row["census_subdivision_current_nm"]
    if actual != {uid: (area, name) for uid, (area, name, _) in CSD_DIRECTORY.items()}:
        raise ValueError("CMHC municipality, identifier or centre code changed")


def check_csd_directory():
    params = urlencode({
        "where": "CSDUID IN (" + ",".join(f"'{uid}'" for uid in CSD_DIRECTORY) + ")",
        "outFields": "CSDUID,census_subdivision_current_nm,metropolitan_major_area_cde,province_current_nm_en",
        "returnGeometry": "false",
        "f": "json",
    })
    with urlopen(f"{CSD_LAYER}?{params}", timeout=60) as response:
        verify_csd_directory(json.load(response))


def verify_cma_directory(payload):
    """Refuse incomplete, ambiguous or changed metropolitan identities."""
    if "error" in payload or payload.get("exceededTransferLimit") or not payload.get("features"):
        raise ValueError("CMHC geography lookup failed or was truncated")
    found = {}
    for feature in payload["features"]:
        row = feature["attributes"]
        code = row["metropolitan_major_area_cde"]
        if code in found or row["province_current_nm_en"] != "Ontario":
            raise ValueError(f"Ambiguous or non-Ontario CMHC geography {code}")
        found[code] = (row["sgc_cma_ca_cde"], row["metropolitan_major_area_current_nm"])
    if found != CMAS:
        raise ValueError(f"CMHC geography mapping changed or incomplete: {found}")


def check_cma_directory():
    """Check the independent CMHC map service before any annual table import."""
    params = urlencode({
        "where": "sgc_cma_ca_cde IN ('532','535','537')",
        "outFields": "metropolitan_major_area_cde,metropolitan_major_area_current_nm,"
                     "sgc_cma_ca_cde,province_current_nm_en",
        "returnGeometry": "false",
        "returnDistinctValues": "true",
        "f": "json",
    })
    with urlopen(f"{TRACT_LAYER}?{params}", timeout=60) as response:
        verify_cma_directory(json.load(response))
