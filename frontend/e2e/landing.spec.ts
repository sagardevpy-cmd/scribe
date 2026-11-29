import { expect, test } from "@playwright/test";
import { expectNoHorizontalOverflow } from "./helpers";
import { expectNoAxeViolations } from "./s2-helpers";

test("home page shows the product story, sections and both calls to action", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: "Speak your sales. Get clean accounts." })).toBeVisible();
  await expect(page.getByTestId("hero-start")).toHaveAttribute("href", "/signup");
  await expect(page.getByTestId("hero-login")).toHaveAttribute("href", "/login");
  await expect(page.getByTestId("explore-sample")).toHaveText("Explore with sample data — no sign-up");
  for (const name of ["How it works", "Everything a commission shop runs on", "Built for", "Pattis in seven languages, voice in Hindi", "Your books stay yours", "Questions", "Start your free account"]) {
    await expect(page.getByRole("heading", { level: 2, name })).toBeVisible();
  }
  for (const native of ["हिन्दी", "తెలుగు", "தமிழ்", "मराठी", "ਪੰਜਾਬੀ", "বাংলা"]) {
    await expect(page.getByTestId("language-strip")).toContainText(native);
  }
  await expect(page.getByText("Free during the pilot").first()).toBeVisible();
  await expect(page.getByText("Telugu, Tamil, Marathi, Punjabi and Bengali voice is being tested.").first()).toBeVisible();
  await expect(page.getByText("Illustration", { exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "WhatsApp channel — coming soon" })).toBeVisible();
  await page.getByText("Does it work on WhatsApp?").click();
  await expect(page.getByText("Not yet. A WhatsApp channel is coming soon; everything works in the website today.")).toBeVisible();
  await page.getByText("Does it save entries automatically?").click();
  await expect(page.getByText("A complete, clear entry is recorded right away")).toBeVisible();
  await expect(page.getByRole("contentinfo")).toContainText("Made by Team Dhwani");
  const text = (await page.locator("body").innerText()).toLowerCase();
  for (const leak of ["demo", "service status", "configured", "twilio", "sarvam", "gemini", "provider", "not set up"]) {
    expect(text, `home page must not show provider status (${leak})`).not.toContain(leak);
  }
  await expectNoAxeViolations(page, "home");
  await expectNoHorizontalOverflow(page);
});

test("header links reach signup and login; Hindi toggle is remembered", async ({ page, isMobile }) => {
  await page.goto("/");
  if (isMobile) await page.getByRole("button", { name: "Menu" }).click();
  await page.getByTestId("lang-toggle").filter({ visible: true }).first().click();
  await expect(page.getByRole("heading", { level: 1, name: "बोल के लिखो, पक्का हिसाब।" })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("lang", "hi");
  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: "बोल के लिखो, पक्का हिसाब।" })).toBeVisible();
  await expectNoAxeViolations(page, "home (hi)");
  if (isMobile) await page.getByRole("button", { name: "Menu" }).click();
  await page.getByTestId("lang-toggle").filter({ visible: true }).first().click();
  await expect(page.getByRole("heading", { level: 1, name: "Speak your sales. Get clean accounts." })).toBeVisible();

  await page.getByRole("link", { name: "Start free" }).first().click();
  await expect(page).toHaveURL(/\/signup$/);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await page.goto("/");
  if (isMobile) await page.getByRole("button", { name: "Menu" }).click();
  await page.getByRole("link", { name: "Log in" }).filter({ visible: true }).first().click();
  await expect(page).toHaveURL(/\/login$/);
});
