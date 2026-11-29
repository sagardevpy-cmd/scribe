import { expect, test } from "@playwright/test";
import { expectNoHorizontalOverflow, openSample } from "./helpers";

test("real stack: a queued recording survives reload and offline, shows honest state, and warns before sign-out", async ({ page, context }) => {
  const ws = await openSample(page);
  let uploadAttempts = 0;
  let offline = false;
  await page.route("**/api/messages/audio", async (route) => {
    if (offline) return route.abort("internetdisconnected");
    uploadAttempts += 1;
    await route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ error: { code: "provider_unavailable", message: "Simulated outage" } }) });
  });
  const userId = await page.evaluate(async () => ((await (await fetch("/api/auth/me", { credentials: "include" })).json()) as { user: { id: string } }).user.id);

  await page.goto(`/w/${ws}/offline`);
  await expect(page.getByTestId("queue-empty")).toBeVisible();

  // Insert while online; navigation under context.setOffline skips route interception (see s4-offline-mocked.spec.ts).
  await page.evaluate(
    async ({ userId, ws }) => {
      const db = await new Promise<IDBDatabase>((resolve, reject) => {
        const req = indexedDB.open("tradescribe-offline", 1);
        req.onupgradeneeded = () => req.result.createObjectStore("recordings", { keyPath: "id" });
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => reject(req.error ?? new Error("indexedDB open failed"));
      });
      const now = new Date().toISOString();
      await new Promise<void>((resolve, reject) => {
        const tx = db.transaction("recordings", "readwrite");
        tx.objectStore("recordings").put({
          id: "e2e-offline-1",
          clientRequestId: "e2e-offline-1",
          scope: `${userId}:${ws}`,
          userId,
          workspaceId: ws,
          blob: new Blob([new Uint8Array(64)], { type: "audio/webm" }),
          mimeType: "audio/webm",
          durationMs: 1200,
          createdAt: now,
          updatedAt: now,
          state: "queued",
          attempts: 0,
          lastError: null,
          sourceId: null,
          jobId: null,
          conversationId: null,
          draftId: null,
        });
        tx.oncomplete = () => resolve();
        tx.onerror = () => reject(tx.error ?? new Error("indexedDB write failed"));
      });
      db.close();
    },
    { userId, ws },
  );
  await page.reload();
  const item = page.getByTestId("queue-item");
  await expect(item).toHaveCount(1);
  await expect(item).toContainText("Simulated outage");
  await expect(item.getByTestId("queue-state")).toHaveText("Waiting to send");
  expect(uploadAttempts).toBeGreaterThan(0);

  await context.setOffline(true);
  offline = true;
  const before = uploadAttempts;
  await page.getByRole("button", { name: "Send now" }).click();
  await expect(item).toContainText("No connection");
  await expect(item.getByTestId("queue-state")).toHaveText("Waiting to send");
  expect(uploadAttempts).toBe(before);
  offline = false;
  await context.setOffline(false);
  await expect(page.getByTestId("last-sync")).not.toContainText("not yet");
  await expect(page.getByText(/saved only after you confirm/)).toBeVisible();
  await expectNoHorizontalOverflow(page);

  await page.goto(`/w/${ws}/more`);
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("alertdialog")).toContainText("not been sent");
  await page.getByRole("button", { name: "Stay signed in" }).click();
  await expect(page.getByRole("alertdialog")).toHaveCount(0);
});
