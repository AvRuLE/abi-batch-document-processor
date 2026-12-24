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
  it.each([
    { status: 201, replayed: false },
    { status: 200, replayed: true },
  ])("posts unchanged JSON and decodes the HTTP $status receipt", async ({ status, replayed }) => {
    // Given raw JSON and a successful API response
    const expected = { ...receipt, replayed };
    const fetch = vi.fn().mockResolvedValue(Response.json({ ...expected, future_field: true }, { status }));
    vi.stubGlobal("fetch", fetch);
    const raw = ' { "claims": [{ "claimed_amount_minor_units": 100.0, "extra": null }] }\n';

    // When the caller submits the JSON with an idempotency key
    const result = await api.submitBatch(raw, key);

    // Then the receipt is decoded and the original JSON and key are sent
    expect(result).toEqual(expected);
    expect(fetch).toHaveBeenCalledExactlyOnceWith("/api/v1/batches", {
      method: "POST",
      cache: "no-store",
      body: raw,
      headers: { "Content-Type": "application/json", "Idempotency-Key": key },
      signal: expect.any(AbortSignal),
    });
  });

  it("exposes structured duplicate errors with their request ID", async () => {
    // Given a structured duplicate response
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

    // When the caller submits the batch
    const error = await api.submitBatch("{}", key).catch((failure: unknown) => failure);

    // Then the error exposes its status, request ID, and claim issue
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
  ])("reports a protocol error for an unexpected batch response without retrying", async (makeResponse) => {
    // Given an unexpected API response
    const fetch = vi.fn().mockResolvedValue(makeResponse());
    vi.stubGlobal("fetch", fetch);

    // When the caller submits the batch
    const submission = api.submitBatch("{}", key);

    // Then the submission fails once with a protocol error
    await expect(submission).rejects.toBeInstanceOf(ApiProtocolError);
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("preserves transport errors so the caller can retry with the same key", async () => {
    // Given the first request loses its connection and the retry returns a replay
    const error = new TypeError("Connection lost");
    const fetch = vi.fn()
      .mockRejectedValueOnce(error)
      .mockResolvedValueOnce(Response.json({ ...receipt, replayed: true }));
    vi.stubGlobal("fetch", fetch);

    // When the caller submits the batch
    const submission = api.submitBatch("{}", key);

    // Then the original transport error reaches the caller
    await expect(submission).rejects.toBe(error);

    // When the caller retries with the same key
    const retry = api.submitBatch("{}", key);

    // Then both requests use the same body and key and the retry returns a replay
    await expect(retry).resolves.toMatchObject({ replayed: true });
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

  it("posts a batch at the UTF-8 byte limit and rejects an oversized batch locally", async () => {
    // Given a multibyte string exactly at the byte limit
    const fetch = vi.fn().mockResolvedValue(Response.json(receipt, { status: 201 }));
    vi.stubGlobal("fetch", fetch);
    const exact = "😀".repeat(limits.maxBodyBytes / 4);
    expect(encodedBodySize(exact)).toBe(limits.maxBodyBytes);

    // When the body exceeds the limit by one byte
    const oversizedSubmission = api.submitBatch(exact + "x", key);

    // Then no request is sent
    await expect(oversizedSubmission).rejects.toBeInstanceOf(BatchBodyTooLargeError);
    expect(fetch).not.toHaveBeenCalled();

    // When the body is exactly at the limit
    const exactSubmission = api.submitBatch(exact, key);

    // Then the request succeeds
    await expect(exactSubmission).resolves.toEqual(receipt);
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});

describe("claim reads", () => {
  it("sends all claim filters as query parameters with the caller’s abort signal", async () => {
    // Given all search filters, a custom API origin, and an abort signal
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

    // When the caller searches for claims
    await client.fetchClaims(filters, signal);

    // Then the request encodes every filter and forwards the abort signal
    const [url, options] = fetch.mock.calls[0];
    expect(url.split("?")[0]).toBe("https://api.example.test/api/v1/claims");
    expect(Object.fromEntries(new URL(url).searchParams)).toEqual({ ...filters, limit: "100" });
    expect(options).toEqual({ signal, cache: "no-store" });
  });

  it("decodes claim metadata and pagination from a response with extra fields", async () => {
    // Given a paginated response with extra fields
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

    // When the caller fetches claims
    const result = await api.fetchClaims();

    // Then the result contains the known claim and pagination fields
    expect(result).toEqual({ items: [claim], has_more: true, next_cursor: "another-page" });
    expect(fetch).toHaveBeenCalledExactlyOnceWith("/api/v1/claims", {
      signal: expect.any(AbortSignal),
      cache: "no-store",
    });
  });

  it("fetches the document by claim ID and preserves its formatting", async () => {
    // Given a stored document with whitespace and an extra response field
    const fetch = vi.fn().mockResolvedValue(Response.json({ claim_id: claimId, document_text: text, extra: true }));
    vi.stubGlobal("fetch", fetch);
    const signal = new AbortController().signal;

    // When the caller fetches the document
    const result = await api.fetchClaimDocument(claimId, signal);

    // Then the request targets the claim and returns the original text
    expect(result).toEqual({ claim_id: claimId, document_text: text });
    expect(fetch).toHaveBeenCalledExactlyOnceWith(`/api/v1/claims/${claimId}/document`, { signal, cache: "no-store" });
  });
});
