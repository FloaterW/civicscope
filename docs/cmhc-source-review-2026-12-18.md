# CMHC source review, December 18, 2026

CivicScope compares 2018–2025. The [Housing Market Information Portal](https://www03.cmhc-schl.gc.ca/hmip-pimh/en)
supplies the observations. [The ETL guide](etl.md#cmhc-tract-verification)
explains how to reproduce the checks.

## Which geography does each value describe?

| Measure | Municipality | Census tract |
| --- | --- | --- |
| Average rent and vacancy | October census subdivision (CSD) observation, when published | Survey zone for 2023–25, then the parent municipality if that field is available. Earlier years use municipal values. |
| Rents by bedroom | Published CSD rent for that bedroom type | Parent municipality only |
| Rental units | Published CSD rental universe | Published tract count or missing for 2023–25. Earlier counts use a municipal allocation where possible. |
| Housing starts and completions | Calendar-year totals | Direct publication for 2023–25. Earlier years use matched tract counts, split-parent allocations or residual municipal estimates. |
| Starts by dwelling type and year-end inventories | Published when in scope | Municipal allocations where available |

An official survey estimate describes the surveyed population. It is distinct
from an allocation calculated by CivicScope. A tract can simultaneously have
a published completion count, a zone rent and no rental-unit observation.
Read the source of each field before comparing or aggregating.

## Boundary and identifier checks

The [CMHC tract directory](https://geospatial.cmhc-schl.gc.ca/server/rest/services/CMHC_APPS/HMIP_CURRENT_CAWD/MapServer/0)
and [subdivision directory](https://geospatial.cmhc-schl.gc.ca/server/rest/services/CMHC_APPS/HMIP_CURRENT_CAWD/MapServer/3)
identify the survey centre, subdivision, tract and zone. Do not infer a
metropolitan area from a short tract number. In particular, preserve the
leading zero in Hamilton's code. The loader checks the complete tract ID
set against independently obtained [2021 Census digital boundary IDs](https://geo.statcan.gc.ca/geo_wa/rest/services/2021/Digital_boundary_files/MapServer/11).

| CMHC area | HMIP code | Census prefix | Full metro tracts | CivicScope tracts |
| --- | --- | --- | ---: | ---: |
| Toronto | `2270` | `535` | 1,227 | 1,198 |
| Oshawa | `1250` | `532` | 92 | 92 |
| Hamilton, including Burlington | `0610` | `537` | 205 | 48 |
| **Total** | | | **1,524** | **1,338** |

An independent overlay of Statistics Canada's 2021 cartographic
[tracts](https://geo.statcan.gc.ca/geo_wa/rest/services/2021/Cartographic_boundary_files/MapServer/11)
and [subdivisions](https://geo.statcan.gc.ca/geo_wa/rest/services/2021/Cartographic_boundary_files/MapServer/9)
identified four previously omitted tracts. Their geometric centroids fall
outside the land polygons. The loader now uses an interior point when the
centroid cannot place a tract. Replaying the loader matched the overlay for
all 1,338 assignments.

| Tract | Parent | CMHC zone | Centroid outside parent, approximately |
| --- | --- | --- | ---: |
| `5350003.00` | Toronto | Toronto (West) | 81 m |
| `5350200.01` | Toronto | Etobicoke (South) | 169 m |
| `5350210.04` | Toronto | Etobicoke (South) | 25 m |
| `5350476.02` | Georgina | Aurora, Newmkt, Whit-St. | 115 m |

The missing `5350200.01` accounts for the entire discrepancy between the
Toronto rental stock and the previous tract sum. Its reported counts were
1,493, 1,493 and 1,492 for 2023, 2024 and 2025.

**Boundary caveat.** The current CMHC display layer shows near-complete
overlaps between `5350044.02` and `5350044.01`, and between `5350528.63` and
`5350528.62`. Statistics Canada's digital polygons for each pair have separate
interiors. CivicScope renders the Statistics Canada boundaries and joins
distinct published observations using the complete tract IDs. It never
copies a value between adjacent polygons. CMHC also cautions in its annual
construction exports that assigning new development to a tract can be
imprecise. Reconciled totals cannot rule out every within-city location error.

## Municipal rent, vacancy and rental units

The [Rental Market Survey](https://www.cmhc-schl.gc.ca/professionals/housing-markets-data-and-research/housing-research/surveys/methods/methodology-rental-market-survey)
covers qualifying privately initiated rental properties. CivicScope uses
the October Row / Apartment universe. Census shelter costs and TRREB lease
transactions measure different populations.

- Reviewed 40 additional zone-year observations in `2.1.31.3` for 2018–25,
  covering Whitby, Clarington, Burlington and both Oshawa zones. Checked
  bedroom tables separately. The zone stock totals in Oshawa reconcile
  to the municipal stock. City rents and rates come from CMHC's own CSD
  observations, avoiding the need to average reported zone estimates.
- Verified the municipal IDs, centre, Ontario location and expected CSD
  labels. The additional standalone centres are Scugog (`6552`) and Brock
  (`6048`). Municipal survey notes specify the 2016 CSD definitions for
  2018–20 and 2021 definitions from 2021.
- Read 200 municipal summary tables (`2.1.31.4`, five centres, eight years,
  total and four bedroom categories). Checked unit sums by bedroom, each
  centre's full total and 24 independent metro CSD stock exports
  (`2.1.26.4`). A missing bedroom row never supplies a rent.
- Of 25 municipalities, 24 have a published rental universe in each year.
  King lacks a CSD summary throughout the period. In 2025, 18 municipalities
  have an average rent and 13 have a vacancy rate. A suppressed vacancy can
  coexist with a rent, as in Clarington in 2024 ($1,563). Brock's published
  2025 vacancy rate is 0.0%.

**Survey precision.** CMHC advises caution with grade D estimates.
CivicScope checks [48 reviewed observations](../backend/app/data/cmhc_rms_cautions.csv)
before publishing a refresh. Across 2018–25 these include 23 municipal
vacancy rates, four all-bedroom rents and 17 rents for specific bedroom
types (five studios, four one-bedroom and eight two-bedroom). Four
survey-zone vacancy rates in the 2023–25 series also carry grade D.
In 2025 CMHC assigned that grade to the municipal vacancy rates for
Brock (0.0%) and Oakville (3.3%) and to the zone vacancy rates for
Oakville (3.3%) and Aurora, Newmkt, Whit-St. (5.4%). A reported zero gives
no guarantee that every property was occupied. The API flags an observation
when the field, year, geographic source and published value match the review.

To verify a grade, use [CMHC's Housing Market Information Portal](https://www03.cmhc-schl.gc.ca/hmip-pimh/en)
and select the Rental Market Statistics Summary, October, Row / Apartment,
Bedroom Type – Total or the bedroom type shown. The subdivision export is `2.1.31.4` and the survey
zone export is `2.1.31.3`. Each rate and average rent has its own adjacent
reliability column. The designation `d` in that column is separate from a
suppressed value (`**`). Match the applicable year, field and source.
An inherited figure uses the municipal designation, while a zone figure
uses the combination of metropolitan area and zone code.

## Tract rental coverage

For each year, the tract export (`2.1.26.6`) reconciles to all three full
metro totals, each of 44 survey zones and each of the 23 municipalities
covered by the tract boundaries. CivicScope uses 34 of those zones. The
three runtime files contain 1,338 tract-to-zone assignments, 102 zone-year
rows and 2,163 published tract-year rental counts. A missing count stays
missing, including when rents exist.

| October | Tracts with counts | Units in those tracts | Rent, zone / municipal / missing | Vacancy, zone / municipal / missing |
| --- | ---: | ---: | ---: | ---: |
| 2023 | 716 | 354,626 | 1,325 / 0 / 13 | 1,267 / 44 / 27 |
| 2024 | 722 | 364,233 | 1,325 / 0 / 13 | 1,301 / 0 / 37 |
| 2025 | 725 | 365,443 | 1,325 / 0 / 13 | 1,264 / 0 / 74 |

The 2018–22 exports contain 2–16 identifiers per metro-year that are absent
from the current tract directory. Toronto's 2020 table also fails the complete
published-total check. Those earlier years retain labeled stock estimates.
The [October 2026 pilot](phase4-cmhc.md#official-coverage) remains outside
the dashboard until construction data cover a complete calendar year.

## Construction and year-end inventories

The [Starts and Completions and Market Absorption survey methods](https://www.cmhc-schl.gc.ca/professionals/housing-markets-data-and-research/housing-research/surveys/methods/methodologies-starts-completions-market-absorption-survey)
distinguish activities from inventories. Completions sum 12 months or four
quarters. Inventory uses the December or Q4 observation. The municipal
review covered 200 starts exports, 25 completion histories, 25 construction
inventory histories and 25 absorption histories. Brock and Scugog report
quarterly. They fall outside the metropolitan Market Absorption Survey,
which covers homeowner and condominium inventory. Their 16 zero-filled
absorption observations stay null, and the refresh omits those two requests.

The review also compared all 25 municipal starts histories (`1.2.1`) with
200 annual exports (`1.1.1`). All 1,000 annual figures matched across the
four dwelling types and the total. The packaged snapshot records the
original annual source. Subsequent refreshes sum the approved monthly or
quarterly histories, saving 175 requests. The read-only annual verification
command remains available for checking a release independently.

Annual tables `1.1.1.11` and `1.1.2.11` cover starts for 2018–25 and
completions for 2018–22. All 39 available metro-year series agree with
their separately requested provincial breakdown controls. The requested
metro determines the scope of each Ontario row. For 2018–22, each year
has 1,213 direct or parent-tract matches. A zero for a whole matched
parent implies zero for its children. A positive parent total is apportioned
among its children by renter households. Remaining municipal counts use
the residual after reserving matched values. No missing count is an observed zero.
Across all 2018–22 cities, the matched totals never exceeded their
corresponding municipal controls. Every fully covered city reconciled.

### Recovery of 2023–25 completions

The nine recent annual tract tables returned archive notices. Table
`1.2.2` supplies monthly completion histories by geographic layer.
The review validates each of the 36 months and all dwelling-type sums on
the construction roster before choosing the 1,338 in-scope IDs. Only 2023–25
pass on the current geography. For example, summing the current Oshawa
tracts in 2022 yields 2,398 against the published 3,013.

| Full metro | 2023 | 2024 | 2025 |
| --- | ---: | ---: | ---: |
| Toronto | 43,139 | 42,442 | 36,063 |
| Oshawa | 2,794 | 2,390 | 1,526 |
| Hamilton | 3,575 | 3,696 | 1,907 |

One of the 1,524 Census tracts lies outside the construction roster.
The [York Region Census crosswalk](https://data-markham.opendata.arcgis.com/datasets/york%3A%3Aprofile-of-language-mother-tongue-by-dissemination-area-2021-census/explore?layer=8)
identifies `5350476.01` as Chippewas of Georgina Island First Nation,
CSD `3519076`. This is separate from the restored Georgina tract
`5350476.02`. The island ID is absent from the three annual starts
tables, its monthly history was unavailable and it lies outside CivicScope.
The full 1,524-ID geography check remains in place. The construction
checks use 1,523 IDs and never create an observation for the omitted tract.

The monthly evidence contains 54,828 tract observations, 108 independent
metro controls and 828 independent municipal controls. These checks catch
offsetting differences across two cities even when the metro sum agrees.
The annual result includes 4,014 recent tract completion
counts, including explicit zeroes. A second check compares both starts and
completions to 138 separately obtained municipality-year controls across
the 23 covered cities. For example, Toronto tract `5350017.01` recorded
zero, 770 and 206 completions in consecutive years from 2023.

Routine refreshes verify the frozen monthly snapshot, check the three live
metro histories and reconcile current annual municipal totals. Offsetting
revisions within a metro and month can escape those aggregate checks. Repeat
the full tract review for a new release, geography change or revision.

## Release and rollback

Revision `0015_cmhc_rental_zones` corrects 1,084 fields across 176 existing
municipality-year records, including the 32 restored quarterly completion
and inventory observations. Revision `0017_add_coastal_tracts` provides
the four shoreline geographies. Revision `0018_cmhc_tract_completions`
adds 27 shoreline tract-year rows and fills 4,002 existing completion cells.
Both CMHC migrations check frozen file digests and skip unmatched previous
records. Fresh installations use the current seed after migrations.

Deployment and rollback must keep code, migrations and packaged files
together. The tract rental files are read by the API at startup. A
downgrade restores previous coverage limitations, including earlier
municipal proxies and the absence of recent tract completions.
