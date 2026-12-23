import { useCallback, useId, useState, type FormEvent } from "react";
import { fetchClaims, providerCodes, type ClaimFilters, type ClaimListItem } from "../../api";
import { formatAmount } from "../../formatAmount";
import { buildClaimFilters, emptyFilters, type FilterDraft } from "./filters";
import { ClaimsNotice, LocalTime, ReadError } from "./presentation";
import { useClaimRead } from "./read";

type ClaimsProps = {
  refreshKey: number;
  onSubmitBatch: () => void;
  onInspect: (claim: ClaimListItem) => void;
  onViewBatch: (batchId: string) => void;
};

const firstPage = [undefined];

export function Claims({ refreshKey, onSubmitBatch, onInspect, onViewBatch }: ClaimsProps) {
  const [draft, setDraft] = useState(emptyFilters);
  const [filters, setFilters] = useState<ClaimFilters>({});
  const [filterError, setFilterError] = useState("");
  const filterErrorId = useId();
  const [pagination, setPagination] = useState<{ refreshKey: number; cursors: (string | undefined)[] }>();
  const cursors = pagination?.refreshKey === refreshKey ? pagination.cursors : firstPage;
  const cursor = cursors.at(-1);
  const pageNumber = cursors.length;
  const fetchPage = useCallback((signal: AbortSignal) => fetchClaims({ ...filters, cursor }, signal), [
    filters, cursor, refreshKey,
  ]);
  const { result, retry } = useClaimRead(fetchPage);
  const filtered = Object.keys(filters).length > 0;
  const nextCursor = result.state === "ready" ? result.data.next_cursor : null;

  function updateDraft(field: keyof FilterDraft, value: string) {
    setDraft((previous) => ({ ...previous, [field]: value }));
    setFilterError("");
  }

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    try {
      setFilters(buildClaimFilters(draft));
      setPagination(undefined);
      setFilterError("");
    } catch (error) {
      setFilterError(error instanceof Error ? error.message : "Check the date range.");
    }
  }

  function clearFilters() {
    setDraft(emptyFilters);
    setFilters({});
    setPagination(undefined);
    setFilterError("");
  }

  return (
    <section className="claims-feature" aria-label="Claim history">
      <div className="claims-heading">
        <h1>Claim history</h1>
        <button type="button" onClick={onSubmitBatch}>Submit batch</button>
      </div>

      <form className="claims-filter" aria-label="Filter claims" onSubmit={applyFilters}>
        <div className="claims-filter-fields">
          <label>
            Provider
            <select value={draft.provider} onChange={(event) => updateDraft("provider", event.target.value)}>
              <option value="">All providers</option>
              {providerCodes.map((provider) => <option key={provider}>{provider}</option>)}
            </select>
          </label>
          <label>
            External claim ID
            <input value={draft.externalId} onChange={(event) => updateDraft("externalId", event.target.value)} />
          </label>
          <label>
            Policy number
            <input value={draft.policyNumber} onChange={(event) => updateDraft("policyNumber", event.target.value)} />
          </label>
          <label>
            Submitted from
            <input type="date" min="0001-01-01" max="9999-12-31" value={draft.fromDate}
              aria-invalid={Boolean(filterError)} aria-describedby={filterError ? filterErrorId : undefined}
              onChange={(event) => updateDraft("fromDate", event.target.value)} />
          </label>
          <label>
            Submitted through
            <input type="date" min="0001-01-01" max="9999-12-31" value={draft.toDate}
              aria-invalid={Boolean(filterError)} aria-describedby={filterError ? filterErrorId : undefined}
              onChange={(event) => updateDraft("toDate", event.target.value)} />
          </label>
        </div>
        <div className="claims-filter-actions">
          <button type="submit">Apply filters</button>
          <button className="claims-secondary" type="button" onClick={clearFilters}>Clear filters</button>
        </div>
        {filterError && <p className="claims-validation" id={filterErrorId} role="alert">{filterError}</p>}
      </form>

      <div className="claims-results" aria-label="Claim results" role="region">
        {result.state === "loading" && <ClaimsNotice title="Loading claims…" />}
        {result.state === "error" && <ReadError title="Couldn’t load claims" error={result.error} retry={retry} />}
        {result.state === "ready" && (result.data.items.length === 0 ? (
          <ClaimsNotice title={filtered ? "No claims match these filters" : "No claims to show"}>
            <p>{filtered ? "Change your filters to search again." : "Submitted claims will appear here."}</p>
          </ClaimsNotice>
        ) : (
          <ClaimTable items={result.data.items} onInspect={onInspect} onViewBatch={onViewBatch} />
        ))}
        {(pageNumber > 1 || nextCursor) && (
          <nav className="claims-pagination" aria-label="Claim history pages">
            <span aria-live="polite">Page {pageNumber}</span>
            <div className="claims-page-actions">
              <button className="claims-secondary" type="button" disabled={pageNumber === 1 || result.state === "loading"}
                onClick={() => setPagination({ refreshKey, cursors: cursors.slice(0, -1) })}>
                Previous
              </button>
              <button className="claims-secondary" type="button" disabled={!nextCursor}
                onClick={() => nextCursor && setPagination({ refreshKey, cursors: [...cursors, nextCursor] })}>
                Next
              </button>
            </div>
          </nav>
        )}
      </div>
    </section>
  );
}

function ClaimTable({ items, onInspect, onViewBatch }: {
  items: ClaimListItem[];
  onInspect: ClaimsProps["onInspect"];
  onViewBatch: ClaimsProps["onViewBatch"];
}) {
  return (
    <table className="claims-table" aria-label="Claims" role="table">
      <thead role="rowgroup">
        <tr role="row">
          <th scope="col" role="columnheader">Claim</th>
          <th scope="col" role="columnheader">Provider</th>
          <th scope="col" role="columnheader">Type</th>
          <th scope="col" role="columnheader">Claimed amount</th>
          <th scope="col" role="columnheader">Submitted</th>
          <th scope="col" role="columnheader" aria-label="Batch actions" />
        </tr>
      </thead>
      <tbody role="rowgroup">
        {items.map((claim) => (
          <tr role="row" key={claim.id}>
            <th scope="row" role="rowheader">
              <button type="button" className="claims-text-button" onClick={() => onInspect(claim)}>
                {claim.external_claim_id}
              </button>
              <span className="claims-claimant">{claim.claimant_name}</span>
            </th>
            <td role="cell"><span className="claims-mobile-label" aria-hidden="true">Provider</span>{claim.provider_code}</td>
            <td role="cell"><span className="claims-mobile-label" aria-hidden="true">Type</span>{claim.claim_type}</td>
            <td role="cell">
              <span className="claims-mobile-label" aria-hidden="true">Claimed amount</span>
              <span className="claims-amount">{formatAmount(claim.claimed_amount_minor_units, claim.currency)}</span>
            </td>
            <td role="cell">
              <span className="claims-mobile-label" aria-hidden="true">Submitted</span>
              <LocalTime timestamp={claim.submitted_at} />
            </td>
            <td role="cell">
              <button className="claims-text-button" type="button" onClick={() => onViewBatch(claim.batch_id)}>
                View batch
              </button>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
