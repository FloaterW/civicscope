import type { ExpressionSpecification, FilterSpecification, StyleSpecification } from "maplibre-gl";

/** No network resources: civic geography layers must work without the basemap service. */
export function fallbackBasemapStyle(dark: boolean): StyleSpecification {
  return {
    version: 8,
    sources: {},
    layers: [{ id: "fallback-background", type: "background", paint: { "background-color": dark ? "#17212d" : "#eef2ed" } }],
  };
}

const roadShieldLayers = new Set(["highway-shield-non-us", "highway-shield-us-interstate", "road_shield_us"]);

/** Adapt place labels and guard the provider's optional numeric attributes. */
export function normalizeBasemapStyle(style: StyleSpecification, dark = false): StyleSpecification {
  return {
    ...style,
    layers: style.layers.map(layer => {
      // The provider's charcoal labels disappear over the dark basemap
      // and blue data fills. An opaque outline also works over pale areas.
      if (dark && layer.type === "symbol" && layer.source === "openmaptiles" &&
          layer["source-layer"] === "place" && layer.layout?.["text-field"]) {
        return {
          ...layer,
          paint: {
            ...layer.paint,
            "text-color": "#f1f5f9",
            "text-halo-color": "#0f172a",
            "text-halo-width": 1.5
          }
        };
      }
      if (layer.type === "symbol" && layer.source === "openmaptiles" &&
          layer["source-layer"] === "transportation_name" && roadShieldLayers.has(layer.id)) {
        const filter = layer.filter;
        if (!Array.isArray(filter) || filter[0] !== "all" ||
            JSON.stringify(filter[1]) !== JSON.stringify(["<=", ["get", "ref_length"], 6])) return layer;
        // Routes without a numeric length were excluded with a warning.
        // Use a value above the six-character limit to keep them excluded.
        const length: ExpressionSpecification = ["number", ["get", "ref_length"], 7];
        const guarded: FilterSpecification = ["all", ["<=", length, 6], ...filter.slice(2) as ExpressionSpecification[]];
        return { ...layer, filter: guarded };
      }
      if (layer.id !== "boundary_3" || layer.type !== "line" || layer.source !== "openmaptiles" || layer["source-layer"] !== "boundary") return layer;
      const filter = layer.filter;
      if (!Array.isArray(filter) || filter[0] !== "all" ||
          JSON.stringify(filter[1]) !== JSON.stringify([">=", ["get", "admin_level"], 3]) ||
          JSON.stringify(filter[2]) !== JSON.stringify(["<=", ["get", "admin_level"], 6])) return layer;
      // Missing/non-numeric values previously failed the whole filter. Keep
      // them excluded, but avoid a runtime assertion warning for each tile.
      const level: ExpressionSpecification = ["number", ["get", "admin_level"], -1];
      const guarded: FilterSpecification = ["all", [">=", level, 3], ["<=", level, 6], ...filter.slice(3) as ExpressionSpecification[]];
      return { ...layer, filter: guarded };
    })
  };
}
