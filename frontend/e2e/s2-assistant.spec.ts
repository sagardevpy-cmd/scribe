import { expect, test } from "@playwright/test";
import { openSample } from "./helpers";
import { createLot, routeAvailable } from "./s2-helpers";

const GOLDEN = "Ramesh ka tamatar, barah crate, teen sau chalees, Salim bhai, udhaar";

test("typed Hinglish sale reaches a draft or a clarification (live model)", async ({ page }) => {
  test.setTimeout(150_000);
  const ws = await openSample(page);
  const config = await page.evaluate(async () => (await (await fetch("/api/config")).json()) as { providers: { model: { configured: boolean } } });
  test.skip(!config.providers.model.configured, "Language model is not configured on this server (/api/config providers.model.configured=false)");
  test.skip(!(await routeAvailable(page, ws, "POST", "/api/messages/text")), "POST /api/messages/text is not deployed on this stack");
  await createLot(page, ws);

  await page.getByTestId("home-speak").click();
  await expect(page.getByRole("heading", { level: 1, name: "Speak" })).toBeVisible();
  await page.getByLabel("What happened?").fill(GOLDEN);
  await page.getByRole("button", { name: "Send", exact: true }).click();

  const card = page.getByTestId("job-timeline").first();
  await expect(card).toBeVisible();
  await expect(page.getByText("Complete entries are recorded automatically; if anything is missing you will be asked.").first()).toBeVisible();
  // D41 outcomes: a recorded table, a question, a waiting draft, or a visible failure. Never a silent success.
  const outcome = page
    .getByTestId("recorded")
    .or(page.getByTestId("clarification"))
    .or(page.getByTestId("job-draft"))
    .or(page.getByText("This note could not be processed"));
  await expect(outcome.first()).toBeVisible({ timeout: 120_000 });
  test.info().annotations.push({ type: "outcome", description: (await outcome.first().innerText()).slice(0, 300) });
  if (await page.getByTestId("recorded").count()) {
    const row = page.locator('[data-testid="recorded-row"], [data-testid="recorded-card"]').first();
    await expect(row).toContainText(/Sale/);
    await expect(row.getByTestId("recorded-undo")).toBeVisible();
  } else if (await page.getByTestId("job-draft").count()) {
    await expect(page.getByTestId("job-draft").first().getByTestId("draft-confirm")).toHaveCount(0);
  }
});

test("microphone denied falls back to typed entry (synthetic getUserMedia rejection)", async ({ page }) => {
  await page.addInitScript(() => {
    const md = navigator.mediaDevices as MediaDevices | undefined;
    if (md) md.getUserMedia = () => Promise.reject(new DOMException("denied", "NotAllowedError"));
  });
  const ws = await openSample(page);
  await page.goto(`/w/${ws}/assistant`);
  await page.getByTestId("record-toggle").click();
  await expect(page.getByText("Microphone permission is blocked")).toBeVisible();
  await expect(page.getByLabel("What happened?")).toBeVisible();
});

test("sample workspace: picker sends a labelled fictional sample input that appears in the conversation timeline", async ({ page }) => {
  const ws = await openSample(page);
  test.skip(!(await routeAvailable(page, ws, "GET", "/api/messages/samples")), "Sample input routes are not deployed on this stack");
  await page.goto(`/w/${ws}/assistant`);
  await expect(page.getByRole("heading", { name: "Try a sample input" })).toBeVisible();
  await expect(page.getByText("Fictional sample input — sent as typed text")).toBeVisible();
  await page.getByRole("button", { name: "Send this sample input" }).first().click();
  await expect(page.getByTestId("job-timeline").first()).toBeVisible();
  const timeline = page.getByTestId("conversation-timeline");
  await expect(timeline).toBeVisible({ timeout: 20_000 });
  await expect(timeline.getByTestId("sample-input-label").first()).toHaveText("Fictional sample input");
});

test.describe("WEB-06 capture fallbacks (synthetic browser stubs)", () => {
  test("no mediaDevices API: recording disabled, typed entry offered", async ({ page }) => {
    await page.addInitScript(() => {
      Object.defineProperty(navigator, "mediaDevices", { value: undefined, configurable: true });
    });
    const ws = await openSample(page);
    await page.goto(`/w/${ws}/assistant`);
    await expect(page.getByTestId("record-toggle")).toBeDisabled();
    await expect(page.getByText("Recording is not available in this browser. Type the sale below.")).toBeVisible();
    await expect(page.getByLabel("What happened?")).toBeEditable();
  });

  test("MediaRecorder unsupported: recording disabled, typed entry offered", async ({ page }) => {
    await page.addInitScript(() => {
      Object.defineProperty(window, "MediaRecorder", { value: undefined, configurable: true });
    });
    const ws = await openSample(page);
    await page.goto(`/w/${ws}/assistant`);
    await expect(page.getByTestId("record-toggle")).toBeDisabled();
    await expect(page.getByText("Recording is not available in this browser. Type the sale below.")).toBeVisible();
    await expect(page.getByLabel("What happened?")).toBeEditable();
  });

  test("no microphone device: clear message and typed entry", async ({ page }) => {
    await page.addInitScript(() => {
      const md = navigator.mediaDevices as MediaDevices | undefined;
      if (md) md.getUserMedia = () => Promise.reject(new DOMException("none", "NotFoundError"));
    });
    const ws = await openSample(page);
    await page.goto(`/w/${ws}/assistant`);
    await page.getByTestId("record-toggle").click();
    await expect(page.getByText("No microphone found")).toBeVisible();
    await expect(page.getByLabel("What happened?")).toBeEditable();
  });
});
