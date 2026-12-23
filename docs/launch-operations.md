# Launch reliability and operations

Hosting remains on the existing free Render and Vercel plans. No paid upgrade is authorized. Render can sleep and scheduled GitHub checks can be delayed; this is not an always-on service or an uptime guarantee.

## Monitoring

The existing GitHub workflow requests five evenly spaced checks per hour at
minutes 7, 19, 31, 43 and 55 UTC. On December 18 several scheduled runs were
hours apart. [GitHub can delay or drop scheduled jobs](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule),
especially at the top of an hour. Check the last run time before interpreting
a green check as current. Run the workflow manually to verify recovery.

The Production health checks workflow checks frontend content, database health, a positive population count, all 1,363 geographies and the numeric values and hashes of a public TRREB record. It records the first failure, one possible retry and total latency. HTTP error reports omit response bodies. A persistent failure opens one GitHub incident. Recovery closes the bot-created incident. Slow responses are reported separately. GitHub notification delivery depends on repository preferences.

Each source family can have a separate verification incident. The monitor reads the six records at `/api/data-status?detail=extended`. Census includes the July population series. CMHC includes the October survey and detailed construction. Transit has its own record. An overdue or missing check opens an incident for the corresponding family. Only current, complete evidence can resolve it. The workflow has a 16-minute budget for the five endpoint checks and incident reporting.

The frontend sends fixed error categories, operation names, timing ranges and connectivity state to a same-origin endpoint. It excludes URLs, search terms, names, payloads and stack traces. Reports are deduplicated per browser load and per server instance. For a slow 502, 503 or 504 from the core API, the dashboard may retry a read once within its original deadline. It honours an exposed `Retry-After` header and skips retries on rate limits or cancellation. Review Vercel runtime logs and structured API events for diagnosis.

Production-only Vercel Web Analytics and Speed Insights integrations strip query strings and fragments. Web Analytics on Hobby was enabled on September 12, 2026; the existing Speed Insights dashboard is available and awaits the deployed integration. Stay within free plan limits; do not enable paid add-ons.

When a service returns HTTP 429 or a `Retry-After` header on an error, the
monitor stops requesting that service for the rest of the run. It also
stops after a retry confirms a Render wake failure. The other service is
checked independently. The run stays red, skipped endpoints are identified
in the summary and missing freshness evidence cannot close a source incident.

## Service interruptions

