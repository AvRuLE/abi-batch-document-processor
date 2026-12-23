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

  it("shows claim metadata with document loading opt-in and original batch navigation", () => {
    const markup = renderToStaticMarkup(<Inspector target={{ kind: "claim", claim }} onClose={onClose} />);
    for (const value of ["Claim details", claim.external_claim_id, claim.policy_number, "In progress", claim.batch_id]) {
      expect(markup).toContain(value);
    }
    expect(markup).toContain("View original batch");
    expect(markup).toContain("View document");
    expect(markup).toContain('aria-expanded="false"');
    expect(markup).not.toContain("<pre>");
  });

  it("shows a loading state while looking up a duplicate or submitted batch", () => {
    const existing = renderToStaticMarkup(<Inspector onClose={onClose}
      target={{ kind: "existing", providerCode: claim.provider_code, externalClaimId: claim.external_claim_id }} />);
    const batch = renderToStaticMarkup(<Inspector onClose={onClose}
      target={{ kind: "batch", batchId: claim.batch_id }} />);
    expect(existing).toContain("Loading claim…");
    expect(batch).toContain("Loading submitted batch…");
  });
});

it("formats zero, two and three currency decimal places without rounding safe integers", () => {
  expect(formatAmount(125, "JPY", "en-US")).toMatch(/^JPY\s125$/);
  expect(formatAmount(Number.MAX_SAFE_INTEGER, "USD", "en-US"))
    .toMatch(/^USD\s90,071,992,547,409\.91$/);
  expect(formatAmount(Number.MAX_SAFE_INTEGER, "KWD", "en-US"))
    .toMatch(/^KWD\s9,007,199,254,740\.991$/);
});
