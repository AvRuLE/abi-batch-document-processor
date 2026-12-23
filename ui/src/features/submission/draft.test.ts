import { describe, expect, it } from "vitest";
import { ApiError, ApiProtocolError, type BatchReceipt } from "../../api";
import {
  emptyManualRow,
  prepareBatch,
  submissionReducer,
  type PreparedBatch,
  type SubmissionState,
} from "./draft";

const claim = {
  provider_code: " AXA ",
  external_claim_id: "00017",
  policy_number: "P-00017",
  claimant_name: "Mika Chen",
  claim_type: "MOTOR",
  currency: "GBP",
  claimed_amount_minor_units: 100,
  received_at: "2025-12-01T10:00:00Z",
  document_text: " First line\nSecond line ",
};

function prepare(json = JSON.stringify({ claims: [claim] })): PreparedBatch {
  const result = prepareBatch("json", [], json);
  if (!("batch" in result)) throw new Error(result.feedback.message);
  return result.batch;
}

const key = "123e4567-e89b-42d3-a456-426614174000";
const updatedKey = "123e4567-e89b-42d3-a456-426614174001";

function start(batch = prepare()): SubmissionState {
  return submissionReducer({ phase: "preview", batch }, { type: "start", key });
}

describe("batch preparation", () => {
  it("uses the parsed preview while retaining the original JSON, including number spelling", () => {
    const raw = JSON.stringify({ claims: [claim] }, null, 2).replace(": 100,", ": 100.0,") + "\n";
    const { body, data } = prepare(raw);
    expect(body).toBe(raw);
    expect(data.claims[0]).toMatchObject({ provider_code: "AXA", external_claim_id: "00017" });
  });

  it("reports strict JSON field issues at the original positions", () => {
    const result = prepareBatch("json", [], JSON.stringify({
      claims: [claim, { ...claim, document_text: "", status: "in_progress" }],
    }));
    expect(result).toMatchObject({
      feedback: {
        errors: expect.arrayContaining([
          expect.objectContaining({ claim_index: 1, field: "document_text" }),
          expect.objectContaining({ claim_index: 1, code: "unrecognized_keys" }),
        ]),
      },
    });
  });

  it("rejects malformed or oversized raw input before preview", () => {
    expect(prepareBatch("json", [], "{ invalid")).toEqual({
      feedback: { message: "Enter valid JSON to preview the batch.", errors: [] },
    });
    const large = "é".repeat(5 * 1024 * 1024 + 1);
    expect(prepareBatch("json", [], large)).toMatchObject({
      feedback: { message: expect.stringContaining("10 MiB") },
    });
  });

  it("converts manual local receipt time to UTC and accepts only integer entry", () => {
    const row = emptyManualRow("1");
    row.claim = { ...claim, received_at: "2025-12-01T10:00:00", claimed_amount_minor_units: "0100" };
    const result = prepareBatch("manual", [row], "");
    expect(result).toMatchObject({
      batch: {
        data: {
          claims: [{
            ...claim,
            provider_code: "AXA",
            received_at: new Date(row.claim.received_at).toISOString(),
          }],
        },
      },
    });

    row.claim.claimed_amount_minor_units = "100.0";
    expect(prepareBatch("manual", [row], "")).toMatchObject({
      feedback: { errors: [expect.objectContaining({ field: "claimed_amount_minor_units" })] },
    });
  });
});

describe("submission transitions", () => {
  it.each([
    new TypeError("fetch failed"),
    new ApiError(503, "DATABASE_UNAVAILABLE", "Unavailable", [], null),
    new ApiProtocolError(201, "unexpected-receipt"),
  ])("holds the original attempt across an uncertain outcome (%s)", (error) => {
    const submitting = start();
    const uncertain = submissionReducer(submitting, { type: "failure", error });
    expect(uncertain.phase).toBe("uncertain");
    expect(submissionReducer(uncertain, { type: "edit" })).toBe(uncertain);
    expect(submissionReducer(uncertain, { type: "start", key: updatedKey })).toEqual(submitting);
  });

  it("requires confirmation to discard an uncertain attempt", () => {
    const uncertain = submissionReducer(start(), { type: "failure", error: new TypeError("fetch failed") });
    const confirming = submissionReducer(uncertain, { type: "confirmDiscard", show: true });
    expect(submissionReducer(confirming, { type: "start", key: updatedKey })).toBe(confirming);
    expect(submissionReducer(confirming, { type: "edit" })).toEqual({ phase: "editing" });
  });

  it("preserves duplicate feedback and allows a corrected draft with a fresh key", () => {
    const errors = [{ code: "CLAIM_ALREADY_EXISTS", message: "A claim with this key already exists.", claim_index: 0, field: "external_claim_id" }];
    const duplicate = new ApiError(409, "DUPLICATE_CLAIMS", "Duplicate claims", errors, "req-1");
    const rejected = submissionReducer(start(), { type: "failure", error: duplicate });
    expect(rejected).toMatchObject({ phase: "preview", feedback: { errors, requestId: "req-1" } });
    expect(submissionReducer(rejected, { type: "start", key: updatedKey })).toBe(rejected);

    const draft = submissionReducer(rejected, { type: "edit", preserveFeedback: true });
    expect(draft).toMatchObject({ phase: "editing", feedback: { errors } });
    const result = prepareBatch("json", [], JSON.stringify({ claims: [{ ...claim, external_claim_id: "00018" }] }));
    const preview = submissionReducer(draft, { type: "prepare", result });
    expect(submissionReducer(preview, { type: "start", key: updatedKey })).toMatchObject({
      phase: "submitting",
      attempt: { key: updatedKey, data: { claims: [{ external_claim_id: "00018" }] } },
    });
  });

  it("ignores double submit and unlocks after a valid replay receipt", () => {
    const pending = start();
    expect(submissionReducer(pending, { type: "start", key: updatedKey })).toBe(pending);
    const receipt: BatchReceipt = { batch_id: key, claim_count: 1, submitted_at: claim.received_at, replayed: true };
    const success = submissionReducer(pending, { type: "success", receipt });
    expect(success).toEqual({ phase: "success", receipt });
    expect(submissionReducer(success, { type: "edit" })).toMatchObject({ phase: "editing" });
  });
});
