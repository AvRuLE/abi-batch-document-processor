import { z } from "zod";
import {
  apiErrorSchema,
  batchReceiptSchema,
  batchSubmissionSchema,
  claimDocumentSchema,
  claimPageSchema,
  limits,
  type ApiIssue,
  type BatchSubmission,
  type ClaimFilters,
} from "./contracts";

const requestTimeoutMs = 30_000;

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
    public readonly errors: ApiIssue[],
    public readonly requestId: string | null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export class ApiProtocolError extends Error {
  constructor(
    public readonly status: number,
    public readonly requestId: string | null,
  ) {
    super(`The API returned an unexpected response (HTTP ${status}).`);
    this.name = "ApiProtocolError";
  }
}

export class BatchBodyTooLargeError extends Error {
  constructor() {
    super("The JSON exceeds 10 MiB. Submit a smaller batch.");
    this.name = "BatchBodyTooLargeError";
  }
}

export function encodedBodySize(body: string) {
  return new TextEncoder().encode(body).byteLength;
}

async function decode<T>(response: Response, schema: z.ZodType<T>): Promise<T> {
  const requestId = response.headers.get("x-request-id");
  let body: unknown;
  try {
    body = await response.json();
  } catch (error) {
    if (error instanceof SyntaxError) {
      throw new ApiProtocolError(response.status, requestId);
    }
    throw error;
  }

  if (!response.ok) {
    const result = apiErrorSchema.safeParse(body);
    if (!result.success) {
      throw new ApiProtocolError(response.status, requestId);
    }
    const { code, message, errors } = result.data;
    throw new ApiError(response.status, code, message, errors, requestId);
  }

  const result = schema.safeParse(body);
  if (!result.success) {
    throw new ApiProtocolError(response.status, requestId);
  }
  return result.data;
}

const claimFilterKeys = [
  "batch_id",
  "provider_code",
  "external_claim_id",
  "policy_number",
  "submitted_from",
  "submitted_to",
  "cursor",
  "limit",
] as const satisfies readonly (keyof ClaimFilters)[];

export function createApiClient(baseUrl = import.meta.env.VITE_API_BASE_URL ?? "") {
  const root = `${baseUrl.trim().replace(/\/+$/, "")}/api/v1`;

  return {
    async submitBatch(body: string | BatchSubmission, idempotencyKey: string) {
      const requestBody = typeof body === "string" ? body : JSON.stringify(batchSubmissionSchema.parse(body));
      if (encodedBodySize(requestBody) > limits.maxBodyBytes) {
        throw new BatchBodyTooLargeError();
      }

      const response = await fetch(`${root}/batches`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey },
        body: requestBody,
        cache: "no-store",
        signal: AbortSignal.timeout(requestTimeoutMs),
      });
      const receipt = await decode(response, batchReceiptSchema);
      if (response.status !== (receipt.replayed ? 200 : 201)) {
        throw new ApiProtocolError(response.status, response.headers.get("x-request-id"));
      }
      return receipt;
    },

    async fetchClaims(filters: ClaimFilters = {}, signal?: AbortSignal) {
      const params = new URLSearchParams();
      for (const key of claimFilterKeys) {
        const value = filters[key];
        if (value !== undefined) {
          params.set(key, String(value));
        }
      }
      const query = params.toString();
      const response = await fetch(`${root}/claims${query ? `?${query}` : ""}`, {
        signal: signal ?? AbortSignal.timeout(requestTimeoutMs),
        cache: "no-store",
      });
      return decode(response, claimPageSchema);
    },

    async fetchClaimDocument(claimId: string, signal?: AbortSignal) {
      const response = await fetch(`${root}/claims/${encodeURIComponent(claimId)}/document`, {
        signal: signal ?? AbortSignal.timeout(requestTimeoutMs),
        cache: "no-store",
      });
      return decode(response, claimDocumentSchema);
    },
  };
}

export const { submitBatch, fetchClaims, fetchClaimDocument } = createApiClient();
