# Saving a view and publishing a housing report

Open [Toronto and Oakville’s two-bedroom rents](https://civicscope-gold.vercel.app/?level=municipality&metric=average_rent_2br&year=2026&geoid=3520005&compare=3520005%2C3524001&trend=average_rent_2br&trend_frequency=annual&trend_period=2026#trends)
to try a comparison. In October 2026, Toronto averaged **$2,062** and
Oakville **$2,264**. The table under **Historical trends** shows the change
since October 2025. Change the **Trend period** to inspect an earlier year.
The map keeps its own year.

1. Choose **Municipalities** or **Census tracts** and a **Map metric**.
   Select an area on the map or search for it. Brock and Scugog are
   available only in the municipal view.
2. Check the area names under **Comparison**. Once the list is pinned,
   searching changes the selected profile. Use **Add selected area to comparison**
   to include the new area in the chart. Compare up to six areas at the same level.
3. Select **View trends** to choose a series and period. For a comparison
   that you plan to publish, check each area’s source and date before
   downloading the file.

## Interpret the dates

| Question | What to select | What the date means |
| --- | --- | --- |
| How many residents were counted? | **Population** or **Population growth** | The 2021 Census count or total growth from 2016 to 2021. Household income in the profile refers to 2020. |
| How has the municipal population changed recently? | **Population estimate** and **Estimate year** | Statistics Canada’s July 1 estimates for 2018–2025 on 2021 municipal boundaries. The 2025 figure is preliminary. Annual change compares consecutive July estimates. |
| What do purpose-built rentals cost? | **Average rent (CMHC)** or bachelor, one-, two- or three-bedroom-plus rent | The October survey for each year from 2018 through 2026 includes existing tenants. **Rental units** counts units in the survey population. **Vacancy rate** measures the percentage vacant and immediately available. |
| How many homes were started or completed? | **Housing starts**, starts by type or **Completions** | Full years 2018–2025. Starts are grouped into single-detached, semi-detached, row, and apartment and other dwellings. |
| How many were still being built or remained unsold? | **Under construction** or **Unabsorbed units** | An end-of-December count in 2018–2025. Unabsorbed units are completed, unsold homeowner and condominium homes. |
| How many routes served a tract? | **Transit routes nearby** or **Transit access score** | Scheduled passenger stops for December 13–19, 2026. Frequency, travel times and actual arrivals are outside the measure. |

A Census, population estimate or transit view can show **October 2026
rentals and 2025 construction** together in the profile. Selecting a 2026
CMHC survey map leaves construction blank because there is no complete
construction year for 2026. Choose 2025 to compare both sources in one
year. The report date tells you when you made the file. A data copy has
its own preparation date.

### Read the rental source beside the number

The Census median rent covers tenant shelter costs. CMHC surveys private row
and apartment rentals. TRREB quarterly rents describe MLS apartment leases.
Keep these populations separate. For example, Toronto’s CMHC average fell
from $1,916 in October 2025 to $1,906 in October 2026, a 0.5% decline.
CMHC’s **same-building change** was **+1.0%**. The average can change
when buildings enter or leave the survey. The second figure compares only
buildings surveyed in both years and is available for municipalities.

- A grade describes reliability. CMHC rates A as excellent, B very good,
  C good and D poor. An asterisk in a rental report marks D. Use the marked
  figure with caution. For changes, check both years.
- **Withheld by CMHC** means CMHC suppressed that result. A missing survey
  row is a separate reason a value may be unavailable. A non-significant
  same-building change means CMHC could not distinguish the change from zero.
  A dash or blank should never be counted as zero. A displayed 0.0% is a
  reported value.
- The table compares vacancy in percentage points. For other measures,
  year-over-year change is a percentage. Missing inputs and a zero base
  for percentage change leave the change blank. In the first year, 2018,
  CMHC’s same-building change uses its October 2017 survey for comparison.

See the [rental survey guide](phase5-rentals.md) for sources and coverage
by bedroom, year and geography.

### Decide how local the comparison should be

By default, each tract rent and vacancy rate uses the most local figure
available. From 2023 the lookup checks the tract, then its survey zone, then
its parent municipality. A zone can cross municipal boundaries. Different
bedroom categories in the same profile can therefore refer to different
areas. In 2018–2022, tract rents and vacancy use municipal context where
available, and tract stock is estimated. Starting in 2023, missing stock
stays blank. King has no published municipal survey row for 2018–2026.

Try [Toronto tract 0004.00](https://civicscope-gold.vercel.app/?level=census_tract&metric=average_rent_total&year=2026&geoid=5350004.00).
In October 2026 its average rent of $1,502 is a tract figure. The $2,343
rent for three or more bedrooms belongs to Toronto. Turn on **Show selected geography only**.
The tract average stays visible and the municipal value disappears.
The filter applies to CMHC figures across the map, profile, comparison,
trends and downloads. Clear it to restore wider-area context.

The same filter hides allocated construction counts and earlier observations
whose boundaries differ from the mapped tract. Of 1,338 tracts, only 340
have a verified identical historical footprint for 2018–2022. When published
tract inventories differ from a municipal figure, the dashboard keeps both
at their own levels. Use the municipal view for the city total.
Brock and Scugog lack counts of completed unsold homes. See the
[construction review](phase5-construction.md).

### Check other sources

[Transit schedules](phase5-transit.md) cover TTC, MiWay, GO Transit,
Brampton Transit, Durham Region Transit, UP Express, Oakville Transit,
Milton Transit and York Region Transit. Each route counts once per operator
if a passenger stop lies inside the tract or within 800 metres. A score of
zero can mean up to four nearby routes. Check the count as well as the score.

The [TRREB archive](phase4-trreb.md) covers municipal reporting areas.
The selected resale month or year controls the sales table unless a resale
trend is open. Apartment leases use the chosen quarterly lease trend or
the latest archived quarter. Tract reports omit both series.

## Choose an export

| Goal | Action | What the file includes |
| --- | --- | --- |
| Describe one place | Select a geography, then **Reports** → **Area profile** → **Download PDF** | Selected indicators, a regional map and one historical chart |
| Compare places | **Reports** → **Comparison** → **Download PDF** | Up to six areas in list order, with dates, sources and limitations |
| Check the underlying figures | Use **CSV** on the selected profile or export the comparison CSV | Profile indicators or the active comparison measure with dates and methods |
| Show a regional pattern | **Reports** → **Map PNG** | Colours, legend, outlined areas and source notes. Street tiles and optional transit overlays are omitted. |
| Compare the map indicator | **Reports** → **Comparison PNG** | Labelled values for the comparison list |
| Share a series | **View trends** → **Download chart PNG** or **Download trend CSV** | The chart highlights the selected period. The CSV covers every period, with sources, warnings and changes. Municipal average rent also includes the same-building result, status and grade. |

When trends are open, the PDF uses the chosen trend and period. With trends
closed, it charts the active CMHC map measure, or CMHC average rent for
other maps. The active bedroom or starts category is included when selected.
An unavailable optional market source produces a warning. Retry the report
if the requested chart fails to load.

The browser creates the files locally. A PDF normally has three pages. Long
source notes can add a page. PNGs are 2,400 × 1,520 pixels. The dashboard
tables and CSV provide text alternatives to the chart images. On the regional
map, a circle helps you find a small selected area. The dark outline inside
the circle marks the actual boundary.

## If the data service is unavailable

After ten seconds or a failed map, summary or comparison request, the dashboard
offers **Open data copy**. When a map or comparison is still loading, look
inside that panel for the button. Check its date. The copy includes
both geography levels, CMHC history and the optional transit layer. TRREB
still comes from its separate website archive. The site and street tiles
require a connection.

Switching keeps the selected area, metric, year, tract filter, pinned
comparisons and trend period in the link. The page reloads, so the map may
recenter. While using the copy you can search, compare and download reports.
PDF and PNG headers identify the copy date. Each observation keeps its own
date. Use **Reconnect to data service** to see the latest update checks.
Saved views store the research settings. They open in whichever mode you are
using at the time.

See [Methodology](https://civicscope-gold.vercel.app/methodology) for
definitions and the [data dictionary](data-dictionary.md) for formulas,
field names and the standard and extended history responses.

## Return to a view

Choose **Saved views** and enter a name. Up to 30 names of 72 characters each
are stored on this browser and site. Each entry contains a name and a validated
relative dashboard link. The link retains the metric, applicable year, geography,
tract filter, comparison list and open trend. Search text and unrelated query
parameters are excluded. Clearing site data, changing browsers or switching
domains can remove access. Bookmark or copy links to take them with you.

A reopened link uses the currently published data. Download an export to keep
the observations from a particular review. To remove a view, select its remove
button and confirm. Escape closes the dialog and restores keyboard focus.

## Deployment checks

`NEXT_PUBLIC_SITE_URL` sets the public HTTPS origin for canonical links, the
sitemap and report footers at build time. It defaults to
`https://civicscope-gold.vercel.app`. To switch to an owned domain, configure
DNS and TLS, add its exact origin to the API's `CORS_ORIGINS`, update the build
setting and verify both origins before redirecting traffic. Check the dashboard,
methodology, robots file, sitemap and social preview on the new host. Keep
existing deep links and query parameters working. No extra domain is required.

The [dashboard tests](../frontend/tests/export-matrix.spec.ts) select each
of the 22 municipal and 23 tract metrics in turn. They check a profile PDF,
map PNG and comparison PNG for each selection. The archive suite checks
representative downloads across Chromium, Firefox and WebKit over HTTPS.
The [release verifier](release-verification.md) checks Toronto municipal and
Markham tract reports in an isolated mobile browser. It saves the files
locally and performs no server-side writes.
