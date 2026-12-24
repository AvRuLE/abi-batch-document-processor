import { afterEach, describe, expect, it, vi } from "vitest";
import { buildClaimFilters, emptyFilters } from "./filters";

afterEach(() => vi.unstubAllEnvs());

describe("claim history filters", () => {
  it("omits blank filters and sends nonblank identifiers unchanged", () => {
    // Given blank and padded identifier filters
    const blank = { ...emptyFilters, externalId: " \u00a0 " };
    const padded = {
      ...emptyFilters,
      provider: "AXA",
      externalId: " \ufeff007-Ab ",
      policyNumber: " 000-P/2 ",
    } as const;

    // When both inputs are converted to query parameters
    const blankFilters = buildClaimFilters(blank);
    const paddedFilters = buildClaimFilters(padded);

    // Then blank values are omitted and identifiers retain their original spacing
    expect(blankFilters).toEqual({});
    expect(paddedFilters).toEqual({
      provider_code: "AXA",
      external_claim_id: " \ufeff007-Ab ",
      policy_number: " 000-P/2 ",
    });
  });

  it("converts a local day with a daylight saving transition to its full UTC range", () => {
    // Given a local day that skips midnight
    vi.stubEnv("TZ", "America/Sao_Paulo");
    const dates = {
      ...emptyFilters,
      fromDate: "2018-11-04",
      toDate: "2018-11-04",
    };

    // When the date range is converted to UTC
    const filters = buildClaimFilters(dates);

    // Then the bounds cover the whole local day
    expect(filters).toEqual({
      submitted_from: "2018-11-04T03:00:00.000Z",
      submitted_to: "2018-11-05T02:00:00.000Z",
    });
  });

  it.each([
    [{ fromDate: "0099-12-31" }, { submitted_from: "0099-12-31T00:00:00.000Z" }],
    [{ toDate: "2024-02-29" }, { submitted_to: "2024-03-01T00:00:00.000Z" }],
    [{ toDate: "9999-12-31" }, {}],
  ] as const)("builds UTC bounds for %j", (dates, expected) => {
    // Given the supplied date range in a UTC browser
    vi.stubEnv("TZ", "UTC");

    // When the date filters are built
    const filters = buildClaimFilters({ ...emptyFilters, ...dates });

    // Then they match the expected bounds
    expect(filters).toEqual(expected);
  });

  it("rejects a reversed date range before requesting claims", () => {
    // Given an end date earlier than the start date
    const dates = {
      ...emptyFilters,
      fromDate: "2024-03-01",
      toDate: "2024-02-29",
    };

    // When the date filters are built
    const build = () => buildClaimFilters(dates);

    // Then the caller receives a date-ordering error
    expect(build).toThrow("The end date must be on or after the start date.");
  });
});
