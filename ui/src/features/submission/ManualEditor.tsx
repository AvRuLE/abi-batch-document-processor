import { useId, useState, type KeyboardEvent } from "react";
import { claimTypes, currencyCodes, currencyMinorUnits, limits, providerCodes } from "../../api";
import { fieldLabels, type ManualClaim, type ManualRow } from "./draft";

type ProviderPickerProps = {
  id: string;
  value: string;
  onChange: (value: string) => void;
};

function ProviderPicker({ id, value, onChange }: ProviderPickerProps) {
  const listId = useId();
  const [expanded, setExpanded] = useState(false);
  const [query, setQuery] = useState("");
  const [highlighted, setHighlighted] = useState(-1);
  const options = providerCodes.filter((provider) => provider.includes(query.trim().toUpperCase()));

  function open() {
    setQuery("");
    setHighlighted(-1);
    setExpanded(true);
  }

  function close() {
    setExpanded(false);
    setHighlighted(-1);
  }

  function choose(provider: string) {
    onChange(provider);
    close();
  }

  function handleKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Escape" && expanded) {
      event.preventDefault();
      close();
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!expanded) {
        open();
        setHighlighted(event.key === "ArrowDown" ? 0 : providerCodes.length - 1);
      } else if (options.length) {
        const next = event.key === "ArrowDown" ? highlighted + 1
          : highlighted < 0 ? options.length - 1 : highlighted - 1;
        setHighlighted(Math.max(0, Math.min(options.length - 1, next)));
      }
    } else if (event.key === "Enter" && expanded && options.length) {
      event.preventDefault();
      choose(options[Math.max(0, highlighted)]);
    }
  }

  return (
    <div className="submission-provider">
      <input
        id={id}
        role="combobox"
        autoComplete="off"
        aria-autocomplete="list"
        aria-expanded={expanded}
        aria-controls={expanded ? listId : undefined}
        aria-activedescendant={expanded && highlighted >= 0 ? `${listId}-${highlighted}` : undefined}
        value={value}
        placeholder="Search providers"
        onFocus={open}
        onClick={() => { if (!expanded) open(); }}
        onBlur={close}
        onKeyDown={handleKey}
        onChange={(event) => {
          onChange(event.target.value);
          setQuery(event.target.value);
          setHighlighted(-1);
          setExpanded(true);
        }}
      />
      {expanded && (
        <div className="submission-provider-menu">
          <ul id={listId} role="listbox" aria-label="Providers">
            {options.map((provider, index) => (
              <li
                id={`${listId}-${index}`}
                key={provider}
                role="option"
                aria-selected={highlighted === index}
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => choose(provider)}
              >
                {provider}
              </li>
            ))}
          </ul>
          {!options.length && <p role="status">No providers match.</p>}
        </div>
      )}
    </div>
  );
}

type ManualEditorProps = {
  rows: ManualRow[];
  onChange: (id: string, field: keyof ManualClaim, value: string) => void;
  onAdd: () => void;
  onRemove: (id: string) => void;
  invalidRows: ReadonlySet<number>;
};

const identityFields = ["external_claim_id", "policy_number", "claimant_name"] as const;

export function ManualEditor({ rows, onChange, onAdd, onRemove, invalidRows }: ManualEditorProps) {
  const editorId = useId();

  return (
    <div className="submission-rows">
      {rows.map(({ id, claim }, index) => {
        const prefix = `${editorId}-${id}`;
        const currency = currencyCodes.find((code) => code === claim.currency);
        return (
          <fieldset key={id} className={invalidRows.has(index) ? "submission-claim submission-invalid" : "submission-claim"}>
            <legend>Claim {index + 1}</legend>
            {rows.length > 1 && (
              <div className="submission-remove">
                <button
                  type="button"
                  className="submission-secondary"
                  aria-label={`Remove claim ${index + 1}`}
                  onClick={() => onRemove(id)}
                >
                  Remove
                </button>
              </div>
            )}
            <div className="submission-grid">
              <div className="submission-field">
                <label htmlFor={`${prefix}-provider`}>{fieldLabels.provider_code}</label>
                <ProviderPicker
                  id={`${prefix}-provider`}
                  value={claim.provider_code}
                  onChange={(value) => onChange(id, "provider_code", value)}
                />
              </div>
              {identityFields.map((field) => (
                <label className="submission-field" key={field}>
                  {fieldLabels[field]}
                  <input value={claim[field]} onChange={(event) => onChange(id, field, event.target.value)} />
                </label>
              ))}
              <label className="submission-field">
                {fieldLabels.claim_type}
                <select value={claim.claim_type} onChange={(event) => onChange(id, "claim_type", event.target.value)}>
                  <option value="">Select type</option>
                  {claimTypes.map((type) => <option key={type}>{type}</option>)}
                </select>
              </label>
              <label className="submission-field">
                {fieldLabels.currency}
                <select value={claim.currency} onChange={(event) => onChange(id, "currency", event.target.value)}>
                  <option value="">Select currency</option>
                  {currencyCodes.map((code) => <option key={code}>{code}</option>)}
                </select>
              </label>
              <div className="submission-field">
                <label htmlFor={`${prefix}-amount`}>{fieldLabels.claimed_amount_minor_units}</label>
                <input
                  id={`${prefix}-amount`}
                  inputMode="numeric"
                  value={claim.claimed_amount_minor_units}
                  onChange={(event) => onChange(id, "claimed_amount_minor_units", event.target.value)}
                  aria-describedby={currency ? `${prefix}-minor-units` : undefined}
                />
                {currency && (
                  <small id={`${prefix}-minor-units`}>
                    1 {currency} equals {10 ** currencyMinorUnits[currency]} {currencyMinorUnits[currency] === 0 ? "minor unit" : "minor units"}.
                  </small>
                )}
              </div>
              <div className="submission-field">
                <label htmlFor={`${prefix}-received`}>{fieldLabels.received_at}</label>
                <input
                  id={`${prefix}-received`}
                  type="datetime-local"
                  step="1"
                  value={claim.received_at}
                  onChange={(event) => onChange(id, "received_at", event.target.value)}
                  aria-describedby={`${prefix}-timezone`}
                />
                <small id={`${prefix}-timezone`}>Local time</small>
              </div>
              <label className="submission-field submission-wide">
                {fieldLabels.document_text}
                <textarea
                  rows={4}
                  value={claim.document_text}
                  onChange={(event) => onChange(id, "document_text", event.target.value)}
                />
              </label>
            </div>
          </fieldset>
        );
      })}
      <button type="button" className="submission-secondary" onClick={onAdd} disabled={rows.length >= limits.maxClaims}>
        Add claim
      </button>
    </div>
  );
}
