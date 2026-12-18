# Census and CMHC source review, December 13, 2026

This is a historical review. The [December 18 CMHC review](cmhc-source-review-2026-12-18.md)
updates the tract coverage, municipal survey definitions and official data sources.

## What changed

The [December 7 workflow](https://github.com/FloaterW/civicscope/actions/runs/47916211716)
produced valid files, but the construction loader could request the wrong metro
area and still pass its total check. The same mistake affected the survey-zone
crosswalk and the tract rental [pilot in PR 44](https://github.com/FloaterW/civicscope/pull/44).
The December 7 construction candidate was rejected and rebuilt on December 13.

The [CMHC current tract directory](https://geospatial.cmhc-schl.gc.ca/server/rest/services/CMHC_APPS/HMIP_CURRENT_CAWD/FeatureServer/0)
and [historical directory](https://geospatial.cmhc-schl.gc.ca/server/rest/services/CMHC_APPS/HMIP_HISTORIC_CAWD/FeatureServer/0)
identify both CMHC's metropolitan code and Statistics Canada's three-digit CMA
code. The leading zero in Hamilton's code is significant.

| CMHC metro | CMHC code | Census prefix | CivicScope tracts | Previous request |
| --- | --- | --- | ---: | --- |
| Toronto | `2270` | `535` | 1,194 | Toronto |
| Oshawa | `1250` | `532` | 92 | Thunder Bay, `2240` / `595` |
| Hamilton | `0610` | `537` | 48 | Trois-Rivières, `2320` / `442` |

CMHC's CSV supplies short tract numbers. A number such as `0001.00` can
exist in several metros. Comparing two exports requested with the same
incorrect code failed to detect these collisions. The loader now verifies
the province, name and identifier pair against the CMHC directory before
importing. It checks the table, period, Ontario aggregate and coverage for
each metro and year. The 2023–25 starts tables must cover every in-scope
tract directly.

## Source evidence

The December 7 Census and CMHC candidate archives and their diagnostic
archives passed SHA-256 checks. Extracted data also matched the workflow's
file sizes and digests. The [refresh manifest](../backend/app/data/refresh_manifest.json)
records the package hashes, the reviewed candidate hashes where applicable
and the date of the oldest contributing check for each source.

- All 1,359 Census geography, boundary and metric records and 1,334 tract CSV
  rows matched. The SDMX candidate differed only in the seed's source and
  notes. The original bulk source attribution and 2021 observation dates remain.
- All 200 municipal CMHC records for 2018–25 matched after accounting for fetch
  time and ordering. The municipal loader uses municipal construction identifiers
  and a separate Toronto survey-zone request. The November bedroom-rent correction
  and municipal coverage metadata are intact.
- All 8,198 old construction rows matched the December 7 candidate by key.
  Of those rows, 350 across 50 tracts used the wrong source area. Rebuilding
  changed 257 rows and withdrew 30 unsupported rows. The other 63 coincidentally
  matched. All 7,848 prior Toronto metro records stayed the same. Expanded coverage
  added 1,884 rows, including 1,334 starts for 2025.

## Construction

The [CMHC Housing Market Information Portal](https://www03.cmhc-schl.gc.ca/hmip-pimh/en)
exported annual starts in table `1.1.1.11` and completions in `1.1.2.11`.
All 39 full metro sums matched the independently requested totals in
`1.1.1.3` and `1.1.2.3` before filtering to CivicScope. These are full
metro counts. Hamilton includes municipalities beyond Burlington.

| Year | Toronto starts | Oshawa starts | Hamilton starts | Toronto completions | Oshawa completions | Hamilton completions |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2018 | 41,107 | 2,532 | 3,616 | 37,750 | 2,233 | 2,504 |
| 2019 | 30,462 | 1,703 | 3,204 | 27,410 | 2,149 | 2,541 |
| 2020 | 38,587 | 2,666 | 3,431 | 30,841 | 2,465 | 2,971 |
| 2021 | 41,898 | 3,863 | 4,187 | 36,723 | 2,489 | 3,003 |
| 2022 | 45,109 | 3,775 | 3,530 | 28,955 | 3,013 | 3,163 |
| 2023 | 47,428 | 1,853 | 3,701 | Archived | Archived | Archived |
| 2024 | 37,718 | 1,591 | 2,627 | Archived | Archived | Archived |
| 2025 | 26,087 | 1,014 | 3,146 | Archived | Archived | Archived |

In 2018–22 each year has 1,210 direct or parent matches. Across all years
the 10,052 packaged rows carry 9,998 starts and 6,003 completions labeled
`official`, including children of a measured zero parent. Another 54 starts
and 47 completions are `estimated_parent`. Unsupported counts retain the
municipal estimate where available. All nine recent tract completion requests
returned archive notices. Their cells remain empty.

## Rental market

The previous crosswalk mapped 38 Oshawa-area tracts to Thunder Bay's North
Ward and South Ward. The rebuilt crosswalk matches all 1,334 CivicScope
identifiers to CMHC's current directory. For October 2024 and 2025, summing
published Row / Apartment universe totals in `2.1.26.6` by survey zone
matched **every** corresponding total in `2.1.31.3` across all 44 zones in
the three metros in each year. Only the 34 zones serving CivicScope are
packaged. The 1,194 existing Toronto-area assignments were unchanged.

| October | Zone rent available | Zone vacancy available | Rental count IDs matching the seed |
| --- | ---: | ---: | ---: |
| 2024 | 1,321 | 1,297 | 721 |
| 2025 | 1,321 | 1,260 | 724 |

These rates represent survey zones. A suppressed rent or vacancy remains
blank and can fall back to the selected year's labeled municipal value.
The 2025 pilot's previous 664 matching IDs could be reproduced using the
old codes. The corrected pilot finds 724, but matching IDs alone do not
prove common boundaries. CMHC's current directory reports 2026 geography
and its historical layer provided 2010–16 for these areas. Neither established
the exact survey-year tract vintage. Keep individual rental counts out of
the production package until CMHC confirms the vintage and the treatment
of omitted tracts. The UI continues to label municipal allocations.

## Reproduction and deployment

Use the [verification commands](etl.md#cmhc-tract-verification) and the
fixture tests in `backend/tests/test_cmhc_tracts.py`. The RMS pilot writes
diagnostic files only under `out`. Zone verification reads the application
files and checks them against live sources. The scheduled job stages separate
construction and municipal data for review. It does not promote zone or pilot
files.

Migration `0014_cmhc_tract_codes` checks a frozen delta's SHA-256, matches
the 2021 tract boundary and verifies every prior count and source label
before replacing or withdrawing data. Existing overrides survive. New rows
are inserted only for matching tracts with no conflicting key. Fresh installations
use the current seed. SQLite and PostGIS round trips reproduced both package
hashes by geography and year. Downgrade restores the previous erroneous package
and is appropriate only for coordinated rollback. Restored rows may receive
new internal sequence IDs.
