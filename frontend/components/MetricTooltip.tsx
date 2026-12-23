"use client";

import { Info } from "lucide-react";
import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState
} from "react";
import { createPortal } from "react-dom";

function rentDefinition(size: string) {
  return {
    term: `${size} rent`,
    definition: `Average monthly rent for ${size.toLowerCase()} units in the October purpose-built rental survey. This includes existing tenants. See the area and reliability grade beside each figure.`,
    source: "CMHC Rental Market Survey"
  };
}

function startsDefinition(type: string) {
  return {
    term: `${type} starts`,
    definition: `Number of ${type.toLowerCase()} dwellings where construction began during the calendar year. Counts refer to individual homes, including each unit in a multi-unit building.`,
    source: "CMHC Starts and Completions Survey"
  };
}

const metricDefinitions: Record<string, { term: string; definition: string; source: string }> = {
  average_rent_bachelor: rentDefinition("Bachelor"),
  average_rent_1br: rentDefinition("1-bedroom"),
  average_rent_2br: rentDefinition("2-bedroom"),
  average_rent_3br_plus: rentDefinition("3-bedroom and larger"),
  housing_starts_single: startsDefinition("Single-detached"),
  housing_starts_semi: startsDefinition("Semi-detached"),
  housing_starts_row: startsDefinition("Row house"),
  housing_starts_apartment: startsDefinition("Apartment and other"),
  trreb_median_price: {
    term: "Median sale price",
    definition: "The middle sale price of MLS® resale transactions for all home types in the selected TRREB reporting area and period. Annual medians come directly from year-end tables, not averages of monthly medians. This is not a rent measure or a current asking price.",
    source: "Toronto Regional Real Estate Board, archived Market Watch reports (full years 2020–2025 and selected monthly reports)"
  },
  trreb_sales: {
    term: "Resale sales",
    definition: "The number of MLS® resale transactions reported for all home types in the selected TRREB area and month or full year. It is not the number of active listings or rental leases.",
    source: "Toronto Regional Real Estate Board, archived Market Watch reports (full years 2020–2025 and selected monthly reports)"
  },
  trreb_property_days: {
    term: "Property days on market",
    definition: "Average property days on market for the selected TRREB area and period. Includes qualifying re-listings of the same property; it differs from listing days on market, which tracks an individual listing.",
    source: "Toronto Regional Real Estate Board, archived Market Watch reports (full years 2020–2025 and selected monthly reports)"
  },
  rent_burden_pct: {
    term: "Rent burden",
    definition:
      "The share of renter households spending 30% or more of before-tax income on shelter costs. Crossing this threshold means the affordability standard is not met; core housing need also considers housing adequacy or suitability and whether acceptable alternative housing is affordable.",
    source: "Statistics Canada, 2021 Census of Population, Catalogue no. 98-316-X2021001"
  },
  affordability_index: {
    term: "Affordability index",
    definition:
      "Ratio of median household income to the income required to afford the median rent (at the 30% threshold). Values above 100 indicate the median household can afford the median rent; below 100 means it cannot.",
    source: "Derived from Statistics Canada 2021 Census Profile (median income and median rent)"
  },
  median_income: {
    term: "Median household income",
    definition:
      "The amount that divides the income distribution of private households into two equal halves — half have incomes above this value and half below. Refers to total income before taxes and deductions.",
    source: "Statistics Canada, 2021 Census of Population, Table 98-10-0055-01"
  },
  median_rent: {
    term: "Median monthly rent",
    definition:
      "The amount that divides the rent distribution of tenant-occupied private households into two halves. Includes payments for electricity, heat, water, and other municipal services where applicable.",
    source: "Statistics Canada, 2021 Census of Population, Catalogue no. 98-316-X2021001"
  },
  rent_to_income_ratio: {
    term: "Rent-to-income ratio",
    definition:
      "Median monthly rent divided by median monthly household income, expressed as a percentage. Provides a simplified indicator of housing cost pressure at the area level.",
    source: "Derived from Statistics Canada 2021 Census Profile"
  },
  population: {
    term: "Population",
    definition:
      "Total population count from the 2021 Census of Population. Includes all persons who have a usual place of residence in Canada, as well as Canadians abroad.",
    source: "Statistics Canada, 2021 Census of Population, Table 98-10-0001-01"
  },
  population_estimate: {
    term: "Population estimate",
    definition: "Statistics Canada's estimate of residents on July 1 each year, on 2021 municipal boundaries. It accounts for population changes and census coverage. The 2025 estimate is preliminary. Compare July estimates with other July estimates.",
    source: "Statistics Canada, Table 17-10-0155-01"
  },
  population_growth_pct: {
    term: "Population growth",
    definition:
      "Percentage change in total population between the 2016 Census and the 2021 Census. Positive values indicate growth; negative values indicate decline.",
    source: "Statistics Canada, 2021 Census of Population"
  },
  vacancy_rate: {
    term: "Vacancy rate",
    definition:
      "The proportion of rental units in the surveyed universe that were physically unoccupied and available for immediate rental on the reference date (October). A lower rate indicates a tighter rental market.",
    source: "CMHC Rental Market Survey (RMS), Housing Market Information Portal"
  },
  average_rent_total: {
    term: "Average rent (CMHC)",
    definition:
      "The average monthly rent for all bedroom types in the private purpose-built rental apartment universe of structures with three or more units, as surveyed in October of the reference year.",
    source: "CMHC Rental Market Survey (RMS), Housing Market Information Portal"
  },
  availability_rate: {
    term: "Availability rate",
    definition:
      "The proportion of rental units that are either vacant or occupied by a tenant who has given notice to move. A broader measure of market looseness than the vacancy rate alone.",
    source: "CMHC Rental Market Survey (RMS), Housing Market Information Portal"
  },
  turnover_rate: {
    term: "Turnover rate",
    definition:
      "The proportion of rental units that were turned over to a new tenant during the 12-month period preceding the survey. Higher turnover can indicate residential instability or market churn.",
    source: "CMHC Rental Market Survey (RMS), Housing Market Information Portal"
  },
  housing_starts_total: {
    term: "Housing starts",
    definition:
      "The number of new dwelling units where construction has begun (foundation poured or equivalent) during the reference period. Includes all intended markets: ownership, rental, and condo.",
    source: "CMHC Starts and Completions Survey (SCSS)"
  },
  housing_completions: {
    term: "Housing completions",
    definition:
      "The number of new dwelling units that reached completion (ready for occupancy) during the reference period. A trailing indicator of new supply entering the market.",
    source: "CMHC Starts and Completions Survey (SCSS)"
  },
  units_under_construction: {
    term: "Housing under construction",
    definition:
      "Homes still being built at the end of December in the selected year. Counts before 2023 use earlier tract boundaries and are shown only where a match was verified.",
    source: "CMHC Starts and Completions Survey (SCSS)"
  },
  unabsorbed_units: {
    term: "Unabsorbed units",
    definition:
      "Completed new homes intended for ownership or condominium sale that have not yet been sold. This is the December inventory. Before 2023, counts use earlier tract boundaries. Gaps mean that a match could not be verified.",
    source: "CMHC Market Absorption Survey (MAS)"
  },
  rental_universe: {
    term: "Rental universe",
    definition:
      "The total count of private purpose-built rental units in structures with three or more units, as surveyed by CMHC. Excludes condos rented in the secondary market, social housing not captured in the survey frame, and rented single/semi-detached homes.",
    source: "CMHC Rental Market Survey (RMS), Housing Market Information Portal"
  },
  transit_score: {
    term: "Transit access score",
    definition:
      "This score compares nearby route counts across GTA census tracts. Counts at or below the 10th percentile score 0, so a tract can score 0 even with a nearby route. Counts at or above the 90th percentile score 100.",
    source: "Derived from agency-published GTFS static feeds; current agency coverage is disclosed in the API snapshot metadata"
  },
  transit_route_count: {
    term: "Transit routes nearby",
    definition:
      "Each route in the packaged agency snapshot counts once if it serves a passenger stop inside the tract or within 800 metres of its boundary during the service week shown.",
    source: "Derived from agency-published GTFS static feeds; included and missing agencies are disclosed beside the map"
  }
};

