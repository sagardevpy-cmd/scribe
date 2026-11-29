import { expect, test } from "@playwright/test";
import { expectNoHorizontalOverflow } from "./helpers";

test("landing shows TradeScribe, provider status and both entry choices", async ({ page, request }) => {
  const config = (await (await request.get("/api/config")).json()) as { providers: { sms: { configured: boolean } } };

  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: "TradeScribe" })).toBeVisible();

  const status = page.getByTestId("provider-status");
  await expect(status).toBeVisible();
  await expect(status).toContainText("SMS sign-in");
  await expect(status).toContainText(config.providers.sms.configured ? "Ready" : "Not set up");

  await expect(page.getByRole("button", { name: "Try the sample workspace" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Sign in with your phone" })).toBeVisible();
  if (config.providers.sms.configured) {
    await expect(page.getByRole("link", { name: "Sign in with your phone" })).toBeVisible();
  } else {
    await expect(page.getByText("Phone sign-in is not available yet")).toBeVisible();
    await expect(page.getByRole("link", { name: "Sign in with your phone" })).toHaveCount(0);
  }
  await expectNoHorizontalOverflow(page);
});
