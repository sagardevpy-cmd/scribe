// Screenshot helper for UI work (local only). Usage:
//   node e2e/shoot.mjs <outDir> <path|sample:/subpath> [more...]
// "sample:" paths open the sample business first, then navigate to /w/<id><subpath>.
// Takes mobile (390x844) and desktop (1366x850) shots; prints console errors and horizontal overflow.
import { chromium } from "@playwright/test";
const [outDir, ...paths] = process.argv.slice(2);
const BASE = process.env.SHOOT_BASE ?? "http://localhost:5180";
const vps = { mobile: { width: 390, height: 844, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }, desktop: { width: 1366, height: 850 } };
const browser = await chromium.launch();
for (const [vpName, vp] of Object.entries(vps)) {
  const ctx = await browser.newContext({ viewport: { width: vp.width, height: vp.height }, isMobile: vp.isMobile, hasTouch: vp.hasTouch, deviceScaleFactor: vp.deviceScaleFactor ?? 1, locale: "en-IN" });
  const page = await ctx.newPage();
  const errors = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(String(e)));
  let ws = null;
  for (const p of paths) {
    let url = p;
    if (p.startsWith("sample:")) {
      if (!ws) {
        await page.goto(BASE + "/");
        await page.getByTestId("explore-sample").first().click();
        await page.waitForURL(/\/w\/[^/]+/, { timeout: 60000 });
        ws = /\/w\/([^/]+)/.exec(new URL(page.url()).pathname)[1];
      }
      url = `/w/${ws}${p.slice(7)}`;
    }
    await page.goto(BASE + url, { waitUntil: "networkidle", timeout: 60000 }).catch(() => {});
    await page.waitForTimeout(800);
    const ov = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    const file = `${outDir}/${vpName}${p.replace(/[^a-z0-9]+/gi, "_")}.png`;
    await page.screenshot({ path: file, fullPage: true });
    console.log(`${file}  overflowX=${ov}px  errors=${errors.length}${errors.length ? " :: " + errors.slice(-3).join(" | ") : ""}`);
    errors.length = 0;
  }
  await ctx.close();
}
await browser.close();
