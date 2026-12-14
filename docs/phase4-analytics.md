# Historical trends

Choose **View trends** at the top of the dashboard, or open **Historical trends**
below Comparison. The history panel follows the comparison list, including
its order. A new search changes the detail panel. Once a comparison is pinned,
use **Add selected area to comparison** to add that selection to the chart.
Remove individual areas or choose **Reset comparison** to restore defaults.

Choose a source and metric. For resales, choose monthly reports or full years.
Select a point or use the period controls to inspect the exact figures. Select an
area name in the table to highlight its line. Select it again to clear the
highlight. The table provides the values even when lines overlap or no chart
can be drawn. The map year, detail report and trend period are independent.

## What the figures measure

| Source | Values | Coverage |
| --- | --- | --- |
| CMHC October Rental Market Survey | Average monthly rent and vacancy rate | 2018–2025, annual October observations |
| CMHC Starts and Completions Survey | Dwellings started and completed | 2018–2025, calendar years |
| TRREB Market Watch | Median sale price, sales, average property days on market for all home types | 83 monthly reports from January 2020 to November 2026, six annual tables for 2020–2025 |
| TRREB Rental Market Report | MLS apartment leases and average monthly lease rent by bedroom count | 27 quarters from Q1 2020 through Q3 2026 |

CMHC covers both geographic levels. The [CMHC coverage review](phase4-cmhc.md)
explains survey zones, allocated counts and the current paired annual release.
The app flags changes in source method across years. TRREB covers municipal
reporting areas only. MLS lease transactions and CMHC's survey of rental units
measure different populations. See the [TRREB report review](phase4-trreb.md)
for source pages, revisions, omitted areas and the Halton discrepancy.

Year-over-year change compares the same month, quarter or full year with the
previous year. For vacancy rates the difference is in percentage points. For
other metrics the percentage change is `100 × (value − previous) / previous`.
A missing observation leaves a gap in the plot and a dash in the table.
A reported zero remains zero. Percentage change from a zero base is undefined.

Annual resale figures come from the December year-end table. For example,
Toronto's published 2025 annual table shows 23,196 transactions. The twelve
monthly vintages sum to 23,270. The dashboard uses the revised annual figure.

## Sharing and exporting

The address bar preserves `trend`, `trend_frequency` and the optional
`trend_period` independently from the map, comparison and resale detail.
An omitted period selects the latest reviewed period for that series.
For example, [compare Toronto and Oakville leases](https://civicscope-gold.vercel.app/?level=municipality&geoid=3520005&compare=3520005,3524001&trend=rent_one&trend_frequency=quarterly&trend_period=2026-Q3#trends).
Closing the panel removes its query parameters.

**Download trend CSV** includes every period of the current metric for all
compared areas. It exports raw values, units, changes, source descriptions,
warnings and TRREB URLs and page numbers. Empty cells indicate unavailable
values or changes. Highlighting an area leaves other rows in the file.
The existing geography and comparison downloads continue to reflect the map.

## Operation and testing

History loads on demand. CMHC uses the configured backend at `/api/history`.
The default archive uses `/api/trreb-archive/history` on the frontend origin.
Legacy public and preview modes keep their existing detail contract and
offer CMHC trends only. The frontend validates the returned area order and
cancels obsolete requests. Source changes and retry states clear unrelated
numbers before accepting a new result. This release requires no database
migration or new hosting service.

From `backend`, run `python -m pytest` and
`python -m etl.trreb_candidates verify --data ../frontend/data`.
Use a seeded backend on port 8000 for the browser suites. From `frontend`,
run `npm run typecheck`, `npm run lint`, `npm run test:unit`,
`npm run test:release-tools`, `npm run build`, `npm run test:e2e`,
`npm run test:e2e:trreb`, `npm run test:e2e:trreb-public` and
`npx playwright test --config playwright.trreb-archive.config.ts`. Run the
browser suites sequentially in one checkout to avoid sharing the Next.js
build directory. The release workflow also checks the published archive,
CMHC trends and deployed revisions through a read-only browser journey.
