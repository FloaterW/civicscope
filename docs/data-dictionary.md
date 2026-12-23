# Data dictionary

Use the [reporting guide](phase5-reporting.md) to choose a view or export.
This reference covers the **December 23, 2026** release. Use each series’
reference period when comparing observations across releases.

| Series | Reference period | Coverage |
| --- | --- | --- |
| Statistics Canada Census Profile | 2021, with 2016 population and 2020 income | 25 municipalities and 1,338 census tracts |
| Statistics Canada population estimates | July 1 each year, 2018–2025 | 25 municipalities on 2021 boundaries. The 2025 estimates are preliminary. |
| [CMHC Rental Market Survey](phase5-rentals.md) | October each year, 2018–2026 | Municipalities, with direct tract and survey-zone data from 2023 where published |
| [CMHC construction](phase5-construction.md) | Calendar years 2018–2025 and December inventories | Municipalities and tracts. Earlier tract geography varies. |
| [Transit schedules](phase5-transit.md) | December 13–19, 2026 in Toronto time | 1,338 tracts, nine operators |
| [TRREB reports](phase4-trreb.md) | Monthly resales January 2020–November 2026, full years 2020–2025, apartment leases Q1 2020–Q3 2026 | Municipal reporting areas where covered. Census boundary equivalence is unverified. |

## geographies

| Field | Meaning |
| --- | --- |
| `id` | Internal database primary key. |
| `geoid` | String identifier. Municipalities use the 2021 census subdivision ID (CSDUID), e.g. Toronto `3520005`. Tracts use the census tract ID (CTUID), e.g. `5350001.00`. Preserve trailing zeroes. |
| `name`, `type` | Display name and level, either `municipality` or `census_tract`. |
| `county`, `state` | Upper-tier region for municipalities or assigned municipality for tracts. The province is `ON`. |
| `geometry`, `geom` | Stored GeoJSON and its GiST-indexed PostGIS geometry in EPSG:4326. The polygon signature identifies the matching display layer. |
| `bbox`, `geometry_source` | Bounding box for selecting an area and a description of its boundary source. |

The map uses Statistics Canada’s 2021 cartographic boundaries. The tract loader
uses the centroid when inside the tract and an interior point otherwise.
Tract populations reconcile to 23 municipality counts. **Brock and Scugog
appear only in the municipal view.** See the [coverage checks](tract-metric-upgrade.md).

## metrics

These fields appear in the API’s `metrics` object. Monetary amounts are in
Canadian dollars. A missing numeric observation is `null`. A measured zero is
a value.

| Field | Meaning |
| --- | --- |
| `geoid`, `year` | The stored row joins to `geographies.geoid`. The serialized `metrics.year` is the Census year, 2021. |
| `population`, `previous_population` | 2021 count and the comparable 2016 count reported in the 2021 Census Profile. |
| `population_growth_pct` | Percentage change over the entire 2016–2021 interval. |
| `population_estimates`, `population_estimate`, `population_estimate_year` | On municipalities, a year-to-count map, the selected July 1 count and its year. All three are null on tracts. |
| `median_income` | Median total household income before tax in 2020. |
| `median_rent` | Median monthly shelter costs for rented dwellings in the 2021 Census, including applicable utility charges. |
| `renter_households` | Renter count in the shelter-cost population. Also used to weight some historical tract allocations. |
| `rent_burden_pct` | Share of tenant households spending at least 30% of before-tax income on shelter. The database stores only the published percentage or null. The API can supply a labelled estimate when the figure is missing. |
| `rent_to_income_ratio`, `affordability_index` | Area-level calculations from two medians. They cannot tell how many individual households meet the affordability threshold. |
| `dwellings_*` | Occupied private dwellings and selected structural types. Census rounding, suppression and omitted categories can affect sums. |
| `owner_households`, `tenure_renter_households` | Counts from the same tenure population. The renter count can differ from `renter_households`. See the [tenure review](census-tenure-correction-2026-09-24.md). |

### July population estimates

