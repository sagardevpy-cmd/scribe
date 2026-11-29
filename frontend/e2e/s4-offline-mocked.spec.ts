import { expect, test, type Page } from "@playwright/test";

// MOCKED API: every /api call is answered by page.route, so this runs without a backend or a sample session.
const WS = "00000000-0000-4000-8000-000000000001";
const USER = "00000000-0000-4000-8000-000000000002";

interface MockState {
  uploads: { clientRequestId: string | null }[];
  uploadStatus: number;
  offline?: boolean;
}

async function mockApi(page: Page, state: MockState) {
  await page.context().addCookies([{ name: "ts_csrf", value: "mock-csrf", url: new URL(page.url() === "about:blank" ? "http://localhost" : page.url()).origin }]).catch(() => undefined);
  await page.context().route("**/api/**", async (route) => {
    const req = route.request();
    // Playwright fulfils routed requests even under context.setOffline, so offline is mirrored here.
    if (state.offline) return route.abort("internetdisconnected");
    const path = new URL(req.url()).pathname;
    const json = (status: number, body: unknown) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (path === "/api/config")
      return json(200, { app_env: "test", providers: { sms: { configured: false, provider: null, label: "" }, speech: { configured: true }, model: { configured: true }, whatsapp: { configured: false } }, sample_mode_available: false });
    if (path === "/api/auth/me")
      return json(200, {
        user: { id: USER, display_name: "Mock Owner", phone_masked: "+91 ••••• 00000", preferred_language: "en", is_sample: false },
        memberships: [{ membership_id: "m1", workspace_id: WS, workspace_name: "Mock Traders", role_preset: "owner", capabilities: ["close_day", "manage_staff"], is_sample: false }],
      });
    if (path === `/api/workspaces/${WS}`) return json(404, { error: { code: "not_found", message: "Not found." } });
    if (path === "/api/notifications") return json(200, { items: [], unread_count: 0 });
    if (path === "/api/business-days/current") return json(200, { business_date: "2026-11-29", status: "open", closed_at: null });
    if (path === "/api/messages/audio") {
      const body = req.postDataBuffer()?.toString("latin1") ?? "";
      const id = /name="client_request_id"\r\n\r\n([^\r]+)/.exec(body)?.[1] ?? null;
      state.uploads.push({ clientRequestId: id });
      if (state.uploadStatus === 202)
        return json(202, { source_id: "src-1", job_id: "job-1", conversation_id: "conv-1", state: "received" });
      return json(state.uploadStatus, { error: { code: "provider_unavailable", message: "Simulated outage" } });
    }
    if (path === "/api/jobs/job-1") return json(200, { job_id: "job-1", source_id: "src-1", conversation_id: "conv-1", kind: "audio", stage: "received", state: "processing", draft_ids: [] });
    return json(404, { error: { code: "not_found", message: `mock: no handler for ${path}` } });
  });
}

async function putQueued(page: Page, id: string) {
  await page.evaluate(
    async ({ id, USER, WS }) => {
      const db = await new Promise<IDBDatabase>((resolve, reject) => {
        const req = indexedDB.open("tradescribe-offline", 1);
        req.onupgradeneeded = () => req.result.createObjectStore("recordings", { keyPath: "id" });
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => reject(req.error ?? new Error("open failed"));
      });
      const now = new Date().toISOString();
      await new Promise<void>((resolve, reject) => {
        const tx = db.transaction("recordings", "readwrite");
        tx.objectStore("recordings").put({
          id, clientRequestId: id, scope: `${USER}:${WS}`, userId: USER, workspaceId: WS,
          blob: new Blob([new Uint8Array(64)], { type: "audio/webm" }), mimeType: "audio/webm", durationMs: 1200,
          createdAt: now, updatedAt: now, state: "queued", attempts: 0, lastError: null,
          sourceId: null, jobId: null, conversationId: null, draftId: null,
        });
        tx.oncomplete = () => resolve();
        tx.onerror = () => reject(tx.error ?? new Error("write failed"));
      });
      db.close();
    },
    { id, USER, WS },
  );
}

// Note: after reload/goto under context.setOffline(true), the page's later requests skipped Playwright route
// interception (observed: the upload reached the real proxy instead of the mock). So the app is reloaded while
// online with a failing upload route, and offline is exercised without navigation.
test("mocked API: queued recording survives reload and offline, retries with the same client_request_id, never claims saved", async ({ page, context }) => {
  const state: MockState = { uploads: [], uploadStatus: 503 };
  await mockApi(page, state);
  await page.goto(`/w/${WS}/offline`);
  await expect(page.getByTestId("queue-empty")).toBeVisible();

  await putQueued(page, "req-offline-1");
  await page.reload();
  const item = page.getByTestId("queue-item");
  await expect(item).toHaveCount(1);
  await expect(item).toContainText("Simulated outage");
  await expect(item.getByTestId("queue-state")).toHaveText("Waiting to send");
  expect(state.uploads.length).toBeGreaterThan(0);

  await context.setOffline(true);
  state.offline = true;
  await expect(page.getByTestId("offline-status")).toContainText("You are offline");
  const before = state.uploads.length;
  await page.getByRole("button", { name: "Send now" }).click();
  await expect(item).toContainText("No connection");
  await expect(item.getByTestId("queue-state")).toHaveText("Waiting to send");
  expect(state.uploads.length).toBe(before);

  state.offline = false;
  await context.setOffline(false);
  state.uploadStatus = 202;
  await page.getByRole("button", { name: "Send now" }).click();
  await expect(item.getByTestId("queue-state")).toHaveText(/Received|Processing/);
  expect(state.uploads.every((u) => u.clientRequestId === "req-offline-1")).toBe(true);
  await expect(item.getByTestId("queue-state")).not.toHaveText("Saved");

  await page.goto(`/w/${WS}/more`);
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("alertdialog")).toHaveCount(0);
});

test("mocked API: rejected upload is shown as not sent and blocks silent sign-out", async ({ page }) => {
  const state: MockState = { uploads: [], uploadStatus: 409 };
  await mockApi(page, state);
  await page.goto(`/w/${WS}/offline`);
  await putQueued(page, "req-conflict-1");
  await page.reload();
  const item = page.getByTestId("queue-item");
  await expect(item.getByTestId("queue-state")).toHaveText("Not sent");
  await page.goto(`/w/${WS}/more`);
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("alertdialog")).toContainText("not been sent");
  await page.getByRole("button", { name: "Stay signed in" }).click();
  await expect(page.getByRole("alertdialog")).toHaveCount(0);
});
