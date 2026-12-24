import { randomUUID } from "node:crypto";
import { expect, test, type Page, type Response } from "@playwright/test";
import { batchSubmissionSchema, type BatchReceipt, type ClaimInput } from "../src/api/contracts";

test.use({ timezoneId: "UTC" });

function syntheticClaim(label: string, provider: ClaimInput["provider_code"] = "AXA"): ClaimInput {
  const suffix = randomUUID();
  return {
    provider_code: provider,
    external_claim_id: `e2e-${label}-${suffix}`,
    policy_number: `e2e-policy-${suffix}`,
    claimant_name: "Synthetic Reviewer Claim",
    claim_type: "MOTOR",
    currency: "GBP",
    claimed_amount_minor_units: 1250,
    received_at: "2025-01-15T12:30:00.000Z",
    document_text: `Synthetic claim notes (${label})\n  Supporting details: ${suffix}\n`,
  };
}

function isBatchResponse(response: Response) {
  return response.request().method() === "POST" && new URL(response.url()).pathname === "/api/v1/batches";
}

async function submitPreview(page: Page) {
  const [response] = await Promise.all([
    page.waitForResponse(isBatchResponse),
    page.getByRole("button", { name: "Submit batch", exact: true }).click(),
  ]);
  return response;
}

async function openJsonImport(page: Page) {
  await page.getByRole("tab", { name: "Submit batch" }).click();
  await page.getByRole("button", { name: "JSON import" }).click();
}

async function previewBatch(page: Page) {
  await page.getByRole("button", { name: "Preview batch" }).click();
  await expect(page.getByRole("heading", { name: "Review batch" })).toBeVisible();
}

async function pastePreview(page: Page, body: string) {
  await page.getByLabel("Batch JSON").fill(body);
  await previewBatch(page);
}

test("a reviewer can submit a JSON file and inspect the accepted batch", async ({ page }) => {
  // Given a two-claim JSON file
  const zurich = syntheticClaim("upload-zurich", "ZURICH");
  const axa = syntheticClaim("upload-axa");
  const body = JSON.stringify({ claims: [zurich, axa] }, null, 2);

  // When the reviewer opens JSON import
  await page.goto("/");
  await openJsonImport(page);

  // Then the empty editor shows a valid example batch as a placeholder
  const editor = page.getByLabel("Batch JSON");
  await expect(editor).toHaveValue("");
  const placeholder = await editor.getAttribute("placeholder");
  const example = batchSubmissionSchema.parse(JSON.parse(placeholder ?? ""));
  expect(example.claims).toHaveLength(1);

  // When the reviewer loads the file
  await page.getByLabel("Upload JSON file").setInputFiles({
    name: "synthetic-claims.json",
    mimeType: "application/json",
    buffer: Buffer.from(body),
  });

  // Then the form shows the original JSON
  await expect(page.getByRole("status")).toContainText("Loaded synthetic-claims.json.");
  await expect(editor).toHaveValue(body);

  // When the reviewer previews the file
  await previewBatch(page);

  // Then the preview shows the claim
  await expect(page.getByText(zurich.external_claim_id, { exact: true })).toBeVisible();

  // When the reviewer submits the preview
  const submitted = await submitPreview(page);

  // Then the API accepts the original JSON and confirms both claims
  expect(submitted.status()).toBe(201);
  expect(submitted.request().postData()).toBe(body);
  const receipt: BatchReceipt = await submitted.json();
  await expect(page.getByRole("heading", { name: "Batch submitted" })).toBeVisible();
  await expect(page.getByRole("status")).toContainText("2 claims accepted");

  // When the reviewer opens the submitted batch
  await page.getByRole("button", { name: "View submitted batch" }).click();

  // Then the batch lists both accepted claims
  const batch = page.getByRole("dialog", { name: "Submitted batch" });
  await expect(batch.getByText(receipt.batch_id, { exact: true })).toBeVisible();
  await expect(batch.getByRole("list").getByRole("button")).toHaveText([
    axa.external_claim_id,
    zurich.external_claim_id,
  ]);
});