[Statistics Canada table 17-10-0155-01](https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid=1710015501)
adjusts for census coverage and demographic change. Compare July estimates
to July estimates. For example, Toronto’s **2021 Census count was 2,794,356**
and its **July 1, 2021 estimate was 2,917,666**. The difference does not
measure growth between the two dates. Annual change in the profile compares
successive July estimates. The first year, 2018, has no prior year in this series.

`GET /api/map-data?type=municipality&metric=population_estimate&year=2024`
selects a July estimate. The year defaults to 2025. The map and
`/api/metrics` reject tract requests and unsupported years for this metric.
For `/api/compare`, read the desired entry in `metrics.population_estimates`.
Its request year selects CMHC data. The [packaged population table](../backend/app/data/statcan_population.csv)
contains 200 estimates. The [verifier](../backend/etl/verify_population.py)
checks all 25 subdivision IDs and compares the table download with Statistics
Canada’s vector service.

## Field-level provenance (`data_quality`)

`metrics.data_quality` describes individual fields. The map’s
`metadata.data_quality.metric_status` summarizes the selected measure across
the features with values. A map badge cannot identify the source of a
particular tract. Use the field’s own source for that.

| Status | Meaning |
| --- | --- |
| `official` | Published value from the named provider. Statistics Canada’s July estimates are official estimates. |
| `derived` | Calculation from source inputs, such as growth or transit access. |
| `estimated` | CivicScope estimate, such as the rent-burden fallback or a tract allocation. The map also uses this status for inherited municipal figures. The field source distinguishes these cases. |
| `unavailable` | No value available. |
| `low_confidence` | Growth calculated with a 2016 population of 1–99 people. The value remains on the feature and is excluded from the map scale. |
| `zone`, `mixed` | Map summaries for zone coverage or several source classes. Missing values alone do not turn a zone map into a mixed map. |

## Formulas

| Measure | Calculation |
| --- | --- |
| `rent_to_income_ratio` | `12 × median_rent / median_income`, rounded to four decimal places and displayed as a percentage |
| `affordability_index` | `100 × 0.30 / rent_to_income_ratio`, rounded to one decimal. At 100, annualized median rent equals 30% of median income. Higher scores mean greater affordability. |
| `population_growth_pct` | `100 × (population − previous_population) / previous_population`, rounded to one decimal |
| Estimated `rent_burden_pct` | `18 + (rent_to_income_ratio − 0.20) × 150`, clamped to 12–65 and rounded to one decimal. Used only when the published percentage is missing and the ratio is available. |

A missing input or nonpositive denominator leaves the corresponding result
empty. The [tract Census file](../backend/app/data/statcan_ct_metrics.csv)
has all 1,338 population pairs. It preserves eight missing burden percentages,
18 missing rents, six missing incomes and five missing shelter-cost renter
counts. Each dwelling field has two gaps and each tenure count has five.
All eight missing burden figures also lack median rent, so the fallback
cannot fill those gaps in this release.

For boundary and Census loading, see the [ETL guide](etl.md). Use reviewed
migrations in production with `SEED_ON_STARTUP=false`. A forced reseed can
erase custom data.

## cmhc_metrics

The map and comparison combine database records with reviewed survey and
construction files. Use `rental_year` and `construction_year` for the dates.
On maps, `metadata.rental_years`, `metadata.available_years` and
`metadata.population_years` list the October survey, complete construction
and July estimate years respectively.

- A 2026 CMHC request has October figures only. `construction_year` and
  construction values are null. A 2025 CMHC request uses 2025 for both series.
- A non-CMHC map with `latest_rentals=true`, or a comparison with that flag
  and no year, pairs October 2026 with construction in 2025. A single
  `year` or `cmhc_year` cannot describe both periods.
- The trend period is independent. TRREB transactions, Census shelter costs
  and transit service dates have their own calendars.

### Measures and source fields

The map and comparison support the following 15 CMHC measures. History
returns the four standard measures by default. Extended history adds the
other eleven. Each value has one corresponding source field.