export function getMetricDefinition(metricKey: string) {
  return metricDefinitions[metricKey] ?? null;
}

export function MetricTooltip({ metricKey }: { metricKey: string }) {
  const def = metricDefinitions[metricKey];
  if (!def) return null;

  return <InfoTooltip term={def.term} definition={def.definition} source={def.source} />;
}

function InfoTooltip({ term, definition, source }: { term: string; definition: string; source: string }) {
  const [open, setOpen] = useState(false);
  const [clickLocked, setClickLocked] = useState(false);
  const [position, setPosition] = useState<{
    left: number;
    top: number;
    arrowLeft: number;
    placement: "top" | "bottom";
  } | null>(null);
  const triggerRef = useRef<HTMLDivElement>(null);
  const tooltipRef = useRef<HTMLDivElement>(null);
  const closeTimerRef = useRef<number | null>(null);
  const tooltipId = useId();

  const clearCloseTimer = useCallback(() => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  }, []);

  const close = useCallback(() => {
    clearCloseTimer();
    setOpen(false);
    setClickLocked(false);
    setPosition(null);
  }, [clearCloseTimer]);

  const showPreview = useCallback(() => {
    clearCloseTimer();
    if (!clickLocked) {
      setOpen(true);
    }
  }, [clearCloseTimer, clickLocked]);

  const schedulePreviewClose = useCallback(() => {
    if (clickLocked) return;
    clearCloseTimer();
    closeTimerRef.current = window.setTimeout(() => {
      setOpen(false);
      setPosition(null);
    }, 120);
  }, [clearCloseTimer, clickLocked]);

  const updatePosition = useCallback(() => {
    const trigger = triggerRef.current?.getBoundingClientRect();
    const tooltip = tooltipRef.current?.getBoundingClientRect();
    if (!trigger || !tooltip) return;

    const viewportWidth = document.documentElement.clientWidth;
    const viewportHeight = window.innerHeight;
    const viewportMargin = 16;
    const gap = 10;
    const idealLeft = trigger.left + trigger.width / 2 - tooltip.width / 2;
    const maxLeft = Math.max(viewportMargin, viewportWidth - viewportMargin - tooltip.width);
    const left = Math.min(Math.max(idealLeft, viewportMargin), maxLeft);
    const topSpace = trigger.top - viewportMargin;
    const bottomSpace = viewportHeight - trigger.bottom - viewportMargin;
    const placement = topSpace >= tooltip.height + gap || topSpace >= bottomSpace ? "top" : "bottom";
    const idealTop = placement === "top" ? trigger.top - tooltip.height - gap : trigger.bottom + gap;
    const maxTop = Math.max(viewportMargin, viewportHeight - viewportMargin - tooltip.height);
    const top = Math.min(Math.max(idealTop, viewportMargin), maxTop);
    const arrowLeft = Math.min(
      Math.max(trigger.left + trigger.width / 2 - left, 14),
      Math.max(14, tooltip.width - 14)
    );

    setPosition({ left, top, arrowLeft, placement });
  }, []);

  useLayoutEffect(() => {
    if (!open) return;

    updatePosition();
    window.addEventListener("resize", updatePosition);
    window.addEventListener("scroll", updatePosition, true);
    const resizeObserver = new ResizeObserver(updatePosition);
    if (tooltipRef.current) resizeObserver.observe(tooltipRef.current);

    return () => {
      window.removeEventListener("resize", updatePosition);
      window.removeEventListener("scroll", updatePosition, true);
      resizeObserver.disconnect();
    };
  }, [open, updatePosition]);

  useEffect(() => {
    if (!open) return;
    function handleClickOutside(e: PointerEvent) {
      const target = e.target as Node;
      if (triggerRef.current?.contains(target) || tooltipRef.current?.contains(target)) return;
      close();
    }
    function handleEscape(e: KeyboardEvent) {
      if (e.key === "Escape") close();
    }
    document.addEventListener("pointerdown", handleClickOutside);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("pointerdown", handleClickOutside);
      document.removeEventListener("keydown", handleEscape);
    };
  }, [open, close]);

  useEffect(() => () => clearCloseTimer(), [clearCloseTimer]);

  const tooltip = open ? (
    <div
      ref={tooltipRef}
      id={tooltipId}
      role="tooltip"
      onMouseEnter={clearCloseTimer}
      onMouseLeave={schedulePreviewClose}
      className={`fixed z-50 w-80 max-w-[calc(100vw-2rem)] rounded-lg border border-civic-line bg-civic-panel shadow-xl ${
        position ? "visible" : "invisible"
      }`}
      style={{
        left: position?.left ?? 16,
        top: position?.top ?? 16,
      }}
    >
      <div className="max-h-[calc(100vh-2rem)] overflow-y-auto rounded-[inherit] p-4">
        <p className="text-sm font-semibold text-civic-ink">{term}</p>
        <p className="mt-1.5 text-sm leading-relaxed text-civic-muted">{definition}</p>
        <p className="mt-2.5 text-xs italic leading-relaxed text-civic-muted">{source}</p>
      </div>
      {position && (
        <span
          aria-hidden="true"
          className={`pointer-events-none absolute h-3 w-3 -translate-x-1/2 rotate-45 border-civic-line bg-civic-panel ${
            position.placement === "top"
              ? "-bottom-1.5 border-b border-r"
              : "-top-1.5 border-l border-t"
          }`}
          style={{ left: position.arrowLeft }}
        />
      )}
    </div>
  ) : null;

  return (
    <div ref={triggerRef} className="relative inline-flex">
      <button
        type="button"
        onClick={() => {
          if (clickLocked) {
            close();
          } else {
            clearCloseTimer();
            setOpen(true);
            setClickLocked(true);
          }
        }}
        onMouseEnter={showPreview}
        onMouseLeave={schedulePreviewClose}
        onFocus={showPreview}
        onBlur={schedulePreviewClose}
        className="-my-2 -ml-1 -mr-2 inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-civic-muted transition hover:bg-civic-hover hover:text-civic-teal focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-civic-teal focus-visible:ring-offset-2 focus-visible:ring-offset-civic-panel"
        aria-label={`What is ${term}?`}
        aria-expanded={open}
        aria-controls={open ? tooltipId : undefined}
        aria-describedby={open ? tooltipId : undefined}
      >
        <Info className="h-3.5 w-3.5" />
      </button>
      {tooltip ? createPortal(tooltip, document.body) : null}
    </div>
  );
}
