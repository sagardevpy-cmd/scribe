import { expect, test } from "@playwright/test";
import { acceptInviteViaApi, createWorkspaceViaApi, fillLogin, fillSignup, inviteViaApi, signupViaApi, uniqueEmail, E2E_PASSWORD } from "./auth-helpers";
import { openSample, uniqueSuffix } from "./helpers";

test("sample owner sees team screen but cannot invite real people", async ({ page }) => {
  const ws = await openSample(page);
  await page.goto(`/w/${ws}/team`);
  await expect(page.getByRole("heading", { name: "Team", level: 1 })).toBeVisible();
  await expect(page.getByText("Sample businesses cannot invite real people")).toBeVisible();
});

test("owner invites a munim by email in the UI; the munim signs up from the link and joins", async ({ browser, baseURL }) => {
  const ownerCtx = await browser.newContext({ baseURL });
  const staffCtx = await browser.newContext({ baseURL });
  const strangerCtx = await browser.newContext({ baseURL });
  const ownerEmail = uniqueEmail("owner");
  const staffEmail = uniqueEmail("munim");
  await signupViaApi(ownerCtx.request, ownerEmail);
  const business = `E2E Invite Traders ${uniqueSuffix()}`;
  const ws = await createWorkspaceViaApi(ownerCtx.request, business);

  const owner = await ownerCtx.newPage();
  await owner.goto(`/w/${ws}/team`);
  await expect(owner.getByRole("heading", { name: "Team", level: 1 })).toBeVisible();
  await owner.getByRole("button", { name: "Create invitation link" }).click();
  await expect(owner.locator("#invite-email-error")).toContainText("Enter their email address");
  await owner.getByLabel("Their email address").fill("not-an-email");
  await owner.getByRole("button", { name: "Create invitation link" }).click();
  await expect(owner.locator("#invite-email-error")).toContainText("valid email address");
  await owner.getByLabel("Their email address").fill(staffEmail);
  await owner.getByRole("radio", { name: /Sales munim/ }).check();
  await owner.getByRole("button", { name: "Create invitation link" }).click();
  await expect(owner.getByText("Invitation created")).toBeVisible();
  const link = await owner.getByLabel("Invitation link").inputValue();
  expect(link).toMatch(/\/invite\/[^/]+$/);
  const token = link.split("/invite/")[1]!;

  // Someone signed in with a different email cannot use the invitation.
  await signupViaApi(strangerCtx.request, uniqueEmail("stranger"));
  expect(await acceptInviteViaApi(strangerCtx.request, token)).toBeGreaterThanOrEqual(400);

  const staff = await staffCtx.newPage();
  await staff.goto(new URL(link).pathname);
  await expect(staff.getByRole("heading", { name: "Join a business", level: 1 })).toBeVisible();
  await expect(staff.getByText(/email address the invitation was sent to/)).toBeVisible();
  await staff.getByRole("button", { name: "Create an account" }).click();
  await staff.waitForURL(/\/signup$/);
  await fillSignup(staff, staffEmail, E2E_PASSWORD, "E2E Munim");
  await staff.waitForURL(new RegExp(`/invite/${token}$`));
  await expect(staff.getByText(staffEmail)).toBeVisible();
  await staff.getByRole("button", { name: "Accept invitation" }).click();
  await staff.waitForURL(new RegExp(`/w/${ws}$`));
  await expect(staff.getByTestId("business-name")).toHaveText(business);

  await owner.goto(`/w/${ws}/team`);
  await expect(owner.getByTestId("member-row").filter({ hasText: "E2E Munim" })).toBeVisible();

  // The munim can log back in with the same email later.
  const again = await browser.newContext({ baseURL });
  const p = await again.newPage();
  await p.goto("/login");
  await fillLogin(p, staffEmail, E2E_PASSWORD);
  await p.waitForURL(new RegExp(`/w/${ws}$`));
  await again.close();
  await ownerCtx.close();
  await staffCtx.close();
  await strangerCtx.close();
});

test("owner revokes a munim with confirmation and the munim loses access", async ({ browser, baseURL }) => {
  const ownerCtx = await browser.newContext({ baseURL });
  const staffCtx = await browser.newContext({ baseURL });
  const staffEmail = uniqueEmail("munim");
  await signupViaApi(ownerCtx.request, uniqueEmail("owner"));
  await signupViaApi(staffCtx.request, staffEmail);
  const ws = await createWorkspaceViaApi(ownerCtx.request, `E2E Revoke Traders ${uniqueSuffix()}`);
  const token = await inviteViaApi(ownerCtx.request, ws, staffEmail);
  expect(await acceptInviteViaApi(staffCtx.request, token)).toBeLessThan(300);

  const owner = await ownerCtx.newPage();
  await owner.goto(`/w/${ws}/team`);
  const row = owner.getByTestId("member-row").first();
  await expect(row).toBeVisible();
  await row.getByRole("button", { name: "Remove access…" }).click();
  await expect(row.getByRole("alertdialog")).toContainText("Remove");
  await row.getByRole("button", { name: "Yes, remove access" }).click();
  await expect(owner.getByTestId("team-notice")).toContainText(/Access removed for/);
  await expect(owner.getByTestId("member-row")).toHaveCount(0);
  await expect(owner.locator("section[aria-labelledby=members-title]")).toContainText("Access removed");

  const me = (await (await staffCtx.request.get("/api/auth/me")).json()) as { memberships: { workspace_id: string }[] };
  expect(me.memberships.some((m) => m.workspace_id === ws)).toBe(false);
  const denied = await staffCtx.request.get("/api/lots", { headers: { "X-Workspace-Id": ws } });
  expect([403, 404]).toContain(denied.status());
  await ownerCtx.close();
  await staffCtx.close();
});