| Value | Unit and period | Source field | History |
| --- | --- | --- | --- |
| `vacancy_rate` | Percent vacant and immediately available in October | `vacancy_rate_source` | Standard |
| `average_rent_total` | Monthly rent, all bedroom types in October | `average_rent_total_source` | Standard |
| `housing_starts_total` | Dwellings started during the year | `starts_source` | Standard |
| `housing_completions` | Dwellings completed during the year | `completions_source` | Standard |
| `average_rent_bachelor` | Monthly bachelor rent in October | `average_rent_bachelor_source` | Extended |
| `average_rent_1br` | Monthly one-bedroom rent in October | `average_rent_1br_source` | Extended |
| `average_rent_2br` | Monthly two-bedroom rent in October | `average_rent_2br_source` | Extended |
| `average_rent_3br_plus` | Monthly rent for three or more bedrooms in October | `average_rent_3br_plus_source` | Extended |
| `rental_universe` | Units in the October survey population | `rental_universe_source` | Extended |
| `housing_starts_single` | Single-detached dwellings started during the year | `housing_starts_single_source` | Extended |
| `housing_starts_semi` | Semi-detached dwellings started during the year | `housing_starts_semi_source` | Extended |
| `housing_starts_row` | Row dwellings started during the year | `housing_starts_row_source` | Extended |
| `housing_starts_apartment` | Apartment and other dwellings started during the year | `housing_starts_apartment_source` | Extended |
| `units_under_construction` | Dwellings still being built at the end of December | `units_under_construction_source` | Extended |
| `unabsorbed_units` | Completed, unsold homeowner and condominium dwellings at the end of December | `unabsorbed_units_source` | Extended |

A missing value has a null source. A published zero keeps its source.
On tract rows the legacy `rms_surveyed` flag describes the parent
municipality. To check for a 2023–2026 tract survey row, look for
`rental_universe_source` equal to `official`. For a specific rent or
vacancy rate always check that field’s own source. CMHC can publish the
stock count while withholding one or more rents.

`allocated` on a map or comparison row means at least one count was
allocated. It does not classify every value in that row. The older
`availability_rate` and `turnover_rate` fields have no observations
in this release and are outside the 15 history series.

### History API

```http
GET /api/history?type=municipality&ids=3520005,3524001
GET /api/history?type=census_tract&ids=5350004.00,5350017.01&detail=extended
```

Specify one level and one to six unique IDs in display order. Malformed,
duplicate or repeated parameters for `type`, `ids` or `detail` return 422.
An unknown or wrong-level area returns 404 for the request. The response
lists `years` (2018–2026), `construction_years` (2018–2025) and ordered
`items`. Each item carries `geoid`, `name`, `type`, `county` and one
`observations` entry per year, including years with missing values.

- Omitting `detail` preserves the `detail=standard` response. Each observation
  includes `year`, the four standard value/source pairs, `survey_zone`,
  `construction_boundary_match`, the two same-building change fields and
  `rms_grades`, `rms_cautions`, `rms_suppressed` for the applicable measures.
- The dashboard requests `detail=extended`. This adds the eleven value/source
  pairs marked Extended above and `inventory_discrepancies`. The same reliability
  and suppression fields then also cover rents by bedroom. The 2026 row keeps
  construction counts and sources null, with an empty discrepancy list.
- `scope=local` is a dashboard link setting. The API returns available
  geographic context. To reproduce the filter on tracts, keep only
  `official` sources. For 2018–2022 construction also require
  `construction_boundary_match` to be true. Apply these rules to both years
  before calculating change.

### Interpreting the rental fields

CMHC surveys privately initiated row and apartment properties with at least
three rental units on the market for at least three months. The average
covers occupied and vacant units. Survey stock counts units in that market.
It excludes secondary-market condo rentals and social and affordable housing.
See [survey definitions, sources and coverage by year](phase5-rentals.md).

