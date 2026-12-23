# ETL Notes

## Geography Loader

`backend/etl/load_geo.py` loads Greater Toronto Area census subdivision boundaries from the Statistics Canada 2021 Cartographic Boundary Files ArcGIS service.

Useful commands:

```bash
docker compose exec backend python etl/load_geo.py --print-url
docker compose exec backend python etl/load_geo.py --update-seed
docker compose exec backend python etl/load_geo.py
```

The loader filters the official CSD layer to the 25 GTA municipalities used by the dashboard, normalizes CSDUIDs into `geographies.geoid`, calculates bounding boxes, and writes an `etl_runs` record.

Use `--update-seed` when the packaged offline demo file should be refreshed from the official boundary service. Use the plain loader command when the database should be refreshed. Database refreshes also sync `geographies.geom` from the stored GeoJSON so PostGIS map operations remain current.

Source:

- Statistics Canada 2021 Cartographic Boundary Files service: `https://geo.statcan.gc.ca/geo_wa/rest/services/2021/Cartographic_boundary_files/MapServer/9`

## Census Tract Loader

`backend/etl/load_tracts.py` loads Statistics Canada 2021 cartographic census tract boundaries and filters them to the current GTA municipality set by tract representative point. Packaged tract Census Profile metrics are official 2021 Statistics Canada values from the normalized DF_CT extract; source-suppressed values remain null.

Useful commands:

```bash
docker compose exec backend python etl/load_tracts.py --print-url
docker compose exec backend python etl/load_tracts.py --from-seed
docker compose exec backend python etl/load_tracts.py --update-seed --geojson /app/data/statcan_ct.geojson
docker compose exec backend python etl/load_tracts.py
```

Use `--from-seed` when an existing local database already has municipality rows and needs the packaged census tract rows added without recreating the Postgres volume. `--update-seed` refreshes geometry only and preserves every official metric for matching CTUIDs. It aborts on identifier drift. `--replace-metrics-with-estimates` is an explicit demo-only escape hatch and must not be used for publication data.

Source:

- Statistics Canada 2021 Cartographic Boundary Files census tract service: `https://geo.statcan.gc.ca/geo_wa/rest/services/2021/Cartographic_boundary_files/MapServer/11`

See the [tract coverage review](tract-metric-upgrade.md) for the four restored shoreline tracts. The census check distinguishes missing rows from suppressed fields. It rejects duplicate identifiers, invalid observations and incomplete identifier sets. Keep diagnostic output from `--allow-partial` outside the packaged data directory.

## Census Metric Loader

`backend/etl/load_census.py` supports four production-facing workflows:

1. Generate a Statistics Canada Census Profile WDS URL for selected CSDUIDs and characteristic IDs.
2. Fetch official 2021 Census Profile metrics for all GTA municipalities.
3. Refresh packaged seed metrics from the official API.
4. Load a normalized CSV extract into the `metrics` table.

Useful commands:

```bash
docker compose exec backend python etl/load_census.py --print-profile-url 3520005 3521005 --characteristics 1 2 229 1476 1478 1480
docker compose exec backend python etl/load_census.py --official-gta
docker compose exec backend python etl/load_census.py --update-seed
docker compose exec backend python etl/load_census.py --csv /app/data/statcan_metrics.csv
```

Official characteristic IDs used by CivicScope:

| Field | Census Profile characteristic |
| --- | --- |
| `population` | `1` - Population, 2021 |
| `previous_population` | `2` - Population, 2016 |
| `median_income` | `229` - Median total income of household in 2020 |
| `renter_households` | `1476` - Total tenant households in non-farm, non-reserve private dwellings |
| `rent_burden_pct` | `1478` - Percent of tenant households spending 30 percent or more of income on shelter costs |
| `median_rent` | `1480` - Median monthly shelter costs for rented dwellings |

Expected CSV columns can use either CivicScope names or common aliases:

```csv
csduid,year,median_household_income,median_monthly_rent,population_2021,population_2016,tenant_households,shelter_cost_burden_pct
3520005,2021,88000,1850,2794000,2731571,650000,43.0
```

The loader calculates `affordability_index`. Official/suppressed rent burden is preserved in storage; a labeled fallback is calculated only at API serialization time when rent and income are available.

Source:

- Statistics Canada 2021 Census Profile Web Data Service: `https://www12.statcan.gc.ca/wds-sdw/2021profile-profil2021-eng.cfm`

## Migrations And Map Payload Modes

Alembic migrations create the core tables and the native `geographies.geom geometry(GEOMETRY, 4326)` column. The migration backfills `geom` from `geographies.geometry` and adds `ix_geographies_geom` as a GiST index.

Choose an area level and level of detail for `GET /api/map-data`.

- `detail=full` returns the current polygon at source resolution, with invalid rings repaired.
- `detail=display` uses the shared display layer if the source boundaries match.
- `type=municipality` and `type=census_tract` select the geography level.

### Rebuilding the interactive map

