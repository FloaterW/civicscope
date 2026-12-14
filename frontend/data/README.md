# Public TRREB historical aggregates

The September 25, 2026 release covers the original 2020–2025 resale archive.
The December extension includes two separate municipal extracts from the
Toronto Regional Real Estate Board (TRREB). The project's MIT license covers
application code. Preserve the publisher attribution on data and exports.

`trreb-resale-2020-2025.json` contains exactly 1,950 observations: 25 municipal
reporting contexts × (72 months + six actual year-end tables). It is exported
without recalculation from approved release
`253fbe7ac0c9668b08d60cc9034aaa9cf81cbc992273fe736e056c5f6148329d`.
Each row preserves the report URL, PDF fingerprint, page, warnings and
geography/vintage disclosures. Annual medians are not monthly averages.

`trreb-resale-2026.json` adds 275 monthly Market Watch observations,
January–November 2026. `trreb-rental-2020-2026.json` contains 661 observations
from the quarterly Rental Market Report for MLS apartment leases. Fourteen
area-quarters have no published row. Keep missing rents blank, including
when the report shows no transactions.

Original PDFs, private manifests, staging databases and listing-level records
stay outside Git. TRREB reporting areas may differ from Census boundaries.
The app does not allocate them to census tracts or shade map polygons with them.

Regenerate the original resale archive through `backend/etl/export_trreb_web.py` with the separately approved
release SHA. Output is exclusively created. Review changes, update the file hash
in the server reader, and run the archive and browser tests before deployment.
For the December extracts use the [candidate review and reproduction guide](../../docs/phase4-trreb.md).
The scheduled job checks new reports and revisions. Publication requires a
reviewed update of both data and fingerprints. Public repository history
cannot be withdrawn by a UI rollback.
