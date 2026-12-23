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
    const parsed = claimInputSchema.parse({
      ...claim,
      provider_code: " allianz ",
      external_claim_id: " 000-A ",
      claimant_name: " Júlia ",
    });
    expect(parsed).toEqual(claim);
  });

  it("normalizes long padding using Python's whitespace rules", () => {
    const padding = "\u00a0\u2003".repeat(limits.maxDocumentCodePoints / 2);
    const parsed = claimInputSchema.parse({
      ...claim,
      provider_code: `${padding}\u001callianz\u001f${padding}`,
      external_claim_id: `${padding}000-A${padding}`,
      policy_number: `${padding}\ufeff001-B${padding}`,
    });
    expect(parsed).toEqual({ ...claim, policy_number: "\ufeff001-B" });
  });

  it("preserves a document at the limit with a long internal whitespace run", () => {
    const document_text = `😀${" ".repeat(limits.maxDocumentCodePoints - 2)}😀`;
    expect(claimInputSchema.parse({ ...claim, document_text }).document_text).toBe(document_text);
  });

  it("rejects blank documents with Python whitespace and accepts a byte order mark as content", () => {
    const blank = "\u001c\u0085\u2003\n".repeat(limits.maxDocumentCodePoints / 4);
    expect(claimInputSchema.safeParse({ ...claim, document_text: blank }).success).toBe(false);
    expect(claimInputSchema.parse({ ...claim, document_text: "\ufeff" }).document_text).toBe("\ufeff");
  });

  it.each([
    { level: "batch", input: { claims: [claim], status: "in_progress" } },
    { level: "claim", input: { claims: [{ ...claim, status: "in_progress" }] } },
  ])("rejects server-managed status at the $level level", ({ input }) => {
    expect(batchSubmissionSchema.safeParse(input).success).toBe(false);
  });

  it.each([
    { length: limits.maxDocumentCodePoints, valid: true },
    { length: limits.maxDocumentCodePoints + 1, valid: false },
  ])("validates a document of $length Unicode code points", ({ length, valid }) => {
    const input = { ...claim, document_text: "😀".repeat(length) };
    expect(claimInputSchema.safeParse(input).success).toBe(valid);
  });

  it.each([
    { count: 0, valid: false },
    { count: 1, valid: true },
    { count: limits.maxClaims, valid: true },
    { count: limits.maxClaims + 1, valid: false },
  ])("validates a batch of $count claims", ({ count, valid }) => {
    const claims = Array(count).fill(claim);
    expect(batchSubmissionSchema.safeParse({ claims }).success).toBe(valid);
  });

  it("rejects an oversized claims array before reading any element", () => {
    const claims = Array(100_000).fill(null);
    Object.defineProperty(claims, 0, {
      get() {
        throw new Error("An oversized batch must be rejected before item validation.");
      },
    });

    const result = batchSubmissionSchema.safeParse({ claims });
    expect(result.error?.issues).toEqual([
      expect.objectContaining({ code: "too_big", maximum: limits.maxClaims, path: ["claims"] }),
    ]);
  });

  it("validates individual claims in an array of allowed length", () => {
    const result = batchSubmissionSchema.safeParse({ claims: [claim, { ...claim, document_text: "" }] });
    expect(result.error?.issues).toEqual([
      expect.objectContaining({ path: ["claims", 1, "document_text"] }),
    ]);
    expect(batchSubmissionSchema.safeParse({ claims: { length: 1, 0: claim } }).success).toBe(false);
  });

  it.each([0, -1, 1.5, "100", true, Number.MAX_SAFE_INTEGER + 1])(
    "rejects an invalid claimed amount %j",
    (claimed_amount_minor_units) => {
      expect(claimInputSchema.safeParse({ ...claim, claimed_amount_minor_units }).success).toBe(false);
    },
  );

  it.each([
    "2026-01-02T03:04:05",
    "2026-01-02T03:04:05+01:00",
    "2026-01-02T03:04Z",
    "2026-01-02T03:04:05.1234567Z",
    "2026-02-29T03:04:05Z",
  ])("rejects an invalid timestamp %s", (received_at) => {
    expect(claimInputSchema.safeParse({ ...claim, received_at }).success).toBe(false);
  });

  it("accepts explicit UTC offsets and the maximum safe amount", () => {
    expect(claimInputSchema.safeParse({
      ...claim,
      received_at: "2026-01-02T03:04:05.1234560+00:00",
      claimed_amount_minor_units: Number.MAX_SAFE_INTEGER,
    }).success).toBe(true);
  });
});
