export type GeographyLevel = "municipality" | "census_tract";

/** Dataset-level provenance for the selected map metric. */
export type MapMetricStatus = "official" | "derived" | "estimated" | "mixed" | "zone" | "unavailable";

export type MetricKey =
  | "median_income"
  | "median_rent"
  | "rent_burden_pct"
  | "population"
  | "population_estimate"
  | "population_growth_pct"
  | "affordability_index"
  | "rent_to_income_ratio"
  | "vacancy_rate"
  | "average_rent_total"
  | "average_rent_bachelor"
  | "average_rent_1br"
  | "average_rent_2br"
  | "average_rent_3br_plus"
  | "turnover_rate"
  | "availability_rate"
  | "rental_universe"
  | "housing_starts_total"
  | "housing_starts_single"
  | "housing_starts_semi"
  | "housing_starts_row"
  | "housing_starts_apartment"
  | "housing_completions"
  | "units_under_construction"
  | "unabsorbed_units"
  | "transit_route_count"
  | "transit_score";

export type GeoJsonGeometry = {
  type: string;
  coordinates: unknown;
};

/** Per-field provenance for a census metric value. */
export type MetricFieldStatus =
  | "official"
  | "derived"
  | "estimated"
  | "unavailable"
  | "low_confidence";

export type MetricQuality = {
  median_income?: MetricFieldStatus;
  median_rent?: MetricFieldStatus;
  population?: MetricFieldStatus;
  previous_population?: MetricFieldStatus;
  renter_households?: MetricFieldStatus;
  rent_burden_pct?: MetricFieldStatus;
  population_growth_pct?: MetricFieldStatus;
  affordability_index?: MetricFieldStatus;
  transit_score?: MetricFieldStatus;
  transit_route_count?: MetricFieldStatus;
};

export type MetricValues = {
  year: number;
  median_income: number | null;
  median_rent: number | null;
  population: number | null;
  /** July 1 counts on 2021 municipal boundaries. Separate from the Census series. */
  population_estimates?: Record<number, number> | null;
  population_estimate?: number | null;
  population_estimate_year?: number | null;
  previous_population: number | null;
  population_growth_pct: number | null;
  renter_households: number | null;
  rent_burden_pct: number | null;
  rent_to_income_ratio: number | null;
  affordability_index: number | null;
  dwellings_total: number | null;
  dwellings_single_detached: number | null;
  dwellings_semi_detached: number | null;
  dwellings_row_house: number | null;
  dwellings_apt_duplex: number | null;
  dwellings_apt_low_rise: number | null;
  dwellings_apt_high_rise: number | null;
  owner_households: number | null;
  /** Renter tenure (Census 1402), separate from non-farm/non-reserve tenants (1476). */
  tenure_renter_households?: number | null;
  transit_route_count: number | null;
  transit_score: number | null;
  /** Field-level provenance flags (official / derived / estimated / unavailable / low_confidence). */
  data_quality?: MetricQuality;
};

export type RmsGrade = "A" | "B" | "C" | "D";
export type RmsField = MetricKey | "same_sample_rent_change_pct";
export type ChangeStatus = "published" | "not_significant" | "suppressed";

export type InventoryDiscrepancy = {
  level: "CSD" | "CMA";
  geoid: string;
  year: number;
  month: number;
  metric: "units_under_construction" | "unabsorbed_units";
  tract_sum: number;
  published_total: number;
  difference: number;
};

