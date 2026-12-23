import { afterEach, describe, expect, it, vi } from "vitest";
import { buildClaimFilters, emptyFilters } from "./filters";

afterEach(() => vi.unstubAllEnvs());

describe("claim history filters", () => {
  it("omits blank values and preserves exact identifiers for API normalization", () => {
    expect(buildClaimFilters({ ...emptyFilters, externalId: " \u00a0 " })).toEqual({});
    expect(buildClaimFilters({
      ...emptyFilters,
      provider: "AXA",
      externalId: " \ufeff007-Ab ",
      policyNumber: " 000-P/2 ",
    })).toEqual({
      provider_code: "AXA",
      external_claim_id: " \ufeff007-Ab ",
      policy_number: " 000-P/2 ",
    });
  });

  it("includes the full last local day even when daylight saving skips midnight", () => {
    vi.stubEnv("TZ", "America/Sao_Paulo");
    expect(buildClaimFilters({
      ...emptyFilters,
      fromDate: "2018-11-04",
      toDate: "2018-11-04",
    })).toEqual({
      submitted_from: "2018-11-04T03:00:00.000Z",
      submitted_to: "2018-11-05T02:00:00.000Z",
    });
  });

  it("supports either date bound and leaves an out-of-range upper bound open", () => {
    vi.stubEnv("TZ", "UTC");
    expect(buildClaimFilters({ ...emptyFilters, fromDate: "0099-12-31" }))
      .toEqual({ submitted_from: "0099-12-31T00:00:00.000Z" });
    expect(buildClaimFilters({ ...emptyFilters, toDate: "2024-02-29" }))
      .toEqual({ submitted_to: "2024-03-01T00:00:00.000Z" });
    expect(buildClaimFilters({ ...emptyFilters, toDate: "9999-12-31" })).toEqual({});
  });

  it("rejects a reversed date range before requesting claims", () => {
    expect(() => buildClaimFilters({
      ...emptyFilters,
      fromDate: "2024-03-01",
      toDate: "2024-02-29",
    })).toThrow("The end date must be on or after the start date.");
  });
});
