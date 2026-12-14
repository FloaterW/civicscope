// Server-only public aggregates. Validate each release once, before serving any row.
import { createHash } from "node:crypto";
import monthly from "@/data/trreb-resale-2026.json";
import quarterly from "@/data/trreb-rental-2020-2026.json";

type KeyedRow = { geoid: string; period: string; source_url: string };
function pinnedRows<T extends KeyedRow>(
  archive: { schema_version: number; source_release: string; observations: T[] },
  release: string, sha: string, size: number
) {
  let index: Map<string, T> | undefined;
  return (geoid: string, period: string) => {
    if (!index) {
      if (archive.schema_version !== 1 || archive.source_release !== release ||
          createHash("sha256").update(JSON.stringify(archive)).digest("hex") !== sha) {
        throw new Error("TRREB supplement integrity check failed");
      }
      const candidate = new Map<string, T>();
      for (const row of archive.observations) {
        if (!row.source_url.startsWith("https://trreb.ca/wp-content/files/market-stats/")) {
          throw new Error("Unexpected report origin");
        }
        candidate.set(`${row.geoid}:${row.period}`, row);
      }
      if (candidate.size !== size || archive.observations.length !== size) {
        throw new Error("TRREB supplement coverage check failed");
      }
      index = candidate;
    }
    const row = index.get(`${geoid}:${period}`);
    return row && { ...row, release_id: release, archive_sha256: sha, preview_only: false };
  };
}

export const readMonthlySupplement = pinnedRows(monthly,
  "dd00d52a827043e23e7a5c92fbacda318b717a9c663524ce08a51af8e7df9505",
  "dde5d4ffd29a864f848dfde0827ccf126c28e8b1cbe11e396407df90809e44cd", 275);
export const readQuarterlyLeases = pinnedRows(quarterly,
  "5e513495cc0c1c76d31b8b4ba8716d0db7693af6876cf55c4169405d7fff0bfc",
  "015151fc18f3fb6832483f3def468e31e539c4871e699dc1fd5a3abcd5a48a80", 661);
