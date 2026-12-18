import { describe, expect, it } from "vitest";

import {
  allTransitFiltersEnabled,
  anyTransitFilterEnabled,
  buildTransitFilter,
  isTransitFeatureCollection,
  TRANSIT_FILTERS_OFF,
  TRANSIT_FILTERS_ON,
  transitFiltersForRoutes,
  transitRouteLabels
} from "@/lib/transit-map";

describe("transit map filters", () => {
  it("represents no enabled routes with an always-empty filter", () => {
    expect(anyTransitFilterEnabled(TRANSIT_FILTERS_OFF)).toBe(false);
    expect(allTransitFiltersEnabled(TRANSIT_FILTERS_OFF)).toBe(false);
    expect(buildTransitFilter(TRANSIT_FILTERS_OFF)).toEqual([
      "==",
      "transit_category",
      "__none__"
    ]);
  });

  it("omits the MapLibre filter when every route category is enabled", () => {
    expect(anyTransitFilterEnabled(TRANSIT_FILTERS_ON)).toBe(true);
    expect(allTransitFiltersEnabled(TRANSIT_FILTERS_ON)).toBe(true);
    expect(buildTransitFilter(TRANSIT_FILTERS_ON)).toBeUndefined();
  });

  it("builds exact one-category and multi-category filters", () => {
    const one = { ...TRANSIT_FILTERS_OFF, go_transit: true };
    const many = { ...one, miway: true };

    expect(buildTransitFilter(one)).toEqual(["==", "transit_category", "go_transit"]);
    expect(buildTransitFilter(many)).toEqual([
      "in",
      "transit_category",
      "go_transit",
      "miway"
    ]);
  });
});

describe("transit route payloads", () => {
  const validRoutes = {
    type: "FeatureCollection",
    features: [
      {
        type: "Feature",
        geometry: {
          type: "LineString",
          coordinates: [[-79.4, 43.7], [-79.3, 43.8]]
        },
        properties: {
          agency: "TTC",
          route_name: "1",
          route_long_name: "Yonge–University",
          route_type: "Subway",
          color: "#C23030",
          transit_category: "ttc_subway"
        }
      }
    ]
  } as const;

  it("accepts a non-empty, well-formed transit FeatureCollection", () => {
    expect(isTransitFeatureCollection(validRoutes)).toBe(true);
  });

  it("keeps UP Express independent of shared GO stations and filters", () => {
    const up = {
      ...validRoutes.features[0],
      properties: {
        agency: "UP Express", route_name: "UP", route_long_name: "Union Pearson Express",
        route_type: "Train", color: "#006B73", transit_category: "up_express"
      }
    };
    const routes = { ...validRoutes, features: [up] };
    if (!isTransitFeatureCollection(routes)) throw new Error("UP Express must be a valid category");
    expect(transitRouteLabels(routes)).toEqual(["UP Express — Route UP — Union Pearson Express"]);
    expect(transitFiltersForRoutes(routes)).toEqual({ ...TRANSIT_FILTERS_OFF, up_express: true });
    expect(transitFiltersForRoutes(routes, { ...TRANSIT_FILTERS_OFF, go_transit: true }))
      .toEqual(TRANSIT_FILTERS_OFF);
    expect(buildTransitFilter(transitFiltersForRoutes(routes))).toEqual(["==", "transit_category", "up_express"]);
  });

  it("recognizes the Oakville Transit overlay category", () => {
    const routes = {
      ...validRoutes,
      features: [{
        ...validRoutes.features[0],
        properties: { agency: "Oakville Transit", color: "#30589C", transit_category: "oakville" }
      }]
    };
    if (!isTransitFeatureCollection(routes)) throw new Error("Oakville Transit must be a valid category");
    expect(transitFiltersForRoutes(routes)).toEqual({ ...TRANSIT_FILTERS_OFF, oakville: true });
    expect(buildTransitFilter(transitFiltersForRoutes(routes))).toEqual(["==", "transit_category", "oakville"]);
  });

  it("limits route details to the active overlay filters, including an empty selection", () => {
    const oakville = {
      ...validRoutes.features[0],
      properties: { agency: "Oakville Transit", route_name: "5", color: "#30589C", transit_category: "oakville" }
    };
    const routes = { ...validRoutes, features: [...validRoutes.features, oakville, oakville] };
    if (!isTransitFeatureCollection(routes)) throw new Error("Mixed routes must be valid");
    expect(transitRouteLabels(routes, TRANSIT_FILTERS_ON)).toEqual([
      "Oakville Transit — Route 5", "TTC — Route 1 — Yonge–University"
    ]);
    expect(transitRouteLabels(routes, { ...TRANSIT_FILTERS_OFF, oakville: true }))
      .toEqual(["Oakville Transit — Route 5"]);
    expect(transitRouteLabels(routes, TRANSIT_FILTERS_OFF)).toEqual([]);
  });

  it("rejects broken geometry and route labels before map rendering", () => {
    const feature = validRoutes.features[0];
    const withGeometry = (coordinates: unknown) => ({
      ...validRoutes, features: [{ ...feature, geometry: { ...feature.geometry, coordinates } }]
    });
    expect(isTransitFeatureCollection(withGeometry([[0, 0]]))).toBe(false);
    expect(isTransitFeatureCollection(withGeometry([[0, 0], [0, 93]]))).toBe(false);
    expect(isTransitFeatureCollection(withGeometry([[0, 0], [Number.NaN, 0]]))).toBe(false);
    expect(isTransitFeatureCollection({
      ...validRoutes,
      features: [{ ...feature, properties: { ...feature.properties, route_name: 7 } }]
    })).toBe(false);
  });

  it("rejects empty and malformed transit payloads", () => {
    expect(isTransitFeatureCollection({ type: "FeatureCollection", features: [] })).toBe(false);
    expect(isTransitFeatureCollection({ type: "FeatureCollection", features: [{}] })).toBe(false);
    expect(isTransitFeatureCollection({ type: "not-geojson", features: validRoutes.features })).toBe(false);
  });

  it("builds deduplicated labels for keyboard-accessible route details", () => {
    if (!isTransitFeatureCollection(validRoutes)) throw new Error("Fixture should be valid");
    expect(transitRouteLabels(validRoutes)).toEqual([
      "TTC — Route 1 — Yonge–University"
    ]);
  });

  it("enables only categories represented by loaded routes", () => {
    if (!isTransitFeatureCollection(validRoutes)) throw new Error("Fixture should be valid");
    const available = transitFiltersForRoutes(validRoutes);
    expect(available).toEqual({ ...TRANSIT_FILTERS_OFF, ttc_subway: true });
    expect(allTransitFiltersEnabled(available, available)).toBe(true);
    expect(allTransitFiltersEnabled(TRANSIT_FILTERS_OFF, available)).toBe(false);
    expect(allTransitFiltersEnabled(TRANSIT_FILTERS_ON, TRANSIT_FILTERS_OFF)).toBe(false);
  });

  it("preserves disabled choices when routes finish loading", () => {
    if (!isTransitFeatureCollection(validRoutes)) throw new Error("Fixture should be valid");
    expect(transitFiltersForRoutes(validRoutes, { ...TRANSIT_FILTERS_ON, ttc_subway: false }))
      .toEqual(TRANSIT_FILTERS_OFF);
    expect(transitFiltersForRoutes(validRoutes, TRANSIT_FILTERS_OFF)).toEqual(TRANSIT_FILTERS_OFF);
  });
});
