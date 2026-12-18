# Census tract coverage and verification

The [2021 Census Profile](https://www12.statcan.gc.ca/census-recensement/2021/dp-pd/prof/index.cfm?Lang=E)
provides the 2016 and 2021 population counts, 2020 household income, monthly
rental shelter costs, tenant shelter-cost burden, dwelling types and household
tenure. The normalized [tract file](../backend/app/data/statcan_ct_metrics.csv)
and [source record](../backend/app/data/census_source_manifest.json) identify
the exact release. The active snapshot uses the DF_CT and DF_CSD dataflows.

## What the two layers cover

| Layer | Areas | 2021 residents |
| --- | ---: | ---: |
| Municipalities | 25 | 6,711,985 |
| Census tracts | 1,338 across 23 municipalities | 6,677,837 |
| Scugog and Brock combined | 2 municipalities without tracts | 34,148 |

A tract normally takes the municipality containing its centroid. For a
concave shoreline polygon the centroid can fall outside the land boundary.
The importer then checks an interior point. The following four additions
were reviewed against the Statistics Canada cartographic boundary layers.

| 2021 tract | Municipality | Population |
| --- | --- | ---: |
| 5350003.00 | Toronto | 457 |
| 5350200.01 | Toronto | 5,594 |
| 5350210.04 | Toronto | 10,080 |
| 5350476.02 | Georgina | 2,366 |

The 585 Toronto tracts total 2,794,356 residents. The nine Georgina tracts
total 47,642. The [coverage regression tests](../backend/tests/test_coastal_tracts.py)
check every represented municipality against its own population. The tract
summary limits CMHC aggregation to the parent municipalities represented in
the selection. Each parent contributes once.

## Missing observations

Every tract has population for both Census years. Missing fields are counted
individually. A single tract can have several withheld fields.

| Field | Missing tracts |
| --- | ---: |
| Median household income | 6 |
| Median rental shelter costs | 18 |
| Tenant shelter-cost households | 5 |
| Rent burden | 8 |
| Each dwelling type and the occupied dwelling total | 2 |
| Each tenure count | 5 |

The source CSV and database preserve nulls and published zeroes. A missing
rent burden can produce a labelled estimate at display time when rent and
income are available. Growth based on fewer than 100 residents in 2016 carries
a low-confidence flag. Suppressed components stay out of tenure ratios and
dwelling-type subtotals.

## Reproduce a source check

From the backend directory, use a new destination for every candidate.
The refresh works in an isolated copy and leaves the live database unchanged.

```sh
python -m etl.refresh_candidate --source census --output ../out/census-candidate
python -m etl.record_source_check --source census --candidate ../out/census-candidate
python -m pytest -q tests/test_coastal_tracts.py tests/test_census_flags.py tests/test_census_corrections.py
```

A changed extract needs review. Check all requested identifiers, source flags,
year, row counts, the CSV, the geometry assignments and each city's population
before accepting it. A boundary-only refresh preserves official metrics and
stops if the identifier set changes. See [ETL operations](etl.md).

Production startup refuses conflicting packaged data. Apply reviewed migrations
to an existing database. Migration 0017 inserts only missing shoreline rows for
the official parent boundaries, records the inserted identities, and preserves
subsequent custom edits on rollback. Fresh databases load the packaged seed
after migration. Reserve forced reseeding for disposable development data.
