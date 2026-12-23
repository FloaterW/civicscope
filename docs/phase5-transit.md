# Transit review, December 23, 2026

## Service week and scope

CivicScope counts scheduled passenger routes for **December 13–19, 2026**,
in Toronto time. All nine operators ran scheduled trips on all seven days.
This keeps the same pre-holiday dates as the
[December 18 release](transit-review-2026-12-18.md). The change in coverage
comes from adding York Region Transit and Milton Transit. It cannot establish
that operators increased service.

| Operator | Eligible trip records | Distinct passenger stop locations | Routes |
| --- | ---: | ---: | ---: |
| TTC | 104,164 | 9,345 | 230 |
| MiWay | 11,841 | 3,122 | 67 |
| GO Transit | 11,298 | 881 | 44 |
| Brampton Transit | 10,889 | 2,844 | 70 |
| Durham Region Transit | 4,120 | 1,913 | 38 |
| UP Express | 1,090 | 5 | 1 |
| Oakville Transit | 2,779 | 1,151 | 35 |
| Milton Transit | 1,066 | 417 | 19 |
| York Region Transit | 9,124 | 4,809 | 125 |

There are **629 routes** and **24,472 distinct passenger stop locations**
after co-located stops are combined at six decimal places. An eligible trip
record runs on at least one of the seven dates. A daily service can use a
single trip record on multiple days. School and limited-service routes can
qualify. The numbers describe timetables. Actual arrivals, frequency,
travel time, walking distance and service reliability are outside this measure.

## What the score measures

