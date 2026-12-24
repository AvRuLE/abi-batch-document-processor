import { describe, expect, it } from "vitest";
import { batchSubmissionSchema, claimInputSchema, limits, type ClaimInput } from "./contracts";

const claim = {
  provider_code: "ALLIANZ",
  external_claim_id: "000-A",
  policy_number: "001-B",
  claimant_name: "Júlia",
  claim_type: "MOTOR",
  currency: "EUR",
  claimed_amount_minor_units: 100,
  received_at: "2026-01-02T03:04:05Z",
  document_text: "  Front bumper\nrear panel  ",
} satisfies ClaimInput;

describe("batch submission schema", () => {
  it("normalizes the provider and identifiers while preserving document formatting", () => {
    // Given a claim with padded fields and formatted document text
    const input = {
      ...claim,
      provider_code: " allianz ",
      external_claim_id: " 000-A ",
      claimant_name: " Júlia ",
    };

    // When the claim is parsed
    const parsed = claimInputSchema.parse(input);

    // Then only the provider and padded fields are normalized
    expect(parsed).toEqual(claim);
  });

  it("trims Python whitespace and preserves a byte order mark in an identifier", () => {
    // Given identifiers padded with Unicode whitespace and control characters
    const padding = "\u00a0\u2003".repeat(limits.maxDocumentCodePoints / 2);

    // When the claim is parsed
    const parsed = claimInputSchema.parse({
      ...claim,
      provider_code: `${padding}\u001callianz\u001f${padding}`,
      external_claim_id: `${padding}000-A${padding}`,
      policy_number: `${padding}\ufeff001-B${padding}`,
    });

    // Then the whitespace is trimmed and the byte order mark remains
    expect(parsed).toEqual({ ...claim, policy_number: "\ufeff001-B" });
  });

  it("preserves a document at the limit with a long internal whitespace run", () => {
    // Given document text at the Unicode code point limit
    const document_text = `😀${" ".repeat(limits.maxDocumentCodePoints - 2)}😀`;

    // When the claim is parsed
    const parsed = claimInputSchema.parse({ ...claim, document_text });

    // Then internal whitespace is preserved
    expect(parsed.document_text).toBe(document_text);
  });

  it("rejects blank documents with Python whitespace and accepts a byte order mark as content", () => {
    // Given a whitespace-only document and a document containing a byte order mark
    const blank = "\u001c\u0085\u2003\n".repeat(limits.maxDocumentCodePoints / 4);

    // When the documents are parsed
    const whitespace = claimInputSchema.safeParse({ ...claim, document_text: blank });
    const byteOrderMark = claimInputSchema.parse({ ...claim, document_text: "\ufeff" });

    // Then whitespace alone is invalid and a byte order mark counts as content
    expect(whitespace.success).toBe(false);
    expect(byteOrderMark.document_text).toBe("\ufeff");
  });

  it.each([
    { level: "batch", input: { claims: [claim], status: "in_progress" } },
    { level: "claim", input: { claims: [{ ...claim, status: "in_progress" }] } },
  ])("rejects server-managed status at the $level level", ({ input }) => {
    // Given the supplied batch or claim includes a status
    // When the submission is parsed
    const result = batchSubmissionSchema.safeParse(input);

    // Then the submission is rejected
    expect(result.success).toBe(false);
  });

  it.each([
    { length: limits.maxDocumentCodePoints, valid: true },
    { length: limits.maxDocumentCodePoints + 1, valid: false },
  ])("checks the document length limit at $length Unicode code points", ({ length, valid }) => {
    // Given a document with the specified Unicode length
    const input = { ...claim, document_text: "😀".repeat(length) };

    // When the claim is parsed
    const result = claimInputSchema.safeParse(input);

    // Then documents at the limit are valid
    expect(result.success).toBe(valid);
  });

  it.each([
    { count: 0, valid: false },
    { count: 1, valid: true },
    { count: limits.maxClaims, valid: true },
    { count: limits.maxClaims + 1, valid: false },
  ])("checks the batch size limit with $count claims", ({ count, valid }) => {
    // Given a batch with the specified number of claims
    const claims = Array(count).fill(claim);

    // When the batch is parsed
    const result = batchSubmissionSchema.safeParse({ claims });

    // Then only batch sizes within the supported range are valid
    expect(result.success).toBe(valid);
  });

  it("rejects an oversized claims array before reading any element", () => {
    // Given an oversized array that throws if its first item is read
    const claims = Array(100_000).fill(null);
    Object.defineProperty(claims, 0, {
      get() {
        throw new Error("An oversized batch must be rejected before item validation.");
      },
    });

    // When the batch is parsed
    const result = batchSubmissionSchema.safeParse({ claims });

    // Then parsing returns a size error without reading any item
    expect(result.error?.issues).toEqual([
      expect.objectContaining({ code: "too_big", maximum: limits.maxClaims, path: ["claims"] }),
    ]);
  });

  it("reports the invalid claim index and rejects objects used in place of arrays", () => {
    // Given an array with a blank document on the second claim and an array-like object
    const claims = [claim, { ...claim, document_text: "" }];
    const arrayLike = { length: 1, 0: claim };

    // When both inputs are parsed
    const result = batchSubmissionSchema.safeParse({ claims });
    const nonArray = batchSubmissionSchema.safeParse({ claims: arrayLike });

    // Then the array reports the field path and the array-like object is rejected
    expect(result.error?.issues).toEqual([
      expect.objectContaining({ path: ["claims", 1, "document_text"] }),
    ]);
    expect(nonArray.success).toBe(false);
  });

  it.each([0, -1, 1.5, "100", true, Number.MAX_SAFE_INTEGER + 1])(
    "rejects an invalid claimed amount %j",
    (claimed_amount_minor_units) => {
      // Given the supplied invalid amount
      // When the claim is parsed
      const result = claimInputSchema.safeParse({ ...claim, claimed_amount_minor_units });

      // Then the claim is rejected
      expect(result.success).toBe(false);
    },
  );

  it.each([
    "2026-01-02T03:04:05",
    "2026-01-02T03:04:05+01:00",
    "2026-01-02T03:04Z",
    "2026-01-02T03:04:05.1234567Z",
    "2026-02-29T03:04:05Z",
  ])("rejects an invalid timestamp %s", (received_at) => {
    // Given the supplied invalid timestamp
    // When the claim is parsed
    const result = claimInputSchema.safeParse({ ...claim, received_at });

    // Then the claim is rejected
    expect(result.success).toBe(false);
  });

  it("accepts explicit UTC offsets and the maximum safe amount", () => {
    // Given a claim at the numeric limit with an explicit UTC offset
    const input = {
      ...claim,
      received_at: "2026-01-02T03:04:05.1234560+00:00",
      claimed_amount_minor_units: Number.MAX_SAFE_INTEGER,
    };

    // When the claim is parsed
    const result = claimInputSchema.safeParse(input);

    // Then the claim is valid
    expect(result.success).toBe(true);
  });
});
