import { describe, expect, it, vi } from "vitest";
import { featureFilter } from "@maplibre/maplibre-gl-style-spec";
import type { LineLayerSpecification, StyleSpecification, SymbolLayerSpecification } from "maplibre-gl";
import { fallbackBasemapStyle, normalizeBasemapStyle } from "@/lib/basemap-style";

const boundary: LineLayerSpecification = {
  id: "boundary_3", type: "line", source: "openmaptiles", "source-layer": "boundary",
  filter: ["all", [">=", ["get", "admin_level"], 3], ["<=", ["get", "admin_level"], 6],
    ["!=", ["get", "maritime"], 1], ["!=", ["get", "disputed"], 1], ["!", ["has", "claimed_by"]]]
};
const style: StyleSpecification = { version: 8, sources: {}, layers: [boundary, { id: "background", type: "background" }] };

describe("basemap boundary filter", () => {
  it("keeps dark place labels readable without restyling roads, icons or the light map", () => {
    const city: SymbolLayerSpecification = {
      id: "place_city", type: "symbol", source: "openmaptiles", "source-layer": "place",
      layout: { "text-field": "{name}" },
      paint: { "text-color": "rgb(101,101,101)", "text-halo-width": 1, "icon-opacity": 0.6 }
    };
    const road = { ...city, id: "road", "source-layer": "transportation_name" };
    const icon = { ...city, id: "icon", layout: { "icon-image": "town" } };
    const original = { ...style, layers: [city, road, icon] };
    const dark = normalizeBasemapStyle(original, true);
    expect(dark.layers[0]).toEqual({
      ...city, paint: { ...city.paint, "text-color": "#f1f5f9", "text-halo-color": "#0f172a", "text-halo-width": 1.5 }
    });
    expect(dark.layers[1]).toBe(road);
    expect(dark.layers[2]).toBe(icon);
    expect(normalizeBasemapStyle(original).layers[0]).toBe(city);
    expect(city.paint?.["text-color"]).toBe("rgb(101,101,101)");
  });

  it("provides a network-independent fallback for both themes", () => {
    for (const dark of [false, true]) {
      const fallback = fallbackBasemapStyle(dark);
      expect(fallback.version).toBe(8);
      expect(fallback.sources).toEqual({});
      expect(fallback.glyphs).toBeUndefined();
      expect(fallback.sprite).toBeUndefined();
      expect(fallback.layers).toHaveLength(1);
      expect(fallback.layers[0].type).toBe("background");
    }
    expect(fallbackBasemapStyle(true)).not.toEqual(fallbackBasemapStyle(false));
  });
  it("excludes invalid levels without warnings, preserving valid range and exclusions", () => {
    const normalized = normalizeBasemapStyle(style);
    const compiled = featureFilter((normalized.layers[0] as LineLayerSpecification).filter, "test");
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    try {
      for (const level of [undefined, null, "unknown", "4", 2, 7]) {
        expect(compiled.filter({ zoom: 10 }, { type: "LineString", properties: { admin_level: level } })).toBe(false);
      }
      for (const level of [3, 4, 5, 6]) {
        expect(compiled.filter({ zoom: 10 }, { type: "LineString", properties: { admin_level: level } })).toBe(true);
      }
      for (const extra of [{ maritime: 1 }, { disputed: 1 }, { claimed_by: "example" }]) {
        expect(compiled.filter({ zoom: 10 }, { type: "LineString", properties: { admin_level: 4, ...extra } })).toBe(false);
      }
      expect(warn).not.toHaveBeenCalled();
    } finally { warn.mockRestore(); }
    expect(style.layers[0]).toBe(boundary);
    expect(normalized.layers[1]).toBe(style.layers[1]);
    expect(normalizeBasemapStyle(normalized)).toEqual(normalized);
  });

  it.each(["highway-shield-non-us", "highway-shield-us-interstate", "road_shield_us"])(
    "skips invalid route lengths in %s without altering the other shield rules", id => {
      const shield: SymbolLayerSpecification = {
        id, type: "symbol", source: "openmaptiles", "source-layer": "transportation_name",
        filter: ["all", ["<=", ["get", "ref_length"], 6],
          ["==", ["geometry-type"], "LineString"], ["==", ["get", "network"], "example"]]
      };
      const original = { ...style, layers: [shield] };
      const normalized = normalizeBasemapStyle(original);
      const compiled = featureFilter((normalized.layers[0] as SymbolLayerSpecification).filter, "test");
      const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
      try {
        const matches = (length: unknown, network = "example") =>
          compiled.filter({ zoom: 12 }, { type: "LineString", properties: { ref_length: length, network } });
        for (const length of [undefined, null, "3", "unknown", 7]) expect(matches(length)).toBe(false);
        expect(matches(3)).toBe(true);
        expect(matches(6)).toBe(true);
        expect(matches(3, "other")).toBe(false);
        expect(compiled.filter({ zoom: 12 }, { type: "Point", properties: { ref_length: 3, network: "example" } })).toBe(false);
        expect(warn).not.toHaveBeenCalled();
      } finally { warn.mockRestore(); }
      expect(normalizeBasemapStyle(normalized)).toEqual(normalized);
      const revised: SymbolLayerSpecification = { ...shield, filter: ["all", ["<=", ["get", "ref_length"], 8]] };
      const other = { ...shield, id: "road-name" };
      const untouched = normalizeBasemapStyle({ ...style, layers: [revised, other] });
      expect(untouched.layers[0]).toBe(revised);
      expect(untouched.layers[1]).toBe(other);
    }
  );

  it("does not override an upstream filter revision or unrelated layer", () => {
    const revised: LineLayerSpecification = { ...boundary, filter: ["==", ["get", "admin_level"], 4] };
    expect(normalizeBasemapStyle({ ...style, layers: [revised] }).layers[0]).toBe(revised);
    const other: LineLayerSpecification = { ...boundary, id: "other" };
    expect(normalizeBasemapStyle({ ...style, layers: [other] }).layers[0]).toBe(other);
  });
});
