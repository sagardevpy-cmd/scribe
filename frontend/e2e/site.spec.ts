import { mkdirSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import { expectNoHorizontalOverflow, openSample } from "./helpers";
import { expectNoAxeViolations } from "./s2-helpers";

const SCREENS = "test-results/screens";

async function shot(page: Page, name: string, project: string) {
  mkdirSync(SCREENS, { recursive: true });
  await page.screenshot({ path: `${SCREENS}/${name}-${project}.png`, fullPage: name === "home" });
}

async function smsConfigured(page: Page): Promise<boolean> {
  const config = (await (await page.request.get("/api/config")).json()) as { providers: { sms: { configured: boolean } } };
  return config.providers.sms.configured;
}

test("signup and login are distinct pages sharing the phone-code form", async ({ page }, info) => {
  await page.goto("/signup");
  const sms = await smsConfigured(page);
  await expect(page.getByRole("heading", { level: 1, name: "Create your free account" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "What happens next" })).toBeVisible();
  if (sms) await expect(page.getByLabel("Mobile number")).toBeVisible();
  else await expect(page.getByText("Phone sign-in isn't available at the moment")).toBeVisible();
  await expectNoAxeViolations(page, "signup");
  await expectNoHorizontalOverflow(page);
  await shot(page, "signup", info.project.name);
  await page.getByRole("link", { name: "Log in", exact: true }).last().click();
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole("heading", { level: 1, name: "Welcome back" })).toBeVisible();
  await expectNoAxeViolations(page, "login");
  await page.getByRole("link", { name: "Create a free account" }).click();
  await expect(page).toHaveURL(/\/signup$/);
});

test("signup OTP flow (mocked API, no real SMS): wrong code message, then verify routes a new user to onboarding", async ({ page }) => {
  await page.goto("/signup");
  test.skip(!(await smsConfigured(page)), "SMS is not configured on this server, so the code form is not shown");
  const me = { user: { id: "u-1", display_name: null, phone_masked: "+91 •••••• 5678", preferred_language: null, is_sample: false }, memberships: [] };
  let verified = false;
  await page.route("**/api/auth/otp/request", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ challenge_id: "mock-challenge", expires_at: new Date(Date.now() + 600_000).toISOString(), resend_available_at: new Date(Date.now() + 30_000).toISOString() }),
    }),
  );
  await page.route("**/api/auth/otp/verify", async (route) => {
    const body = route.request().postDataJSON() as { code: string };
    if (body.code !== "123456") {
      await route.fulfill({ status: 400, contentType: "application/json", body: JSON.stringify({ error: { code: "otp_invalid", message: "Invalid code", details: {} } }) });
      return;
    }
    verified = true;
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(me) });
  });
  await page.route("**/api/auth/me", (route) =>
    verified
      ? route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(me) })
      : route.fulfill({ status: 401, contentType: "application/json", body: JSON.stringify({ error: { code: "not_authenticated", message: "Sign in", details: {} } }) }),
  );

  await page.getByLabel("Mobile number").fill("9812345678");
  await page.getByRole("button", { name: "Send code" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Enter the code" })).toBeVisible();
  await page.getByLabel("6-digit code").fill("000000");
  await page.getByRole("button", { name: "Verify and continue" }).click();
  await expect(page.getByText("That code did not work")).toBeVisible();
  await page.getByLabel("6-digit code").fill("123456");
  await page.getByRole("button", { name: "Verify and continue" }).click();
  await page.waitForURL(/\/onboarding$/);
});

test("login: a failed code request shows a plain customer message, no provider names (mocked)", async ({ page }) => {
  await page.goto("/login");
  test.skip(!(await smsConfigured(page)), "SMS is not configured on this server, so the code form is not shown");
  await page.route("**/api/auth/otp/request", (route) =>
    route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ error: { code: "provider_unavailable", message: "Twilio Verify error 60200", details: {} } }) }),
  );
  await page.getByLabel("Mobile number").fill("9812345678");
  await page.getByRole("button", { name: "Send code" }).click();
  await expect(page.getByText("We couldn't send the code right now. Please try again in a few minutes.")).toBeVisible();
  await expect(page.getByText(/twilio/i)).toHaveCount(0);
});

test("privacy, terms and contact pages render honest content", async ({ page }) => {
  await page.goto("/privacy");
  await expect(page.getByRole("heading", { level: 1, name: "Privacy" })).toBeVisible();
  await expect(page.getByText("Sarvam AI")).toBeVisible();
  await expect(page.getByText("Google Gemini")).toBeVisible();
  await expect(page.getByText("We do not sell your data")).toBeVisible();
  await expect(page.getByText("Twilio Verify")).toBeVisible();
  await expect(page.getByText("Meta's WhatsApp Business Platform")).toBeVisible();
  await expect(page.getByText("United States")).toBeVisible();
  await expect(page.getByTestId("privacy-contact").first()).toBeVisible();
  await expect(page.locator("article")).toHaveAttribute("lang", "en");
  await expectNoAxeViolations(page, "privacy");
  await expectNoHorizontalOverflow(page);
  await page.goto("/terms");
  await expect(page.getByRole("heading", { level: 1, name: "Terms of use" })).toBeVisible();
  await expectNoAxeViolations(page, "terms");
  await page.goto("/contact");
  await expect(page.getByRole("heading", { level: 1, name: "Contact" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Open the issues page" })).toHaveAttribute("href", "https://github.com/sagardevpy-cmd/scribe/issues");
  await expectNoAxeViolations(page, "contact");
});

test("signed-in users go from / to their workspace dashboard", async ({ page }, info) => {
  await page.goto("/");
  await shot(page, "home", info.project.name);
  const ws = await openSample(page);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByTestId("home-speak")).toBeVisible();
  await page.waitForLoadState("networkidle");
  await expectNoAxeViolations(page, "dashboard");
  await expectNoHorizontalOverflow(page);
  await shot(page, "dashboard", info.project.name);
  await page.goto("/");
  await page.waitForURL(new RegExp(`/w/${ws}$`));
});

test("Hindi choice carries to signup and legal pages; legal pages say they are in English", async ({ page }) => {
  await page.addInitScript(() => {
    try {
      localStorage.setItem("ts:site_lang", "hi");
    } catch {
      /* storage blocked: test would then see English */
    }
  });
  await page.goto("/signup");
  await expect(page.getByRole("heading", { level: 1, name: "अपना मुफ़्त खाता बनाइए" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "आगे क्या होगा" })).toBeVisible();
  await expectNoAxeViolations(page, "signup (hi)");
  await page.goto("/privacy");
  await expect(page.getByTestId("english-only-note")).toHaveText("यह पृष्ठ अंग्रेज़ी में है।");
  await expect(page.getByRole("heading", { level: 1, name: "Privacy" })).toBeVisible();
});

test("a signed-in (non-sample) user is sent from /login and /signup to their business (mocked session)", async ({ page }) => {
  const me = {
    user: { id: "u-2", display_name: "Owner", phone_masked: "+91 •••••• 1111", preferred_language: "hi", is_sample: false },
    memberships: [{ membership_id: "m-1", workspace_id: "ws-mock", workspace_name: "Mock Traders", role_preset: "owner", capabilities: [], is_sample: false }],
  };
  await page.route("**/api/auth/me", (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(me) }));
  await page.goto("/login");
  await page.waitForURL(/\/w\/ws-mock$/);
  await page.goto("/signup");
  await page.waitForURL(/\/w\/ws-mock$/);
});
