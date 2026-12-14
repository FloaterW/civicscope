# CMHC history and coverage review

Reviewed December 13, 2026.

## Reading a trend

The dashboard requests `GET /api/history?type=census_tract&ids=5350017.01,5350400.16`
when the user opens Historical trends. The API accepts one to six distinct IDs
at a single level, `municipality` or `census_tract`. It preserves comparison
order and returns all eight annual observations from 2018 through 2025 for
each area. An invalid request returns 422. An unknown or wrong-level ID
returns 404 for the whole request.

| Field | Period and unit | Source field |
| --- | --- | --- |
| `housing_starts_total` | January–December, dwellings | `starts_source` |
| `housing_completions` | January–December, dwellings | `completions_source` |
| `average_rent_total` | October, monthly Canadian dollars | `average_rent_total_source` |
| `vacancy_rate` | October, percent | `vacancy_rate_source` |

A missing value and its source are both `null`. A measured zero keeps its
source. Each field can have a different method in the same year.

- Construction can be official, estimated from a split parent tract
  (`estimated_parent`), or allocated from a municipality (`estimated`).
  A 2021 child of a parent with zero measured starts also has zero starts.
- Rental values can come from a municipality, a CMHC survey zone, or a
  tract's parent municipality. Check the source for each field before using
  `survey_zone`. A zone name can be present even when one rate falls back
  to a parent or is unavailable.

For example, Toronto tract `5350017.01` has 179 estimated starts in 2022,
2,304 published starts in 2023 and zero published starts in 2025. Its
2025 completions are allocated. Changes in method can affect the trend.
Census housing costs and TRREB lease transactions stay separate from CMHC
Rental Market Survey observations.

## Official coverage

The [Housing Market Information Portal](https://www03.cmhc-schl.gc.ca/hmip-pimh/en)
was checked using the [validated metro identifiers](official-data-2026-12-13.md)
for Toronto (`2270`), Oshawa (`1250`) and Hamilton (`0610`).

**Tract completions.** All nine annual exports from table `1.1.2.11` for
2023–25 returned archive notices. Both the December 2025 monthly and
year-to-date exports for Toronto returned the same notice. The
[CMHC construction workbook](https://www.cmhc-schl.gc.ca/professionals/housing-markets-data-and-research/housing-data/data-tables/housing-market-data/starts-completions-units-under-construction-geography)
and [Statistics Canada table 34-10-0154-01](https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid=3410015401)
cover larger areas. Neither provides the missing tract observations. Keep the
estimates visibly labeled until tract totals can be reconciled with independent
metro totals and the tract boundaries verified.

**October 2026 rentals.** CMHC [released the rental report on December 8](https://www.cmhc-schl.gc.ca/professionals/housing-markets-data-and-research/news-releases-reports-calendar).
The full 2026 construction year is still in progress. The dashboard keeps the
2018–25 range so the four series cover the same years. The following checks
used the Row / Apartment universe from `2.1.26.6` and the independently
requested survey-zone summary from `2.1.31.3`.

| Metro | Zones reconciled | Full metro rental units | Tract IDs matching CivicScope |
| --- | ---: | ---: | ---: |
| Toronto | 31 | 348,368 | 647 |
| Oshawa | 4 | 13,798 | 55 |
| Hamilton | 9 | 48,729 | 24 |

Every zone total reconciled. These totals include places outside CivicScope.
The 726 matching IDs alone cannot establish that CMHC used the same tract
boundaries as CivicScope's 2021 Census polygons. CMHC's export note specifies
the census geography for metropolitan areas, agglomerations and subdivisions
but leaves tracts unspecified. Keep missing tracts distinct from zero. Verify
the boundary vintage and omitted records before publishing tract rental-unit
counts. The [current](https://geospatial.cmhc-schl.gc.ca/server/rest/services/CMHC_APPS/HMIP_CURRENT_CAWD/FeatureServer/0)
and [historical](https://geospatial.cmhc-schl.gc.ca/server/rest/services/CMHC_APPS/HMIP_HISTORIC_CAWD/FeatureServer/0)
layers supply geography checks.

**Next municipal coverage opportunity.** The current municipal loader reads
Toronto's rental survey zones. The Oshawa and Hamilton exports have 40
additional zone-year rows across 2018–25 covering Whitby, Clarington,
Burlington and two Oshawa zones. Clarington's 2024 vacancy is suppressed.
Verify the annual zone-to-municipality definitions and bedroom-specific
weights before extending the loader, seed and database together. Preserve
suppression and apply the same changes to the map, comparison and history.

## Verification

From `backend`, run `python -m pytest -q tests/test_history.py tests/test_cmhc_allocations.py`.
These checks compare all four fields and sources with the comparison API for
every year, verify gaps and zeroes, and enforce a ceiling of three database
queries for municipalities and six for tracts. The tract query includes all
siblings in the relevant municipalities so selecting fewer areas never
redistributes their counts. No map geometry is requested.

The [PostGIS integration tests](../backend/tests/test_postgis_integration.py)
also exercise both levels against a freshly migrated, seeded test database.
The release check compared all 43,488 value and source pairs with the map
across 25 municipalities, 1,334 tracts, eight years and four fields.
The read-only [rental pilot](../backend/etl/pilot_cmhc_rms_tracts.py) and
[zone reconciliation](../backend/etl/verify_cmhc_zones.py) contain the
parsers and reconciliation rules used for the coverage checks.
