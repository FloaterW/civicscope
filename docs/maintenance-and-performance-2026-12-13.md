# Dashboard maintenance and performance, December 13, 2026

## Scope

- Reconciled the [frontend update](https://github.com/FloaterW/civicscope/pull/99) with the [Python and Actions changes](dependencies-2026-12-13.md). The local write-guard fixture explicitly enables its unload callback for the test origin. The dashboard's production permissions are unchanged.
- Reviewed the [Census and CMHC inputs](official-data-2026-12-13.md) and the [December 7–13 transit service week](transit-review-2026-12-13.md). The dashboard reports observation periods, source checks and snapshot dates separately. TRREB remains a distinct historical archive.
- Removed the unused summary request on selected views. Clearing the selection loads the regional overview. The status disclosure loads on demand. Switching from Census to a matching CMHC year can reuse the response when the data, year and metric provenance agree.
- Reduced the fields sent to the map renderer. The original feature objects still supply details, tooltips and exports. Comparison bars switch positions immediately at narrow widths so hover targets stay aligned with the data during a resize.

## Local measurements

The earlier API at `fcc0589` and the revised API used the same Python environment and SQLite database on Windows. Each process requested the population display layer once, then five more times using FastAPI's test client. Other tests were running. Results include local serialization and compression. Hosted PostGIS, network latency and free-instance startup can produce different timings.

| Layer | Prior first request | Revised first request | Prior median of next five | Revised median of next five |
| --- | ---: | ---: | ---: | ---: |
| 25 municipalities | 1,391 ms | 1,328 ms | 1,547 ms | 250 ms |
| 1,334 census tracts | 2,688 ms | 2,391 ms | 2,735 ms | 719 ms |

Checksums over all geography IDs, population values and display geometry matched for both layers. The API skips a redundant conversion of JSON primitives and caches simplified geometry on the SQLite fallback path. PostGIS retains its spatial query. Weak ETags support conditional GETs. A map validation still computes the current response to detect changes.

| Transit routes | JSON bytes | Gzip bytes at level 5 |
| --- | ---: | ---: |
| Full geometry | 4,901,453 | 1,308,269 |
| Display geometry | 659,823 | 144,571 |

The overlay requests `/api/transit-routes?detail=display`. The default route endpoint retains full precision. The two responses have the same 449 routes and properties. Simplification retains both endpoints to five decimal places. Scores are computed from the source feeds before display simplification.

## Verification and recovery

Run the backend suite, dedicated PostGIS checks and frontend suites described in the [README](../README.md). The cross-browser tests check request counts on a shared view, a switch to a cached metric, a new year, a return to the original year, clearing a selection and opening the source dates. The [release checks](release-verification.md) verify both deployment revisions, source labels and samples in all three metro areas. They also enforce a 1 MB uncompressed budget for the display overlay and check the Brampton route count and service dates. Update these reference observations when promoting a new audited snapshot.

Apply `alembic upgrade head` before serving the API. Existing deployments with seeding disabled receive the frozen, checksum-verified changes in revisions 0013 and 0014. A fresh installation seeds the current files. The [migration rehearsal](dependencies-2026-12-13.md) covers both paths and checks the results by geography and year.

Prefer a forward repair if verification fails. A coordinated rollback requires a database backup and matching prior service versions. Downgrading to 0012 restores the previous service snapshot and the known historical CMHC geography errors. Reinserted observations may receive new internal IDs. Leave force reseeding disabled in production.
