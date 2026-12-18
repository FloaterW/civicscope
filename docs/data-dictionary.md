# Data Dictionary

## geographies

| Column | Meaning |
| --- | --- |
| `id` | Internal primary key. |
| `geoid` | Stable geography identifier. Municipality rows use official 2021 CSDUID values such as `3520005` for Toronto. Census tract rows use official CTUID values such as `5350001.00`. |
| `name` | Display name. |
| `type` | Geography type: `municipality` or `census_tract`. |
| `county` | Region-like display field. Municipality rows store upper-tier region names; census tract rows store the assigned parent municipality. This column is retained from the original schema and should be renamed to `region` or split into parent fields in a future migration. |
| `state` | Province/region code, currently `ON`. |
| `geometry` | Stored GeoJSON geometry retained for provenance, portability, and seed loading. |
| `geom` | Native PostGIS geometry in EPSG:4326, backfilled from `geometry` and indexed with GiST. Its polygon signature identifies the matching display layer. |
| `bbox` | Bounding box used by the frontend when selecting a geography. |
| `geometry_source` | Human-readable provenance note. |

## metrics

| Column | Meaning |
| --- | --- |
| `geoid` | Joins to `geographies.geoid`. |
| `year` | Metric vintage. |
| `median_income` | Median household income in dollars. |
| `median_rent` | Median monthly gross rent in dollars. |
| `population` | Official 2021 Census population count. |
| `previous_population` | Official 2016 population count reported for comparison in the 2021 Census Profile. |
| `renter_households` | Renter household count used as a weight. |
| `rent_burden_pct` | Percent of tenant households spending 30 percent or more of income on shelter costs. Stored as the **official** Statistics Canada 2021 Census Profile value, or **null** when Statistics Canada suppressed it. No estimate is ever persisted to the database. When the official value is missing the API returns a clearly-labeled **estimate** derived from rent and income (see Field-level provenance). |
| `affordability_index` | Derived score where 100 equals the 30 percent rent-to-income threshold; higher is more affordable. Computed from median rent and income, not a published Statistics Canada value. |
| `dwellings_*`, `owner_households`, `tenure_renter_households` | Official dwelling-type and tenure counts for both municipalities and census tracts, subject to Census rounding and suppression. `tenure_renter_households` uses the same tenure universe as `owner_households`; it is distinct from the renter count used for shelter-cost measures. Missing values remain null. |

## Field-level provenance (`data_quality`)

Every serialized `metrics` object includes a `data_quality` map giving the provenance of each census field so the UI never implies an estimated or missing number is official:

| Status | Meaning | UI treatment |
| --- | --- | --- |
| `official` | Published Statistics Canada 2021 Census Profile value. | Shown plainly. |
| `derived` | Calculated from published inputs, such as affordability, rent-to-income, population growth, or transit access. | Shown with a derived indicator and formula/source explanation. |
| `estimated` | Official value was suppressed; a labeled fallback was computed (currently only `rent_burden_pct`). | Value shown with an "est." flag and an explanatory note. |
| `unavailable` | Suppressed/missing and not estimable; value is null. | Rendered as "Not available". |
| `low_confidence` | Derived value off an unreliable base (currently `population_growth_pct` where the 2016 base population is below 100). | Value shown with a caution flag and note. |

The map badge uses `data_quality.metric_status` for the selected metric.
It reports `official`, `derived`, `estimated`, `mixed`, `zone` or `unavailable`.
CMHC maps classify the sources actually shown. A zone-only map stays
`zone` when some tracts have no value. A `mixed` status indicates more
than one source class among the values shown.

## Formulas

`rent_to_income_ratio = (median_rent * 12) / median_income`

`affordability_index = 100 * (0.30 / rent_to_income_ratio)`

`population_growth_pct = ((population - previous_population) / previous_population) * 100`

When the prior (2016) base population is below 100, the result is flagged `low_confidence`: a handful of GTA tracts were largely undeveloped in 2016, so an ordinary increase becomes an extreme percentage that must not be read as a stable trend.

`rent_burden_pct` estimated fallback (used only when the official value is suppressed, and always labeled `estimated`):

`estimate = clamp(18 + (rent_to_income_ratio - 0.20) * 150, 12, 65)`

Municipal geometries in the seed data come from Statistics Canada 2021 cartographic census subdivision boundaries filtered to GTA municipalities. They can now be refreshed with `backend/etl/load_geo.py`.

