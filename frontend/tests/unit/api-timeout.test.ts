import { afterEach, describe, expect, it, vi } from "vitest";

import { fetchJson, normalizeApiTimeout } from "@/lib/api";
import { reportClientError } from "@/lib/error-reporting";

vi.mock("@/lib/error-reporting", () => ({ reportClientError: vi.fn() }));


afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});


function pendingFetch() {
  return vi.fn((_url: string, init?: RequestInit) =>
    new Promise<Response>((_resolve, reject) => {
      init?.signal?.addEventListener(
        "abort",
        () => reject(new DOMException("Aborted", "AbortError")),
        { once: true }
      );
    })
  );
}


describe("fetchJson request deadlines", () => {
  it.each([['Service temporarily unavailable', 'Service temporarily unavailable'], ['{"detail":"Invalid year"}', 'Invalid year'], ['', 'temporarily unavailable (503)']])("preserves error response %s", async (body, message) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(body, { status: 503 })));
    await expect(fetchJson("/failed")).rejects.toThrow(message);
  });
  it.each(['<html><body>Proxy failure</body></html>', 'x'.repeat(500)])("does not expose raw proxy errors", async (body) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(body, { status: 502 })));
    await expect(fetchJson("/failed")).rejects.toThrow("temporarily unavailable (502)");
  });
  it("offers nontechnical recovery advice for network failures", async () => {
    vi.stubGlobal("window", Object.assign(new EventTarget(), { location: { search: "" } }));
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(fetchJson("/offline")).rejects.toThrow("Check your connection and try again");
    expect(reportClientError).toHaveBeenCalledWith("api_network", expect.objectContaining({ operation: "other", failure: "network" }));
  });

  it("falls back to a safe deadline for invalid configuration", () => {
    expect(normalizeApiTimeout(Number.NaN)).toBe(60_000);
    expect(normalizeApiTimeout(0)).toBe(60_000);
    expect(normalizeApiTimeout(.5)).toBe(60_000);
    expect(normalizeApiTimeout(2 ** 31)).toBe(60_000);
    expect(normalizeApiTimeout(12.8)).toBe(12);
  });

  it("turns a deadline abort into an actionable timeout error", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", pendingFetch());

    const request = fetchJson("/slow", undefined, 25);
    const rejection = request.catch((error: unknown) => error);
    await vi.advanceTimersByTimeAsync(25);

    expect(await rejection).toEqual(
      expect.objectContaining({
        message: expect.stringContaining("did not respond within 1 second.")
      })
    );
    expect(reportClientError).toHaveBeenCalledWith("api_timeout", expect.objectContaining({ failure: "timeout" }));
  });

  it("retries just once after a slow gateway wake-up and reports no error when that succeeds", async () => {
    vi.useFakeTimers();
    const read = vi.fn().mockImplementationOnce(async () => {
      await vi.advanceTimersByTimeAsync(12_000);
      return new Response(null, { status: 502 });
    }).mockResolvedValueOnce(Response.json({ population: 5 }));
    vi.stubGlobal("fetch", read);
    expect(await fetchJson("/api/summary")).toEqual({ population: 5 });
    expect(read).toHaveBeenCalledTimes(2);
    expect(read.mock.calls[0][1].signal).toBe(read.mock.calls[1][1].signal);
    expect(reportClientError).not.toHaveBeenCalled();
  });

  it.each([[503, 0, false], [503, 8000, true], [429, 8000, false], [504, 59_000, false]] as const)(
    "avoids unsafe retries on status %s, delay %s, backoff %s", async (status, delay, backoff) => {
      vi.useFakeTimers();
      const read = vi.fn(async () => {
        await vi.advanceTimersByTimeAsync(delay);
        return new Response(null, { status, headers: backoff ? { "Retry-After": "30" } : {} });
      });
      vi.stubGlobal("fetch", read);
      await expect(fetchJson("/api/map-data?type=municipality")).rejects.toThrow(`temporarily unavailable (${status})`);
      expect(read).toHaveBeenCalledTimes(1);
    }
  );

  it("cancels pending reads on departure but lets a cached page resume", async () => {
    const page = Object.assign(new EventTarget(), { location: { search: "" } });
    vi.stubGlobal("window", page);
    const read = pendingFetch();
    vi.stubGlobal("fetch", read);
    const reads = [fetchJson("/api/compare"), fetchJson("/api/summary")];
    const signals = read.mock.calls.map(([, init]) => init?.signal);
    page.dispatchEvent(new Event("visibilitychange"));
    page.dispatchEvent(Object.assign(new Event("pagehide"), { persisted: true }));
    expect(signals.map(signal => signal?.aborted)).toEqual([false, false]);
    page.dispatchEvent(Object.assign(new Event("pagehide"), { persisted: false }));
    expect(signals.map(signal => signal?.aborted)).toEqual([true, true]);
    await Promise.all(reads.map(read => expect(read).rejects.toMatchObject({ name: "AbortError" })));
    expect(reportClientError).not.toHaveBeenCalled();
  });

  it("handles a network rejection arriving just before the pagehide listener", async () => {
    const page = Object.assign(new EventTarget(), { location: { search: "" } });
    vi.stubGlobal("window", page);
    const interrupted = new TypeError("Failed to fetch");
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(interrupted));
    const result = fetchJson("/api/compare");
    await Promise.resolve();
    page.dispatchEvent(Object.assign(new Event("pagehide"), { persisted: false }));
    await expect(result).rejects.toBe(interrupted);
    expect(reportClientError).not.toHaveBeenCalled();
  });

  it.each([false, true])("checks whether navigation was cancelled before blaming a network failure (cancelled=%s)", async cancelled => {
    const page = Object.assign(new EventTarget(), { location: { search: "" } });
    vi.stubGlobal("window", page);
    const response = Promise.withResolvers<Response>();
    vi.stubGlobal("fetch", vi.fn().mockReturnValue(response.promise));
    const result = fetchJson("/api/compare");
    if (cancelled) page.addEventListener("beforeunload", event => event.preventDefault());
    page.dispatchEvent(new Event("beforeunload", { cancelable: true }));
    response.reject(new TypeError("Failed to fetch"));
    if (cancelled) {
      await expect(result).rejects.toThrow("Check your connection");
      expect(reportClientError).toHaveBeenCalledWith("api_network", expect.objectContaining({ operation: "compare" }));
    } else {
      await expect(result).rejects.toThrow("interrupted during navigation");
      expect(reportClientError).not.toHaveBeenCalled();
    }
  });

  it("keeps a real HTTP failure visible even when a navigation starts", async () => {
    const page = Object.assign(new EventTarget(), { location: { search: "" } });
    vi.stubGlobal("window", page);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("", { status: 503 })));
    const result = fetchJson("/api/compare");
    page.dispatchEvent(new Event("beforeunload"));
    await expect(result).rejects.toThrow("temporarily unavailable (503)");
    expect(reportClientError).toHaveBeenCalledWith("api_response", expect.objectContaining({ status: 503 }));
  });

  it("detaches the departure listener when the response finishes", async () => {
    const page = Object.assign(new EventTarget(), { location: { search: "" } });
    const add = vi.spyOn(page, "addEventListener");
    const remove = vi.spyOn(page, "removeEventListener");
    vi.stubGlobal("window", page);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({ ok: true })));
    await expect(fetchJson("/api/compare")).resolves.toEqual({ ok: true });
    for (const event of ["beforeunload", "pagehide"]) {
      const listener = add.mock.calls.find(([name]) => name === event)?.[1];
      expect(listener).toEqual(expect.any(Function));
      expect(remove).toHaveBeenCalledWith(event, listener);
    }
  });

  it("preserves caller-initiated cancellation", async () => {
    vi.stubGlobal("fetch", pendingFetch());
    const controller = new AbortController();

    const request = fetchJson("/cancelled", controller.signal, 10_000);
    controller.abort();

    await expect(request).rejects.toMatchObject({ name: "AbortError" });
    expect(reportClientError).not.toHaveBeenCalled();
  });

  it("distinguishes browser-level cancellation from caller cancellation", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new DOMException("private message", "AbortError")));
    await expect(fetchJson("/api/map-data?geoid=private")).rejects.toThrow("Check your connection");
    expect(reportClientError).toHaveBeenCalledWith("api_network", expect.objectContaining({ operation: "map", failure: "browser_abort" }));
  });

  it("reports malformed successful JSON separately from network and HTTP errors", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("not JSON", { status: 200 })));
    await expect(fetchJson("/api/compare?ids=private")).rejects.toThrow("The data service returned unreadable data. Please try again.");
    expect(reportClientError).toHaveBeenCalledExactlyOnceWith("api_decode", expect.objectContaining({ operation: "compare", failure: "decode" }));
  });
});
