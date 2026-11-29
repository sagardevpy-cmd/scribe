import { expect, test } from "@playwright/test";
import { openSample } from "./helpers";
import { routeAvailable } from "./s2-helpers";

// Real MediaRecorder capture using Chromium's fake audio device (synthetic input; does not satisfy the real-device gate S2-12).
test.use({
  launchOptions: { args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"] },
  permissions: ["microphone"],
});

test("records about 2 seconds, plays back, uploads and shows processing timeline", async ({ page, browserName }) => {
  test.skip(browserName !== "chromium", "Fake media device flags are Chromium-only");
  const ws = await openSample(page);
  await page.goto(`/w/${ws}/assistant`);
  await page.getByTestId("record-toggle").click();
  await expect(page.getByTestId("record-toggle")).toHaveAttribute("aria-pressed", "true");
  await page.waitForTimeout(2_200);
  await expect(page.getByTestId("record-elapsed")).not.toHaveText(/^0:00/);
  await page.getByTestId("record-toggle").click();
  await expect(page.getByTestId("recording-ready")).toContainText("not sent yet");

  const available = await routeAvailable(page, ws, "POST", "/api/messages/audio");
  test.skip(!available, "POST /api/messages/audio is not deployed on this stack; capture verified up to upload");
  const upload = page.waitForResponse((r) => r.url().endsWith("/api/messages/audio") && r.request().method() === "POST");
  await page.getByTestId("send-recording").click();
  const res = await upload;
  expect(res.status(), await res.text()).toBe(202);
  await expect(page.getByTestId("job-timeline").first()).toBeVisible();
  await expect(page.getByTestId("job-timeline").first().getByText("Received")).toBeVisible();
  await expect(page.getByText("Saved", { exact: true })).toHaveCount(0);
});