Packaged seed metrics use official Statistics Canada 2021 Census Profile values for the selected GTA municipalities. Refresh them with `backend/etl/load_census.py --update-seed`, or refresh the database directly with `backend/etl/load_census.py --official-gta`.

The 1,338 tracts use Statistics Canada 2021 cartographic boundaries. `backend/etl/load_tracts.py` assigns a municipality using the centroid where it lies inside the tract, with an interior point fallback for concave shapes and holes. The counts reconcile to the 2021 population of all 23 municipalities with tracts. Brock and Scugog appear only in the municipal view. See the [coverage checks](tract-metric-upgrade.md).

The 1,338 rows of `backend/app/data/statcan_ct_metrics.csv` preserve Census Profile suppression. The December 18, 2026 check found eight missing rent burden figures, 18 missing median rents, six missing median incomes and five missing renter household counts. Both population fields are complete. Each dwelling-type field has two gaps. Owner and renter tenure counts each have five. A calculated or estimated display value never overwrites a missing source observation.

From `backend/`, run `python -m etl.load_tract_census --from-csv app/data/statcan_ct_metrics.csv` to sync the packaged seed. Use `--generate-csv` with an isolated `--output` path to build a candidate. Development volumes can refresh from the package. Keep `SEED_ON_STARTUP=false` in production and apply reviewed migrations. Unexpected drift during a production seed check requires investigation. A forced reseed can erase custom data.

## cmhc_metrics

Municipal observations are stored by municipality and year. Construction
counts cover a calendar year, inventory uses the final month or quarter,
and the rental survey describes October. [The source review](cmhc-source-review-2026-12-18.md)
gives the table IDs, population definitions and verification totals.

| API field | Meaning |
| --- | --- |
| `starts_source`, `completions_source` | `official` for a published count or a measured zero across a whole parent tract, `estimated_parent` for a nonzero split-parent allocation, `estimated` for a residual municipal allocation. |
| `vacancy_rate_source`, `average_rent_total_source` | `municipality` for an observed city value, `survey_zone` for a wider zone or `inherited_municipality` for a parent city's value shown on a tract. Each field is checked independently. |
| `rental_universe_source` | `official` for a published municipal or tract stock count, `estimated` for an earlier municipal allocation, null for a missing count. Only map and comparison records include rental stock. |
| `other_rms_source` | Geographic context for rents by bedroom. Tracts use their parent municipality. |
| `rms_cautions` | List of fields CMHC marked grade D for this observation. The grade follows the actual rental geography. Use these values with caution. History returns warnings for average rent and vacancy only. An empty list does not establish statistical precision. |

A missing individual observation has a null value and null source.
`/api/history` returns starts, completions, average rent and vacancy only.
The record's `allocated` flag describes how the tract record was built.
Use the individual field source to interpret each value.

All 1,338 tracts have published starts and completions in 2023–25. For
2018–22, each year has 1,213 direct or parent-tract matches. A deterministic
largest-remainder allocation distributes a positive municipal residual
after reserving published counts. Estimated counts remain labeled even
when they equal zero.

For 2023–25, 34 CMHC survey zones supply October average rent to 1,325
tracts in each year. The corresponding zone vacancy coverage is 1,267,
1,301 and 1,264 tracts. Missing rates use a disclosed municipal fallback
where available. CMHC published tract rental stock for 716, 722 and 725
tracts respectively. Other recent tracts remain missing for this count.

## Transit snapshot

`app/data/transit_manifest.json` records the packaged GTFS method, buffer distance,
coverage status, included and missing agencies, build timestamp, feed timestamps when
known, and SHA-256 checksums for the route and score artifacts. The December 13–19,
2026 snapshot includes all seven configured agencies (TTC, MiWay, GO Transit,
Brampton Transit, Durham Region Transit, UP Express and Oakville Transit). Other GTA operators remain outside
this measure. Transit fields are `derived`.

`routes-within-800m-service-week-v4` counts each distinct agency and route ID
with a passenger stop inside or within 800 metres of a tract on at least one of seven
consecutive Toronto service dates. Calendar exceptions can add or remove trips.
At least one trip must permit boarding or alighting at the stop. An on-request
stop counts. Timing points prohibiting both actions do not count.
The score maps the 10th and 90th percentiles across all supported tracts,
including zero counts, to 0 and 100 and clamps values outside this range.
It measures route availability. It does not estimate walking distance, frequency,
travel times or actual service delivered. The map shows one representative shape
per route. All active trip variants contribute stops to the count.

See the [December 18 review](transit-review-2026-12-18.md) for coverage,
the change in percentile thresholds, previous methods and validation results.
