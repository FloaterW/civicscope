import type { Metadata } from "next";
import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { BrandMark } from "@/components/BrandMark";
import { DataStatus } from "@/components/DataStatus";
import { ThemeToggle } from "@/components/ThemeToggle";
import { TRREB_MODE } from "@/lib/trreb-mode";
import attribution from "@/data/transit-attribution.json";

const title = "How to read the housing data | CivicScope";
const description = "Understand the sources, calculations, reporting periods and limitations behind CivicScope’s GTA housing maps, trends and reports.";
export const metadata: Metadata = {
  title, description, alternates: { canonical: "/methodology" },
  openGraph: { title, description, url: "/methodology", type: "website", locale: "en_CA", siteName: "CivicScope" },
  twitter: { title, description, card: "summary_large_image" }
};

const sourceLink = "font-medium text-civic-teal underline underline-offset-2 focus-visible:outline-civic-teal";
const topics = [
  ["geography", "Boundaries and maps"],
  ["census", "Affordability and population"],
  ["cmhc", "Rents and construction"],
  ...(TRREB_MODE === "archive" ? [["trreb", "Resales and leases"]] : []),
  ["transit", "Transit access"],
  ["reports", "Trends and reports"]
];

export default function Methodology() {
  return (
    <main className="mx-auto max-w-5xl px-5 pb-12 text-civic-ink sm:px-8">
      <header className="flex items-center justify-between gap-3 border-b border-civic-line py-4">
        <Link href="/" className="inline-flex items-center gap-2 rounded-md font-semibold focus-visible:outline-civic-teal">
          <BrandMark />CivicScope
        </Link>
        <Link href="/" className="ml-auto inline-flex min-h-11 items-center gap-1.5 text-sm font-semibold text-civic-teal">
          <ArrowLeft className="size-4" aria-hidden="true" />Dashboard
        </Link>
        <ThemeToggle />
      </header>
      <p className="mt-9 text-xs font-semibold uppercase tracking-wider text-civic-teal">Methodology</p>
      <h1 className="mt-2 text-3xl font-semibold tracking-tight sm:text-4xl">How to read the housing data</h1>
      <p className="mt-4 max-w-2xl text-base leading-7 text-civic-muted">
        Start with the source, area and date. A 2021 Census shelter cost, an October rental survey and a new lease can all give different answers to “What does rent cost here?”
      </p>
      <div className="mt-8 grid gap-6 md:grid-cols-[13rem_1fr] md:gap-12">
        <nav aria-label="On this page" className="self-start border-l-2 border-civic-line pl-4 md:sticky md:top-6">
          {topics.map(([id, name]) => <a href={`#${id}`} key={id} className="block py-2 text-sm font-medium text-civic-teal hover:underline">{name}</a>)}
        </nav>
        <article className="min-w-0 space-y-8 text-[15px] leading-7 [&_section]:scroll-mt-5 [&_section]:space-y-3 [&_h2]:text-xl [&_h2]:font-semibold">
          <section id="geography">
            <h2>Boundaries and maps</h2>
            <p>Choose among 25 municipalities or 1,338 census tracts. The tract layer covers 23 municipalities. Brock and Scugog have no 2021 Census tracts, so the municipal total includes 34,148 additional residents.</p>
            <p>Tracts are statistical areas and can cross neighbourhood boundaries. CivicScope uses Statistics Canada’s 2021 boundaries. Where a shoreline tract’s centre falls outside its municipality, a point inside the tract determines the assignment.</p>
            <p>Each map groups the available values into up to five quantiles. The cutoffs change with the selected metric, year and geography. Read the legend before comparing colours. A grey area has no value. A reported zero remains zero.</p>
            <p>Published figures carry the source’s geographic scope. A <strong>derived</strong> figure uses a calculation on observed inputs. An <strong>estimate</strong> uses a model or allocates a larger area’s count. Missing or suppressed observations appear as a dash or an unavailable label.</p>
          </section>
          <section id="census">
            <h2>Affordability and population</h2>
            <p>The <a className={sourceLink} href="https://www12.statcan.gc.ca/census-recensement/2021/dp-pd/prof/index.cfm?Lang=E">Statistics Canada 2021 Census Profile</a> supplies household income for 2020 and monthly shelter costs for rented dwellings. Shelter costs include applicable utilities.</p>
            <p><strong>Rent burden</strong> is the share of tenant households spending at least 30% of income on shelter. The <strong>rent-to-income ratio</strong> divides 12 months of median rent by annual median household income. Only rent burden counts households crossing the threshold.</p>
            <p>When published burden is missing and both medians are available, CivicScope labels its fallback as estimated. It calculates 18 + 150 × (ratio − 0.20) using the ratio as a fraction, then limits the result to 12%–65%. Treat this approximation cautiously.</p>
            <p>The <strong>affordability index</strong> is 100 × 0.30 ÷ the rent-to-income ratio. For example, $2,000 monthly rent and $100,000 annual income give a ratio of 24% and an index of 125. A higher index indicates greater affordability.</p>
            <p><strong>Population growth</strong> measures total change from 2016 to 2021. Growth from fewer than 100 residents receives a low-confidence flag because small changes can produce extreme percentages.</p>
          </section>
          <section id="cmhc">
            <h2>Rents and construction</h2>
            <p>The <a className={sourceLink} href="https://www03.cmhc-schl.gc.ca/hmip-pimh/en">Canada Mortgage and Housing Corporation (CMHC)</a> October survey measures the purpose-built rental market and includes existing tenants. The rental universe counts units covered by the survey. Some rents or vacancy rates are suppressed even when the unit count is published.</p>
            <p>Published rents and vacancy rates are survey estimates. CMHC gives less reliable observations a grade of D and advises using them with caution. The warning follows the source of each figure, even when the map uses a larger area. A reported 0.0% vacancy rate can reflect rounding or the survey sample. It does not establish that every rental unit was occupied.</p>
            <p>For 2023–2025 the tract map uses published survey-zone figures for average rent and vacancy where available. Tracts in a zone share the same observation. The panel labels any values taken from the parent municipality, including bedroom rents. Municipal reports for 2018–2020 use 2016 boundaries and those from 2021 onward use 2021 boundaries.</p>
            <p>CMHC publishes some rental unit counts directly by tract for 2023–2025. Missing counts stay blank. Earlier tract counts are estimates based on the tract’s share of renter households in its municipality.</p>
            <p>Starts and completions cover the calendar year. Units under construction and unabsorbed units are December snapshots. A split estimate divides a published parent tract’s count among newer tracts. Other estimated counts allocate a municipal total by renter-household share.</p>
          </section>
          {TRREB_MODE === "archive" && <section id="trreb">
            <h2>Resales and leases</h2>
            <p>The <a className={sourceLink} href="https://trreb.ca/market-data/">Toronto Regional Real Estate Board (TRREB)</a> publishes Market Watch resale reports and quarterly Rental Market Reports. These reporting areas can differ from Census boundaries. These figures apply only at the municipal level.</p>
            <p>Annual resale figures use year-end tables, which may include revisions to earlier months. Quarterly apartment lease rents measure MLS transactions. Gaps remain when the report omits an area or gives no rent. In Q4 2024, Halton’s totals differ from the sum of the municipal rows. CivicScope retains the published municipal figures.</p>
          </section>}
          <section id="transit">
            <h2>Transit access</h2>
            <p>We count distinct scheduled routes with an eligible stop inside a tract or within 800 m of its boundary during the stated service week. Boarding or alighting must be permitted. The count includes on-request stops. Check the agencies included for that week.</p>
            <p>Scores scale linearly between the 10th and 90th percentiles across GTA tracts, with 0 and 100 as the limits. A high score describes route choice. It gives no information about walking paths, frequency or travel time.</p>
            <p className="border-l-2 border-civic-line pl-4 text-sm leading-6 text-civic-muted">{attribution.metrolinx}</p>
            <p><a className={sourceLink} href={attribution.oakvilleLicense}>{attribution.oakville}</a></p>
          </section>
          <section id="reports">
            <h2>Trends and reports</h2>
            <p>Changes compare the same period a year earlier. A vacancy rate moving from 2% to 3% increases by one percentage point. Other changes use percentages and stay blank when the previous value is zero. Check for changes in coverage or estimation method across years.</p>
            <p>Reports use the selected area or the comparison list, the current map metric and the open trend. With trends closed, the report charts the selected CMHC indicator or average rent. The map graphic shows regional boundaries and omits the street basemap and optional route overlays.</p>
            <p>Saved views live in the current browser and reopen with the latest available data. Download a dated PDF or CSV to retain a snapshot. A source check records verification of a file and can be more recent than the figures it contains.</p>
            <div className="rounded-lg border border-civic-line bg-civic-panel p-4 text-sm"><DataStatus /></div>
            <p><a className={sourceLink} href="https://github.com/FloaterW/civicscope/blob/main/docs/data-dictionary.md">Technical data dictionary</a></p>
          </section>
        </article>
      </div>
    </main>
  );
}