test("a duplicate submission preserves the draft and links to the stored claim", async ({ page }) => {
  // Given one claim already belongs to an accepted batch
  const original = syntheticClaim("duplicate");
  const newClaim = syntheticClaim("duplicate-companion");
  await page.goto("/");
  await openJsonImport(page);
  await pastePreview(page, JSON.stringify({ claims: [original] }));
  const submitted = await submitPreview(page);
  expect(submitted.status()).toBe(201);
  const receipt: BatchReceipt = await submitted.json();
  await page.getByRole("button", { name: "Start another batch" }).click();

  // When another batch contains that claim and a new claim
  const draft = JSON.stringify({
    claims: [newClaim, { ...original, document_text: "Unsaved replacement document" }],
  }, null, 2);
  await pastePreview(page, draft);
  const rejected = await submitPreview(page);

  // Then the batch is rejected and the issue identifies the duplicate
  expect(rejected.status()).toBe(409);
  expect(await rejected.json()).toMatchObject({
    code: "DUPLICATE_CLAIMS",
    errors: [{ code: "CLAIM_ALREADY_EXISTS", claim_index: 1 }],
  });

  const issue = page.getByRole("alert");
  await expect(issue).toContainText("Claim 2");

  // When the reviewer follows the duplicate link
  await issue.getByRole("button", { name: "View existing claim" }).click();

  // Then the stored claim is available and the document stays hidden
  const claim = page.getByRole("dialog", { name: "Claim details" });
  await expect(claim.getByText(original.external_claim_id, { exact: true })).toBeVisible();
  const document = claim.getByRole("region", { name: "Document text" });
  await expect(document).toBeHidden();

  // When the reviewer requests the document
  const [retrieved] = await Promise.all([
    page.waitForResponse((response) =>
      /^\/api\/v1\/claims\/[^/]+\/document$/.test(new URL(response.url()).pathname),
    ),
    claim.getByRole("button", { name: "View document" }).click(),
  ]);

  // Then the original stored document appears
  expect(retrieved.status()).toBe(200);
  expect(await retrieved.json()).toMatchObject({ document_text: original.document_text });
  await expect(document).toContainText("Supporting details");

  // When the reviewer follows the original batch link
  await claim.getByRole("button", { name: "View original batch" }).click();

  // Then the original batch contains only the stored claim
  const batch = page.getByRole("dialog", { name: "Submitted batch" });
  await expect(batch.getByText(receipt.batch_id, { exact: true })).toBeVisible();
  await expect(batch.getByRole("list").getByRole("button")).toHaveText([original.external_claim_id]);

  // When the reviewer returns to the rejected batch
  await batch.getByRole("button", { name: "Close" }).click();

  // Then the issue and the original editable draft are still available
  await expect(issue).toContainText("Claim 2");
  await page.getByRole("button", { name: "Edit batch" }).click();
  await expect(page.getByLabel("Batch JSON")).toHaveValue(draft);

  // When the reviewer searches for the new claim
  await page.getByRole("tab", { name: "Claims", exact: true }).click();
  await page.getByLabel("External claim ID").fill(newClaim.external_claim_id);
  await page.getByRole("button", { name: "Apply filters" }).click();

  // Then the new claim was never stored and the draft remains intact
  await expect(page.getByText("No claims match these filters")).toBeVisible();
  await page.getByRole("tab", { name: "Submit batch" }).click();
  await expect(page.getByLabel("Batch JSON")).toHaveValue(draft);
});

test("a decimal amount rejected by the API leaves the original JSON editable", async ({ page }) => {
  // Given a decimal token that the JSON preview reads as an integer
  const input = syntheticClaim("validation");
  const body = JSON.stringify({ claims: [input] }).replace(
    '"claimed_amount_minor_units":1250',
    '"claimed_amount_minor_units":1250.0',
  );
  await page.goto("/");
  await openJsonImport(page);
  await pastePreview(page, body);

  // When the reviewer submits the preview
  const rejected = await submitPreview(page);

  // Then the API error identifies the amount field and the editor keeps the source JSON
  expect(rejected.status()).toBe(422);
  expect(await rejected.json()).toMatchObject({
    code: "VALIDATION_ERROR",
    errors: [{ claim_index: 0, field: "claimed_amount_minor_units" }],
  });
  await expect(page.getByRole("alert")).toContainText(/Claim 1.*Claimed amount in minor units/);
  await page.getByRole("button", { name: "Edit batch" }).click();
  await expect(page.getByLabel("Batch JSON")).toHaveValue(body);
});

