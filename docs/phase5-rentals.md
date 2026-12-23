# CMHC rental observations

The October 2026 [Rental Market Survey](https://www.cmhc-schl.gc.ca/professionals/housing-markets-data-and-research/housing-data/data-tables/rental-market/rental-market-report-data-tables) was released on December 8, 2026. CivicScope keeps October surveys and December construction reports on separate calendars. A dashboard showing the latest figures can pair October 2026 rents with calendar-year 2025 construction. A request for 2026 alone leaves construction blank.

## Reading the figures

These monthly rents cover CMHC’s primary rental market for row houses and apartments. The survey samples privately initiated properties with at least three rentals available on the market for at least three months. It excludes social and affordable housing. Average rent includes both vacant and occupied units. A signed lease, an advertised asking rent and the Census median measure different things. See [CMHC’s survey methodology](https://www.cmhc-schl.gc.ca/professionals/housing-markets-data-and-research/housing-research/surveys/methods/methodology-rental-market-survey).

For year-over-year movement, CMHC compares buildings present in both survey samples. Changes in the mix of buildings affect the two all-building averages. Toronto’s municipal average fell from $1,916 in October 2025 to $1,906 in October 2026. Over that period, CMHC reported a **1.0% increase** in the matched buildings, graded A. CivicScope displays [CMHC’s published change](https://www03.cmhc-schl.gc.ca/hmip-pimh/en/TableMapChart/TableMatchingCriteria?CategoryLevel1=Primary+Rental+Market&CategoryLevel2=%25+Change+of+Average+Rent&ColumnField=2&GeographyId=2270&GeographyType=MetropolitanMajorArea&RowField=22) only for municipalities.

- `published` carries the provider’s numeric change and reliability grade. The 2018 point compares 2018 with 2017.
- `not_significant` preserves CMHC’s `++`. The survey could not distinguish the change from zero.
- `suppressed` preserves `**`. CMHC withheld the result for reliability or confidentiality reasons.
- A missing survey row leaves both the change and its status empty. Census tracts also leave both empty.

The 225 municipal periods from 2018 through 2026 contain 115 numeric changes, 27 non-significant results, 74 suppressed results and nine missing rows. King has no published survey row in this series. Numeric zeroes remain zeroes.

## Geography and coverage

Each tract has its own lookup for average rent, rent in each bedroom category and the vacancy rate. The lookup checks the tract, then its CMHC survey zone, then the parent municipality. If all three lack a figure, the field stays empty. The per-field source identifies which area supplied the number. A zone can span municipalities, so a zone figure describes the wider survey area.

The `rms_grades` map describes each displayed estimate. CMHC rates A as excellent, B as very good, C as good and D as poor. `rms_cautions` lists the D grades. `rms_suppressed` records which rates or rents CMHC withheld for the selected geography. A tract can have a withheld rent and a visible zone rent at the same time. An omitted tract has no suppression flags. For example, Toronto tract `5350004.00` had a direct average rent of $1,502 and vacancy of 3.2% in October 2026. Its three-bedroom-or-larger rent was withheld at both tract and zone levels, so the $2,343 figure describes the municipality.

The counts below cover **directly published tract observations** among CivicScope’s 1,338 tracts. Each bedroom column counts tracts with a reported average rent for that unit type.

| October | Stock | Units in stock | Vacancy | Average rent | Bachelor | 1 bed | 2 beds | 3+ beds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2023 | 716 | 354,626 | 174 | 198 | 67 | 179 | 189 | 91 |
| 2024 | 722 | 364,233 | 163 | 196 | 61 | 169 | 178 | 86 |
| 2025 | 725 | 365,443 | 170 | 187 | 69 | 171 | 171 | 82 |
| 2026 | 727 | 370,625 | 164 | 197 | 66 | 173 | 184 | 79 |

In October 2026, 611 tracts had no published survey row. Of the 727 reported tracts, CMHC withheld 530 average rents and 563 vacancy rates. Among published values, 12 direct average rents and 35 direct vacancy rates carry grade D. CivicScope shows wider-area context separately. For 1,128 tracts the rent comes from the zone, and for 1,161 the vacancy rate comes from the zone. Thirteen tracts lack each measure.

Survey stock has no fallback in 2023–26. Only published counts are included. Municipal stock totals 370,874 units in 2026, including 249 units in Brock and Scugog, where CivicScope has no tract layer. In 2018–22 the dashboard labels allocated tract stock as estimated and shows available municipal rents and vacancy as wider-area context. These historical figures do not establish a time series on a constant tract boundary.

The [Toronto metro rental inventory table](https://www03.cmhc-schl.gc.ca/hmip-pimh/en/TableMapChart/TableMatchingCriteria?CategoryLevel1=Primary+Rental+Market&CategoryLevel2=Rental+Universe&ColumnField=2&GeographyId=2270&GeographyType=MetropolitanMajorArea&RowField=23) illustrates why the tract release begins in 2023. In the October 2020 export, the published tract rows add to 325,829 units and the metro total is 326,290. CivicScope leaves the 461-unit difference unresolved. In October 2022 the same table still used earlier parent IDs such as `0011.00` and `0044.00`. Assigning either parent’s observations to each present-day child would double count the units.

## Source checks

The [Housing Market Information Portal](https://www03.cmhc-schl.gc.ca/hmip-pimh/en/TableMapChart) exports are filtered to October and `Row / Apartment`. Census subdivisions correspond to the municipalities in this layer. The verifier reads these table IDs.

| Geography | Years | HMIP reports |
| --- | --- | --- |
| Census subdivision | 2018–26 | `2.1.31.4` summary, `2.1.1.4` vacancy, `2.1.11.4` rent, `2.1.12.4` same-sample change, `2.1.26.4` stock |
| Survey zone | 2023–26 | `2.1.31.3` summary, `2.1.1.3` vacancy, `2.1.11.3` rent, `2.1.26.3` stock |
| Census tract | 2023–26 | `2.1.1.6` vacancy, `2.1.11.6` rent, `2.1.26.6` stock |

Before filtering to the GTA, the verifier checks report titles, dates, definitions, row sets, grade codes and complete metropolitan totals. The full check compares rent, vacancy and stock at both municipal and zone levels with the matching summaries. A separate export verifies the municipal change and its significance. Published bedroom counts must reconcile with stock. All in-scope tract counts must also reconcile independently to the 34 survey zones and the covered municipalities for each direct year.

The [CMHC geography service](https://geospatial.cmhc-schl.gc.ca/server/rest/services/CMHC_APPS/HMIP_CURRENT_CAWD/MapServer) supplies the subdivision IDs, metropolitan codes and tract assignments. The directory checks all 25 municipalities and the 2021 Census tract roster. The Toronto, Oshawa and Hamilton CMHC codes `2270`, `1250` and `0610` map to Census prefixes `535`, `532` and `537` respectively. Burlington belongs to Hamilton’s survey area. Brock and Scugog use CMHC centres `6048` and `6552`. Richmond Hill’s label changed from `(T)` to `(CY)` for 2026. The legal-type exception applies only to CSD `3519038` in that release.

## Reproducing the review

Run these commands from `backend` with the pinned Python dependencies installed.

```sh
python -m etl.verify_cmhc_rms
python -m pytest -q tests/test_cmhc_rms.py tests/test_cmhc_rental_coverage.py tests/test_history.py
```

The offline check enforces the reviewed SHA-256 digests, archived observations and grade D flags, complete expected rosters and stock controls. The packaged `app/data/cmhc_rms_observations.csv` holds 225 municipal periods, 136 zone periods and 2,890 tract periods. API requests use local data only.

Use `python -m etl.verify_cmhc_rms --live --latest` for a fresh comparison of the latest reviewed year. This checks 35 public reports and revalidates all earlier observations offline. This shorter run reads municipality and zone vacancy and zone stock from the summaries alone. Use `python -m etl.verify_cmhc_rms --live` to compare all 309 reports. Both commands verify the live geography directories and fail on a revision. The latest check follows the configured year and does not automatically enable a new survey.

To stage a new candidate, choose a fresh cache directory and a new output path inside `out`.

```sh
python -m etl.verify_cmhc_rms --live --cache ../out/rms-review --output ../out/rms-candidate.csv
```

Reuse that cache only to resume the same collection. A cache hit skips the download. The command refuses to overwrite an existing candidate. Review changes in source definitions, IDs, grades, suppression and totals before replacing the packaged release and updating its digest, year lists, tests and dataset manifest. Historical corrections require a separate review of the archived controls.