| Field or code | Interpretation |
| --- | --- |
| `municipality` | Published municipal rent or vacancy shown for that municipality. |
| `official` | Direct tract rent or vacancy, or a published stock count at the requested level. |
| `survey_zone`, `inherited_municipality` | A tract displays the rent or vacancy for its CMHC zone or parent municipality. A zone can span municipalities. `survey_zone` on the row names the zone. Check each field’s source before attributing a value to it. |
| `estimated` | Tract stock allocated from the municipality in 2018–2022. |
| `rms_grades`, `rms_cautions` | Grades follow the source supplying each displayed estimate. A is excellent, B very good, C good and D poor. The caution list names the D fields. A missing grade does not imply high precision. |
| `rms_suppressed` | Fields CMHC withheld for the requested area. A suppressed tract rent can have a visible zone value. An absent survey row contributes no suppression flags. |
| `same_sample_rent_change_pct`, `same_sample_rent_change_status` | CMHC municipal change for buildings surveyed in consecutive Octobers. `published` has a numeric percentage. `not_significant` (`++`) and `suppressed` (`**`) have null values. Both fields are null for tracts and absent municipal rows. |

The dashboard checks the tract, zone and parent municipality separately
for each rent and vacancy field in 2023–2026. For 2018–2022, wider-area
figures come from the parent municipality. Use the specific bedroom source
instead of the older shared `other_rms_source`. In 2026, 727 tracts had
published stock, 197 a direct average rent and 164 a direct vacancy rate.
Stock has no fallback from 2023 onward. A tract with no published stock
stays blank. King has no published municipal survey row in 2018–2026.
The 2018 same-building change, where available, compares 2018 with 2017.

### Interpreting the construction fields

The [construction review](phase5-construction.md) lists the primary tables,
boundary comparisons and differences between published totals.

- Brock and Scugog are outside the Market Absorption Survey coverage here.
  Their municipal unabsorbed counts are unavailable in all eight years.
- All 1,338 tracts have direct starts, completions, starts by type and both
  inventories for 2023–2025. The four start types appear together only when
  they sum to the official total. The apartment category includes other forms
  such as stacked townhouses and duplexes.
- For 2018–2022, 1,194 tracts have a reviewed historical match for starts by
  type and inventories. Of these, 340 have identical 2016 and 2021 boundaries.
  `construction_boundary_match` is true for those 340, false for other older
  tracts and null where the historical test does not apply. The remaining
  144 tracts lack historical type and inventory values. Those fields are
  never allocated. Historical totals for starts and completions have
  separate coverage, including split-parent observations.
- For total starts and completions, `official` includes a measured zero for
  an entire parent tract. `estimated_parent` indicates an allocation from a
  split parent tract. `estimated` indicates a municipal allocation. The
  allocator reserves published counts, then distributes any positive residual
  among uncovered sibling tracts by renter-household share using largest
  remainders. Allocated zeroes retain their estimation label.
- `inventory_discrepancies` lists applicable December differences by
  `level`, `geoid`, `year`, `month`, and `metric`. The signed `difference`
  equals `tract_sum − published_total`. The release has nine December
  discrepancies, all for units under construction in 2023 or 2024.
  Each geography keeps its published count. The city total takes precedence
  for a city question.

## Transit snapshot

The [transit manifest](../backend/app/data/transit_manifest.json) records
the dates, checksums and coverage for TTC, MiWay, GO Transit, Brampton
Transit, Durham Region Transit, UP Express, Oakville Transit, Milton Transit
and York Region Transit. All nine configured operators are included.
The [transit review](phase5-transit.md) explains the 629-route service
week, feed sources and the effect of adding two agencies.

- `transit_route_count` counts each operator and route ID once if a passenger
  stop lies inside a tract or within 800 metres of its polygon on any service
  day. The method `routes-within-800m-service-week-v4` applies calendar
  exceptions. At least one trip must permit boarding or alighting. On-request
  stops qualify. All active branches contribute stops, while the overlay
  draws one representative shape per route.
- `transit_score` scales the 10th and 90th percentiles across all 1,338 tracts,
  including zero counts, to 0 and 100. This release uses 4 and 23 routes.
  Scores are clamped to 0–100 and rounded to one decimal. A score of
  zero can mean up to four routes. Both transit fields are derived and
  tract-only. They measure scheduled route availability. Frequency, walking
  distance, travel time and actual service delivered are outside the measure.
