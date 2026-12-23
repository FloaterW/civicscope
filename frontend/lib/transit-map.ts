import type { FilterSpecification } from "maplibre-gl";

export const TRANSIT_LAYERS = [
  { key: "ttc_subway" as const, label: "TTC Subway", color: "#C23030" },
  { key: "ttc_other" as const, label: "TTC Bus / Streetcar", color: "#888888" },
  { key: "go_transit" as const, label: "GO Transit", color: "#5C8A4D" },
  { key: "up_express" as const, label: "UP Express", color: "#006B73" },
  { key: "oakville" as const, label: "Oakville Transit", color: "#30589C" },
  { key: "miway" as const, label: "MiWay", color: "#8C7356" },
  { key: "durham_rt" as const, label: "Durham RT", color: "#7A6B8C" },
  { key: "yrt" as const, label: "York Region Transit", color: "#20699C" },
  { key: "milton" as const, label: "Milton Transit", color: "#8F4B78" },
  { key: "brampton" as const, label: "Brampton Transit", color: "#A36343" }
] as const;

export type TransitFilters = Record<(typeof TRANSIT_LAYERS)[number]["key"], boolean>;

const TRANSIT_CATEGORIES = new Set(TRANSIT_LAYERS.map((layer) => layer.key));

export type TransitRouteFeature = {
  type: "Feature";
  geometry: {
    type: "LineString" | "MultiLineString";
    coordinates: unknown[];
  };
  properties: {
    agency: string;
    route_name?: string;
    route_long_name?: string;
    route_type?: string;
    color: string;
    transit_category: (typeof TRANSIT_LAYERS)[number]["key"];
  };
};

export type TransitFeatureCollection = {
  type: "FeatureCollection";
  features: TransitRouteFeature[];
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isLine(value: unknown): boolean {
  return Array.isArray(value) && value.length >= 2 && value.every((point) =>
    Array.isArray(point) && point.length >= 2 &&
    Number.isFinite(point[0]) && Math.abs(point[0]) <= 180 &&
    Number.isFinite(point[1]) && Math.abs(point[1]) <= 90
  );
}

export function isTransitFeatureCollection(value: unknown): value is TransitFeatureCollection {
  if (!isRecord(value) || value.type !== "FeatureCollection" || !Array.isArray(value.features)) {
    return false;
  }
  if (value.features.length === 0) return false;

  return value.features.every((feature) => {
    if (!isRecord(feature) || feature.type !== "Feature") return false;
    const geometry = feature.geometry;
    const properties = feature.properties;
    if (
      !isRecord(geometry) ||
      (geometry.type !== "LineString" && geometry.type !== "MultiLineString") ||
      !Array.isArray(geometry.coordinates) ||
      geometry.coordinates.length === 0 ||
      !(geometry.type === "LineString" ? isLine(geometry.coordinates) : geometry.coordinates.every(isLine)) ||
      !isRecord(properties)
    ) {
      return false;
    }
    return (
      typeof properties.agency === "string" &&
      properties.agency.trim().length > 0 &&
      (properties.route_name === undefined || typeof properties.route_name === "string") &&
      (properties.route_long_name === undefined || typeof properties.route_long_name === "string") &&
      (properties.route_type === undefined || typeof properties.route_type === "string") &&
      typeof properties.color === "string" &&
      /^#[0-9a-f]{6}$/i.test(properties.color) &&
      typeof properties.transit_category === "string" &&
      TRANSIT_CATEGORIES.has(properties.transit_category as TransitRouteFeature["properties"]["transit_category"])
    );
  });
}

export function transitRouteLabels(
  routes: TransitFeatureCollection,
  filters: TransitFilters = TRANSIT_FILTERS_ON
): string[] {
  const visible = routes.features.filter(({ properties }) => filters[properties.transit_category]);
  const labels = visible.map(({ properties }) => {
    const routeNumber = properties.route_name?.trim();
    const routeName = properties.route_long_name?.trim();
    const route = [routeNumber ? `Route ${routeNumber}` : "", routeName ?? ""]
      .filter(Boolean)
      .join(" — ");
    return route ? `${properties.agency} — ${route}` : properties.agency;
  });
  return [...new Set(labels)].sort((a, b) => a.localeCompare(b, "en-CA"));
}

export const TRANSIT_FILTERS_OFF: TransitFilters = {
  ttc_subway: false,
  ttc_other: false,
  go_transit: false,
  up_express: false,
  oakville: false,
  miway: false,
  durham_rt: false,
  yrt: false,
  milton: false,
  brampton: false
};

export const TRANSIT_FILTERS_ON: TransitFilters = {
  ttc_subway: true,
  ttc_other: true,
  go_transit: true,
  up_express: true,
  oakville: true,
  miway: true,
  durham_rt: true,
  yrt: true,
  milton: true,
  brampton: true
};

export function anyTransitFilterEnabled(filters: TransitFilters): boolean {
  return Object.values(filters).some(Boolean);
}

export function allTransitFiltersEnabled(
  filters: TransitFilters,
  available: TransitFilters = TRANSIT_FILTERS_ON
): boolean {
  return anyTransitFilterEnabled(available) &&
    TRANSIT_LAYERS.every(({ key }) => !available[key] || filters[key]);
}

/** Keep only requested categories that have routes in this published snapshot. */
export function transitFiltersForRoutes(
  routes: TransitFeatureCollection,
  requested: TransitFilters = TRANSIT_FILTERS_ON
): TransitFilters {
  const filters = { ...TRANSIT_FILTERS_OFF };
  for (const { properties } of routes.features) {
    filters[properties.transit_category] = requested[properties.transit_category];
  }
  return filters;
}

export function buildTransitFilter(filters: TransitFilters): FilterSpecification | undefined {
  const active = Object.entries(filters)
    .filter(([, enabled]) => enabled)
    .map(([key]) => key);

  if (active.length === 0) return ["==", "transit_category", "__none__"];
  if (active.length === Object.keys(filters).length) return undefined;
  if (active.length === 1) return ["==", "transit_category", active[0]];
  return ["in", "transit_category", ...active] as unknown as FilterSpecification;
}