A route qualifies for a tract if any passenger stop is inside or within
800 metres of its polygon. Each operator and route ID pair counts once.
The [GTFS pickup and drop-off rules](https://gtfs.org/documentation/schedule/reference/#stop_timestxt)
include advance arrangements and one-way passenger access. The calculation
excluded 9,409 stop-time records with both boarding and alighting prohibited.
The overlay draws one representative shape per route, the shape occurring
most often among eligible trip records. Stops on every active branch count
towards the score.

The score scales route counts linearly between the 10th and 90th percentiles
across all 1,338 tracts, including zeroes. Scores are clamped to 0–100 and
rounded to one decimal. The percentile thresholds moved from 1 and 21.3
to 4 and 23 routes. The median moved from 11 to 13. **A score of zero
can mean up to four nearby routes.** Check the count to distinguish these cases.

York Region Transit serves 281 tracts by this measure, including 54 with no
previously counted route. Milton serves 36, including 13 previously at zero.
The number of tracts with no counted routes fell from 93 to 26. Counts changed
in 317 tracts. Another 877 retained their counts but changed score as the
regional distribution shifted.

| Tract | Prior routes | Current routes | Current score | Explanation |
| --- | ---: | ---: | ---: | --- |
| Markham `5350400.16` | 1 | 11 | 36.8 | 10 York and 1 TTC |
| Markham `5350403.16` | 5 | 20 | 84.2 | 15 York, 3 TTC and 2 GO |
| Brampton `5350528.31` | 15 | 15 | 57.9 | The previous score was 69.0 |
| Oakville `5350612.05` | 24 | 24 | 100.0 | All 24 are Oakville routes |

## Inputs and permitted use

The [transit manifest](../backend/app/data/transit_manifest.json) records
all nine SHA-256 digests, retrieval times, dates, method and output hashes.
The [refresh manifest](../backend/app/data/refresh_manifest.json) links each
input to the review. A feed's retrieval date can differ from its service dates.

* The TTC schedule comes from the [December 7 archive](https://github.com/FloaterW/civicscope/actions/runs/47916211716).
  MiWay, GO Transit, Brampton, Durham, UP Express and Oakville come from the
  [December 18 archive](https://github.com/FloaterW/civicscope/actions/runs/50399017623).
  The newer Oakville feed changed 11 representative shapes. The counts for
  the original seven operators remained identical across all tracts.
* The [Town of Milton catalogue](https://www.arcgis.com/home/item.html?id=6d91cda9496043a395710d0a73a7699f)
  identifies the [live schedule](https://metrolinx.tmix.se/gtfs/gtfs-milton.zip).
  For this week use [Mobility Database's dated Milton copy](https://files.mobilitydatabase.org/mdb-759/mdb-759-202612100001/mdb-759-202612100001.zip)
  covering December 8 through January 2. The [archive entry](https://mobilitydatabase.org/feeds/gtfs/mdb-759)
  identifies the provider.
* The [York Region Transit archive entry](https://mobilitydatabase.org/feeds/gtfs/mdb-728)
  identifies the operator. Its [December 1 copy](https://files.mobilitydatabase.org/mdb-728/mdb-728-202612010028/mdb-728-202612010028.zip)
  covers November 1 through December 19. Its bytes matched the
  [current public copy](https://files.mobilitydatabase.org/mdb-728/latest.zip)
  on December 23. The [GTFS validator report](https://files.mobilitydatabase.org/mdb-728/mdb-728-202612010028/report_9.0.1.html)
  is available for this version.
* The [City of Burlington feed](https://opendata.burlington.ca/gtfs-rt/)
  available on December 23 starts January 10, 2027. Earlier copies exist in
  the [schedule archive](https://mobilitydatabase.org/feeds/gtfs/mdb-724).
  The [city's terms](https://opendata.burlington.ca/opendata-terms-of-use/City%20of%20Burlington%20-%20Open%20Data%20Terms%20of%20Use.pdf)
  require recipients to agree to conditions for redistribution of original
  or modified datasets. How to meet that condition for public route downloads
  remains unresolved. Burlington Transit is excluded from both scores and
  the overlay. Other listed operators may serve Burlington. Complete coverage
  in the manifest refers only to the nine configured operators.

Under the [Mobility Database terms](https://mobilitydatabase.org/terms-and-conditions),
operator licences continue to apply to redistributed schedules. CivicScope
processes the original schedules into representative shapes and area scores.
The operators have not endorsed these calculations.

Contains public transit Information made available under YRT's Open Data Licence.
[York Region Transit Open Data Licence](https://www.yrt.ca/about-yrt/open-data/)

Contains information licensed under the Open Government Licence – Milton.
[Open Government Licence – Milton](https://discover-milton.hub.arcgis.com/pages/disclaimer-and-terms-of-use)

See the [public credit lines](../frontend/data/transit-attribution.json) for
the Oakville and Metrolinx notices.

## Checks and rollback

An independent parser reconstructed the calendar exceptions, passenger
stops and route shapes from the same nine ZIP files. It reproduced all 629
shapes. A second geographic join used an 805-metre search followed by exact
spheroidal distance at the 800-metre threshold. Inclusive percentiles computed
separately reproduced every one of the 1,338 count and score pairs. Repeating
the calculation with unrounded coordinates yielded the same results, including
21 stop and tract pairs within 10 centimetres of the threshold. The two added
operators had no route with an identical stop set to an existing operator.

To replay, use a disposable PostGIS database seeded with the 1,338 reviewed
tract boundaries. In an isolated backend checkout, place the nine ZIP files
under `app/data/gtfs_cache/<agency_id>.zip`, check their hashes against the
manifest, set `DATABASE_URL` to that database and create a clean output folder.
From `backend`, run

```sh
python etl/load_transit.py --skip-download --service-start 2026-12-13 \
  --generate-csv --output ../out/replay/transit_scores.csv \
  --manifest-output ../out/replay/transit_manifest.json \
  --routes-output ../out/replay/transit_routes.geojson
```

Compare both output hashes and the calendar fields. The packaging timestamp
will differ. Workflow archives expire after 30 days. Keep verified inputs
for replay subject to each operator's terms. A newer feed can cover different
dates even when its download URL is unchanged.

[Migration 0019](../backend/alembic/versions/0019_transit_york_milton.py)
checks the reviewed change set, 2021 tract boundary provenance and previous
metric pair before writing. It records affected rows so rollback preserves
custom values. Two upgrade and downgrade cycles on a disposable copy of the
previous release changed 1,194 rows and restored every prior pair, with no
change to other metrics. Roll back the matching app, data and display version
together. The two previous display revisions continue to serve 449 and 485
representative routes respectively.

## Holiday refresh handling

A separate December 23–29 rehearsal checked all nine downloads. Eight
operators contributed 457 routes across 19,420 passenger locations. The York
schedule still ended December 19, so this rehearsal produced **no candidate**.
[York's holiday schedule](https://www.yrt.ca/news-and-updates/posts/holiday-service-schedule-and-contact-centre-hours/)
also suspends school special routes from December 21 through January 1.
The published scores stay on the shared pre-holiday week.

The [candidate workflow](../.github/workflows/data-refresh.yml) recognises
one exact York archive digest from December 20 through January 3 inclusive.
In this case it checks the other eight operators, emits a visible warning
and records `awaiting-timetable`. It uploads diagnostics only and leaves
existing incidents open. A changed York archive must pass the full nine-feed
check. The held file fails normally after January 3. An unrelated download,
calendar, route identity or validation problem still fails the run.

[Milton's published holiday closures](https://www.milton.ca/parking-transportation/transit/schedules/)
are recognised only within the feed's declared coverage and only when there
is no service on that date. The manifest identifies closure dates. No trips
are imputed. A missing weekday outside the reviewed dates fails verification.

For the reviewed GO holiday feed, 44 public routes change internal IDs on
January 2. Automatic checks with a reference date from December 27 through
January 1 use December 26–January 1 when that whole window is covered by
every available schedule. This avoids counting both generations. A different
feed digest or an explicit service date cannot activate this exception.

## Production monitoring

The [production monitor](../scripts/monitor.py) reads
`/api/data-status?detail=extended`. The workflow summary and the
`source_checks` output record each series separately. The existing GitHub
incidents follow the three refresh jobs.

| Incident | Evidence required for recovery |
| --- | --- |
| `census` | Census profiles and annual population estimates |
| `cmhc` | Base housing data, rental survey and construction |
| `transit` | A current review of the published snapshot with complete coverage of the configured agencies |

Missing, duplicate, unknown and overdue records fail the affected group.
A legacy response that omits the three supplemental reviews cannot clear
the Census or CMHC incidents. If the status endpoint is unavailable,
all three results remain indeterminate and the availability check fails.

The transit review interval starts at the verified check time. The December
13–19 service dates describe the observations. A timetable hold produces
no new evidence and does not restart the 14-day review interval.
