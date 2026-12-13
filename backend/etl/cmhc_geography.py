"""Verify CMHC metro codes independently of the short tract IDs in HMIP exports."""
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
    "CMHC_APPS/HMIP_CURRENT_CAWD/FeatureServer/0/query"
)


def verify_cma_directory(payload):
    """Refuse incomplete, ambiguous or changed metropolitan identities."""
    if "error" in payload or payload.get("exceededTransferLimit"):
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
