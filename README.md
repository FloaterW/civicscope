# CivicScope

A geospatial analytics dashboard for exploring housing affordability, income, and population patterns across Greater Toronto Area communities. Every metric shows where its data came from.

[![CI](https://github.com/FloaterW/civicscope/actions/workflows/ci.yml/badge.svg)](https://github.com/FloaterW/civicscope/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![API Docs](https://img.shields.io/badge/API-OpenAPI%20Docs-009688)](https://civicscope.onrender.com/docs)
![Next.js](https://img.shields.io/badge/Next.js-16.5.2-black)
![FastAPI](https://img.shields.io/badge/FastAPI-0.168.1-009688)
![PostGIS](https://img.shields.io/badge/PostgreSQL-PostGIS-316192)

[![CivicScope overview dashboard](docs/screenshots/overview-dashboard.png)](https://civicscope-gold.vercel.app)

## Live Demo

- **Frontend:** https://civicscope-gold.vercel.app
- **Backend API:** https://civicscope.onrender.com
- **Health check:** https://civicscope.onrender.com/health
- **API docs:** https://civicscope.onrender.com/docs

> The free API can take a while to wake up. After a long wait or a failed request, select **Open data copy** to continue with the [dated public data](https://civicscope-gold.vercel.app/?data=copy). The dashboard keeps your selection and labels the copy. **Reconnect to data service** switches back to the API.

## Overview

CivicScope is a full-stack project for public-sector analytics. The backend is FastAPI with a SQLAlchemy data model on Postgres/PostGIS (Docker), packaged GTA seed data, tested API endpoints, and repeatable Statistics Canada and CMHC ETL scripts. The frontend is a Next.js dashboard with an interactive MapLibre map, municipality/census-tract switching, summary cards, a comparison chart, search, and a detail panel.

Municipal geometries use Statistics Canada 2021 cartographic census subdivision boundaries. Housing and household characteristics come from the 2021 Census Profile. Annual population estimates, rental surveys, construction and resale each have their own reporting dates.

Use **View trends** to compare up to six areas over time, inspect the same
period a year earlier and download the selected series. The [history guide](docs/phase4-analytics.md)
explains the chart, exports and data gaps.

Open **Reports** to download an area profile or a comparison of up to six
areas. Save the map or chart as a PNG. **Saved views** keeps up to 30 named
dashboard links in the current browser. Explore the [methodology](https://civicscope-gold.vercel.app/methodology)
for data definitions or read the [reporting guide](docs/phase5-reporting.md) for examples.

- **Population** includes the 2021 Census and annual July 1 municipal estimates from 2018 to 2025. The 2025 estimates are preliminary.
- **CMHC** covers October rent, vacancy and rental units for 2018–2026. Starts by dwelling type, completions and December inventories cover 2018–2025. Each observation identifies its geographic scope. Select **Show selected geography only** to exclude wider-area and allocated tract figures.
- **TRREB resale** covers January 2020 through November 2026 and six revised
  year-end tables for 2020–2025. The **Resale market — TRREB** detail panel
  lets users inspect monthly or full-year figures for one municipal area.
- **TRREB leases** cover quarterly MLS apartment transactions and monthly
  lease rents by bedroom type from Q1 2020 through Q3 2026.

Vercel serves the reviewed TRREB aggregates. TRREB figures stay at the
municipal reporting level, with source links and coverage warnings.
See [archive operations](docs/trreb-vercel-archive.md) for updates and rollback.

Census tracts use Statistics Canada 2021 cartographic boundaries and Census Profile characteristics fetched via the SDMX DF_CT dataflow.

### Data provenance

The app tracks where every value comes from instead of silently filling gaps:

- Source labels distinguish published figures, calculations, estimates, lower-confidence results and missing observations. A published figure may describe a survey zone or parent municipality. Check the geography on the label.
- The Census file preserves suppressed observations. A missing rent burden may have a labeled estimate in the dashboard when the necessary inputs are available.
- Tracts with a tiny 2016 base population have their growth rate flagged low-confidence, since a near-empty base turns ordinary growth into an absurd percentage.
- The [construction review](docs/phase5-construction.md) checks published tract figures against independent totals. The dashboard flags nine year-end discrepancies. The [rental review](docs/phase5-rentals.md) distinguishes direct rents and vacancies from survey zones and municipalities, and records which cells CMHC withheld.

## Screenshots

[Watch the dashboard walkthrough](docs/demo/civicscope-demo.webm) or [open the October 2026 rental map](https://civicscope-gold.vercel.app/?level=census_tract&metric=average_rent_total&year=2026&geoid=5350004.00&scope=local).

**Show selected geography only** keeps direct CMHC average rents for 197 of 1,338 tracts. The other tracts appear in grey. Clear the filter to see wider-area figures where available.

![Toronto tract 0004.00 with an October 2026 average rent of $1,502 and the direct observation filter enabled](docs/screenshots/direct-tract-rents.png)

<details>
<summary>View the municipal profile, reports, population growth, census tracts and mobile layout</summary>

![Selected Toronto municipality](docs/screenshots/selected-toronto.png)

![Area report options](docs/screenshots/area-report.png)

![Population growth metric view](docs/screenshots/population-growth.png)

![Census tract map layer](docs/screenshots/census-tracts.png)

![CivicScope mobile overview](docs/screenshots/mobile-overview.png)

</details>

To regenerate the screenshots from the running app, use the following commands.

```bash
cd frontend
npm run screenshots
```

The capture scripts use `http://localhost:3000` by default. Set
`CIVICSCOPE_SCREENSHOT_URL` to capture another running deployment or port.

Regenerate the demo video from the running app:

```bash
cd frontend
npm run demo:video
```

## Case Study

CivicScope answers a practical planning question: where are GTA housing affordability conditions most strained relative to local incomes, and how do those conditions differ between nearby municipalities and census tracts?

Start with the regional overview and choose a metric. Search for an area or select it on the map, inspect the detail panel, then pin areas for comparison. A source label accompanies estimates, derived indicators and data from a broader area.

See [docs/case-study.md](docs/case-study.md) for the full project narrative.

### Documentation

- [docs/architecture.md](docs/architecture.md): system design and component overview.
- [docs/data-dictionary.md](docs/data-dictionary.md): every column, metric, provenance status, and fallback formula.
- [Phase 5 reporting guide](docs/phase5-reporting.md) covers filters, period choices, source grades, comparisons and downloads.
- [Source checks](docs/etl.md) explain how to replay and reconcile the files.
- [docs/etl.md](docs/etl.md): ETL workflows and data refresh.
- [docs/tract-metric-upgrade.md](docs/tract-metric-upgrade.md): tract-metric upgrade notes and follow-ups.

## Architecture

```mermaid
flowchart LR
  user["Planner / policy analyst"] --> web["Next.js dashboard"]
  web --> api["FastAPI API"]
  api --> db["PostgreSQL + PostGIS"]
  migrations["Alembic migrations"] --> db
  seed["Packaged GTA seed data (validated)"] --> api
  statcan["Statistics Canada Census Profile + boundaries"] --> etl["Python ETL scripts"]
  cmhc["CMHC HMIP (Starts & Completions, validated)"] --> etl
  etl --> db
```

## Project Structure

```text
civicscope/
  backend/
    app/
    alembic/
    etl/
    tests/
  frontend/
    app/
    components/
    lib/
    types/
  docs/
    architecture.md
    case-study.md
    data-dictionary.md
    cmhc-source-review-2026-12-18.md
    etl.md
    launch-checklist.md
    tract-metric-upgrade.md
    deployment.md
    demo/
    screenshots/
  docker-compose.yml
  render.yaml
  Makefile
```

## Setup

Copy the example environment file if you want local overrides. Docker Compose also has safe local defaults, so this step is optional for a first run:

```bash
cp .env.example .env
```

Production-style environment values are documented in `.env.production.example`.

Run the full stack with Docker:

```bash
docker compose up --build
```

If port `3000` is already in use, set `FRONTEND_PORT=3102` in `.env` or run PowerShell with `$env:FRONTEND_PORT='3102'` before starting Docker.

Local URLs:

- Frontend: http://localhost:3000, or your configured `FRONTEND_PORT` such as http://localhost:3102
- Backend API: http://localhost:8000
- API docs: http://localhost:8000/docs
- Health: http://localhost:8000/health

Run services manually. The backend requires a running PostgreSQL + PostGIS instance
(the migrations are PostGIS-specific). The easiest way is to start just the database
with Docker, then point the backend at it:

```bash
# 1. Start the PostGIS database (or use your own Postgres+PostGIS).
docker compose up -d db

# 2. Backend (DATABASE_URL must point at PostGIS; .env.example has this value).
cd backend
python -m pip install --require-hashes -r requirements-dev.txt
export DATABASE_URL="postgresql+psycopg://civicscope:civicscope@localhost:5432/civicscope"
alembic upgrade head
uvicorn app.main:app --reload
```

```bash
cd frontend
npm install
npm run dev
```

> Note: without a PostGIS database, `alembic upgrade head` fails, because the schema uses
> PostGIS types and functions that SQLite does not support. (Tests are the exception:
> `pytest` uses an isolated in-memory SQLite database created from SQLAlchemy metadata.)

## API Reference

| Endpoint | Purpose |
| --- | --- |
| `GET /health` | Service and database health check. |
| `GET /api/geographies` | List/search GTA geographies. Defaults to municipalities; pass `type=census_tract` for tracts. |
| `GET /api/geographies/{id}` | Get one geography by internal id or GEOID. |
| `GET /api/metrics?metric=rent_burden` | Return metric values by geography. |
| `GET /api/summary` | GTA summary. |
| `GET /api/summary?ids=3520005` | Summary for selected geography IDs. |
| `GET /api/compare?ids=3520005,3521005` | Compare selected geographies. |
| `GET /api/map-data?metric=affordability_index` | GeoJSON FeatureCollection for map rendering. |
| `GET /api/map-data?metric=rent_burden&detail=display` | Map-ready GeoJSON with shared borders. Add `type=census_tract` for tract-level data. |
| `GET /api/transit-routes` | Packaged transit-route GeoJSON plus snapshot coverage, agency, timestamp, and checksum metadata. |
| `GET /api/history?type=municipality&ids=3520005&detail=extended` | All 15 CMHC series, methods, survey grades and inventory notes. |
| `GET /api/data-status?detail=extended` | Independent verification dates for six series. |

Supported metrics:

- `median_income`
- `median_rent`
- `rent_burden_pct`
- `population`
- `population_growth_pct`
- `population_estimate` (municipalities only)
- `affordability_index`
- `rent_to_income_ratio`
- `vacancy_rate`
- `average_rent_total`, `average_rent_bachelor`, `average_rent_1br`, `average_rent_2br`, `average_rent_3br_plus`
- `housing_starts_total`, `housing_starts_single`, `housing_starts_semi`, `housing_starts_row`, `housing_starts_apartment`
- `housing_completions`
- `units_under_construction`
- `unabsorbed_units`
- `rental_universe`
- `transit_score` and `transit_route_count` (tracts only)

The backend accepts aliases such as `rent_burden`, `income`, `rent` and `growth`. Use `year` for October surveys (2018–2026), annual construction and July estimates (2018–2025). The single 2021 Census vintage ignores `year`. Use `latest_rentals=true` on a Census map to include the latest October survey alongside the last completed construction year.

## Data Sources

The packaged seed covers GTA lower/single-tier municipalities:

- Toronto
- Peel municipalities: Mississauga, Brampton, Caledon
- York municipalities: Vaughan, Markham, Richmond Hill, Aurora, Newmarket, King, Whitchurch-Stouffville, East Gwillimbury, Georgina
- Durham municipalities: Pickering, Ajax, Whitby, Oshawa, Clarington, Uxbridge, Scugog, Brock
- Halton municipalities: Oakville, Burlington, Milton, Halton Hills

The [1,338 census tracts](docs/tract-metric-upgrade.md) cover 23 municipalities with 6,677,837 residents in 2021. Brock and Scugog add 34,148 residents at the municipality level. Statistics Canada cartographic boundaries and Census Profile values are matched by identifier. Missing observations remain blank in the source tables.

The [data dictionary](docs/data-dictionary.md) describes definitions and reporting periods.

- **Housing construction** uses published type and inventory counts for all 1,338 mapped tracts in 2023–25. Earlier breakdowns cover 1,194 historical matches. The direct-only filter keeps the 340 whose footprints also match. Older headline starts and completions may include labeled estimates.
- **Rent and vacancy** use direct published observations first, then a labeled survey zone or parent municipality when available. October 2026 has direct average rents in 197 tracts and vacancy rates in 164. Each bedroom group has its own coverage. The same-building change compares properties surveyed in both years.
- **Rental units** use CMHC’s published counts in 716 tracts in 2023, 722 in 2024, 725 in 2025 and 727 in 2026. Other counts for these years remain unavailable. Earlier allocations are labeled.

> **Note:** Turnover rate and availability rate are defined in the CMHC schema but CMHC's RMS summary export does not include values for them. These metrics are not exposed in the UI and contain no data. They may be populated in a future release if CMHC makes this data available.

Current and planned sources:

- Statistics Canada Census Profile Web Data Service/downloads for income, shelter costs, population, renters, and affordability indicators.
- Statistics Canada 2021 Cartographic Boundary Files for census subdivisions and census tracts.
- Ontario GeoHub municipal boundaries for provincial municipal layers.
- CMHC Housing Market Information Portal for rental, construction and absorption observations.
- [Scheduled transit service](docs/phase5-transit.md) for December 13–19, 2026, covers 629 routes from TTC, GO Transit, MiWay, Brampton Transit, Durham Region Transit, UP Express, Oakville Transit, Milton Transit and York Region Transit. Burlington Transit is outside this release.

## Metric Definitions

`rent_to_income_ratio = annualized median rent / median household income`

`affordability_index = 100 * (0.30 / rent_to_income_ratio)`

An affordability score of 100 means median rent is exactly 30 percent of median household income. Higher values indicate more affordability. GTA `rent_burden_pct` values come from the Statistics Canada Census Profile tenant shelter-cost burden characteristic.

Summary cards use weighted averages of local median values, which are useful for a demo dashboard but should not be treated as official regional medians.

## ETL Workflows

Print the official Statistics Canada CSD boundary query URL:

```bash
docker compose exec backend python etl/load_geo.py --print-url
```

Load GTA municipal boundaries from the Statistics Canada cartographic boundary service:

```bash
docker compose exec backend python etl/load_geo.py
```

Print the official Statistics Canada census tract boundary query URL:

```bash
docker compose exec backend python etl/load_tracts.py --print-url
```

Load packaged census tract rows into an existing local database:

```bash
docker compose exec backend python etl/load_tracts.py --from-seed
```

Refresh packaged census tract rows from a Statistics Canada CT GeoJSON file or URL:

```bash
docker compose exec backend python etl/load_tracts.py --update-seed --geojson /app/data/statcan_ct.geojson
```

This refresh is geometry-only and preserves official tract metrics. It aborts if
boundary identifiers no longer match the metric seed. The explicit
`--replace-metrics-with-estimates` flag exists for demo-only rebuilds and must not be
used for publication data.

Refresh the packaged offline seed geometries from the same official service:

```bash
docker compose exec backend python etl/load_geo.py --update-seed
```

Print a Census Profile WDS URL for selected CSDUIDs and characteristic IDs:

```bash
docker compose exec backend python etl/load_census.py --print-profile-url 3520005 3521005 --characteristics 1 2 229 1476 1478 1480
```

Load official 2021 Census Profile metrics for all 25 GTA municipalities:

```bash
docker compose exec backend python etl/load_census.py --official-gta
```

Refresh the packaged offline seed metrics from the official Census Profile API:

```bash
docker compose exec backend python etl/load_census.py --update-seed
```

Load a normalized Census Profile CSV extract:

```bash
docker compose exec backend python etl/load_census.py --csv /app/data/statcan_metrics.csv
```

Check the CMHC census-tract construction series against the published
metro totals and recheck the survey zones. The example writes a temporary
construction CSV and leaves packaged data unchanged.

```bash
docker compose exec backend python etl/load_cmhc_tracts.py --self-test
docker compose exec backend python etl/load_cmhc_tracts.py --generate-csv --output /tmp/reviewed-scss.csv
docker compose exec backend python -m etl.verify_cmhc_zones
docker compose exec backend python -m etl.verify_cmhc_rms
docker compose exec backend python -m etl.verify_cmhc_construction
docker compose exec backend python -m etl.verify_population
```

The [ETL guide](docs/etl.md#cmhc-tract-verification) covers the complete
monthly review for 2023–25 completions and how to replay the cached files.

## Database Migrations

Docker Compose runs `alembic upgrade head` before starting Uvicorn. The API checks the database revision during startup. Revision `0015` corrects municipal CMHC observations, `0016` updates transit, `0017` restores the four shoreline tracts and `0018` applies the audited tract construction data. Keep code, migrations and packaged files together. Back up the database and review the [upgrade and rollback notes](docs/audit-2026-12-18.md) before changing an existing installation.

Run migrations manually:

```bash
docker compose exec backend alembic upgrade head
```

Check migration state:

```bash
docker compose exec db psql -U civicscope -d civicscope -c "SELECT version_num FROM alembic_version;"
```

## Testing

Run everything:

```bash
make test          # backend pytest + frontend vitest
make lint          # typecheck + eslint
make frontend-e2e  # Playwright browser tests (needs backend running)
```

The dashboard job also runs `python scripts/verify_local_geographies.py` against a disposable local API on port 8000. It checks the map, summary and comparison results and all 10,904 geographic observations in the eight-year history. Use the [local verification steps](docs/release-verification.md#local-data-check) with a test rate limit.

### Individual checks

```bash
cd backend && pytest                   # PostgreSQL checks need POSTGIS_TEST_DATABASE_URL
cd frontend && npm run test:unit       # Vitest unit tests
cd frontend && npm run test:e2e        # Dashboard journeys and browser smoke checks
cd frontend && npm run typecheck       # TypeScript strict mode
cd frontend && npm run lint            # ESLint
```

**Test coverage highlights:**

- **Backend and opt-in PostgreSQL integration tests** cover API endpoints, data migrations, provenance, refresh safety, conservation rules, ETL coverage gates, metric calculations, and validation
- **Playwright browser tests** cover map rendering, shareable URL/history state, theme/layer persistence, metric selection, search, retry states, responsive controls, comparison, provenance, accessibility, and critical journeys repeated in Chromium, Firefox, and WebKit; separate production-build suites verify the TRREB archive
- **Vitest unit tests** cover formatting, request cancellation/timeouts, cache keys, dashboard URL state, transit-map helpers, reduced-motion behavior, spreadsheet-safe CSV exports, color semantics, labeling, and CMHC classification
- **axe-core WCAG accessibility checks** run in CI; automated checks supplement manual visual and keyboard review
- **Rate limiting** at 60 req/min per IP via slowapi

The Playwright suite expects the backend API running at `NEXT_PUBLIC_API_URL` or `http://127.0.0.1:8000`. It starts its own Next.js server on port `3101`. To run against Docker, pass `PLAYWRIGHT_PORT=3102`.

[CivicScope CI](https://github.com/FloaterW/civicscope/actions/workflows/ci.yml) reports current test counts and results for each commit. It runs dependency audits, backend pytest, frontend typecheck/lint/build, Vitest, Playwright across Chromium plus critical Firefox and WebKit journeys against a freshly seeded API, schema migration round trips and guarded data corrections against real PostGIS, and production Docker builds/startup checks. CodeQL and Dependabot add scheduled static analysis and update checks.

Screenshot generation:

```bash
cd frontend
npm run screenshots
```

## Deployment Notes

See `docs/deployment.md` for a deployment checklist.
See `docs/launch-checklist.md` for the exact GitHub, Render, and Vercel launch sequence.

Current production stack:

- **Database:** Render PostgreSQL 16 from `render.yaml` by default; an external PostGIS provider such as Neon can be used by supplying `DATABASE_URL`
- **Backend API:** Render Docker web service
- **Frontend:** Vercel (Next.js auto-deploy from `main` branch)
- Render Blueprint: `render.yaml`
- Vercel project config: `frontend/vercel.json`
- Migrations: `alembic upgrade head` runs automatically on backend startup.
- CORS: set `CORS_ORIGINS` to the deployed frontend URL and any local preview URLs needed for testing.

SQLite test databases still use SQLAlchemy metadata creation for fast isolated tests.

## Resume Bullets

- Built CivicScope, a geospatial housing-affordability analytics platform using Next.js, FastAPI, PostgreSQL/PostGIS, and public-data-ready workflows to visualize rent burden and income patterns across Greater Toronto Area municipalities and census tracts.
- Designed ETL-ready civic data workflows for Statistics Canada municipal and census tract boundary loading, Census Profile metric normalization, PostGIS geometry indexing, and GeoJSON API delivery for interactive map visualizations.
- Tracked each CMHC field's source across the map, comparison and history endpoints, with separate checks for survey zones, municipal fallbacks, estimates and missing data.
- Implemented production-style API, database, CI (GitHub Actions gating every push), testing, and Docker workflows for a public-sector analytics dashboard used to compare housing affordability across regions.

## Performance & Security

- **Next.js standalone output** with tree-shaking; heavy components (`ComparisonPanel`, `DetailPanel`) are code-split via `next/dynamic`
- **Tailwind CSS** compiles utility styles without client-side style injection
- **GZip compression** on all API responses via Starlette middleware
- **HTTP caching** — `Cache-Control: public, max-age=3600, stale-while-revalidate=86400` on census data endpoints (2021 data is immutable)
- **Map boundaries** — SQLite, PostGIS and the dated copy use the same [shared borders](docs/etl.md). A source change restores full resolution until the next build.
- **PostGIS spatial indexing** — GiST index on `geographies.geom` for efficient spatial queries
- **Rate limiting** — 60 requests/minute per IP via slowapi
- **Security headers** — a restrictive Content Security Policy, HSTS, cross-origin opener isolation, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, and CORS locked to configured origins
- **Reproducible dependencies** — npm lockfile plus hash-locked Python runtime/development environments, audited in CI
- **Bundle analysis** available via `npm run build:analyze` (`@next/bundle-analyzer`)

## Current Limitations

- Packaged seed data remains available for offline demos even though the database can refresh boundaries and metrics from Statistics Canada and CMHC.
- The native PostGIS `geom` column is currently backfilled from stored GeoJSON; a future migration can make it the canonical geometry store.
- Census tract boundaries and metrics use official Statistics Canada 2021 Census Profile values (SDMX DF_CT). A small number of tracts have source-suppressed values, surfaced as "Not available".
- Earlier tract boundaries can differ from the mapped areas. Some construction totals and older rental counts are allocated. The [CMHC geography checks](docs/phase5-construction.md#historical-geography) explain which historical figures can be compared directly.
- Dissemination areas and parcel-level workflows remain planned expansion paths.
- Transit access counts distinct routes scheduled during the selected service week with a stop inside or within 800 m of each tract. Scores include tracts with zero routes. Frequency, walking distance and travel time are outside this measure.

## How this was built

I designed the architecture, data model and source tracking and led the investigation of a boundary mismatch between CMHC’s historical tract tables and the 2021 Census. The [audit notes](docs/audit-2026-12-18.md) describe what was reconciled and where published observations are still unavailable.

## License

MIT. See [LICENSE](LICENSE).
