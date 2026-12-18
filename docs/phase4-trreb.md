# TRREB reports and municipal history

The December 18, 2026 review compared all 110 selected PDFs against the
official links and SHA-256 fingerprints. No new, revised or missing reports
were found. Rebuilding the 116 tables reproduced all 2,886 published
observations, including the same gaps and warnings. The original PDFs and
staging database stay private.

| Source | Reviewed coverage | Report page | Public observations |
| --- | --- | --- | ---: |
| [Market Watch](https://trreb.ca/market-data/market-watch/) and [archive](https://trreb.ca/market-data/market-watch/market-watch-archive/) | January 2020–December 2025, plus six December year-end tables | 3 monthly, 5 year-end | 1,950 |
| Market Watch | January–November 2026 | 3 | 275 |
| [Rental Market Report](https://trreb.ca/market-data/rental-market-report/) and [archive](https://trreb.ca/market-data/rental-market-report/rental-market-report-archive/) | 2020 Q1–2026 Q3 | 2 | 661 |

November 2026 was on the current Market Watch page only. December, full-year
2026 and Q4 2026 are outside this selection. Each observed month retains its
own vintage. For 141 of the 150 municipality-years, published annual sales
differ from the sum of the monthly reports. The dashboard uses the December
year-end table for annual sales, medians and days on market. The audit only
compares totals when all twelve monthly sales figures are present and each
has a single validated vintage.

The separate quarterly series covers MLS apartment lease transactions.
Listed and leased counts come from the all-apartment columns. The average
monthly lease rate belongs to a specific bedroom category. From 2026 Q3 the
report calls the bachelor category “Studio”. The extract uses the same
`bachelor` key across that label change. Zero transactions yield a null average,
even when the report prints zero or NaN. This series stays separate from CMHC
survey rents, rental stock, townhouses and resale transactions.

## Geography and source exceptions

The [municipal crosswalk](../backend/app/services/trreb_preview.py) pairs an
explicit Census ID with a reporting area and its parent. The
[crosswalk test](../backend/tests/test_trreb_preview.py) checks the packaged
municipalities and their counties. The TRREB tables group four municipalities
in Halton, three in Peel, nine in York and eight in Durham. Toronto is the
single city total. Whitchurch-Stouffville uses the Stouffville reporting area
within York. Toronto subdivisions, regional and all-area totals, Dufferin and
Simcoe remain outside the 25 municipal selections. This provides market
context without certifying Census polygon equivalence or assigning any
transactions to tracts.

Every municipality has every reviewed resale period. Missing apartment rows
stay absent. A printed zero remains a zero.

| Rental quarter | Municipalities without a published row |
| --- | --- |
| 2020 Q1–2024 Q4 | None |
| [2025 Q1](https://trreb.ca/wp-content/files/market-stats/rental-reports/rental_report_Q1-2025.pdf#page=2) | Brock, Georgina, Scugog, Uxbridge |
| [2025 Q2](https://trreb.ca/wp-content/files/market-stats/rental-reports/rental_report_Q2-2025.pdf#page=2) | Brock, Georgina, Scugog |
| [2025 Q3](https://trreb.ca/wp-content/files/market-stats/rental-reports/rental_report_Q3-2025.pdf#page=2), [2025 Q4](https://trreb.ca/wp-content/files/market-stats/rental-reports/rental_report_Q4-2025.pdf#page=2), [2026 Q1](https://trreb.ca/wp-content/files/market-stats/rental-reports/rental_report_Q1-2026.pdf#page=2) | Brock, Scugog |
| [2026 Q2](https://trreb.ca/wp-content/files/market-stats/rental-reports/rental_report_Q2-2026.pdf#page=2) | Brock |
| 2026 Q3 | None |

The rendered apartment tables on page 2 confirm all 14 omissions across
six quarters. In 2025 Q1 the York Region listing count exceeds the sum of
the published municipal rows by one. Georgina has no row, so the report
does not establish a value for Georgina. None of the 14 gaps are filled by
subtraction, townhouse data or CMHC. Separately, 134 municipal rows explicitly
report zero leases. The importer checks all four bedroom counts and leaves
the average rent blank where no leases took place.

The [2024 Q4 report, page 2](https://trreb.ca/wp-content/files/market-stats/rental-reports/rental_report_Q4-2024.pdf#page=2)
prints Halton totals of 1,272 listed and 474 leased. Its four municipal rows
add to 1,172 and 463 respectively. The discrepancy is visible in the rendered
page. The 11-lease difference comprises six one-bedroom, four two-bedroom
and one three-bedroom leases. The source does not identify which municipal
figures, if any, to amend. All four rows retain their printed values. The
trend table and CSV identify the affected region and show both pairs of totals.

## Verify and reproduce

Run these commands from `backend/`. The offline verification and fingerprint
comparison use the Python 3.12 standard library.

```sh
python -m etl.trreb_candidates verify --data ../frontend/data
python -m etl.trreb_candidates scan --cache ../output/phase4/reports
```

The scan checks both current pages and both archive indexes. The optional
cache stores PDFs by family, period and content hash, and preserves earlier
versions. A revised file is recorded independently. Missing or superseded
files might require the earlier private cache to reproduce a selected vintage.

For a complete reconstruction, use an isolated environment with the backend
dependencies and the [locked PDF readers](../backend/etl/trreb-runner-requirements.txt)
on Linux with Python 3.12. Pick a fresh output directory.

```sh
python -m etl.trreb_candidates build --cache ../output/phase4/reports --output ../output/phase4/review
python -m etl.trreb_candidates verify --data ../output/phase4/review
```

The build rechecks PDF hashes against
[`trreb_report_pins.json`](../backend/etl/trreb_report_pins.json), parses
the selected 83 monthly, six annual and 27 quarterly tables into private
SQLite, and checks parser versions, table coverage and referential integrity.
The September 2026 Market Watch layout and Q3 2026 overlapping rental labels
have separate adapters. The original 1,950 observations must match the existing
archive before either new extract is written. A new archive's `source_release`
is SHA-256 of its ordered observations serialized with Python's sorted keys,
ASCII escaping and compact separators. The independent approved fingerprints
in `trreb_candidates.py` protect against edits to values or provenance.

## Revisions

The [read-only workflow](../.github/workflows/trreb-candidates.yml) compares
all reviewed PDFs on the 9th and 24th of each month and on manual dispatch.
It uses the hashed Linux runner dependencies to run `scan --inspect`.
Each new or changed report is parsed in temporary storage. The summary
lists periods, digests, observed row counts, municipal coverage, regional
total warnings and any unsupported layouts. A new quarter may be inspected
before approval. It cannot enter the release database until its coverage
has been reviewed. Publisher revisions require review without failing the
job. Network or ambiguous index failures are actionable errors. The workflow
has no credentials to publish, retains no PDFs and uploads no database.

For each change, retain the old fingerprint and PDF, inspect the new page,
check the universe, period, units, parent grouping, omitted areas, and
published regional totals. Review changed observations against the previous
release. Update the reviewed periods, source pins, adapters, regression
fixtures and approved observation hashes together. Rerun the build, verify
both archives and exercise the dashboard before replacing approved JSON.
Keep private reports, SQLite and intermediate artifacts in ignored `output/`.
Rollback restores the previous pins, code and approved JSON together.
