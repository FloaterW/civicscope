# Dependency review · December 13, 2026

## Reviewed changes

[Backend proposal #96](https://github.com/FloaterW/civicscope/pull/96) supplied the six new minimum versions. Its generated development lock dropped pip and Windows-only dependencies. Both locks attempted to install uvloop on Windows. Those failures appeared in the [backend and Windows jobs](https://github.com/FloaterW/civicscope/actions/runs/49015543834) and the [dependency audit](https://github.com/FloaterW/civicscope/actions/runs/49015543791). We applied the inputs and regenerated both locks from the last verified release using uv 0.13.7.

| Dependency | Previous lock | Reviewed lock |
| --- | --- | --- |
| FastAPI | 0.141.1 | 0.166.0 |
| Uvicorn with standard extras | 0.54.0 | 0.56.0 |
| SQLAlchemy | 2.1.8 | 2.1.10 |
| psycopg with binary extras | 3.3.8 | 3.3.10 |
| Pydantic | 2.13.5 | 2.14.4 |
| httpx2 for tests | 2.16.0 | 2.18.1 |

Related changes include psycopg-binary 3.3.10, pydantic-core 2.50.5, httpcore2 2.18.1 and FastAPI's new opentelemetry-api 1.46.1 dependency. The latter introduces no service configuration. Both locks retain their OS selectors, pip stays at 26.2.1 in development, and filelock stays at 4.3.0.

We verified these action commits against the corresponding upstream release tags. The annotated CodeQL tag resolves to the same commit for initialization and analysis.

| Proposal | Upstream tag | Pinned commit |
| --- | --- | --- |
| [#92](https://github.com/FloaterW/civicscope/pull/92) | [CodeQL v4.39.5](https://github.com/github/codeql-action/releases/tag/v4.39.5) | `915412ff23e8b7659517e607487dbeae018f2934` |
| [#93](https://github.com/FloaterW/civicscope/pull/93) | [Dependency Review v5.0.1](https://github.com/actions/dependency-review-action/releases/tag/v5.0.1) | `bbc44d14a204704ccc493733616cd1e93a0321ec` |
| [#98](https://github.com/FloaterW/civicscope/pull/98) | [Setup Node v7.2.0](https://github.com/actions/setup-node/releases/tag/v7.2.0) | `8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce` |

## Recovering a host-specific update

The [Dependabot options reference](https://docs.github.com/en/code-security/reference/supply-chain-security/dependabot-options-reference) provides no setting for uv universal mode in its [pip-compile updater](https://github.com/dependabot/dependabot-core/blob/main/python/lib/dependabot/python/file_updater/pip_compile_file_updater.rb). Keep scheduled proposals, security scans and native checks enabled. The lock checker now evaluates both platforms on either runner and flags the specific omissions above. An update can still fail CI when the bot drops markers.

Start with the accepted runtime and development lock files on a clean review branch. Apply the reviewed input changes to the two `.in` files. Running the compiler directly on the damaged locks from #96 also upgraded unrelated pip and tzdata versions in a local replay.

Use the following commands from the repository root with uv 0.13.7. Substitute the reviewed exact targets for each new proposal. The second pass preserves the selected versions and restores the standard generation header.

```sh
uv pip compile backend/requirements.in --universal --python-version 3.12 --generate-hashes --no-strip-markers --index-url https://pypi.org/simple --output-file backend/requirements.txt --upgrade-package fastapi==0.166.0 --upgrade-package uvicorn==0.56.0 --upgrade-package sqlalchemy==2.1.10 --upgrade-package psycopg==3.3.10 --upgrade-package pydantic==2.14.4
uv pip compile backend/requirements.in --universal --python-version 3.12 --generate-hashes --no-strip-markers --index-url https://pypi.org/simple --output-file backend/requirements.txt
uv pip compile backend/requirements-dev.in --universal --python-version 3.12 --generate-hashes --no-strip-markers --index-url https://pypi.org/simple --output-file backend/requirements-dev.txt --upgrade-package httpx2==2.18.1
uv pip compile backend/requirements-dev.in --universal --python-version 3.12 --generate-hashes --no-strip-markers --index-url https://pypi.org/simple --output-file backend/requirements-dev.txt
```

The independent replay using the [production baseline](https://github.com/FloaterW/civicscope/commit/fcc0589dd1b3506ee7d80de2d803fa0247ccf844) produced byte-identical locks. Run the [native installation and validation checks](backend-dependency-locks.md) on both supported systems after reviewing the diff.

## Verification

Fresh Windows CPython 3.12.10 and Linux CPython 3.12.16 installations passed hash verification, native dependency closure checks including extras, pip check, and nine dependency regression tests each. Both runtime and development pip-audit scans reported zero known vulnerabilities on each platform. The installed AnyIO test plugin still warns that pytest 10 will remove an internal alias. Pytest remains below version 10.

Separate runtime-only installations on both systems loaded CivicScope and the expected package versions. The initial full test runs overlapped changes to transit and source verification fixtures. With those edits in place, all 55 checks covering the affected files and dependency locks passed on both platforms.

Once the migration and construction coverage fixtures were updated, a frozen Linux backend run passed 595 tests and 60 subtests. The eight database-only tests skipped in that run passed separately on Linux and Windows with the disposable PostGIS database. Four more source-validation tests landed during that run. Both systems passed the 40 focused tests including those additions, the tract migration, the rental pilot and dependency checks.

## Production migration rehearsal

An isolated PostgreSQL 16 / PostGIS 3.4 database used the previous production revision `fcc0589` and its dependencies to migrate to 0012 and load packaged data. The migration checks used the new dependencies with startup seeding disabled.

- Upgrading to 0013 reconciled all 1,334 tract count and score pairs to the new transit CSV. 1,140 pairs changed. The number of tracts with no nearby routes dropped from 175 to 128.
- All 1,359 geometries remained valid. Row fingerprints for geographies, non-transit metric fields, 200 municipal CMHC records and 8,198 tract CMHC records remained unchanged.
- Downgrading to 0012 restored the original fingerprints and every transit value. Reapplying 0013 reproduced the upgraded state. Seven dedicated PostGIS tests passed, and the application data fingerprints still matched afterward.
- The first populated 0014 rehearsal exposed a PostgreSQL parameter type conflict during insertion. The transaction rolled back without changing the records or revision. Selecting the geography ID from the geographies table resolved the conflict. A populated PostGIS regression test covers this path.
- The corrected 0014 added 1,884 tract-year records, corrected 257 and withdrew 30. All 10,052 records matched the packaged CSV by tract, year, value and source. Each of the 1,334 tracts had an official 2025 starts count. No official tract completions were present for 2025.
- Downgrading to 0013 restored the prior 8,198 observations. The 30 reinserted records received new internal serial IDs. Reapplying 0014 reproduced all 10,052 observations. The other tables retained identical fingerprints across these operations.
- A second, empty database passed the full migration to head, downgrade to base and upgrade to head. After seeding, all geographies, census metrics, municipal CMHC and tract CMHC records matched the upgraded database, excluding internal IDs. All eight dedicated PostGIS integration checks passed on both databases.
- A local production-mode startup with seeding enabled and forced reseeding disabled passed the health check. The display API returned the exact 2025 starts and transit scores for every tract, labeled 2025 completions as estimates, and correctly compared two tracts including one with zero starts.
- With startup seeding off, all 16 historical construction maps returned 1,334 unique tracts each. For 2018–2025 the API matched all packaged counts and source labels, including zeroes. Across 21,344 observations, 16,001 were official, 101 were estimates from parent tracts and 5,242 were labeled municipal estimates. We checked the source labels for the municipal estimates, which have no published tract figure for direct comparison.
