import { z } from "zod";

export const providerCodes = ["ALLIANZ", "AXA", "ZURICH", "AIG", "AVIVA", "GENERALI"] as const;
export const claimTypes = ["MOTOR", "HEALTH", "LIFE", "PROPERTY", "TRAVEL", "LIABILITY", "OTHER"] as const;
export const currencyCodes = ["EUR", "USD", "GBP", "INR", "JPY", "KWD"] as const;

export const limits = {
  maxClaims: 100,
  maxDocumentCodePoints: 50_000,
  maxBodyBytes: 10 * 1024 * 1024,
  maxIdentifierCodePoints: 128,
  maxClaimantNameCodePoints: 255,
  maxAmountMinorUnits: Number.MAX_SAFE_INTEGER,
  defaultPageSize: 20,
  maxPageSize: 100,
} as const;

export const currencyMinorUnits = {
  EUR: 2,
  USD: 2,
  GBP: 2,
  INR: 2,
  JPY: 0,
  KWD: 3,
} as const satisfies Record<(typeof currencyCodes)[number], number>;

const providerCode = z.enum(providerCodes);
const claimType = z.enum(claimTypes);
const currency = z.enum(currencyCodes);
const amount = z.int().positive().max(limits.maxAmountMinorUnits);
const utcTimestamp = z.iso.datetime({ offset: true }).refine(
  (value) => /T\d{2}:\d{2}:\d{2}(?:\.\d{1,6}0*)?(?:Z|\+00:00)$/.test(value) && !value.startsWith("0000"),
  "Enter a UTC timestamp with seconds, using Z or +00:00.",
);

// Match Python's str.strip() whitespace set, including the ASCII separators.
const nonWhitespace = /[^\p{White_Space}\x1c-\x1f]/u;

function stripWhitespace(value: string) {
  const start = value.search(nonWhitespace);
  if (start === -1) return "";

  let end = value.length;
  while (end > start && !nonWhitespace.test(value[end - 1])) {
    end--;
  }
  return value.slice(start, end);
}

function hasAtMostCodePoints(value: string, maximum: number) {
  if (value.length <= maximum) return true;
  if (value.length > maximum * 2) return false;

  let count = 0;
  for (const _character of value) {
    if (++count > maximum) return false;
  }
  return true;
}

function identifier(maxCodePoints: number) {
  return z.string()
    .refine((value) => !/[\p{Cc}\p{Cs}]/u.test(value), "Control characters and malformed Unicode are unsupported.")
    .transform(stripWhitespace)
    .pipe(z.string().min(1, "Enter a value.").refine(
      (value) => hasAtMostCodePoints(value, maxCodePoints),
      `Enter at most ${maxCodePoints} characters.`,
    ));
}

const documentText = z.string()
  .refine((value) => nonWhitespace.test(value), "Enter document text.")
  .refine((value) => !/[\u0000\p{Cs}]/u.test(value), "NUL characters and malformed Unicode are unsupported.")
  .refine(
    (value) => hasAtMostCodePoints(value, limits.maxDocumentCodePoints),
    `Enter at most ${limits.maxDocumentCodePoints} characters.`,
  );

export const claimInputSchema = z.strictObject({
  provider_code: z.string().transform((value) => stripWhitespace(value).toUpperCase()).pipe(providerCode),
  external_claim_id: identifier(limits.maxIdentifierCodePoints),
  policy_number: identifier(limits.maxIdentifierCodePoints),
  claimant_name: identifier(limits.maxClaimantNameCodePoints),
  claim_type: claimType,
  currency,
  claimed_amount_minor_units: amount,
  received_at: utcTimestamp,
  document_text: documentText,
});

export const batchSubmissionSchema = z.strictObject({
  // Zod arrays parse every element before running length checks.
  claims: z.custom<z.input<typeof claimInputSchema>[]>(Array.isArray, "Enter an array of claims.")
    .check(z.minLength(1), z.maxLength(limits.maxClaims))
    .pipe(z.array(claimInputSchema)),
});

export const batchReceiptSchema = z.object({
  batch_id: z.guid(),
  claim_count: z.int().positive().max(limits.maxClaims),
  submitted_at: utcTimestamp,
  replayed: z.boolean(),
});

export const claimListItemSchema = z.object({
  id: z.guid(),
  batch_id: z.guid(),
  submitted_at: utcTimestamp,
  created_at: utcTimestamp,
  status: z.literal("in_progress"),
  provider_code: providerCode,
  external_claim_id: z.string(),
  policy_number: z.string(),
  claimant_name: z.string(),
  claim_type: claimType,
  currency,
  claimed_amount_minor_units: amount,
  received_at: utcTimestamp,
});

export const claimPageSchema = z.object({
  items: z.array(claimListItemSchema),
  next_cursor: z.string().min(1).nullable(),
  has_more: z.boolean(),
}).refine((page) => page.has_more === (page.next_cursor !== null));

export const claimDocumentSchema = z.object({
  claim_id: z.guid(),
  document_text: z.string(),
});

export const apiIssueSchema = z.object({
  code: z.string(),
  message: z.string(),
  claim_index: z.int().nonnegative().nullish().transform((value) => value ?? undefined),
  field: z.string().nullish().transform((value) => value ?? undefined),
});

export const apiErrorSchema = z.object({
  code: z.string(),
  message: z.string(),
  errors: z.array(apiIssueSchema),
});

export type ClaimInput = z.infer<typeof claimInputSchema>;
export type BatchSubmission = z.infer<typeof batchSubmissionSchema>;
export type BatchReceipt = z.infer<typeof batchReceiptSchema>;
export type ClaimListItem = z.infer<typeof claimListItemSchema>;
export type ClaimPage = z.infer<typeof claimPageSchema>;
export type ClaimDocument = z.infer<typeof claimDocumentSchema>;
export type ApiIssue = z.infer<typeof apiIssueSchema>;

export type ClaimFilters = {
  batch_id?: string;
  provider_code?: string;
  external_claim_id?: string;
  policy_number?: string;
  submitted_from?: string;
  submitted_to?: string;
  cursor?: string;
  limit?: number;
};
