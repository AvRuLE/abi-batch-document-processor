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
  it("normalizes the preview while preserving the original JSON body", () => {
    // Given JSON with custom formatting and a decimal amount token
    const raw = JSON.stringify({ claims: [claim] }, null, 2).replace(": 100,", ": 100.0,") + "\n";

    // When the batch is prepared
    const { body, data } = prepare(raw);

    // Then the preview is normalized and the submission body is unchanged
    expect(body).toBe(raw);
    expect(data.claims[0]).toMatchObject({ provider_code: "AXA", external_claim_id: "00017" });
  });

  it("reports invalid JSON fields at their original claim index", () => {
    // Given a second claim with a blank document and a server-managed field
    const body = JSON.stringify({ claims: [claim, { ...claim, document_text: "", status: "in_progress" }] });

    // When the batch is prepared
    const result = prepareBatch("json", [], body);

    // Then both errors identify the second claim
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
    // Given malformed JSON and a multibyte body above the byte limit
    const large = "é".repeat(5 * 1024 * 1024 + 1);

    // When each batch is prepared
    const malformed = prepareBatch("json", [], "{ invalid");
    const oversized = prepareBatch("json", [], large);

    // Then validation returns distinct errors before preview
    expect(malformed).toEqual({
      feedback: { message: "Enter valid JSON to preview the batch.", errors: [] },
    });
    expect(oversized).toMatchObject({
      feedback: { message: expect.stringContaining("10 MiB") },
    });
  });

  it("converts manual receipt times to UTC and rejects decimal amounts", () => {
    // Given a manually entered claim with a local timestamp and a padded integer
    const row = emptyManualRow("1");
    row.claim = { ...claim, received_at: "2025-12-01T10:00:00", claimed_amount_minor_units: "0100" };

    // When the row is prepared
    const result = prepareBatch("manual", [row], "");

    // Then the preview contains the UTC timestamp and normalized amount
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

    // When the amount uses a decimal token
    row.claim.claimed_amount_minor_units = "100.0";
    const invalid = prepareBatch("manual", [row], "");

    // Then validation identifies the amount field
    expect(invalid).toMatchObject({
      feedback: { errors: [expect.objectContaining({ field: "claimed_amount_minor_units" })] },
    });
  });
});

describe("submission transitions", () => {
  it.each([
    new TypeError("fetch failed"),
    new ApiError(503, "DATABASE_UNAVAILABLE", "Unavailable", [], null),
    new ApiProtocolError(201, "unexpected-receipt"),
  ])("retries an uncertain submission with the original attempt (%s)", (error) => {
    // Given an in-flight batch submission
    const submitting = start();

    // When the failure leaves the outcome uncertain
    const uncertain = submissionReducer(submitting, { type: "failure", error });

    // Then editing stays locked and retry keeps the original attempt
    expect(uncertain.phase).toBe("uncertain");
    expect(submissionReducer(uncertain, { type: "edit" })).toBe(uncertain);
    expect(submissionReducer(uncertain, { type: "start", key: updatedKey })).toEqual(submitting);
  });

  it("requires confirmation to discard an uncertain attempt", () => {
    // Given an uncertain submission
    const uncertain = submissionReducer(start(), { type: "failure", error: new TypeError("fetch failed") });

    // When the reviewer opens discard confirmation
    const confirming = submissionReducer(uncertain, { type: "confirmDiscard", show: true });

    // Then retry stays locked and confirming discard returns to editing
    expect(submissionReducer(confirming, { type: "start", key: updatedKey })).toBe(confirming);
    expect(submissionReducer(confirming, { type: "edit" })).toEqual({ phase: "editing" });
  });

  it("preserves duplicate feedback and allows a corrected draft with a fresh key", () => {
    // Given a duplicate error for the first claim
    const errors = [{ code: "CLAIM_ALREADY_EXISTS", message: "A claim with this key already exists.", claim_index: 0, field: "external_claim_id" }];
    const duplicate = new ApiError(409, "DUPLICATE_CLAIMS", "Duplicate claims", errors, "req-1");

    // When the submission fails with that error
    const rejected = submissionReducer(start(), { type: "failure", error: duplicate });

    // Then the preview shows the feedback and blocks resubmission
    expect(rejected).toMatchObject({ phase: "preview", feedback: { errors, requestId: "req-1" } });
    expect(submissionReducer(rejected, { type: "start", key: updatedKey })).toBe(rejected);

    // When the reviewer returns to editing
    const draft = submissionReducer(rejected, { type: "edit", preserveFeedback: true });

    // Then the editor still shows the duplicate feedback
    expect(draft).toMatchObject({ phase: "editing", feedback: { errors } });

    // When the reviewer corrects the claim and prepares a fresh batch
    const result = prepareBatch("json", [], JSON.stringify({ claims: [{ ...claim, external_claim_id: "00018" }] }));
    const preview = submissionReducer(draft, { type: "prepare", result });

    // Then the corrected draft can be submitted with a fresh key
    expect(submissionReducer(preview, { type: "start", key: updatedKey })).toMatchObject({
      phase: "submitting",
      attempt: { key: updatedKey, data: { claims: [{ external_claim_id: "00018" }] } },
    });
  });

  it("ignores a second submit while pending and unlocks on replay success", () => {
    // Given a pending submission
    const pending = start();

    // When a second submission starts
    const duplicate = submissionReducer(pending, { type: "start", key: updatedKey });

    // Then the original pending attempt stays in place
    expect(duplicate).toBe(pending);

    // When the API returns a valid replay receipt
    const receipt: BatchReceipt = { batch_id: key, claim_count: 1, submitted_at: claim.received_at, replayed: true };
    const success = submissionReducer(pending, { type: "success", receipt });

    // Then the submission succeeds and editing is available again
    expect(success).toEqual({ phase: "success", receipt });
    expect(submissionReducer(success, { type: "edit" })).toMatchObject({ phase: "editing" });
  });
});
