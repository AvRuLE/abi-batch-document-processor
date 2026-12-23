import {
  ApiError,
  ApiProtocolError,
  BatchBodyTooLargeError,
  batchSubmissionSchema,
  encodedBodySize,
  limits,
  type ApiIssue,
  type BatchReceipt,
  type BatchSubmission,
  type ClaimInput,
} from "../../api";

export type DraftMode = "manual" | "json";
export type ManualClaim = Record<keyof ClaimInput, string>;
export type ManualRow = { id: string; claim: ManualClaim };

export const fieldLabels: Record<keyof ClaimInput, string> = {
  provider_code: "Provider",
  external_claim_id: "External claim ID",
  policy_number: "Policy number",
  claimant_name: "Claimant name",
  claim_type: "Claim type",
  currency: "Currency",
  claimed_amount_minor_units: "Claimed amount in minor units",
  received_at: "Received at",
  document_text: "Document text",
};

export function emptyManualRow(id: string): ManualRow {
  return {
    id,
    claim: {
      provider_code: "",
      external_claim_id: "",
      policy_number: "",
      claimant_name: "",
      claim_type: "",
      currency: "",
      claimed_amount_minor_units: "",
      received_at: "",
      document_text: "",
    },
  };
}

export type Feedback = {
  message: string;
  errors: ApiIssue[];
  requestId?: string | null;
};

export type PreparedBatch = {
  body: string;
  data: BatchSubmission;
};

type Preparation = { batch: PreparedBatch } | { feedback: Feedback };

function manualBody(rows: ManualRow[]) {
  return {
    claims: rows.map(({ claim }) => {
      const received = new Date(claim.received_at);
      const amount = claim.claimed_amount_minor_units.trim();
      return {
        ...claim,
        received_at: Number.isFinite(received.getTime()) ? received.toISOString() : "",
        claimed_amount_minor_units: /^\d+$/.test(amount) ? Number(amount) : null,
      };
    }),
  };
}

export function prepareBatch(mode: DraftMode, rows: ManualRow[], json: string): Preparation {
  let payload: unknown;
  if (mode === "json") {
    if (encodedBodySize(json) > limits.maxBodyBytes) {
      return { feedback: { message: new BatchBodyTooLargeError().message, errors: [] } };
    }
    try {
      payload = JSON.parse(json) as unknown;
    } catch {
      return { feedback: { message: "Enter valid JSON to preview the batch.", errors: [] } };
    }
  } else {
    payload = manualBody(rows);
  }

  const parsed = batchSubmissionSchema.safeParse(payload);
  if (!parsed.success) {
    return {
      feedback: {
        message: "Correct these fields to preview the batch.",
        errors: parsed.error.issues.map((issue) => ({
          code: issue.code,
          message: issue.message,
          claim_index: typeof issue.path[1] === "number" ? issue.path[1] : undefined,
          field: typeof issue.path[2] === "string" ? issue.path[2] : undefined,
        })),
      },
    };
  }

  const body = mode === "json" ? json : JSON.stringify(parsed.data);
  if (mode === "manual" && encodedBodySize(body) > limits.maxBodyBytes) {
    return { feedback: { message: new BatchBodyTooLargeError().message, errors: [] } };
  }
  return { batch: { data: parsed.data, body } };
}

export type Attempt = PreparedBatch & { key: string };

export type SubmissionState =
  | { phase: "editing"; feedback?: Feedback }
  | { phase: "preview"; batch: PreparedBatch; feedback?: Feedback }
  | { phase: "submitting"; attempt: Attempt }
  | { phase: "uncertain"; attempt: Attempt; feedback: Feedback; confirmingDiscard: boolean }
  | { phase: "success"; receipt: BatchReceipt };

export type SubmissionAction =
  | { type: "edit"; preserveFeedback?: boolean }
  | { type: "prepare"; result: Preparation }
  | { type: "start"; key: string }
  | { type: "failure"; error: unknown }
  | { type: "success"; receipt: BatchReceipt }
  | { type: "confirmDiscard"; show: boolean };

const definitiveRejections = new Set([400, 409, 413, 415, 422]);

export function submissionReducer(state: SubmissionState, action: SubmissionAction): SubmissionState {
  switch (action.type) {
    case "edit":
      if (state.phase === "submitting" || (state.phase === "uncertain" && !state.confirmingDiscard)) {
        return state;
      }
      return { phase: "editing", feedback: action.preserveFeedback && state.phase === "preview" ? state.feedback : undefined };
    case "prepare":
      if (state.phase !== "editing") return state;
      return "batch" in action.result
        ? { phase: "preview", batch: action.result.batch }
        : { phase: "editing", feedback: action.result.feedback };
    case "start":
      if (state.phase === "uncertain" && !state.confirmingDiscard) {
        return { phase: "submitting", attempt: state.attempt };
      }
      if (state.phase === "preview" && !state.feedback) {
        return { phase: "submitting", attempt: { ...state.batch, key: action.key } };
      }
      return state;
    case "failure": {
      if (state.phase !== "submitting") return state;
      const { error } = action;
      if (error instanceof BatchBodyTooLargeError) {
        return { phase: "preview", batch: state.attempt, feedback: { message: error.message, errors: [] } };
      }
      if (error instanceof ApiError && definitiveRejections.has(error.status)) {
        return {
          phase: "preview",
          batch: { body: state.attempt.body, data: state.attempt.data },
          feedback: { message: error.message, errors: error.errors, requestId: error.requestId },
        };
      }
      return {
        phase: "uncertain",
        attempt: state.attempt,
        confirmingDiscard: false,
        feedback: {
          message: "We couldn’t confirm the outcome. Retry the same batch to check whether it was accepted.",
          errors: [],
          requestId: error instanceof ApiError || error instanceof ApiProtocolError ? error.requestId : null,
        },
      };
    }
    case "success":
      return state.phase === "submitting" ? { phase: "success", receipt: action.receipt } : state;
    case "confirmDiscard":
      return state.phase === "uncertain" ? { ...state, confirmingDiscard: action.show } : state;
  }
}
