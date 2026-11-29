import { expect, test, type Page } from "@playwright/test";
import { E2E_PASSWORD, fillLogin, fillSignup, signupViaApi, uniqueEmail, whatsappEnabled } from "./auth-helpers";
import { expectNoHorizontalOverflow, uniqueSuffix } from "./helpers";
import { expectNoAxeViolations } from "./s2-helpers";

async function onboard(page: Page, business: string): Promise<void> {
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
}

async function signOutFromMore(page: Page, ws: string): Promise<void> {
  await page.goto(`/w/${ws}/more`);
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await page.waitForURL((url) => url.pathname === "/");
}

test.describe("email + password sign-up, onboarding and log-in (real backend)", () => {
  test("sign up, onboard, open workspace, sign out, log back in", async ({ page }) => {
    const email = uniqueEmail();
    await page.goto("/signup");
    await expect(page.getByRole("heading", { level: 1, name: "Create your free account" })).toBeVisible();
    await expect(page.getByLabel("Email address")).toHaveAttribute("autocomplete", "email");
    await expect(page.getByLabel("Create a password")).toHaveAttribute("autocomplete", "new-password");
    await expect(page.getByLabel("Create a password")).toHaveAttribute("type", "password");
    await page.getByRole("button", { name: "Show password" }).first().click();
    await expect(page.getByLabel("Create a password")).toHaveAttribute("type", "text");
    await page.getByRole("button", { name: "Hide password" }).first().click();
    await expect(page.getByLabel("Create a password")).toHaveAttribute("type", "password");
    await expect(page.getByText(/OTP|6-digit code|Mobile number/)).toHaveCount(0);

    // Client-side validation first.
    await page.getByLabel("Email address").fill("not-an-email");
    await page.getByLabel("Create a password").fill("short");
    await page.getByRole("button", { name: "Create account" }).click();
    await expect(page.locator("#email-error")).toContainText("valid email address");
    await page.getByLabel("Email address").fill(email);
    await page.getByRole("button", { name: "Create account" }).click();
    await expect(page.locator("#password-error")).toContainText("at least 8 characters");
    await page.getByLabel("Create a password").fill(E2E_PASSWORD);
    await page.getByLabel("Confirm password").fill(`${E2E_PASSWORD}x`);
    await page.getByRole("button", { name: "Create account" }).click();
    await expect(page.locator("#confirm-password-error")).toContainText("do not match");

    await fillSignup(page, email, E2E_PASSWORD, "E2E Owner");
    await page.waitForURL(/\/onboarding$/);
    const business = `E2E Traders ${uniqueSuffix()}`;
    await onboard(page, business);
    await page.waitForURL(/\/w\/[^/]+\/assistant$/);
    await expect(page.getByTestId("business-name")).toHaveText(business);
    await expect(page.getByTestId("sample-banner")).toHaveCount(0);
    const ws = /\/w\/([^/]+)/.exec(new URL(page.url()).pathname)![1]!;

    await page.goto(`/w/${ws}/more`);
    await expect(page.getByText(email).filter({ visible: true }).first()).toBeVisible();
    await signOutFromMore(page, ws);

    await page.goto("/login");
    await expect(page.getByRole("heading", { level: 1, name: "Welcome back" })).toBeVisible();
    await expect(page.getByLabel("Password", { exact: true })).toHaveAttribute("autocomplete", "current-password");
    await expect(page.getByRole("link", { name: "Contact us" })).toHaveAttribute("href", "/contact");
    await fillLogin(page, email, E2E_PASSWORD);
    await page.waitForURL(new RegExp(`/w/${ws}$`));
    await expect(page.getByTestId("business-name")).toHaveText(business);
  });

  test("wrong password shows a generic message; duplicate sign-up offers log in", async ({ page, browser, baseURL }) => {
    const email = uniqueEmail();
    const other = await browser.newContext({ baseURL });
    await signupViaApi(other.request, email);
    await other.close();

    await page.goto("/login");
    await fillLogin(page, email, "definitely-wrong-password");
    await expect(page.getByText("Email or password is incorrect.")).toBeVisible();
    await expect(page).toHaveURL(/\/login$/);
    await fillLogin(page, uniqueEmail("nobody"), "definitely-wrong-password");
    await expect(page.getByText("Email or password is incorrect.")).toBeVisible();

    await page.goto("/signup");
    await fillSignup(page, email, E2E_PASSWORD);
    await expect(page.getByText("An account with this email already exists")).toBeVisible();
    await page.getByRole("link", { name: "log in instead" }).click();
    await expect(page).toHaveURL(/\/login$/);
  });

  test("change password in Settings, then log in with the new password only", async ({ page, browser, baseURL }) => {
    const email = uniqueEmail();
    const newPassword = "a brand new passphrase";
    await page.goto("/signup");
    await fillSignup(page, email, E2E_PASSWORD);
    await page.waitForURL(/\/onboarding$/);
    await onboard(page, `E2E Pw ${uniqueSuffix()}`);
    await page.waitForURL(/\/w\/[^/]+\/assistant$/);
    const ws = /\/w\/([^/]+)/.exec(new URL(page.url()).pathname)![1]!;

    await page.goto(`/w/${ws}/settings`);
    const card = page.getByRole("region", { name: "Change password" });
    await expect(card).toBeVisible();
    await expectNoAxeViolations(page, "settings with change password");
    await expectNoHorizontalOverflow(page);
    await card.getByLabel("Current password", { exact: true }).fill("not my password");
    await card.getByLabel("New password", { exact: true }).fill(newPassword);
    await card.getByLabel("Confirm new password", { exact: true }).fill(newPassword);
    await card.getByRole("button", { name: "Change password" }).click();
    await expect(card.getByText("Your current password is not correct.")).toBeVisible();

    await card.getByLabel("Current password", { exact: true }).fill(E2E_PASSWORD);
    await card.getByLabel("New password", { exact: true }).fill(newPassword);
    await card.getByLabel("Confirm new password", { exact: true }).fill(newPassword);
    await card.getByRole("button", { name: "Change password" }).click();
    await expect(card.getByText("Your password has been changed.")).toBeVisible();

    const fresh = await browser.newContext({ baseURL });
    const p2 = await fresh.newPage();
    await p2.goto("/login");
    await fillLogin(p2, email, E2E_PASSWORD);
    await expect(p2.getByText("Email or password is incorrect.")).toBeVisible();
    await fillLogin(p2, email, newPassword);
    await p2.waitForURL(new RegExp(`/w/${ws}$`));
    await fresh.close();
  });

  test("WhatsApp UI is absent when the server has WhatsApp switched off", async ({ page, request }) => {
    test.skip(await whatsappEnabled(request), "WhatsApp is enabled on this server");
    await page.goto("/signup");
    await fillSignup(page, uniqueEmail(), E2E_PASSWORD);
    await page.waitForURL(/\/onboarding$/);
    await onboard(page, `E2E NoWA ${uniqueSuffix()}`);
    await page.waitForURL(/\/w\/[^/]+\/assistant$/);
    const ws = /\/w\/([^/]+)/.exec(new URL(page.url()).pathname)![1]!;

    await page.goto(`/w/${ws}/more`);
    await expect(page.getByRole("heading", { level: 1, name: "More" })).toBeVisible();
    await expect(page.getByText("Connect WhatsApp")).toHaveCount(0);
    await page.goto(`/w/${ws}/whatsapp`);
    await page.waitForURL(new RegExp(`/w/${ws}/settings$`));
    await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toBeVisible();
    await page.goto(`/w/${ws}/preferences`);
    await expect(page.getByRole("heading", { level: 1, name: "My preferences" })).toBeVisible();
    await expect(page.getByText(/WhatsApp/)).toHaveCount(0);
  });
});
