import { useCallback, useId, useLayoutEffect, useRef, useState } from "react";
import { fetchClaimDocument, fetchClaims, limits, type ClaimListItem } from "../../api";
import { formatAmount } from "../../formatAmount";
import { ClaimsNotice, LocalTime, ReadError } from "./presentation";
import { useClaimRead } from "./read";

export type InspectionTarget =
  | { kind: "claim"; claim: ClaimListItem }
  | { kind: "batch"; batchId: string }
  | { kind: "existing"; providerCode: string; externalClaimId: string };

type InspectorProps = {
  target: InspectionTarget;
  onClose: () => void;
};

export function Inspector({ target, onClose }: InspectorProps) {
  const identity = target.kind === "claim" ? [target.kind, target.claim.id]
    : target.kind === "batch" ? [target.kind, target.batchId]
    : [target.kind, target.providerCode, target.externalClaimId];
  return <InspectionDialog key={JSON.stringify(identity)} target={target} onClose={onClose} />;
}

function InspectionDialog({ target, onClose }: InspectorProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const [trail, setTrail] = useState<InspectionTarget[]>([]);
  const current = trail.at(-1) ?? target;

  useLayoutEffect(() => {
    const dialog = dialogRef.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);

  useLayoutEffect(() => {
    titleRef.current?.focus();
    if (panelRef.current) panelRef.current.scrollTop = 0;
  }, [current]);

  function open(next: InspectionTarget) {
    setTrail((previous) => [...previous, next]);
  }

  return (
    <dialog
      className="claims-feature claims-inspector"
      aria-labelledby={titleId}
      ref={dialogRef}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
    >
      <div className="claims-inspector-head">
        <h2 id={titleId} ref={titleRef} tabIndex={-1}>
          {current.kind === "batch" ? "Submitted batch" : "Claim details"}
        </h2>
        <button className="claims-secondary" type="button" onClick={onClose}>Close</button>
      </div>
      <div className="claims-inspector-body" ref={panelRef}>
        {trail.length > 0 && (
          <button className="claims-text-button claims-back" type="button"
            onClick={() => setTrail((previous) => previous.slice(0, -1))}>
            <span aria-hidden="true">←</span> Back
          </button>
        )}
        {current.kind === "claim" && (
          <ClaimDetail key={current.claim.id} claim={current.claim}
            onViewBatch={trail.at(-2)?.kind === "batch" || (trail.length === 1 && target.kind === "batch")
              ? undefined
              : () => open({ kind: "batch", batchId: current.claim.batch_id })} />
        )}
        {current.kind === "existing" && (
          <ExistingClaim providerCode={current.providerCode} externalClaimId={current.externalClaimId}
            onViewBatch={(batchId) => open({ kind: "batch", batchId })} />
        )}
        {current.kind === "batch" && (
          <SubmittedBatch batchId={current.batchId} onInspect={(claim) => open({ kind: "claim", claim })} />
        )}
      </div>
    </dialog>
  );
}

function ExistingClaim({ providerCode, externalClaimId, onViewBatch }: {
  providerCode: string;
  externalClaimId: string;
  onViewBatch: (batchId: string) => void;
}) {
  const findClaim = useCallback(async (signal: AbortSignal) => {
    const page = await fetchClaims({ provider_code: providerCode, external_claim_id: externalClaimId, limit: 1 }, signal);
    return page.items[0];
  }, [providerCode, externalClaimId]);
  const { result, retry } = useClaimRead(findClaim);

  if (result.state === "error") return <ReadError title="Couldn’t load the claim" error={result.error} retry={retry} />;
  if (result.state !== "ready") return <ClaimsNotice title="Loading claim…" />;
  const claim = result.data;
  if (!claim) return <ClaimsNotice title="No claim found" />;

  return <ClaimDetail key={claim.id} claim={claim} onViewBatch={() => onViewBatch(claim.batch_id)} />;
}

function SubmittedBatch({ batchId, onInspect }: { batchId: string; onInspect: (claim: ClaimListItem) => void }) {
  const fetchBatch = useCallback((signal: AbortSignal) => fetchClaims({ batch_id: batchId, limit: limits.maxPageSize }, signal), [batchId]);
  const { result, retry } = useClaimRead(fetchBatch);

  if (result.state === "error") return <ReadError title="Couldn’t load the submitted batch" error={result.error} retry={retry} />;
  if (result.state !== "ready") return <ClaimsNotice title="Loading submitted batch…" />;
  const { items } = result.data;
  if (items.length === 0) return <ClaimsNotice title="No claims found for this batch" />;

  return (
    <>
      <dl className="claims-metadata">
        <div className="claims-metadata-wide"><dt>Batch ID</dt><dd className="claims-id">{batchId}</dd></div>
        <div><dt>Submitted</dt><dd><LocalTime timestamp={items[0].submitted_at} /></dd></div>
        <div><dt>Claims</dt><dd>{items.length}</dd></div>
      </dl>
      <h3>Claims in this batch</h3>
      <ul className="claims-batch-list">
        {items.map((claim) => (
          <li key={claim.id}>
            <button type="button" className="claims-text-button" onClick={() => onInspect(claim)}>
              {claim.external_claim_id}
            </button>
            <span>{claim.provider_code}</span>
          </li>
        ))}
      </ul>
    </>
  );
}

function ClaimDetail({ claim, onViewBatch }: { claim: ClaimListItem; onViewBatch?: () => void }) {
  const [showDocument, setShowDocument] = useState(false);
  const fetchDocument = useCallback(async (signal: AbortSignal) => {
    const document = await fetchClaimDocument(claim.id, signal);
    if (document.claim_id !== claim.id) {
      throw new Error("The document did not match the selected claim.");
    }
    return document;
  }, [claim.id]);
  const { result, retry } = useClaimRead(showDocument ? fetchDocument : null);
  const documentId = useId();

  function toggleDocument() {
    if (!showDocument) retry();
    setShowDocument(!showDocument);
  }

  return (
    <>
      <dl className="claims-metadata">
        <div><dt>External claim ID</dt><dd>{claim.external_claim_id}</dd></div>
        <div><dt>Provider</dt><dd>{claim.provider_code}</dd></div>
        <div><dt>Claimant</dt><dd>{claim.claimant_name}</dd></div>
        <div><dt>Policy number</dt><dd>{claim.policy_number}</dd></div>
        <div><dt>Claim type</dt><dd>{claim.claim_type}</dd></div>
        <div><dt>Claimed amount</dt><dd className="claims-amount">{formatAmount(claim.claimed_amount_minor_units, claim.currency)}</dd></div>
        <div><dt>Status</dt><dd><span className="claims-status">In progress</span></dd></div>
        <div><dt>Received</dt><dd><LocalTime timestamp={claim.received_at} /></dd></div>
        <div><dt>Submitted</dt><dd><LocalTime timestamp={claim.submitted_at} /></dd></div>
        <div><dt>Created</dt><dd><LocalTime timestamp={claim.created_at} /></dd></div>
        <div className="claims-metadata-wide"><dt>Claim ID</dt><dd className="claims-id">{claim.id}</dd></div>
        <div className="claims-metadata-wide"><dt>Batch ID</dt><dd className="claims-id">{claim.batch_id}</dd></div>
      </dl>
      <div className="claims-inspector-actions">
        <button type="button" aria-expanded={showDocument} aria-controls={documentId} onClick={toggleDocument}>
          {showDocument ? "Hide document" : "View document"}
        </button>
        {onViewBatch && <button className="claims-secondary" type="button" onClick={onViewBatch}>View original batch</button>}
      </div>
      <div id={documentId} hidden={!showDocument} className="claims-document" aria-label="Document text" role="region">
        {result.state === "loading" && <ClaimsNotice title="Loading document…" />}
        {result.state === "error" && <ReadError title="Couldn’t load the document" error={result.error} retry={retry} />}
        {result.state === "ready" && <pre>{result.data.document_text}</pre>}
      </div>
    </>
  );
}