Run `python scripts/build_dashboard_copy.py --write` from the repository root after reviewing a boundary update. It builds the two layers under `backend/app/data/display/` and the dated browser copy from the same Census seed. Rerun without `--write` to check the result. The locked environment supplies Shapely 2.2 and GEOS 3.14.

The builder aligns shared vertices without filling water gaps. It [simplifies adjoining polygons together](https://shapely.readthedocs.io/en/stable/reference/shapely.coverage_simplify.html). A second pass removes interior vertices only where the initial trial keeps changes small. The outer edges and all edges against a protected tract stay fixed. The build rejects invalid coverage and checks the area that belongs to only one of the two outlines, divided by the original area. The limits are 0.01% for municipalities and 0.5% for tracts. A separate check limits maximum tract boundary displacement to 0.00015 degrees.

PostGIS and SQLite compute signatures for the current sorted set of IDs and normalized polygons. A changed signature or missing file makes the entire layer use its full polygons. This keeps the two sides of each border at the same resolution. After changing a layer, update `CORE_DATA_REVISION` in `frontend/lib/api.ts` so clients revalidate immediately.

The map payload includes all relevant values plus a per-metric metadata catalog. The frontend caches one payload per geography/data-family/year and changes metrics in that family locally. A different CMHC year, geography level, or Census/CMHC family triggers a new request.

## Statistics Canada annual estimates

Run `python -m etl.verify_population` from `backend`. It verifies all 200 July 1 estimates for the 25 municipalities against the bulk table and individual Web Data Service vectors in [table 17-10-0155-01](https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid=1710015501). These are annual estimates on 2021 boundaries, independent of the 2021 Census count. No tract-level estimate is allocated. The 2025 estimates are preliminary.

## CMHC tract verification

Run these commands from `backend` with the backend dependencies installed.
Use new output paths under `out`. These checks contact CMHC and leave the
application database and packaged files unchanged.

```bash
python etl/load_cmhc.py --update-seed --output ../out/reviewed-cmhc.json
python etl/load_cmhc_tracts.py --generate-csv --output ../out/reviewed-scss.csv
python -m etl.verify_cmhc_zones
python -m etl.verify_cmhc_rms --live --latest
python -m etl.verify_cmhc_construction --check-live
```

The municipal loader checks subdivision codes and uses CMHC's published
rents for each bedroom type. It requests one historical starts series per
municipality and validates the components and calendar periods. For the
separate annual cross-check, run `python etl/load_cmhc.py --verify-annual-starts`.
That read-only check compares the packaged seed with 200 annual exports.
It runs only on demand.

The tract construction loader supports starts
and completions for 2018–25. Each available annual tract table must match
the correct metropolitan area and an independent control. The archived
2023–25 completion tables use the separately reviewed monthly evidence.
Scheduled refreshes verify the evidence digest and all 108 monthly totals
against three live metro exports. A revision stops the refresh.

The base download covers 298 municipal survey tables, 78 annual tract and control tables, three completion controls, 18 rental stock and zone tables, and six geographic directory requests. The weekly candidate also checks the latest October survey against 35 reports and rechecks construction controls and affected municipalities. The base tables and each supplemental series have separate evidence records.

The [rental review](phase5-rentals.md) gives the full 309-report replay and the treatment of withheld cells. The [construction review](phase5-construction.md) covers dwelling types, December inventories, revision checks and historical boundaries. Both verifiers run offline without the live flags. Re-run the full reviews before accepting a revision. The October 2026 survey does not imply a completed 2026 construction series.

For a full monthly review, use a new cache outside the application data.
This checks the 1,524 tract identifiers and fetches 1,523 covered
construction histories, three independent metro histories and 23
municipal histories.
Rerunning in the same cache resumes a partial download. The second command
replays the cached files without contacting CMHC.

```bash
python -m etl.verify_cmhc_completions --cache ../out/cmhc-completions-review
python -m etl.verify_cmhc_completions --cache ../out/cmhc-completions-review --offline
```

Review the output and hash before replacing any snapshot. Offsetting changes
that leave aggregate controls unchanged require a full review. The promotion
check also verifies starts and completions against each covered municipality
for 2023–25.

The rental verifier checks the 2023–25 crosswalk and all reported counts
against the corresponding zones, municipalities and metro totals. In the
isolated refresh run, `--generate-csv` writes the three candidate rental
files. Missing files, incompatible zone assignments and inconsistent
stock totals stop API startup. Blank rents and vacancy fields remain
valid missing observations. The separate pilot never alters application data. See the
[December 18 review](cmhc-source-review-2026-12-18.md) for exclusions,
publication thresholds and migration behavior.

## Publication Safety

The loaders reject missing, unexpected, duplicate or wrong-vintage identifiers before updating the database or seed. CMHC tract slices must reconcile to published metro totals. Nine December differences in municipal inventory are recorded with both published values. A new difference or a changed control stops the check. A partial result from a loader that supports `--allow-partial` can only go to an explicit diagnostic path outside the packaged files.

## Transit Loader

`backend/etl/load_transit.py` builds route and tract-score artifacts from the configured
TTC, MiWay, GO Transit, Durham Region Transit, Brampton Transit, UP Express, Oakville Transit, Milton Transit and York Region Transit GTFS feeds. Canonical
publication requires all configured feeds. Downloads are refreshed after 24 hours (or
with `--refresh`), are staged atomically, and never replace a usable cached feed on a
failed request. `--skip-download` is the explicit offline-cache mode.

Every canonical generation also writes `app/data/transit_manifest.json` with agency
coverage, timestamps, method parameters, and artifact hashes. As with the other loaders,
`--allow-partial` requires an explicit noncanonical output and cannot update the database.

The loader uses `routes-within-800m-service-week-v4`. Its preferred start date
is today in `America/Toronto`. If an operator replaces a timetable before it
starts, the loader accepts the first shared week starting up to six days ahead.
When a schedule is ending, it can move the first day back by up to six days
provided the week still contains today. The console and manifest report any
change. No interior service gaps are skipped. Review holiday schedules separately
before publishing. To replay an exact week offline, use
`--skip-download --service-start YYYY-MM-DD` with its original, verified GTFS
ZIPs. Keep the original retrieval timestamps. The selected service week runs
through the sixth day after the start date, inclusive.

Each agency must have a scheduled trip on each service date except for explicitly reviewed closures inside a valid service calendar. A known expired York timetable during the holiday window can produce an `awaiting-timetable` diagnostic without a candidate. The published week and its verification date remain unchanged.
The importer applies weekday schedules, added dates and cancellations before
selecting trips for both the route overlay and the scores. An active route must
have stops with valid coordinates and a representative shape. Stops with
both pickup and drop-off prohibited are excluded. Each active trip must have
at least one passenger stop. Two active route
IDs with the same operator, short name, long name and mode in disjoint schedule
periods hold the refresh for review. No route names are merged. Score
normalization includes all tracts, including tracts with zero routes.
See the [transit review](phase5-transit.md) for reproduction, time-limited calendar checks, coverage exclusions and promotion checks.

## Isolated refreshes and incident handling

Run from the repository root, with the backend dependencies installed:

```bash
python backend/etl/refresh_candidate.py --source census --output out/candidate-census --diagnostics-output out/diagnostics-census
```

Use new, separate directories. The candidate appears only after complete source
coverage and validation pass. The diagnostics directory is also emitted after an ETL
failure, containing step status, exception types, HTTP status, hashed request identifiers
and staged file hashes. It excludes response bodies, request URLs, subprocess output,
headers and environment values. Failed staged hashes are evidence only, never proof
that the corresponding files are fit to publish. A setup failure before the refresh
starts may have no diagnostics artifact.

Census reads make at most three attempts for transient network failures or HTTP
408/429/500/502/503/504. Delays are 1 and 2 seconds unless a valid `Retry-After` asks
for longer. Both seconds and HTTP dates are supported; a requested delay above
30 seconds aborts the candidate instead of retrying early. Certificate, permanent
HTTP, schema, suppression-flag and coverage failures are not retried. See
[HTTP Retry-After semantics](https://www.rfc-editor.org/rfc/rfc9110.html#name-retry-after).

The data-refresh workflow retains candidates and sanitized diagnostics for 30 days.
Transit candidates also retain the exact downloaded public GTFS ZIPs under
`source-inputs/`, with their hashes, source URLs and retrieval dates in
`source-inputs.json`. Missing or mismatched ZIPs block candidate export. These are
review inputs, not application assets: preserve upstream attribution and terms;
do not commit or serve them as dashboard downloads. Download evidence before its
Actions artifact expiry when review will take longer. Hashes alone cannot reproduce
inputs that have expired upstream.

For transit review, validate calendar coverage and exceptions from the retained
archives before accepting a service-date interpretation. GTFS defines weekly service
dates in `calendar.txt` and additions/removals (or all dates) in `calendar_dates.txt`.
See the [GTFS Schedule reference](https://gtfs.org/documentation/schedule/reference/#calendartxt).
Also inspect every configured agency, tract coverage, changed counts versus changed
normalization, overlay consistency, and zero/missing semantics. “Complete” coverage
means the configured feed list, not every agency operating in the GTA.

Production monitoring maintains separate bot-owned `Source verification - census`,
`Source verification - cmhc`, and `Source verification - transit` issues. A stale or
unknown source reported by a reachable API opens its own incident; repeated unchanged
states create no new comments. An unavailable status endpoint is indeterminate and
cannot close any source incident. The old combined issue is retired only after all
states are known and every outstanding failure has a confirmed replacement issue.
Newly created issues are confirmed directly by their returned URL, avoiding GitHub
search-index delays during migration.
Availability and refresh-execution incidents remain separate from source freshness.

Candidate validation does not update production or silently mark a source verified.
Review and promote only the relevant source's artifacts/manifest entry in a separate
data change; never copy a candidate's whole manifest over later reviews of other
sources. The [November 20 review](source-refresh-review-2026-11-20.md) records the
existing candidates' dispositions.
