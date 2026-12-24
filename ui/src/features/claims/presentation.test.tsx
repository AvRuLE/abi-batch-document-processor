import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { ClaimListItem } from "../../api";
import { formatAmount } from "../../formatAmount";
import { Inspector } from "./Inspector";

const claim: ClaimListItem = {
  id: "c78a7bd2-1c4f-4d78-9d0c-1d09972dec47",
  batch_id: "c7a69c9e-618b-44c3-8db5-0f302b737354",
  submitted_at: "2024-01-02T10:00:00Z",
  created_at: "2024-01-02T10:00:00Z",
  received_at: "2024-01-02T09:00:00Z",
  status: "in_progress",
  provider_code: "AXA",
  external_claim_id: "007-Ab",
  policy_number: "000-P/2",
  claimant_name: "Example Claimant",
  claim_type: "MOTOR",
  currency: "JPY",
  claimed_amount_minor_units: 125,
};

describe("claim inspector", () => {
  const onClose = () => undefined;

  it("shows claim metadata and links to the document and original batch", () => {
    // Given a stored claim
    const target = { kind: "claim", claim } as const;

    // When the claim inspector opens
    const markup = renderToStaticMarkup(<Inspector target={target} onClose={onClose} />);

    // Then metadata is visible and the document stays collapsed
    for (const value of ["Claim details", claim.external_claim_id, claim.policy_number, "In progress", claim.batch_id]) {
      expect(markup).toContain(value);
    }
    expect(markup).toContain("View original batch");
    expect(markup).toContain("View document");
    expect(markup).toContain('aria-expanded="false"');
    expect(markup).not.toContain("<pre>");
  });

  it.each([
    {
      target: { kind: "existing", providerCode: claim.provider_code, externalClaimId: claim.external_claim_id },
      label: "Loading claim…",
    },
    { target: { kind: "batch", batchId: claim.batch_id }, label: "Loading submitted batch…" },
  ] as const)("shows $label during a $target.kind lookup", ({ target, label }) => {
    // Given a lookup target without loaded data
    // When its inspector opens
    const markup = renderToStaticMarkup(<Inspector onClose={onClose} target={target} />);

    // Then it shows the loading state for that target
    expect(markup).toContain(label);
  });
});

it.each([
  ["JPY", 125, /^JPY\s125$/],
  ["USD", Number.MAX_SAFE_INTEGER, /^USD\s90,071,992,547,409\.91$/],
  ["KWD", Number.MAX_SAFE_INTEGER, /^KWD\s9,007,199,254,740\.991$/],
] as const)("formats %s without rounding minor units", (currency, amount, expected) => {
  // Given the supplied currency and amount in minor units
  // When the amount is formatted for en-US
  const formatted = formatAmount(amount, currency, "en-US");

  // Then every minor unit is represented exactly
  expect(formatted).toMatch(expected);
});
