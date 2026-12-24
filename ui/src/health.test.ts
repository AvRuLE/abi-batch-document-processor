import { afterEach, describe, expect, it, vi } from "vitest";
import { checkHealth } from "./health";

const signal = new AbortController().signal;
afterEach(() => vi.unstubAllGlobals());

describe("checkHealth", () => {
  it("reports liveness through a relative URL when no API origin is configured", async () => {
    // Given a healthy API
    const fetch = vi.fn().mockResolvedValue(Response.json({ status: "ok" }));
    vi.stubGlobal("fetch", fetch);

    // When the caller checks liveness
    const result = await checkHealth("live", signal, "");

    // Then the API is healthy and the URL is relative
    expect(result).toEqual({ state: "healthy" });
    expect(fetch).toHaveBeenCalledWith("/api/v1/health/live", { signal, cache: "no-store" });
  });

  it("reports database unavailability through the configured API origin", async () => {
    // Given the database readiness endpoint returns 503
    const fetch = vi.fn().mockResolvedValue(new Response(null, { status: 503 }));
    vi.stubGlobal("fetch", fetch);

    // When the caller checks readiness with an explicit origin
    const result = await checkHealth("ready", signal, "https://api.example.com/");

    // Then the database is unavailable and the URL uses the configured origin
    expect(result).toMatchObject({
      state: "unavailable",
    });
    expect(fetch).toHaveBeenCalledWith("https://api.example.com/api/v1/health/ready", expect.any(Object));
  });

  it.each([
    {
      failure: "a non-JSON response",
      mockFetch: () => vi.fn().mockResolvedValue(new Response("<html>")),
      detail: "The health check returned an unexpected response.",
    },
    {
      failure: "a connection error",
      mockFetch: () => vi.fn().mockRejectedValue(new TypeError()),
      detail: "Could not connect to the API.",
    },
  ])("reports $failure as a liveness error", async ({ mockFetch, detail }) => {
    // Given a failing fetch
    vi.stubGlobal("fetch", mockFetch());

    // When the caller checks liveness
    const result = await checkHealth("live", signal, "");

    // Then the health check explains the failure
    expect(result).toEqual({ state: "error", detail });
  });
});
