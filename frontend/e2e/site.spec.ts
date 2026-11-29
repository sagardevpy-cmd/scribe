import { mkdirSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import { expectNoHorizontalOverflow, openSample } from "./helpers";
import { expectNoAxeViolations } from "./s2-helpers";

const SCREENS = "test-results/screens";

async function shot(page: Page, name: string, project: string) {
  mkdirSync(SCREENS, { recursive: true });
  await page.screenshot({ path: `${SCREENS}/${name}-${project}.png`, fullPage: name === "home" });
}

const ME_NEW = { user: { id: "u-1", display_name: null, email: "new@example.test", preferred_language: null, is_sample: false }, memberships: [] };

function errorBody(code: string, message: string, details: Record<string, unknown> = {}) {
  return JSON.stringify({ error: { code, message, details } });
}

test("signup and login are distinct email + password pages", async ({ page }, info) => {
  await page.goto("/signup");
  await expect(page.getByRole("heading", { level: 1, name: "Create your free account" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "What happens next" })).toBeVisible();
  await expect(page.getByLabel("Your name (optional)")).toBeVisible();
  await expect(page.getByLabel("Email address")).toHaveAttribute("type", "email");
  await expect(page.getByLabel("Create a password")).toHaveAttribute("autocomplete", "new-password");
  await expect(page.getByLabel("Confirm password")).toHaveAttribute("autocomplete", "new-password");
  await expect(page.getByText("At least 8 characters.")).toBeVisible();
  await expect(page.getByText(/mobile number|6-digit|OTP|SMS/i)).toHaveCount(0);
  await expectNoAxeViolations(page, "signup");
  await expectNoHorizontalOverflow(page);
  await shot(page, "signup", info.project.name);
  await page.getByRole("link", { name: "Log in", exact: true }).last().click();
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole("heading", { level: 1, name: "Welcome back" })).toBeVisible();
  await expect(page.getByLabel("Password", { exact: true })).toHaveAttribute("autocomplete", "current-password");
  await expect(page.getByText("Forgot your password?")).toBeVisible();
  await expect(page.getByRole("link", { name: "Contact us" })).toHaveAttribute("href", "/contact");
  await expectNoAxeViolations(page, "login");
  await page.getByRole("link", { name: "Create a free account" }).click();
  await expect(page).toHaveURL(/\/signup$/);
});

test("signup (mocked API): taken email links to log in, field errors show inline, success goes to onboarding", async ({ page }) => {
  let signedUp = false;
  let calls = 0;
  await page.route("**/api/auth/signup", async (route) => {
    calls += 1;
    const body = route.request().postDataJSON() as { email: string; password: string; display_name?: string };
    if (body.email === "taken@example.test") {
      await route.fulfill({ status: 409, contentType: "application/json", body: errorBody("email_taken", "Email taken") });
      return;
    }
    if (body.password === "password") {
      await route.fulfill({ status: 422, contentType: "application/json", body: errorBody("validation_failed", "Check", { fields: { password: "This password is too common." } }) });
      return;
    }
    expect(body.display_name).toBe("Asha");
    signedUp = true;
    await route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(ME_NEW) });
  });
  await page.route("**/api/auth/me", (route) =>
    signedUp
      ? route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(ME_NEW) })
      : route.fulfill({ status: 401, contentType: "application/json", body: errorBody("not_authenticated", "Sign in") }),
  );
  await page.goto("/signup");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.locator("#email-error")).toHaveText("Enter your email address.");
  expect(calls).toBe(0);

  await page.getByLabel("Email address").fill("taken@example.test");
  await page.getByLabel("Create a password").fill("long enough pw");
  await page.getByLabel("Confirm password").fill("long enough pw");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "An account with this email already exists" })).toBeVisible();
  await expect(page.getByRole("link", { name: "log in instead" })).toHaveAttribute("href", "/login");

  await page.getByLabel("Email address").fill("asha@example.test");
  await page.getByLabel("Create a password").fill("password");
  await page.getByLabel("Confirm password").fill("password");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.locator("#password-error")).toHaveText("This password is too common.");

  await page.getByLabel("Your name (optional)").fill("Asha");
  await page.getByLabel("Create a password").fill("a long passphrase");
  await page.getByLabel("Confirm password").fill("a long passphrase");
  await page.getByRole("button", { name: "Create account" }).click();
  await page.waitForURL(/\/onboarding$/);
});

test("login (mocked API): wrong credentials and rate limit show plain messages", async ({ page }) => {
  let status = 401;
  await page.route("**/api/auth/login", (route) =>
    status === 401
      ? route.fulfill({ status: 401, contentType: "application/json", body: errorBody("invalid_credentials", "Invalid credentials") })
      : route.fulfill({ status: 429, contentType: "application/json", body: errorBody("rate_limited", "Slow down") }),
  );
  await page.goto("/login");
  await page.getByLabel("Email address").fill("someone@example.test");
  await page.getByLabel("Password", { exact: true }).fill("wrong password");
  await page.getByRole("button", { name: "Log in", exact: true }).click();
  await expect(page.getByText("Email or password is incorrect.")).toBeVisible();
  await expect(page.getByLabel("Password", { exact: true })).toHaveValue("");
  status = 429;
  await page.getByLabel("Password", { exact: true }).fill("wrong again");
  await page.getByRole("button", { name: "Log in", exact: true }).click();
  await expect(page.getByText("Too many attempts. Please wait a few minutes and try again.")).toBeVisible();
});

test("privacy, terms and contact pages render honest content", async ({ page }) => {
  await page.goto("/privacy");
  await expect(page.getByRole("heading", { level: 1, name: "Privacy" })).toBeVisible();
  await expect(page.getByText("Sarvam AI")).toBeVisible();
  await expect(page.getByText("Google Gemini")).toBeVisible();
  await expect(page.getByText("We do not sell your data")).toBeVisible();
  await expect(page.getByText(/twilio/i)).toHaveCount(0);
  await expect(page.getByText("secure one-way hash", { exact: false })).toBeVisible();
  await expect(page.getByRole("heading", { name: "WhatsApp (coming soon)" })).toBeVisible();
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
  await expect(page.getByRole("heading", { name: "Forgot your password?" })).toBeVisible();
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
  await expect(page.getByLabel("ईमेल पता")).toBeVisible();
  await expect(page.getByLabel("पासवर्ड बनाइए")).toBeVisible();
  await expect(page.getByRole("button", { name: "खाता बनाएँ" })).toBeVisible();
  await expectNoAxeViolations(page, "signup (hi)");
  await page.goto("/privacy");
  await expect(page.getByTestId("english-only-note")).toHaveText("यह पृष्ठ अंग्रेज़ी में है।");
  await expect(page.getByRole("heading", { level: 1, name: "Privacy" })).toBeVisible();
});

test("a signed-in (non-sample) user is sent from /login and /signup to their business (mocked session)", async ({ page }) => {
  const me = {
    user: { id: "u-2", display_name: "Owner", email: "owner@example.test", preferred_language: "hi", is_sample: false },
    memberships: [{ membership_id: "m-1", workspace_id: "ws-mock", workspace_name: "Mock Traders", role_preset: "owner", capabilities: [], is_sample: false }],
  };
  await page.route("**/api/auth/me", (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(me) }));
  await page.goto("/login");
  await page.waitForURL(/\/w\/ws-mock$/);
  await page.goto("/signup");
  await page.waitForURL(/\/w\/ws-mock$/);
});
