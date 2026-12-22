import { afterEach, describe, expect, it, vi } from "vitest";
import { checkHealth } from "./health";

const signal = new AbortController().signal;
afterEach(() => vi.unstubAllGlobals());

describe("checkHealth", () => {
  it("uses the relative API path when no origin is set", async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json({ status: "ok" }));
    vi.stubGlobal("fetch", fetch);
    await expect(checkHealth("live", signal, "")).resolves.toEqual({ state: "healthy" });
    expect(fetch).toHaveBeenCalledWith("/api/v1/health/live", { signal, cache: "no-store" });
  });

  it("recognizes an unavailable database using the configured origin", async () => {
    const fetch = vi.fn().mockResolvedValue(new Response(null, { status: 503 }));
    vi.stubGlobal("fetch", fetch);
    await expect(checkHealth("ready", signal, "https://api.example.com/")).resolves.toMatchObject({
      state: "unavailable",
    });
    expect(fetch).toHaveBeenCalledWith("https://api.example.com/api/v1/health/ready", expect.any(Object));
  });

  it("handles malformed responses and connection failures", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(new Response("<html>")).mockRejectedValueOnce(new TypeError()));
    await expect(checkHealth("live", signal, "")).resolves.toEqual({
      state: "error",
      detail: "The health check returned an unexpected response.",
    });
    await expect(checkHealth("live", signal, "")).resolves.toEqual({
      state: "error",
      detail: "Could not connect to the API.",
    });
  });
});
