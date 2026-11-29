import { expect, test, type Page } from "@playwright/test";
import { openSample } from "./helpers";
import { routeAvailable } from "./s2-helpers";

// Real MediaRecorder capture using Chromium's fake audio device (synthetic input; does not satisfy the real-device gate S2-12).
test.use({
  launchOptions: { args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"] },
  permissions: ["microphone"],
});

test.beforeEach(async ({ page, browserName }) => {
  test.skip(browserName !== "chromium", "Fake media device flags are Chromium-only");
  await page.addInitScript(() => {
    const w = window as unknown as { __tsStreams: MediaStream[] };
    w.__tsStreams = [];
    const md = navigator.mediaDevices;
    const original = md.getUserMedia.bind(md);
    md.getUserMedia = async (c?: MediaStreamConstraints) => {
      const s = await original(c);
      w.__tsStreams.push(s);
      return s;
    };
  });
});

async function trackStates(page: Page): Promise<string[]> {
  return page.evaluate(() =>
    (window as unknown as { __tsStreams: MediaStream[] }).__tsStreams.flatMap((s) => s.getTracks().map((t) => t.readyState)),
  );
}

async function startRecording(page: Page) {
  await page.getByTestId("record-toggle").click();
  await expect(page.getByTestId("record-toggle")).toHaveAttribute("aria-pressed", "true");
  await expect.poll(() => trackStates(page)).toEqual(["live"]);
}

test("records about 2 seconds, plays back, uploads and shows processing timeline", async ({ page }) => {
  const ws = await openSample(page);
  await page.goto(`/w/${ws}/assistant`);
  await expect(page.getByTestId("record-elapsed")).toContainText("/ 0:30");
  await startRecording(page);
  await expect(page.getByText(/seconds left/)).toBeVisible();
  await page.waitForTimeout(2_200);
  await expect(page.getByTestId("record-elapsed")).not.toHaveText(/^0:00/);
  await page.getByTestId("record-toggle").click();
  await expect(page.getByTestId("recording-ready")).toContainText("not sent yet");
  await expect(page.getByTestId("too-long-warning")).toHaveCount(0);
  await expect.poll(() => trackStates(page)).toEqual(["ended"]);

  test.skip(!(await routeAvailable(page, ws, "POST", "/api/messages/audio")), "POST /api/messages/audio is not deployed on this stack");
  const upload = page.waitForResponse((r) => r.url().endsWith("/api/messages/audio") && r.request().method() === "POST");
  await page.getByTestId("send-recording").click();
  const res = await upload;
  expect(res.status(), await res.text()).toBe(202);
  await expect(page.getByTestId("job-timeline").first()).toBeVisible();
  await expect(page.getByTestId("job-timeline").first().getByText("Received")).toBeVisible();
  await expect(page.getByText("Saved", { exact: true })).toHaveCount(0);
});

test("WEB-17: microphone track is released after cancel", async ({ page }) => {
  const ws = await openSample(page);
  await page.goto(`/w/${ws}/assistant`);
  await startRecording(page);
  await page.getByRole("button", { name: "Cancel recording" }).click();
  await expect.poll(() => trackStates(page)).toEqual(["ended"]);
  await expect(page.getByTestId("recording-ready")).toHaveCount(0);
});

test("WEB-17: microphone track is released when leaving the screen mid-recording", async ({ page }) => {
  const ws = await openSample(page);
  await page.goto(`/w/${ws}/assistant`);
  await startRecording(page);
  await page.getByRole("link", { name: "Home" }).filter({ visible: true }).first().click();
  await expect(page.getByTestId("home-speak")).toBeVisible();
  await expect.poll(() => trackStates(page)).toEqual(["ended"]);
});

test("D16: a note longer than 30 seconds is not trimmed; it is uploaded to be kept and the server marks it too long", async ({ page }) => {
  test.setTimeout(180_000);
  const ws = await openSample(page);
  await page.goto(`/w/${ws}/assistant`);
  await startRecording(page);
  await expect(page.getByTestId("over-limit-live")).toBeVisible({ timeout: 40_000 });
  await expect(page.getByTestId("record-toggle")).toHaveAttribute("aria-pressed", "true");
  await page.waitForTimeout(1_500);
  await page.getByTestId("record-toggle").click();
  await expect(page.getByTestId("too-long-warning")).toContainText("It will be kept but not processed");
  await expect(page.getByTestId("recording-ready")).toContainText(/Recorded 0:3[1-9]/);
  await expect(page.getByTestId("send-recording")).toHaveText(/will not be processed/);
  await expect.poll(() => trackStates(page)).toEqual(["ended"]);

  test.skip(!(await routeAvailable(page, ws, "POST", "/api/messages/audio")), "POST /api/messages/audio is not deployed on this stack");
  const upload = page.waitForResponse((r) => r.url().endsWith("/api/messages/audio") && r.request().method() === "POST");
  await page.getByTestId("send-recording").click();
  expect((await upload).status()).toBe(202);
  await expect(page.getByText("Too long: record a shorter note")).toBeVisible({ timeout: 90_000 });
  await expect(page.getByTestId("job-draft")).toHaveCount(0);
});