export type CmhcMetricValues = {
  inventory_discrepancies?: InventoryDiscrepancy[];
  year: number;
  rental_year?: number;
  construction_year?: number | null;
  construction_boundary_match?: boolean | null;
  local_only?: boolean;
  rms_grades?: Partial<Record<RmsField, RmsGrade>>;
  rms_suppressed?: MetricKey[];
  same_sample_rent_change_pct?: number | null;
  same_sample_rent_change_status?: ChangeStatus | null;
  /** Individual October survey fields marked grade D by CMHC. */
  rms_cautions?: RmsField[];
  vacancy_rate: number | null;
  average_rent_total: number | null;
  average_rent_bachelor: number | null;
  average_rent_1br: number | null;
  average_rent_2br: number | null;
  average_rent_3br_plus: number | null;
  turnover_rate: number | null;
  availability_rate: number | null;
  rental_universe: number | null;
  /** Counts can be published directly for a tract even when rents cover a larger area. */
  rental_universe_source?: "official" | "estimated" | null;
  housing_starts_total: number | null;
  housing_starts_single: number | null;
  housing_starts_semi: number | null;
  housing_starts_row: number | null;
  housing_starts_apartment: number | null;
  housing_completions: number | null;
  units_under_construction: number | null;
  unabsorbed_units: number | null;
  rms_surveyed: boolean;
  allocated?: boolean;
  /** Provenance of the SCSS count metrics:
   * - "official": real CMHC census-tract value (incl. a parent tract that recorded 0)
   * - "estimated_parent": allocated from a real CMHC parent tract (2016→2021 split)
   * - "estimated": renter-share allocation from the parent municipality */
  starts_source?: CmhcCountSource | null;
  completions_source?: CmhcCountSource | null;
  /** When set, CMHC reports this municipality as part of a combined Rental
   * Market Survey zone, so its rental values are shared across the named
   * municipalities (real survey granularity, not duplicated data). */
  survey_zone?: string | null;
  vacancy_rate_source?: CmhcRmsSource | null;
  average_rent_total_source?: CmhcRmsSource | null;
  average_rent_bachelor_source?: CmhcRmsSource | null;
  average_rent_1br_source?: CmhcRmsSource | null;
  average_rent_2br_source?: CmhcRmsSource | null;
  average_rent_3br_plus_source?: CmhcRmsSource | null;
  housing_starts_single_source?: CmhcCountSource | null;
  housing_starts_semi_source?: CmhcCountSource | null;
  housing_starts_row_source?: CmhcCountSource | null;
  housing_starts_apartment_source?: CmhcCountSource | null;
  units_under_construction_source?: CmhcCountSource | null;
  unabsorbed_units_source?: CmhcCountSource | null;
  other_rms_source?: CmhcRmsSource;
};

export type CmhcCountSource = "official" | "estimated_parent" | "estimated";
export type CmhcRmsSource = "official" | "municipality" | "survey_zone" | "inherited_municipality";

export type Geography = {
  id: number;
  geoid: string;
  name: string;
  type: string;
  county: string | null;
  state: string;
  bbox: [number, number, number, number];
  geometry?: GeoJsonGeometry;
  geometry_source: string;
  metrics?: MetricValues;
};

export type MapFeature = {
  type: "Feature";
  geometry: GeoJsonGeometry;
  properties: Geography & {
    metric: MetricKey;
    value: number | null;
    metrics: MetricValues;
    cmhc_metrics?: CmhcMetricValues | null;
    cmhc_year?: number | null;
  };
};

export type MapData = {
  type: "FeatureCollection";
  metadata: {
    metric: MetricKey;
    year: number;
    cmhc_year?: number | null;
    domain: {
      min: number | null;
      max: number | null;
    };
    geography_type: GeographyLevel;
    available_years?: number[];
    rental_years?: number[];
    population_years?: number[];
    local_only?: boolean;
    data_quality: {
      metric_status: MapMetricStatus;
      label: string;
      description: string;
    };
    source: string;
    metric_catalog?: Partial<
      Record<
        MetricKey,
        {
          data_quality: MapData["metadata"]["data_quality"];
          source: string;
        }
      >
    >;
    transit_snapshot?: TransitSnapshot;
  };
  features: MapFeature[];
};

export type TransitSnapshot = {
  schema_version: number;
  service_calendar_policy?: {
    calendar_filtering?: boolean;
    service_reference_date?: string;
    service_end_date?: string;
    timezone?: string;
  };
  packaged_at?: string;
  coverage_status: "complete" | "partial" | "unknown";
  method_version?: string;
  buffer_meters?: number;
  included_agencies: Array<{
    id: string;
    name: string;
    route_features?: number;
    feed_retrieved_at?: string | null;
  }>;
  missing_agencies: Array<{ id: string; name: string }>;
  notes?: string[];
};

export type Summary = {
  year: number;
  region_count: number;
  population: number;
  previous_population: number;
  population_growth_pct: number | null;
  median_income: number | null;
  median_rent: number | null;
  rent_to_income_ratio: number | null;
  rent_burden_pct: number | null;
  affordability_index: number | null;
  renter_households: number;
  vacancy_rate?: number | null;
  average_rent_total?: number | null;
  housing_starts_total?: number | null;
  housing_completions?: number | null;
  unabsorbed_units?: number | null;
  selected_geographies: Array<{
    geoid: string;
    name: string;
    type: string;
    county: string | null;
  }>;
  notes: string[];
};

export type CompareResponse = {
  year: number;
  cmhc_year?: number | null;
  items: Array<{
    geoid: string;
    name: string;
    type: string;
    county: string | null;
    metrics: MetricValues;
    cmhc_metrics?: CmhcMetricValues | null;
  }>;
};

export type GeographiesResponse = {
  year: number;
  items: Geography[];
};
