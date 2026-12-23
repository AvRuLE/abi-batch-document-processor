import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, ApiProtocolError, BatchBodyTooLargeError, createApiClient, encodedBodySize } from "./client";
import { limits } from "./contracts";

const batchId = "37ef2b78-8fd1-4217-9fc9-a4df6eb062d0";
const claimId = "568358df-03a5-4dbf-8281-065dc42b9bed";
const key = "6a400630-0c61-40e9-a8f4-d71cd60a3502";
const time = "2026-01-02T03:04:05Z";
const text = "  Notes\nrest of the document  ";
const receipt = { batch_id: batchId, claim_count: 1, submitted_at: time, replayed: false };
const api = createApiClient("");

afterEach(() => vi.unstubAllGlobals());

describe("submitBatch", () => {
  it("sends raw JSON unchanged and accepts additional receipt fields", async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json({ ...receipt, future_field: true }, { status: 201 }));
    vi.stubGlobal("fetch", fetch);
    const raw = ' { "claims": [{ "claimed_amount_minor_units": 100.0, "extra": null }] }\n';
    await expect(api.submitBatch(raw, key)).resolves.toEqual(receipt);
    expect(fetch).toHaveBeenCalledExactlyOnceWith("/api/v1/batches", {
      method: "POST",
      cache: "no-store",
      body: raw,
      headers: { "Content-Type": "application/json", "Idempotency-Key": key },
      signal: expect.any(AbortSignal),
    });
  });

  it("accepts an HTTP 200 replay receipt", async () => {
    const replay = { ...receipt, replayed: true };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json(replay)));
    await expect(api.submitBatch("{}", key)).resolves.toEqual(replay);
  });

  it("preserves structured failures and the request ID", async () => {
    const issue = {
      code: "CLAIM_ALREADY_EXISTS",
      message: "This claim already exists.",
      claim_index: 0,
      field: "external_claim_id",
    };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({
      code: "DUPLICATE_CLAIMS",
      message: "Claims already exist.",
      errors: [{ ...issue, future_detail: "Additional context" }],
    }, { status: 409, headers: { "X-Request-ID": "req-4" } })));

    const error = await api.submitBatch("{}", key).catch((failure: unknown) => failure);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({
      status: 409,
      requestId: "req-4",
      code: "DUPLICATE_CLAIMS",
      message: "Claims already exist.",
    });
    expect((error as ApiError).errors).toEqual([issue]);
  });

  it.each([
    () => Response.json({ ...receipt, claim_count: "1" }, { status: 201 }),
    () => Response.json(receipt, { status: 200 }),
    () => new Response("<html>Unavailable</html>", { status: 503 }),
  ])("reports unexpected responses without retrying", async (makeResponse) => {
    const fetch = vi.fn().mockResolvedValue(makeResponse());
    vi.stubGlobal("fetch", fetch);
    await expect(api.submitBatch("{}", key)).rejects.toBeInstanceOf(ApiProtocolError);
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("preserves transport errors so the caller can retry with the same key", async () => {
    const error = new TypeError("Connection lost");
    const fetch = vi.fn()
      .mockRejectedValueOnce(error)
      .mockResolvedValueOnce(Response.json({ ...receipt, replayed: true }));
    vi.stubGlobal("fetch", fetch);
    await expect(api.submitBatch("{}", key)).rejects.toBe(error);
    await expect(api.submitBatch("{}", key)).resolves.toMatchObject({ replayed: true });
    expect(fetch).toHaveBeenCalledTimes(2);
    for (const [url, options] of fetch.mock.calls) {
      expect(url).toBe("/api/v1/batches");
      expect(options).toMatchObject({
        body: "{}",
        headers: { "Idempotency-Key": key },
        signal: expect.any(AbortSignal),
      });
    }
  });

  it("enforces the inclusive body limit in UTF-8 bytes before posting", async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json(receipt, { status: 201 }));
    vi.stubGlobal("fetch", fetch);
    const exact = "😀".repeat(limits.maxBodyBytes / 4);
    expect(encodedBodySize(exact)).toBe(limits.maxBodyBytes);
    await expect(api.submitBatch(exact + "x", key)).rejects.toBeInstanceOf(BatchBodyTooLargeError);
    expect(fetch).not.toHaveBeenCalled();
    await expect(api.submitBatch(exact, key)).resolves.toEqual(receipt);
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});

describe("claim reads", () => {
  it("encodes each search filter and forwards the abort signal", async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json({ items: [], has_more: false, next_cursor: null }));
    vi.stubGlobal("fetch", fetch);
    const client = createApiClient(" https://api.example.test/// ");
    const signal = new AbortController().signal;
    const filters = {
      batch_id: batchId,
      provider_code: "AVIVA",
      external_claim_id: "000+A/&é",
      policy_number: "P 000",
      submitted_from: "2026-01-02T00:00:00+00:00",
      submitted_to: time,
      cursor: "abc/+=?",
      limit: 100,
    };
    await client.fetchClaims(filters, signal);
    const [url, options] = fetch.mock.calls[0];
    expect(url.split("?")[0]).toBe("https://api.example.test/api/v1/claims");
    expect(Object.fromEntries(new URL(url).searchParams)).toEqual({ ...filters, limit: "100" });
    expect(options).toEqual({ signal, cache: "no-store" });
  });

  it("decodes required claim fields from a response with additive fields", async () => {
    const claim = {
      id: claimId,
      batch_id: batchId,
      submitted_at: time,
      created_at: time,
      status: "in_progress",
      provider_code: "ALLIANZ",
      external_claim_id: "000-A",
      policy_number: "001-B",
      claimant_name: "Júlia",
      claim_type: "MOTOR",
      currency: "EUR",
      claimed_amount_minor_units: 100,
      received_at: time,
    };
    const fetch = vi.fn().mockResolvedValue(Response.json({
      items: [{ ...claim, future_field: "ignore" }],
      has_more: true,
      next_cursor: "another-page",
      future_field: "ignore",
    }));
    vi.stubGlobal("fetch", fetch);
    await expect(api.fetchClaims()).resolves.toEqual({ items: [claim], has_more: true, next_cursor: "another-page" });
    expect(fetch).toHaveBeenCalledExactlyOnceWith("/api/v1/claims", {
      signal: expect.any(AbortSignal),
      cache: "no-store",
    });
  });

  it("loads the requested document separately and preserves its formatting", async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json({ claim_id: claimId, document_text: text, extra: true }));
    vi.stubGlobal("fetch", fetch);
    const signal = new AbortController().signal;
    await expect(api.fetchClaimDocument(claimId, signal)).resolves.toEqual({ claim_id: claimId, document_text: text });
    expect(fetch).toHaveBeenCalledExactlyOnceWith(`/api/v1/claims/${claimId}/document`, { signal, cache: "no-store" });
  });
});
