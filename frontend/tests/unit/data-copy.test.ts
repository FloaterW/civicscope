import { readFile } from "node:fs/promises";
import { gunzipSync } from "node:zlib";
import { isDeepStrictEqual } from "node:util";
import { afterEach, describe, expect, it, vi } from "vitest";
import manifest from "@/data/published.json";
import { dataCopyUrl, usingDataCopy } from "@/lib/data-copy";
import { viewHref } from "@/lib/saved-views";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.resetModules();
});

const map = "/api/map-data?type=municipality&metric=population&detail=display";
const asset = (name: keyof typeof manifest.files) => readFile("public/published/" + name + ".json.gz");
const copyRequest = (name: keyof typeof manifest.files) => "/published/" + name + ".json.gz?v=" + manifest.files[name].sha256;

describe("dated public data copy", () => {
  it("preserves research links, keeps the choice out of storage and stays on this dashboard", () => {
    const link = "/?level=municipality&metric=population&geoid=3520005&compare=3520005%2C3524001#trends";
    const copied = dataCopyUrl(link, true);
    expect(dataCopyUrl(copied, false)).toBe(link);
    expect(dataCopyUrl("https://example.org//redirect?level=municipality", true)).toBe("/?level=municipality&data=copy");
    expect(viewHref(copied.slice(1))).not.toContain("data=copy");
    expect(usingDataCopy()).toBe(false);
    vi.stubGlobal("window", { location: { search: "?data=unknown" } });
    expect(usingDataCopy()).toBe(false);
  });

  it("rejects different content of the same size and accepts a subsequent decoded response", async () => {
    const { readPublished } = await import("@/lib/published-data");
    const original = gunzipSync(await asset("municipality")).toString();
    const changed = original.replace("Toronto", "Torontx");
    expect(changed).not.toBe(original);
    const read = vi.fn().mockResolvedValueOnce(new Response(changed)).mockResolvedValueOnce(new Response(original));
    vi.stubGlobal("fetch", read);
    const signal = new AbortController().signal;
    await expect(readPublished(map, signal)).rejects.toThrow("match this release");
    await expect(readPublished(map, signal)).resolves.toMatchObject({ metadata: { metric: "population" } });
    expect(read).toHaveBeenCalledTimes(2);
  });

  it("shares a file between readers without leaking a search or cancelling a second request", async () => {
    const { readPublished } = await import("@/lib/published-data");
    const pending = Promise.withResolvers<Response>();
    const read = vi.fn(() => pending.promise);
    vi.stubGlobal("fetch", read);
    const first = new AbortController();
    const signal = new AbortController().signal;
    const cancelled = readPublished(map, first.signal);
    const results = readPublished("/api/geographies?type=municipality&search=Toronto", signal);
    first.abort();
    await expect(cancelled).rejects.toMatchObject({ name: "AbortError" });
    pending.resolve(new Response(new Uint8Array(await asset("municipality"))));
    await expect(results).resolves.toMatchObject({ items: [{ geoid: "3520005" }] });
    await expect(readPublished("/api/geographies?type=municipality&search=%25", signal)).resolves.toMatchObject({ items: [] });
    expect(read).toHaveBeenCalledExactlyOnceWith(copyRequest("municipality"),
      expect.objectContaining({ credentials: "omit", referrerPolicy: "no-referrer", redirect: "error" }));
  });

  it("keeps the independent TRREB archive on its own endpoint", async () => {
    const { fetchJson } = await import("@/lib/api");
    vi.stubGlobal("window", { location: { search: "?data=copy" } });
    const read = vi.fn().mockResolvedValueOnce(Response.json({ year: 2024 }));
    vi.stubGlobal("fetch", read);
    const path = "/api/trreb-archive/resale/3520005?year=2024";
    expect(await fetchJson(path, undefined, 1000, "same-origin")).toEqual({ year: 2024 });
    expect(read).toHaveBeenCalledWith(path, expect.anything());
  });
});

// CI uses a local, freshly seeded SQLite instance. Never query a live service.
if (process.env.CIVICSCOPE_CHECK_LOCAL_COPY === "1") {
  it("matches the local API for every annual layer, summary, route and selected comparisons, search and history", async () => {
    const { readPublished } = await import("@/lib/published-data");
    const request = globalThis.fetch;
    const signal = new AbortController().signal;
    vi.stubGlobal("fetch", async (url: string) => {
      const name = (Object.keys(manifest.files) as (keyof typeof manifest.files)[]).find(name => copyRequest(name) === url);
      if (!name) throw new Error("Unexpected file request");
      return new Response(new Uint8Array(await asset(name)));
    });
    const compare = async (path: string) => {
      const response = await request("http://127.0.0.1:8000" + path, { redirect: "error", signal: AbortSignal.timeout(45_000) });
      expect(response.status, path).toBe(200);
      const live = await response.json();
      const copy = await readPublished(path, signal);
      // Avoid rendering many megabytes in CI when a layer differs.
      expect(isDeepStrictEqual(copy, live), path).toBe(true);
    };
    for (const [type, ids] of [["municipality", "3524001,3520005,3518039"], ["census_tract", "5350400.16,5350403.16,5350004.00,5370206.00"]]) {
      for (let year = 2018; year <= 2026; year++) {
        const selection = "?type=" + type + "&year=" + year;
        const metric = year === 2026 ? "average_rent_total" : "housing_completions";
        await compare("/api/map-data" + selection + "&detail=display&metric=" + metric);
        await compare("/api/summary" + selection);
        await compare("/api/compare" + selection + "&ids=" + ids);
      }
      await compare("/api/map-data?type=" + type + "&detail=display&metric=population_growth_pct");
      await compare("/api/compare?type=" + type);
      await compare("/api/map-data?type=" + type + "&detail=display&metric=average_rent_total");
      await compare("/api/map-data?type=" + type + "&detail=display&metric=population&latest_rentals=true");
      await compare("/api/compare?type=" + type + "&latest_rentals=true&ids=" + ids);
      if (type === "municipality") {
        await compare("/api/map-data?type=municipality&detail=display&metric=population_estimate&year=2019&latest_rentals=true");
      }
      await compare("/api/history?type=" + type + "&ids=" + ids);
      await compare("/api/history?detail=extended&type=" + type + "&ids=" + ids);
      await compare("/api/geographies?type=" + type + "&search=Toronto");
    }
    await compare("/api/transit-routes?detail=display");
  }, 240_000);
}
