# Verifying CMHC tract construction

Reviewed on 23 December 2026. The construction release ends in December 2025. A later rental survey or a partial construction year cannot extend that range.

## What the numbers mean

The [CMHC Housing Market Information Portal](https://www03.cmhc-schl.gc.ca/hmip-pimh/en) supplies the counts. The [Starts and Completions Survey and Market Absorption Survey definitions](https://www.cmhc-schl.gc.ca/professionals/housing-markets-data-and-research/housing-research/surveys/methods/methodologies-starts-completions-market-absorption-survey) govern their interpretation.

* Starts count dwellings begun during the calendar year. The four types are single-detached, semi-detached, row, and apartment and other. CMHC shortens that last label to `Apartment` in the CSV. It includes, among other forms, stacked townhouses and duplexes.
* Under construction counts dwellings still being built at the end of December across all intended markets. CMHC can adjust this inventory as construction changes.
* Unabsorbed counts completed, unsold homeowner and condominium dwellings at the end of December. It does not measure rental vacancies.
* The two inventories use the December observation only. Summing the monthly observations would repeatedly count units. The loader preserves published zeroes and rejects missing, suppressed, inconsistent or misaligned counts.

## Publication and controls

| Period and measure | HMIP tables | Scope and verification |
| --- | --- | --- |
| 2018–25 starts | `1.1.1.11` tracts, `1.1.1.3` Ontario row within each metro, `1.1.1` municipality | 11,694 tract-years across three metros. Each of the four types and the headline agrees with all 1,040 annual control values. All 9,984 selected tract-years match the existing official headline. |
| 2018–22 December inventories | `1.1.3.11` and `1.1.4.9` tracts, `1.2.3` and `1.2.4` area histories | 14,250 tract counts. Both inventories and all dwelling components agree with the December controls across every full 2016 metro and mapped municipality. |
| 2023–25 monthly inventories | `1.2.3` under construction and `1.2.4` completed and unabsorbed | 109,656 tract observations and 1,872 area controls. Read all 36 months for each series, then extract December for each year. The monthly history remains available even where the single-period table reports that the series was archived. |
| 2018–25 alternative inventory check | `1.9.3` under construction by intended market | The five intended-market components sum to the same total as the dwelling-type publication in all 2,496 monthly comparisons for the 23 municipalities and three metros. Both tables come from CMHC. |

The three complete survey rosters cover Hamilton, Oshawa and Toronto. They include 1,425 historical or 1,523 current tracts before the dashboard filter. The CMHC roster excludes reserve tract `5350476.01`, outside the map. Metro comparisons include the tracts outside CivicScope's municipalities. Municipal comparisons use the correct census subdivision for each vintage. Brock and Scugog are outside this tract release. The annual and December controls also agree with the existing municipal seed for every mapped municipality and year.

### Differences between the two published levels

There are **169 monthly differences** across ten municipalities, all in under-construction inventory. Every metro inventory comparison agrees. All 936 comparisons for unabsorbed inventory agree at both levels. None of the municipal differences persists beyond June 2025. The [complete monthly comparison exceptions](../backend/app/data/cmhc_inventory_discrepancies_20261223.csv) give both counts and the signed difference, calculated as the sum of tract observations minus the separately published area total.

Nine differences affect the annual dashboard.

| Municipality | December | Tract sum | CMHC municipality | Difference |
| --- | ---: | ---: | ---: | ---: |
| East Gwillimbury | 2023 | 430 | 431 | −1 |
| Markham | 2023 | 3,481 | 3,369 | +112 |
| Markham | 2024 | 3,333 | 3,245 | +88 |
| Richmond Hill | 2023 | 2,287 | 2,399 | −112 |
| Richmond Hill | 2024 | 1,688 | 1,776 | −88 |
| Toronto | 2023 | 66,151 | 66,141 | +10 |
| Toronto | 2024 | 60,476 | 60,467 | +9 |
| Vaughan | 2023 | 7,811 | 7,820 | −9 |
| Vaughan | 2024 | 9,188 | 9,197 | −9 |

The remaining affected municipalities are Aurora, Brampton, Caledon, King and Whitchurch-Stouffville. Their differences fall outside December.

For each of the ten affected municipalities we separately checked the tract with the largest sum of monthly inventory observations over 2023–25, using that sum only to select the sample. The 2023–25 observations matched the separate intended-market breakdown in all 360 comparisons. The sample comprised `5350411.08`, `5350401.18`, `5350424.13`, `5350430.07`, `5350442.06`, `5350460.01`, `5350456.01`, `5350034.02`, `5350576.65` and `5350586.02`.

CMHC cautions in its tract exports that construction in unmapped areas can cause location errors. This is a possible explanation. Neither published breakdown identifies which individual observations, if any, require correction. We retain each observed count at its own geography, report the discrepancy in the affected period and use the published city total for city figures. No residual is distributed to another tract.

## Historical geography

A repeated tract code alone cannot establish that a 2016 boundary still matches its 2021 counterpart. The annual HMIP tract roster through 2022 matches the 2016 roster, even when the notes describe newer definitions for larger areas. From 2023 the roster matches the 2021 census.

1. The 2016 digital polygons assign each of the 1,426 historical tracts, including the excluded reserve, to exactly one municipality with more than 99.9999% overlap. The 2021 GeoSuite tract-to-subdivision reference agrees with every mapped 2021 tract assignment.
2. A historical observation requires a matching identifier and municipality, plus a zero `CTadj` in [GeoSuite](https://www150.statcan.gc.ca/n1/pub/92-150-g/2021001/tbl/tbl4-1-eng.htm). The adjustment flags agree with the revised 2016 population symbol in [Statistics Canada table 98-10-0014](https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid=9810001401) for all 1,524 current metro tracts.
3. Of 1,338 mapped tracts, 1,201 have a matching 2016 identifier and municipality. Seven are adjusted, leaving 1,194 historical matches or 5,970 tract-years. Those figures refer to the original 2016 geography. The other 144 current identifiers receive no historical type or inventory values from this release. The 137 unmatched identifiers include splits and renumbered tracts. Nothing is prorated between children.
4. The strict comparison requires the two digital polygons to be topologically equal on a common 1 mm grid in NAD83 / Statistics Canada Lambert. Only 340 tracts pass the geography and polygon checks. The other 854 eligible historical matches provide earlier-area context. A cartographic revision can change the geometry without a population adjustment.

For example, `5350065.01` has matching footprints. In 2022 it recorded 1,261 apartment-and-other starts. `5350004.00` has an earlier observation on a different footprint. `5350194.01` has an adjustment flag and `5350017.01` has no earlier match. The latter recorded 2,304 apartment-and-other starts in 2023, 3,272 units under construction and 17 completed and unsold units in December 2025.

## Reproduce the checks

Run from `backend/` with the backend dependencies. The packaged verifier uses local data only. It pins reviewed file digests after normalizing CRLF to LF and independently recomputes the controls.

```sh
python -m etl.verify_cmhc_construction
python -m pytest -q tests/test_cmhc_construction.py
python -m etl.verify_cmhc_construction --check-live
```

The optional live check re-reads the geographic directories, metro starts and inventory controls, and affected municipal inventory series. It can catch revisions to those controls. A full recollection is needed to detect offsetting changes within a metro or between tracts.

For a full review start with an empty directory outside `app/data`. The downloader is sequential and waits between exports. Reuse the same directory to resume an interruption in that review. Use a new directory for each later vintage. The second command needs a complete raw cache and uses no network.

```sh
python -m etl.verify_cmhc_construction --cache ../out/construction-review
python -m etl.verify_cmhc_construction --cache ../out/construction-review --offline
```

To rebuild the historical crosswalk, install `pyogrio==0.12.1` in a separate review environment with Shapely. Supply the following unmodified Statistics Canada archives. The first four links are preserved copies from Data for Canada's Source Cooperative archive. The loader pins each input digest.

* [2016 tract boundaries](https://data.source.coop/dataforcanada/d4c-datapkg-statistical/archive/statcan/boundaries/2016/lct_000a16a_e.zip)
* [2016 municipal boundaries](https://data.source.coop/dataforcanada/d4c-datapkg-statistical/archive/statcan/boundaries/2016/lcsd000a16a_e.zip)
* [2021 tract boundaries](https://data.source.coop/dataforcanada/d4c-datapkg-statistical/archive/statcan/boundaries/2021/lct_000a21a_e.zip)
* [2021 GeoSuite](https://data.source.coop/dataforcanada/d4c-datapkg-statistical/archive/statcan/geosuite/2021/2021_92-150-X_eng.zip)
* [Census table 98-10-0014](https://www150.statcan.gc.ca/n1/tbl/csv/98100014-eng.zip)

```sh
python -m etl.cmhc_historical_geography --inputs ../out/construction-review
```

Compare the candidate CSVs, evidence, digests and any revised controls before replacing packaged data. A changed, added or resolved difference blocks the build until reviewed. The candidate differences are written in the cache for investigation. Release or revert the reviewed CSVs, checksums, controls and application changes together. The application makes no live CMHC requests.
