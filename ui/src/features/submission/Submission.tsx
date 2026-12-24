import { useId, useReducer, useRef, useState } from "react";
import { limits, submitBatch, type BatchReceipt, type BatchSubmission, type ClaimInput } from "../../api";
import { formatAmount } from "../../formatAmount";
import {
  emptyManualRow,
  fieldLabels,
  prepareBatch,
  submissionReducer,
  type DraftMode,
  type Feedback,
  type ManualClaim,
} from "./draft";
import { ManualEditor } from "./ManualEditor";
import "./submission.css";

const sampleBatchJson = JSON.stringify({
  claims: [{
    provider_code: "AXA",
    external_claim_id: "CLM-001",
    policy_number: "POL-001",
    claimant_name: "Alex Smith",
    claim_type: "MOTOR",
    currency: "GBP",
    claimed_amount_minor_units: 12500,
    received_at: "2025-01-15T12:30:00Z",
    document_text: "Vehicle damage reported after a collision.",
  }],
} satisfies BatchSubmission, null, 2);

export type SubmissionProps = {
  onViewExisting: (providerCode: string, externalClaimId: string) => void;
  onViewBatch: (batchId: string) => void;
  onSubmitted: () => void;
};

function fieldLabel(field?: string) {
  if (!field) return "";
  return Object.hasOwn(fieldLabels, field) ? fieldLabels[field as keyof ClaimInput] : field;
}

