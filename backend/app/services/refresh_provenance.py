"""Validate source check evidence against immutable packaged artifacts."""
import hashlib
import json
from functools import lru_cache

ARTIFACTS = {
    "census": ("demo_seed.json", "statcan_ct_metrics.csv"),
    "cmhc": ("cmhc_seed.json", "cmhc_ct_metrics.csv", "cmhc_tract_zone_crosswalk.csv",
             "cmhc_zone_rms.csv", "cmhc_tract_rms.csv"),
    "transit": ("transit_scores.csv", "transit_routes.geojson", "transit_manifest.json"),
}


# Supplemental series have independent reporting periods and source controls.
# Keep them separate from the base importer to avoid marking an entire family
# as checked after a supplemental-only review (and vice versa).
SUPPLEMENTAL = {
    "population": ("statcan_population.csv",),
    "rental_survey": ("cmhc_rms_observations.csv", "cmhc_tract_zone_crosswalk.csv"),
    "construction": ("cmhc_tract_construction.csv", "cmhc_legacy_starts.csv",
                     "cmhc_construction_geography_20261223.csv", "cmhc_inventory_discrepancies_20261223.csv",
                     "cmhc_start_controls_20261223.csv", "cmhc_inventory_20261223.csv"),
}


def packaged_digest(path):
    # Git checks these text artifacts out as LF in deployment. Normalize Windows
    # working copies too, so evidence is portable without changing data values.
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


@lru_cache(maxsize=1)
def verified_sources(directory):
    # Packaged files are immutable for a process lifetime. Hash once, not on
    # every health check (the geography seed is large).
    try:
        manifest = json.loads(directory.joinpath("refresh_manifest.json").read_text(encoding="utf-8"))
        sources = manifest["sources"]
        if not isinstance(sources, dict):
            return {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    verified = {}
    for source, names in (ARTIFACTS | SUPPLEMENTAL).items():
        try:
            evidence = sources[source]
            if all(
                packaged_digest(directory.joinpath(name))
                == evidence["artifacts"][name]["sha256"]
                for name in names
            ):
                verified[source] = evidence
        except (OSError, KeyError, TypeError):
            continue
    return verified
