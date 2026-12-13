# Transit service review, December 13, 2026

## Decision

Use the five archived GTFS schedules for **December 7–13, 2026**, inclusive,
in `America/Toronto`. All five configured operators have service every day.
“Complete” refers to those five operators. Other GTA operators fall outside
the calculation. These figures describe scheduled service during one week.
They cannot establish actual operation, frequency, travel time or walkability.

The previous June snapshot excluded Brampton Transit. The [December 3
review](source-refresh-review-2026-12-03.md) also found two generations of
GO Transit IDs in the November 30 candidate. The December 7 feeds contain
44 distinct active GO routes. We found no overlapping schedule generations
with the same public identity in those 44 routes.

The December 7 candidate counted all trips in the files. That included
Brampton route 219, whose service begins in January 2027. Selecting the
week removes that route and excludes out-of-week trips on other routes.
Compared with the unfiltered candidate, 12 tracts changed route counts and
12 changed scores. The published artifacts use the filtered calculations.

## Evidence and independent checks

The [December 7 validation run](https://github.com/FloaterW/civicscope/actions/runs/47916211716)
created [candidate-transit](https://github.com/FloaterW/civicscope/actions/runs/47916211716/artifacts/16102637942).
The downloaded ZIP matched the GitHub size of 65,006,539 bytes and SHA-256
`4c6942e83b463d1948f1ac5a6eb89701567fcc194f22cfb9648b0785358f92c0`.
All ten members matched the extracted files. The five input ZIPs passed
checksum, source URL, timestamp and archive checks. GitHub lists an expiry
of January 6, 2027. The ZIPs are review evidence and are excluded from the app.

An isolated PostgreSQL 16 / PostGIS 3.4 replay reproduced all 1,334 original
scores and 450 original route features. Separately filtering the retained
GTFS trips to the selected dates reproduced the corrected CSV and GeoJSON
byte for byte. A separate join of eligible stop coordinates and route IDs
against all 1,334 valid tract geometries found zero count discrepancies.

| Operator | Active trip records | Distinct stop coordinates | Routes |
| --- | ---: | ---: | ---: |
| TTC | 104,164 | 9,349 | 230 |
| MiWay | 11,841 | 3,122 | 67 |
| GO Transit | 11,394 | 881 | 44 |
| Brampton Transit | 10,889 | 2,849 | 70 |
| Durham Region Transit | 4,120 | 1,913 | 38 |

The merged network has 18,107 unique stop locations and 449 representative
route features. Nearby route counts range from 0 to 48, with a median of 11.
Brampton Transit contributes to 191 tracts, including 50 where it is the only
configured provider. Tract `5350528.31` has 15 routes, 11 from Brampton,
and a score of 70.0. Tract `5350528.50` has 14 routes, 10 from Brampton,
and a score of 65.0.

Compared with the June seed, 1,140 tract count/score pairs changed and the
number of tracts with zero routes fell from 175 to 128. The independent
seeded database upgrade, downgrade and second upgrade confirmed all 1,334
pairs and preserved unrelated values. The provider set, service dates and
normalization changed, so this difference cannot measure an improvement
in service over time.

## How the method works

- `routes-within-800m-service-week-v3` uses seven consecutive local service
  dates so weekday and weekend schedules can both contribute. The importer
  applies additions and removals in `calendar_dates.txt` to weekly service
  in `calendar.txt`. Dates supplied solely through exceptions also work.
  After-midnight trips retain their GTFS service date. See the
  [GTFS Schedule reference](https://gtfs.org/documentation/schedule/reference/).
- The importer checks local time offsets for the chosen week. Brampton's
  `America/New_York` has the same service-day offsets as Toronto that week.
  A missing day for an operator stops publication. So do active route IDs
  with the same operator, short name, long name and mode in disjoint
  schedule periods. Review ambiguous versions before changing the window.
- A route contributes once per tract if an active trip serves a stop inside
  or within 800 metres of the tract polygon. Stop coordinates use six
  decimal places. Counts distinguish the same route ID at different agencies.
  The overlay uses the most common shape among eligible trip records for
  each route. Counts include stops on all eligible variants.
- The 10th and 90th percentiles across all tracts, including zeros, were
  1 and 21 routes. The score maps those endpoints linearly to 0 and 100,
  clamps outside that range and rounds to one decimal place.

## Future refreshes and incident recovery

1. Run **Validate data refresh** for `transit` with its disposable PostGIS
   service. The default start is the run's Toronto date. For an offline
   replay, use an isolated backend copy with a seeded disposable database.
   Verify `source-inputs.json`, place the five ZIPs in
   `app/data/gtfs_cache/` with their recorded retrieval times, then run
   the following from that backend directory with `DATABASE_URL` pointing
   to the disposable database. Replace the date for a different week.

   ```bash
   python etl/load_transit.py --skip-download --service-start 2026-12-07 --generate-csv --output transit_scores.csv --manifest-output transit_manifest.json --routes-output transit_routes.geojson
   ```

2. Confirm every service date, agency, route, tract and hash. Compare the
   counts, zeroes and normalization with the previous package. Preserve
   both candidate and reviewed hashes when recalculating. The source-check
   date remains December 7 for this package. Replaying the same inputs on
   December 13 did not refresh their retrieval dates.
3. Promote the three reviewed artifacts together, update only the transit
   record in `refresh_manifest.json`, and test an upgrade and rollback
   with a versioned data migration for already seeded databases. Verify
   the [packaged manifest](../backend/app/data/transit_manifest.json)
   against the deployed `/api/transit-routes` metadata, 449 features and
   the two tract checks above for this release.
4. For [source verification issue #89](https://github.com/FloaterW/civicscope/issues/89),
   confirm that deployed `/api/data-status` returns 1,359 geographies and
   transit reports `check_status=checked` and `coverage=complete`. Run
   [Production health checks](https://github.com/FloaterW/civicscope/actions/workflows/keep-alive.yml)
   and verify that the bot resolves the transit issue. The 14-day check
   interval applies to verified source evidence. A historical service
   week is valid. Partial or unknown coverage and an unreachable endpoint
   cannot close the issue.

## Additional operators investigated

- [UP Express](https://www.gotransit.com/en/information-resources/software-developers)
  has a [separate static feed](https://assets.metrolinx.com/raw/upload/Documents/Metrolinx/Open%20Data/UP-GTFS.zip).
  The inspected file starts December 9 and cannot cover the selected week.
  A December 14–20 diagnostic found one route with five stop locations.
  Check for overlap with GO and repeat the five-provider comparison before
  expanding the provider set.
- [Burlington Transit](https://opendata.burlington.ca/gtfs-rt/) offers a
  [static GTFS download](https://opendata.burlington.ca/gtfs-rt/GTFS_Data.zip).
  The inspected schedule runs January 10 through March 6, 2027. Neither
  December week qualified.
- [York Region Transit](https://www.yrt.ca/about-yrt/open-data/) requests an
  agreement through its [GTFS form](https://forms.yrt.ca/YRT-GTFS-Data).
  No application was submitted or terms accepted.
- [Oakville](https://www.oakvilletransit.ca/schedules-maps/) and
  [Milton](https://www.milton.ca/parking-transportation/transit/schedules/)
  publish rider schedules. This review did not verify matching static GTFS
  ZIPs for those operators and dates.
