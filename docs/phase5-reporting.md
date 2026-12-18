# Saving a view and publishing a housing report

Start with a question, such as how Toronto and Oakville compare on rents and
vacancy. Open [a two-area comparison](https://civicscope-gold.vercel.app/?level=municipality&metric=vacancy_rate&year=2024&geoid=3520005&compare=3520005%2C3524001&trend=average_rent_total&trend_frequency=annual&trend_period=2024).
The map year controls the CMHC figures in the profile. The selected trend and
its period control the chart. A 2024 vacancy map can accompany a 2025 trend.
Read both dates before sharing a file.

## Choose an export

| Goal | Action | What the file includes |
| --- | --- | --- |
| Describe one place | Select a geography, then **Reports** → **Area profile** → **Download PDF** | The selected area, its indicators, a regional map and one historical chart |
| Compare places | Edit the comparison list, then **Reports** → **Comparison** → **Download PDF** | Up to six areas in list order, with periods, geographic scope and data limitations |
| Illustrate the regional pattern | **Reports** → **Map PNG** | Map colours, legend, outlined areas and source notes. The street basemap and optional transit overlays are omitted. |
| Compare the active map indicator | **Reports** → **Comparison PNG** | Labelled positive and negative values for the comparison list |
| Share a series | **View trends** → **Download chart PNG** or export the trend CSV | The chart highlights the chosen period. The CSV contains every period, source, method, warning and year-over-year change. |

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

Switching keeps the selected area, metric, year, pinned comparisons and trend
period in the link. The page reloads, so the map may recenter. While using
the copy you can search, compare and download reports. The PDF and PNG
headers identify the copy date. The observation dates still refer to each
source. Use **Reconnect to data service** to see the latest update checks.
Saved views store the research settings. They open in whichever mode you are
using at the time.

## Interpret the dates

- The Census profile is fixed to 2021. Growth covers 2016–2021 and household
  income refers to 2020.
- With trends closed, the report charts the active CMHC map measure, or CMHC
  average rent for other maps. October survey rents include existing tenants.
  The calendar year applies to construction flows.
- The municipal archive reports TRREB sales at the selected resale period.
  An open resale trend takes precedence. Leases use the chosen quarterly trend
  or the latest archived quarter. They cover MLS apartment transactions.
  Tract reports exclude both TRREB series.
- A dash means missing or suppressed. A zero remains zero. Notes identify
  estimates, survey zones, parent municipalities and unstable growth rates.
  An asterisk in the rental table identifies a CMHC grade D observation.
  Use that estimate with caution. In a trend, check both the selected year
  and the prior year before interpreting a change.
  When an optional market source is unavailable, its figures are omitted
  with a warning. Failure to load the requested chart requires a retry.

See [Methodology](https://civicscope-gold.vercel.app/methodology) for
definitions and [historical analytics](phase4-analytics.md) for coverage.

## Return to a view

Choose **Saved views** and enter a name. Up to 30 names of 72 characters each
are stored on this browser and site. Each entry contains a name and a validated
relative dashboard link. The link retains the metric, applicable year, geography,
comparison list and open trend. Search text and unrelated query parameters are
excluded. Clearing site data, changing browsers or switching domains can remove
access. Bookmark or copy links to take them with you.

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
of the 10 municipal and 12 tract metrics in turn. They check a profile PDF,
map PNG and comparison PNG for each selection. The archive suite checks
representative downloads across Chromium, Firefox and WebKit over HTTPS.
The [release verifier](release-verification.md) checks Toronto municipal and
Markham tract reports in an isolated mobile browser. It saves the files
locally and performs no server-side writes.
