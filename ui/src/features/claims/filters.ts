import type { ClaimFilters } from "../../api";

export type FilterDraft = {
  provider: string;
  externalId: string;
  policyNumber: string;
  fromDate: string;
  toDate: string;
};

export const emptyFilters: FilterDraft = {
  provider: "",
  externalId: "",
  policyNumber: "",
  fromDate: "",
  toDate: "",
};

function startOfLocalDate(date: string, daysAfter = 0): Date {
  const [year, month, day] = date.split("-").map(Number);
  const local = new Date(0);
  local.setHours(0, 0, 0, 0);
  local.setFullYear(year, month - 1, day + daysAfter);
  return local;
}

export function buildClaimFilters(draft: FilterDraft): ClaimFilters {
  if (draft.fromDate && draft.toDate && draft.fromDate > draft.toDate) {
    throw new Error("The end date must be on or after the start date.");
  }
  const from = draft.fromDate ? startOfLocalDate(draft.fromDate) : undefined;
  const to = draft.toDate ? startOfLocalDate(draft.toDate, 1) : undefined;
  if (from && to && from >= to) {
    throw new Error("The date range has no time in your local timezone.");
  }

  // The API normalizes nonblank identifiers. Preserve every character for that validation.
  return {
    ...(draft.provider && { provider_code: draft.provider }),
    ...(/\P{White_Space}/u.test(draft.externalId) && { external_claim_id: draft.externalId }),
    ...(/\P{White_Space}/u.test(draft.policyNumber) && { policy_number: draft.policyNumber }),
    // Bounds outside the API year range cannot exclude any stored timestamp.
    ...(from && from.getUTCFullYear() >= 1 && { submitted_from: from.toISOString() }),
    ...(to && to.getUTCFullYear() <= 9999 && { submitted_to: to.toISOString() }),
  };
}