test("retrying after a lost response retrieves the original receipt with the same key", async ({ page }) => {
  // Given a preview whose first submission will commit but lose its response
  const input = syntheticClaim("retry");
  const body = JSON.stringify({ claims: [input] }, null, 2);
  await page.goto("/");
  await openJsonImport(page);
  await pastePreview(page, body);

  let committedReceipt: BatchReceipt | undefined;
  const batchRequests: { key: string | null; body: string | null }[] = [];
  await page.route("**/api/v1/batches", async (route) => {
    const request = route.request();
    if (request.method() !== "POST") {
      await route.continue();
      return;
    }
    batchRequests.push({ key: await request.headerValue("idempotency-key"), body: request.postData() });
    if (batchRequests.length === 1) {
      // Allow the real API to commit before simulating a connection failure in the browser.
      const committed = await route.fetch();
      expect(committed.status()).toBe(201);
      committedReceipt = await committed.json();
      await route.abort("connectionreset");
    } else {
      await route.continue();
    }
  });

  // When the reviewer submits the batch
  await page.getByRole("button", { name: "Submit batch", exact: true }).click();

  // Then the preview stays locked while the outcome is uncertain
  await expect(page.getByRole("alert")).toContainText("couldn’t confirm the outcome");
  await expect(page.getByRole("button", { name: "Edit batch" })).toBeHidden();
  await expect(page.getByText(input.external_claim_id, { exact: true })).toBeVisible();

  // When the reviewer retries the submission
  const [retried] = await Promise.all([
    page.waitForResponse(isBatchResponse),
    page.getByRole("button", { name: "Retry submission" }).click(),
  ]);

  // Then the retry sends the same body and key and receives the original receipt
  expect(retried.status()).toBe(200);
  expect(committedReceipt?.replayed).toBe(false);
  expect(await retried.json()).toEqual({ ...committedReceipt, replayed: true });
  expect(batchRequests).toHaveLength(2);
  expect(batchRequests[0]).toEqual({ key: expect.stringMatching(/^[\da-f-]{36}$/i), body });
  expect(batchRequests[1]).toEqual(batchRequests[0]);
  await expect(page.getByRole("heading", { name: "Batch already accepted" })).toBeVisible();
});

test("a manually entered claim appears when all history filters match", async ({ page }) => {
  // Given a claim entered through the manual form
  const input = syntheticClaim("manual", "AVIVA");
  await page.goto("/");
  await page.getByRole("tab", { name: "Submit batch" }).click();
  const form = page.getByRole("tabpanel", { name: "Submit batch" });
  const provider = form.getByRole("combobox", { name: "Provider", exact: true });
  await provider.fill("avi");
  await form.getByRole("option", { name: "AVIVA" }).click();
  await form.getByLabel("External claim ID").fill(input.external_claim_id);
  await form.getByLabel("Policy number").fill(input.policy_number);
  await form.getByLabel("Claimant name").fill(input.claimant_name);
  await form.getByLabel("Claim type").selectOption(input.claim_type);
  await form.getByLabel("Currency").selectOption(input.currency);
  await form.getByLabel("Claimed amount in minor units").fill(String(input.claimed_amount_minor_units));
  await form.getByLabel("Received at").fill(input.received_at.slice(0, -1));
  await form.getByLabel("Document text").fill(input.document_text);
  await previewBatch(page);

  // When the reviewer submits the preview
  const submitted = await submitPreview(page);

  // Then the API stores the entered data
  expect(submitted.status()).toBe(201);
  expect(submitted.request().postDataJSON()).toEqual({ claims: [input] });
  const receipt: BatchReceipt = await submitted.json();
  await expect(page.getByRole("heading", { name: "Batch submitted" })).toBeVisible();

  // When the reviewer applies filters with the wrong provider
  await page.getByRole("tab", { name: "Claims", exact: true }).click();
  const filters = page.getByRole("form", { name: "Filter claims" });
  await filters.getByLabel("Provider").selectOption("AXA");
  await filters.getByLabel("External claim ID").fill(input.external_claim_id);
  await filters.getByLabel("Policy number").fill(input.policy_number);
  const date = receipt.submitted_at.slice(0, 10);
  await filters.getByLabel("Submitted from").fill(date);
  await filters.getByLabel("Submitted through").fill(date);
  await filters.getByRole("button", { name: "Apply filters" }).click();

  // Then no claim matches
  await expect(page.getByText("No claims match these filters")).toBeVisible();

  // When the reviewer corrects the provider
  await filters.getByLabel("Provider").selectOption(input.provider_code);
  await filters.getByRole("button", { name: "Apply filters" }).click();

  // Then only the newly submitted claim matches
  const results = page.getByRole("table", { name: "Claims" });
  await expect(results.getByRole("rowheader")).toHaveCount(1);
  await expect(results.getByRole("button", { name: input.external_claim_id })).toBeVisible();
  await expect(results.getByRole("cell", { name: input.provider_code, exact: true })).toBeVisible();
});