On December 18, 2026 the [Render incident](https://status.render.com/incidents/lylmjyylqr15)
caused rapid HTTP 503 responses when a free instance tried to wake up. A
browser may see only a connection error because a gateway response can omit
cross-origin headers. The dashboard offers a [dated copy](https://civicscope-gold.vercel.app/?data=copy)
after a core failure or ten seconds of waiting. In an ordinary outage the
visitor chooses whether to switch. During a staggered deployment, the new
dashboard can recognize the previous API catalog or its rejection of the
population estimate metric. Where the copy is enabled, it then opens the
whole view on the dated copy, preserving the requested geography and year.
Use the live-data button to reconnect after both releases are ready.
The health and deployment checks continue to require a working API.
Release verification also opens the dated copy directly, loads a municipality,
a tract and transit, and checks a survey warning. The browser must retrieve the
three assets from the website without contacting the live API during those
visits. A failure of either data path fails verification.

The website serves the public municipality, tract and transit files separately.
No file is requested on a normal live visit. The browser checks the decoded
byte count and SHA-256 against the deployed manifest before showing a value.
A failed download can be retried. A persistent mismatch calls for reloading
the page and verifying that the website files and manifest are from the same
release. A failure emits only the fixed category `copy_unavailable`.

This mode requires a secure browser context with gzip decompression and
Web Crypto. It covers the public GTA dataset. Legacy TRREB database modes
require their own service and omit this option. The website archive continues
to serve TRREB separately. No search, selection, saved view or database
credential is used to generate the copy. Live source checks are unavailable
in this mode. The copy date records when the public files were prepared.

## Transit during a release

Tabs running the December 13 and December 18 dashboards reject unfamiliar operators. The older `cmhc-transit-20261213` and `shared-boundaries-20261218` display requests receive five and seven operators respectively, with separate cache validators and partial coverage labels. Reload for the full nine-operator layer. Tract scores and the full download use all nine.

## Data refresh

The weekly Validate data refresh workflow stages Census, CMHC and transit in isolated directories. The Census job verifies annual population estimates. The CMHC job also checks rental and construction supplements. Transit uses a disposable local PostGIS database. Failed or partial candidates are rejected and raise a source-specific GitHub issue. The [holiday schedule check](phase5-transit.md#holiday-refresh-handling) can hold a known expired timetable and report a warning without generating a candidate or clearing an existing incident. Candidate retention is 30 days. Publication requires review.

To promote a candidate:

1. Review source coverage, observation years, changed values, route geometry and the manifest hashes. A successful download is not proof that upstream values are correct.
2. Merge only the relevant source artifacts into `backend/app/data`. If promoting multiple candidates, merge their source entries in `refresh_manifest.json`; do not overwrite one source's history with another candidate's manifest.
3. From the root, run `python scripts/build_dashboard_copy.py` with the locked backend development environment. If the approved public data changed, regenerate with `--write` and review the date, coverage and hashes in `frontend/data/published.json`. The script uses an empty temporary SQLite database and reads no external service.
4. Run the normal CI checks. CI compares the decoded files to a fresh build and the browser reader to the local API for both levels, all nine survey years, eight construction years and both history formats. Include `frontend/public/published/` and the manifest in the same commit as the sources. Keep these files together during rollback.
5. Confirm all six records on `/api/data-status?detail=extended` and check representative July population, October rent, December inventory and transit values after deployment. Open a copy link, verify the date and switch back. Confirm the API and copy reproduce the same source figures.

The [rental](phase5-rentals.md), [construction](phase5-construction.md) and [transit](phase5-transit.md) reviews explain the source files, comparisons and remaining gaps. Verify the shared service week before promoting a new transit snapshot. For a rollback across migration 0019, keep the release containing its downgrade available. Restore the prior reviewed transit pairs and schema revision before restarting the older backend. Verify the database backup and expected revision first.

The public Data dates and update status disclosure separates observation years, source checks and packaging dates. The API also reports the last recorded database load. Missing refresh records remain unknown. Deployment alone never marks data freshly checked.

### Recording an unchanged candidate

For a successful, reviewed workflow candidate whose values match production, run
`python -m etl.record_source_check --source cmhc --candidate ../out/candidate-cmhc`
from `backend`. Review the JSON output and apply it to `app/data/refresh_manifest.json`.
The helper checks candidate hashes, rejects changed values, and preserves other source records. Run it independently with `--source population` on the Census candidate and `--source rental_survey` and `--source construction` on the CMHC candidate. Merge only the matching source entries. The supplemental scope describes what was compared to live tables, which may be narrower than the original review.
The comparison ignores CMHC fetch timestamps, equivalent row order and line endings.
Changes in coverage diagnostics require review.
It preserves missing and suppressed values as gaps. Other JSON and geometry files must match exactly.
Changed data still needs the full promotion review above. Do not copy a candidate's check date alone.

The municipal importer requires 12 distinct months or four complete quarters for annual completions. For rental data, it checks the municipality and year directly, including each bedroom category. Missing counts, suppressed rates and out-of-scope observations remain blank. A reported zero remains zero.

### November 4 CMHC correction

The [audited correction](cmhc-bedroom-correction-2026-11-04.md) changes 90 bedroom-rent cells across Toronto, Mississauga and Brampton for 2018–2025. Migration `0012_cmhc_bedroom_weights` updates only the recorded old values on the expected municipal boundaries. It preserves missing rows and conflicting/custom values, logs skipped conflicts, and never deletes or inserts rows. A downgrade does not restore incorrect statistics.

Production CMHC startup seeding now refuses unexplained drift before deleting anything, matching the existing Census safeguard. If startup reports a mismatch, inspect the migration log and compare the database with the audited snapshot; do not use `FORCE_RESEED` to bypass that review. Keep `SEED_ON_STARTUP=false` for normal production operation. New empty databases can still be initialized explicitly with the corrected seed.

The API verifies all required packaged file hashes before accepting a source record.
Text hashes normalize CRLF to LF for consistent Windows/Linux checkout behavior, and are cached
for the immutable deployment's process lifetime. Missing, malformed or mismatched evidence stays unknown.
CMHC verification covers municipal and tract construction data, the tract-to-zone
crosswalk, survey-zone observations and published tract rental unit counts.
The [grade D file](../backend/app/data/cmhc_rms_cautions.csv) has a separate
[review checksum](../backend/app/services/cmhc_reliability.py). The importer
checks total, bedroom and survey-zone estimates against this list before
writing. Review revisions against the full CMHC table, including its grade
columns, before updating both the evidence and checksum.

On September 20, the successful September 15 CMHC candidate from workflow
https://github.com/FloaterW/civicscope/actions/runs/34987098673 was compared against
the packaged data. All values matched; its original check timestamp was retained.
No statistics were replaced in that September review. The November 4 [source review](source-refresh-review-2026-11-04.md) subsequently confirmed that all Census observations matched the official November 2 SDMX candidate. The November transit candidate was held for reconciliation. The December 13 review used five feeds and an explicit service week. The December 18 review expanded this to seven.

Frontend dependency groups now include only minor/patch upgrades. Major upgrades remain separate
review items, not silently bundled migrations. The September 20 repair retained the existing major
versions. The November 4 integration adds independently tested Tailwind 4, Recharts 3 and Vitest 4
upgrades. ESLint and runtime-major migrations remain separate compatibility reviews; see the
[audit remediation](audit-remediation-2026-11-04.md) and [backend lock workflow](backend-dependency-locks.md).

## User-testing results

See the [December 18 review](audit-2026-12-18.md) for current coverage and tests. The [five-agent review](agent-usability-review-2026-09-15.md) and [official-source investigation](official-data-source-review-2026-09-15.md) describe earlier findings. Compare each future candidate with the latest verified baseline and investigate any missing tract, field or year before promotion.

The September 4 reports in this directory describe agent-simulated resident and researcher workflows, not recruited human participants. They led to year-correct survey values, clearer field-level provenance, corrected selection announcements, selectable comparison groups, shareable links and export period/source/method columns. The test suite also covers mobile accessibility, navigation, downloads, backend validation and refresh failure isolation. Real resident/researcher sessions remain valuable before making broader usability claims.

Comparison groups support up to six areas of one geography level. Changing levels clears the group. Shared links contain the comparison and dashboard state; no account is required.
