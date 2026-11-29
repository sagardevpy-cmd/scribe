import { execSync } from "node:child_process";
import { expect, test } from "@playwright/test";
import { uniqueSuffix } from "./helpers";

const otpCommand = process.env.E2E_OTP_FROM_LOG_CMD;

test.describe("phone login and onboarding", () => {
  test.skip(!otpCommand, "E2E_OTP_FROM_LOG_CMD is not set, so the DEV OTP cannot be read from server logs; real SMS login is not exercised.");

  test("request OTP, verify, onboard with explicit charges, open the workspace", async ({ page, request }) => {
    const config = (await (await request.get("/api/config")).json()) as { providers: { sms: { configured: boolean; provider: string | null } } };
    test.skip(!config.providers.sms.configured, "SMS provider is not configured on this server.");

    const local = `98${String(Date.now()).slice(-8)}`;
    await page.goto("/login");
    await page.getByLabel("Mobile number").fill(local);
    await page.getByRole("button", { name: "Send code" }).click();
    await expect(page.getByRole("heading", { name: "Enter the code" })).toBeVisible();

    await page.getByLabel("6-digit code").fill("000000");
    await page.getByRole("button", { name: "Verify and continue" }).click();
    await expect(page.getByText("That code did not work")).toBeVisible();

    let code = "";
    for (let attempt = 0; attempt < 10 && !code; attempt += 1) {
      const out = execSync(otpCommand!, { encoding: "utf8", env: { ...process.env, E2E_PHONE: `+91${local}` } });
      code = [...out.matchAll(/\b(\d{6})\b/g)].at(-1)?.[1] ?? "";
      if (!code) await page.waitForTimeout(500);
    }
    expect(code, "OTP command printed a 6-digit code").toMatch(/^\d{6}$/);
    await page.getByLabel("6-digit code").fill(code);
    await page.getByRole("button", { name: "Verify and continue" }).click();

    await page.waitForURL(/\/onboarding$/);
    const business = `E2E Traders ${uniqueSuffix()}`;
    await page.getByLabel("Business name").fill(business);
    await page.getByLabel("Mandi or city").fill("Azadpur, Delhi");
    await page.getByRole("button", { name: "Continue" }).click();

    await page.getByRole("radio", { name: /Commission agent/ }).check();
    await page.getByRole("button", { name: "Continue" }).click();

    await page.getByRole("button", { name: "Continue" }).click();
    await expect(page.locator("#commission_payer-error")).toContainText("Choose who pays commission");
    await page.getByRole("radio", { name: "Farmer pays" }).first().check();
    await page.getByLabel("Farmer’s percent").fill("6");
    await page.getByRole("radio", { name: "No labour charge (zero)" }).check();
    await page.getByRole("radio", { name: "Amount confirmed for each lot" }).check();
    await page.getByRole("group", { name: "Who pays transport?" }).getByRole("radio", { name: "Farmer pays" }).check();
    await page.getByRole("button", { name: "Continue" }).click();

    await page.getByRole("radio", { name: /हिन्दी/ }).check();
    await page.getByLabel("Day-close reminder time").fill("20:00");
    await page.getByRole("button", { name: "Continue" }).click();

    await expect(page.getByRole("listitem").filter({ hasText: "Commission 6% paid by the farmer" })).toBeVisible();
    await expect(page.getByRole("listitem").filter({ hasText: "No labour charge (zero)" })).toBeVisible();
    await page.getByRole("button", { name: "Create business" }).click();

    await page.waitForURL(/\/w\/[^/]+$/);
    await expect(page.getByTestId("business-name")).toHaveText(business);
    await expect(page.getByTestId("sample-banner")).toHaveCount(0);
  });
});
