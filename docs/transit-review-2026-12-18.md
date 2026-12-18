# Transit service review, December 18, 2026

## What changed

CivicScope now counts passenger service on **December 13–19, 2026** in
`America/Toronto`. The seven configured operators include UP Express and
Oakville Transit for the first time. A complete snapshot requires service on
each date from every listed operator. It covers only the named operators.
It describes scheduled routes and cannot establish actual service, frequency,
travel time or walking distance.

| Operator | Eligible trip records | Distinct passenger stop locations | Routes |
| --- | ---: | ---: | ---: |
| TTC | 104,164 | 9,345 | 230 |
| MiWay | 11,841 | 3,122 | 67 |
| GO Transit | 11,298 | 881 | 44 |
| Brampton Transit | 10,889 | 2,844 | 70 |
| Durham Region Transit | 4,120 | 1,913 | 38 |
| UP Express | 1,090 | 5 | 1 |
| Oakville Transit | 2,779 | 1,151 | 35 |

The combined network has 19,251 distinct passenger stop coordinates and
485 representative route shapes. UP Express contributes to 33 tracts.
Oakville Transit contributes to 73, including 36 with no other configured
service. Tract `5350612.05` now has 24 nearby routes. Among the original
1,334 tracts, the number with zero routes fell from 128 to 92. One of the
four newly included shoreline tracts also has zero routes, for 93 in total.

### Interpreting the score

Method `routes-within-800m-service-week-v4` counts each distinct agency
and route serving a stop within a tract or within 800 metres of its
polygon. The [GTFS stop-time fields](https://gtfs.org/documentation/schedule/reference/#stop_timestxt)
distinguish stops from timing points. A stop where passengers can only board,
only alight, or arrange service in advance counts. A call where both
actions are prohibited does not. This removed 19 otherwise counted
route-stop pairs and changed the route count in three tracts.

The 10th and 90th percentiles across all 1,338 tracts, including zeroes,
are 1 and 21.3 routes. The score maps these to 0 and 100, clamps outside
that range and rounds to one decimal. The median route count is 11.
Compared with the [December 7–13 release](transit-review-2026-12-13.md),
108 tracts changed counts and 1,060 changed scores. In 982 of those tracts,
only the score changed. For example, Brampton tract `5350528.31` still has
15 routes. Its score changed from 70.0 to 69.0
because the comparison distribution changed. These changes cannot be
interpreted as a trend in local service.

## Why the scheduled check failed

[The December 14 validation job](https://github.com/FloaterW/civicscope/actions/runs/49457941046/job/152247561564)
downloaded the original five feeds. TTC lacked dates for the requested
December 14–20 week, so the job stopped before scoring. A December 18
download with the same reported archive size starts on December 20.
The failed job retained no source ZIP, so its exact contents are unknown.

The loader now checks calendar exceptions and computes a single seven-day
window across all feeds. The default is the current Toronto date. At an
outer timetable boundary it permits a start up to six days ahead, or a
start up to six days earlier if the week still includes today. The console
and manifest record any shift. Missing dates inside that window, expired
feeds, ambiguous schedule generations and incompatible time zones still
stop the calculation. An explicit `--service-start` always requires the
exact requested week.

The seven fresh downloads produced a complete **December 20–26** candidate
in an isolated PostGIS run. Current files select this same week when using
December 14 or December 21 as the reference date. That holiday week has
445 routes. Its hashes are recorded as `candidate_sha256` in the
[refresh evidence](../backend/app/data/refresh_manifest.json). It remains
separate from the published week.

## Source selection and checks

For December 13–19 the TTC timetable comes from the
[December 7 validation archive](https://github.com/FloaterW/civicscope/actions/runs/47916211716/artifacts/16102637942).
Its source URL, retrieval time and SHA-256 match the prior release. The
retained TTC schedule covers each chosen date. The other six schedules were
retrieved on December 18. The [published manifest](../backend/app/data/transit_manifest.json)
records the separate retrieval times and archive hashes. The source check
timestamp reflects the successful December 18 comparison with all fresh
feeds.

- [Metrolinx](https://www.gotransit.com/en/partner-with-us/software-developers)
  publishes distinct GO and UP Express schedules. GO has seven rail lines
  and no UP route. Shared stations do not make those services interchangeable.
  The [attribution metadata](../frontend/data/transit-attribution.json)
  includes the publisher's required credit from section 3 of its agreement.
- The [Town of Oakville dataset](https://www.arcgis.com/home/item.html?id=d78a1c1ad6a940009de8b68839a8f606)
  identifies Oakville Transit and links to its
  [Open Data Licence](https://www.oakville.ca/town-hall/plans-strategies/open-data/open-data-licence/).
  The release includes its multi-source attribution. The current file ends
  December 26. Verify its replacement before using later service dates.
- The [Town of Milton's feed](https://www.arcgis.com/home/item.html?id=6d91cda9496043a395710d0a73a7699f)
  covers December 13–19. Its
  [holiday closures](https://www.milton.ca/parking-transportation/transit/schedules/)
  explain the absence of trips on December 25 and 26. Adding Milton
  requires a reviewed closure policy that distinguishes these dates from
  unavailable data. This release excludes Milton Transit.
- The [Burlington Transit schedule](https://opendata.burlington.ca/gtfs-rt/)
  begins January 10, 2027. [York Region Transit](https://www.yrt.ca/about-yrt/open-data/)
  asks users to request access. Neither provider contributed data.

### Verification and rollback

1. For an offline replay, use a disposable seeded PostGIS database and the
   seven original ZIPs, preserving each retrieval timestamp. Verify their
   SHA-256 values against the manifest. From the isolated backend run
   `python etl/load_transit.py --skip-download --service-start 2026-12-13 --generate-csv --output transit_scores.csv --manifest-output transit_manifest.json --routes-output transit_routes.geojson`.
   The regenerated manifest will have a new packaging timestamp.
2. An independent calendar and stop parser grouped eligible route IDs by
   coordinates. A separate PostGIS spatial join against 1,338 valid tract
   boundaries and independent inclusive decile calculation reproduced every
   route count and score. Independent selection of each most common eligible
   shape matched all 485 routes and their coordinates. Repeating both
   checks for the holiday week confirmed all 1,338 pairs and 445 shapes.
3. Revision `0016_transit_up_express` pins the 1,090 changed pairs. It updates
   only 2021 tract records with the expected boundary and old values.
   In isolated PostGIS, upgrade, downgrade and second upgrade reproduced
   all 1,334 original tracts and preserved the other fields of all 1,359
   metric records. Revision `0017_add_coastal_tracts` adds the four
   remaining pairs, using the same 1,338-tract score distribution. A separate
   rehearsal through revision 0017, back to 0015 and up to 0017 again
   confirmed all scores, route counts and valid geometries at each step.
   Roll back the matching application and snapshot together. A startup
   configured to reseed will use the files in the deployed release.
4. After deployment, verify the service dates, seven operators and 485
   routes on `/api/transit-routes`. Check `5350528.31` for 15 routes and
   69.0 and `5350612.05` for 24 and 100. A successful new
   [transit validation](https://github.com/FloaterW/civicscope/actions/workflows/data-refresh.yml)
   can resolve [incident 106](https://github.com/FloaterW/civicscope/issues/106).