function FeedbackPanel({ feedback, data, onViewExisting }: {
  feedback: Feedback;
  data?: BatchSubmission;
  onViewExisting: SubmissionProps["onViewExisting"];
}) {
  return (
    <div className="submission-feedback" role="alert">
      <strong>{feedback.message}</strong>
      {feedback.errors.length > 0 && (
        <ul>
          {feedback.errors.map((issue, index) => {
            const claim = issue.claim_index === undefined ? undefined : data?.claims[issue.claim_index];
            return (
              <li key={index}>
                {issue.claim_index !== undefined && <strong>Claim {issue.claim_index + 1} · </strong>}
                {issue.field && <span>{fieldLabel(issue.field)} · </span>}
                {issue.message}
                {claim && issue.code === "CLAIM_ALREADY_EXISTS" && (
                  <button
                    className="submission-secondary submission-view-existing"
                    type="button"
                    onClick={() => onViewExisting(claim.provider_code, claim.external_claim_id)}
                  >
                    View existing claim
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {feedback.requestId && <small>Request ID {feedback.requestId}</small>}
    </div>
  );
}

function ClaimPreview({ claims, invalidRows }: { claims: ClaimInput[]; invalidRows: ReadonlySet<number> }) {
  return (
    <ol className="submission-preview">
      {claims.map((claim, index) => (
        <li key={index} className={invalidRows.has(index) ? "submission-invalid" : undefined}>
          <details>
            <summary>
              <span className="submission-preview-number">Claim {index + 1}</span>
              <strong>{claim.external_claim_id}</strong>
              <span>{claim.provider_code}</span>
              <span>{claim.claim_type}</span>
            </summary>
            <dl>
              <div><dt>Policy number</dt><dd>{claim.policy_number}</dd></div>
              <div><dt>Claimant name</dt><dd>{claim.claimant_name}</dd></div>
              <div><dt>Claimed amount</dt><dd>{formatAmount(claim.claimed_amount_minor_units, claim.currency)}</dd></div>
              <div><dt>Received at</dt><dd>{new Date(claim.received_at).toLocaleString()}</dd></div>
              <div className="submission-wide"><dt>Document text</dt><dd className="submission-document-preview">{claim.document_text}</dd></div>
            </dl>
          </details>
        </li>
      ))}
    </ol>
  );
}

function createIdempotencyKey() {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join("-");
}

export function Submission({ onViewExisting, onViewBatch, onSubmitted }: SubmissionProps) {
  const titleId = useId();
  const [mode, setMode] = useState<DraftMode>("manual");
  const [rows, setRows] = useState(() => [emptyManualRow("0")]);
  const [json, setJson] = useState("");
  const [upload, setUpload] = useState<{ reading?: boolean; message?: string; error?: string }>({});
  const [state, dispatch] = useReducer(submissionReducer, { phase: "editing" });
  const nextRow = useRef(1);
  const uploadVersion = useRef(0);
  const submitting = useRef(false);

  const batch = state.phase === "preview" ? state.batch
    : state.phase === "submitting" || state.phase === "uncertain" ? state.attempt : undefined;
  const feedback = "feedback" in state ? state.feedback : undefined;
  const invalidRows = new Set(
    feedback?.errors.flatMap(({ claim_index }) => claim_index === undefined ? [] : [claim_index]),
  );

  function clearDraft() {
    if (mode === "manual") {
      setRows([emptyManualRow(String(nextRow.current++))]);
    } else {
      uploadVersion.current += 1;
      setJson("");
      setUpload({});
    }
  }

  function switchMode(nextMode: DraftMode) {
    if (nextMode === mode) return;
    if (upload.reading) {
      uploadVersion.current += 1;
      setUpload({});
    }
    setMode(nextMode);
    dispatch({ type: "edit" });
  }

  function changeField(id: string, field: keyof ManualClaim, value: string) {
    setRows((current) => current.map((row) =>
      row.id === id ? { ...row, claim: { ...row.claim, [field]: value } } : row));
  }

  async function loadFile(file: File) {
    const version = ++uploadVersion.current;
    if (file.size > limits.maxBodyBytes) {
      setUpload({ error: "The file exceeds 10 MiB. Choose a smaller JSON file." });
      return;
    }
    setUpload({ reading: true });
    try {
      const content = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(await file.arrayBuffer());
      if (version !== uploadVersion.current) return;
      setJson(content);
      setUpload({ message: `Loaded ${file.name}.` });
      dispatch({ type: "edit" });
    } catch {
      if (version !== uploadVersion.current) return;
      setUpload({ error: "Couldn’t load the file. Choose a UTF-8 JSON file." });
    }
  }

  async function submit() {
    if (submitting.current) return;
    const attempt = state.phase === "uncertain" && !state.confirmingDiscard ? state.attempt
      : state.phase === "preview" && !state.feedback ? { ...state.batch, key: createIdempotencyKey() }
      : undefined;
    if (!attempt) return;

    submitting.current = true;
    dispatch({ type: "start", key: attempt.key });
    let receipt: BatchReceipt;
    try {
      receipt = await submitBatch(attempt.body, attempt.key);
    } catch (error) {
      dispatch({ type: "failure", error });
      return;
    } finally {
      submitting.current = false;
    }
    dispatch({ type: "success", receipt });
    clearDraft();
    onSubmitted();
  }

  return (
    <section className="submission-workspace" aria-labelledby={titleId}>
      <div className="submission-heading">
        <h2 id={titleId}>{state.phase === "editing" ? "Submit a batch" : batch ? "Review batch" : "Submission receipt"}</h2>
        {state.phase === "editing" && (
          <p>Up to {limits.maxClaims} claims per batch, {limits.maxDocumentCodePoints.toLocaleString()} characters per document, and {limits.maxBodyBytes / 1024 ** 2} MiB of JSON.</p>
        )}
        {batch && <p>{batch.data.claims.length} {batch.data.claims.length === 1 ? "claim" : "claims"}</p>}
      </div>

      {state.phase === "editing" && (
        <div className="submission-modes" role="group" aria-label="Batch input method">
          <button type="button" className="submission-secondary" aria-pressed={mode === "manual"} onClick={() => switchMode("manual")}>
            Manual entry
          </button>
          <button type="button" className="submission-secondary" aria-pressed={mode === "json"} onClick={() => switchMode("json")}>
            JSON import
          </button>
        </div>
      )}

      {feedback && <FeedbackPanel feedback={feedback} data={batch?.data} onViewExisting={onViewExisting} />}

      {state.phase === "editing" && (
        <form onSubmit={(event) => {
          event.preventDefault();
          if (!upload.reading) dispatch({ type: "prepare", result: prepareBatch(mode, rows, json) });
        }}>
          {mode === "manual" ? (
            <ManualEditor
              rows={rows}
              onChange={changeField}
              onAdd={() => {
                const row = emptyManualRow(String(nextRow.current++));
                setRows((current) => current.length < limits.maxClaims ? [...current, row] : current);
              }}
              onRemove={(id) => {
                setRows((current) => current.length > 1 ? current.filter((row) => row.id !== id) : current);
                dispatch({ type: "edit" });
              }}
              invalidRows={invalidRows}
            />
          ) : (
            <div className="submission-import">
              <label className="submission-field">
                Upload JSON file
                <input type="file" accept=".json,application/json" onChange={(event) => {
                  const input = event.currentTarget;
                  const file = input.files?.[0];
                  input.value = "";
                  if (file) void loadFile(file);
                }} />
              </label>
              {upload.reading && <p role="status">Reading JSON…</p>}
              {upload.error && <p className="submission-feedback" role="alert">{upload.error}</p>}
              {upload.message && <p role="status">{upload.message}</p>}
              <label className="submission-field">
                Batch JSON
                <textarea
                  className="submission-json"
                  rows={15}
                  spellCheck={false}
                  autoCapitalize="off"
                  value={json}
                  placeholder={sampleBatchJson}
                  onChange={(event) => {
                    uploadVersion.current += 1;
                    setJson(event.target.value);
                    setUpload({});
                  }}
                />
              </label>
            </div>
          )}
          <div className="submission-actions">
            <button type="submit" disabled={upload.reading}>Preview batch</button>
            {(mode === "json" ? json.length > 0 : rows.length > 1 || Object.values(rows[0].claim).some(Boolean)) && (
              <button type="button" className="submission-secondary" onClick={() => {
                clearDraft();
                dispatch({ type: "edit" });
              }}>Discard draft</button>
            )}
          </div>
        </form>
      )}

      {batch && (
        <>
          <ClaimPreview claims={batch.data.claims} invalidRows={invalidRows} />
          <div className="submission-actions">
            {state.phase === "preview" && (
              <>
                {!state.feedback && <button type="button" onClick={() => void submit()}>Submit batch</button>}
                <button type="button" className="submission-secondary" onClick={() => dispatch({ type: "edit", preserveFeedback: true })}>
                  Edit batch
                </button>
              </>
            )}
            {state.phase === "submitting" && <p role="status">Submitting batch…</p>}
            {state.phase === "uncertain" && !state.confirmingDiscard && (
              <>
                <button type="button" onClick={() => void submit()}>Retry submission</button>
                <button type="button" className="submission-secondary" onClick={() => dispatch({ type: "confirmDiscard", show: true })}>
                  Discard draft
                </button>
              </>
            )}
          </div>
        </>
      )}

      {state.phase === "uncertain" && state.confirmingDiscard && (
        <div className="submission-feedback">
          <p role="alert">Discarding clears this draft and its retry key. Any claim already committed will stay in claim history.</p>
          <div className="submission-actions">
            <button type="button" className="submission-secondary" onClick={() => dispatch({ type: "confirmDiscard", show: false })}>
              Keep draft
            </button>
            <button type="button" className="submission-danger" onClick={() => {
              clearDraft();
              dispatch({ type: "edit" });
            }}>
              Confirm discard
            </button>
          </div>
        </div>
      )}

      {state.phase === "success" && (
        <div className="submission-receipt">
          <div role="status">
            <h3>{state.receipt.replayed ? "Batch already accepted" : "Batch submitted"}</h3>
            <p>{state.receipt.claim_count} {state.receipt.claim_count === 1 ? "claim" : "claims"} accepted · {new Date(state.receipt.submitted_at).toLocaleString()}</p>
          </div>
          <div className="submission-actions">
            <button type="button" onClick={() => onViewBatch(state.receipt.batch_id)}>View submitted batch</button>
            <button type="button" className="submission-secondary" onClick={() => dispatch({ type: "edit" })}>Start another batch</button>
          </div>
        </div>
      )}
    </section>
  );
}
