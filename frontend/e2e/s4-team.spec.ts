import { expect, test } from "@playwright/test";
import { openSample } from "./helpers";
import { canLoginWithOtp, loginWithOtp } from "./s4-helpers";

test("sample owner sees team screen but cannot invite real people", async ({ page }) => {
  const ws = await openSample(page);
  await page.goto(`/w/${ws}/team`);
  await expect(page.getByRole("heading", { name: "Team", level: 1 })).toBeVisible();
  await expect(page.getByText("Sample businesses cannot invite real people")).toBeVisible();
});

test.describe("staff revoke", () => {
  test.skip(!canLoginWithOtp, "E2E_OTP_FROM_LOG_CMD is not set; real two-user revoke flow is not exercised.");

  test("owner invites a munim, munim accepts, owner revokes with confirmation, munim loses access", async ({ browser, baseURL }) => {
    const ownerCtx = await browser.newContext({ baseURL });
    const staffCtx = await browser.newContext({ baseURL });
    const ownerPhone = `+9197${String(Date.now()).slice(-8)}`;
    const staffPhone = `+9196${String(Date.now() + 7).slice(-8)}`;
    await loginWithOtp(ownerCtx.request, ownerPhone);
    await loginWithOtp(staffCtx.request, staffPhone);
    const owner = await ownerCtx.newPage();
    const csrfHeaders = async (): Promise<Record<string, string>> => {
      const c = (await ownerCtx.cookies()).find((k) => k.name === "ts_csrf");
      return c ? { "X-CSRF-Token": decodeURIComponent(c.value) } : {};
    };
    const wsRes = await ownerCtx.request.post("/api/workspaces", {
      headers: await csrfHeaders(),
      data: {
        business_name: "E2E Revoke Traders",
        mandi_city: "Nashik",
        shop_ref: null,
        configuration: "commission_agent",
        preferred_language: "en",
        day_close_reminder_time: "20:00",
        charges: { commission: { payer: "farmer", farmer_percent: "6", buyer_percent: "0" }, labour: { basis: "none" }, transport: { basis: "none" } },
      },
    });
    expect(wsRes.status(), await wsRes.text()).toBeLessThan(300);
    const ws = ((await wsRes.json()) as { id: string }).id;
    const inv = await ownerCtx.request.post("/api/invites", { headers: { ...(await csrfHeaders()), "X-Workspace-Id": ws }, data: { phone: staffPhone, role_preset: "sales" } });
    expect(inv.status()).toBeLessThan(300);
    const { token } = (await inv.json()) as { token: string };
    const staffCsrf = (await staffCtx.cookies()).find((k) => k.name === "ts_csrf");
    const acc = await staffCtx.request.post(`/api/invites/${token}/accept`, { headers: staffCsrf ? { "X-CSRF-Token": decodeURIComponent(staffCsrf.value) } : {} });
    expect(acc.status()).toBeLessThan(300);

    await owner.goto(`/w/${ws}/team`);
    const row = owner.getByTestId("member-row").first();
    await expect(row).toBeVisible();
    await row.getByRole("button", { name: "Remove access…" }).click();
    await expect(row.getByRole("alertdialog")).toContainText("Remove");
    await row.getByRole("button", { name: "Yes, remove access" }).click();
    await expect(owner.getByTestId("team-notice")).toContainText(/Access removed for/);
    await expect(owner.getByTestId("member-row")).toHaveCount(0);
    await expect(owner.getByRole("region", { name: "People with access" }).or(owner.locator("section[aria-labelledby=members-title]"))).toContainText("Access removed");

    const staffMe = await staffCtx.request.get("/api/auth/me");
    const me = (await staffMe.json()) as { memberships: { workspace_id: string }[] };
    expect(me.memberships.some((m) => m.workspace_id === ws)).toBe(false);
    const denied = await staffCtx.request.get("/api/lots", { headers: { "X-Workspace-Id": ws } });
    expect([403, 404]).toContain(denied.status());
    await ownerCtx.close();
    await staffCtx.close();
  });
});
