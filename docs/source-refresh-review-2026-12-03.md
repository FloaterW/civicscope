# Source candidate review — December 3, 2026

The November 30 Census and CMHC candidates are numerically equivalent to the
packaged data. The transit candidate is reproducible but remains unsuitable for
publication: it counts both expired and current GO Transit schedule-version IDs
as separate routes. This audit changes no published data or verification dates.

Reviewed workflow: [Validate data refresh, run 46505113628](https://github.com/FloaterW/civicscope/actions/runs/46505113628),
commit `f106d51769fe152f4dfb3cc4d8475df73cf2bbfb`. The three archive SHA-256 values
match GitHub's artifact metadata. All individual candidate payload hashes match
their manifests. Local evidence is retained under `output/audit-2026-12-03/`;
GitHub's artifacts expire December 30. The local copy is not a durable remote backup.

## Census and CMHC

- All 1,359 Census geography records, including boundaries and metrics, match
  the packaged seed. All 1,334 tract CSV rows match, including missing values.
  Differences are confined to seed metadata.
- All 200 municipality/year CMHC records and all 8,198 tract/year records match.
  Fetch metadata and CSV line endings do not change observed values.
- CMHC starts retain 8,043 `official` and 155 `estimated_parent` cells.
  Completions retain 5,596 `official`, 114 `estimated_parent`, and 2,488 missing
  cells. Municipal completion coverage remains 92%. Official reporting gaps and
  explicitly labeled allocations have not disappeared because a refresh succeeded.

These comparisons support a separate reviewed verification-record update if
desired. No candidate manifest was copied over the published manifest, and no
source check date was advanced by this audit.

## Transit: exact replay passes; interpretation fails

The new retention mechanism works: all five exact input ZIPs are present, and
their hashes match both `source-inputs.json` and `transit_manifest.json`.
Recomputing in a disposable PostGIS database reproduces all 1,334 tract route
counts/scores and all 493 overlay features exactly. The manifest correctly states
the v2 normalization universe and that calendars are not used to select service.

| Agency | Route features in candidate |
| --- | ---: |
| TTC | 230 |
| MiWay | 67 |
| GO Transit | 88 |
| Brampton Transit | 70 |
| Durham Region Transit | 38 |

The GO input contains **44 pairs** with identical operator, short name, long name
and mode. Each pair has an old `09261126-*` ID and a new `11260127-*` ID. The old
IDs operate only November 27; the new IDs begin November 30. Treating both IDs as
distinct nearby routes therefore counts schedule generations as additional routes.
The [GTFS Schedule reference](https://gtfs.org/documentation/schedule/reference/)
defines service availability through `calendar.txt` and `calendar_dates.txt`.

A diagnostic recomputation removing only the expired GO IDs changes **594 tract
route counts**, with up to **16 extra routes** in the all-feed result. Normalization
then changes **1,068 scores**. This diagnostic is evidence of the defect, not an
approved replacement method or publication candidate; other agencies were left
unchanged to isolate the GO effect.

Relative to the current published snapshot, the November 30 candidate adds 175
tract rows, includes 128 zero-route tracts and changes 825 existing route counts.
It changes 1,042 existing scores, including 304 whose route count is unchanged.
The differences combine new agency coverage, new feeds and the normalization
change. They cannot be described simply as adding Brampton service.

## Corrective gate and remaining decision

`etl/transit_calendar.py` now rejects distinct IDs with the same complete public
route identity when their operating-date ranges do not overlap. The gate runs
before score or overlay generation, applies regular calendars plus additions and
removals, and fails closed when an ambiguous identity lacks usable calendar
evidence. It does not merge route names or apply a new service-date filter.
Concurrent branches and weekday/weekend variants with overlapping date ranges
are permitted; different operators, modes or names are not conflated.

The gate rejects the retained November 30 GO feed and accepts the other four
retained feeds. Regression tests also cover legitimate variants, calendar
exceptions, missing/invalid calendar evidence, input immutability and stopping
before score output. Future refresh runs encountering this ambiguity will fail
their transit check and retain the existing published snapshot. That source
incident is actionable data review, not evidence that the dashboard is down.

Verification: 96 focused transit/refresh/coverage tests passed; independent peer
review and 11 additional edge probes found no blocking issues. The final full
backend suite passed 540 tests and 60 subtests. Its six dedicated PostGIS cases
were run separately by the backend audit and all passed. The review gate does not
detect every possible overlapping duplicate generation; it deliberately avoids
claiming a comprehensive route-identity policy.

Before releasing new transit data, explicitly choose and implement the service
window, review route identity across schedule generations, independently replay
the exact inputs, and update user-facing methodology. Do not substitute the
diagnostic result or mark transit verified automatically. Existing issue
[#89](https://github.com/FloaterW/civicscope/issues/89) remains open; the current
partial-snapshot warning remains warranted.

## TRREB historical archive

The retained original historical database and all 96 PDF fingerprints pass the
current read-only audit. Coverage is 72 monthly resale tables, six actual annual
tables and 24 separate rental tables. The database contains 2,952 monthly resale
rows, 246 annual rows, 965 rental-area rows and 3,860 bedroom observations.
All 1,950 public municipal resale observations match the retained database in
every displayed field, report/page, source hash and reconciliation warning.
Independently re-running the documented `pdfplumber==0.11.9` parser over all 102
retained tables also matches every imported field in all 3,198 resale rows, 965
rental-area rows and 3,860 bedroom observations. This is extraction replay, not
an assertion that every original PDF cell received a fresh manual visual review.

The original source limitations remain explicit: 32 resale reconciliation
discrepancies, two rental discrepancies, and 233 differences between archived
monthly sales sums and actual annual totals. They are preserved, not forced to
reconcile. Rental figures remain separate from CMHC; omitted quarterly reporting
areas remain missing. Municipal reporting context does not certify TRREB/Census
polygon equivalence, and no tract allocations were introduced.

## Reviewed artifact hashes

| GitHub artifact ZIP | SHA-256 |
| --- | --- |
| `candidate-census` | `e0a300c958ffffaae5be290c8242cbf116eccd847b3a27a455df7376a6e65265` |
| `candidate-cmhc` | `74dc92761b975cedece4da0edda0e402ebcf04145156f69cf141850c1ee9df3b` |
| `candidate-transit` | `32c63761adef9249b556026e70ff25ab48029da00e820415d0025c67ead2aae5` |
| Retained TRREB SQLite database | `250588cba121bebab0c6ede2eb770ea1bd14e0cc295ca28b2c7c68b00cbfa7ae` |
