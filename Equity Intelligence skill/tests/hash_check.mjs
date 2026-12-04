// Playwright check of the ping link hash: /equity/#digest-<TICKER> selects that stock, opens its
// "Analyst digest" part, scrolls it into view and highlights it; an unknown ticker or no hash shows the page normally
// with no error. Served from a local route with made-up /api answers (no network, nothing private).
//   node tests/hash_check.mjs      (needs Playwright + Chromium; the Python wrapper skips without them)
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..", "..");              // the repo root
const UI = path.join(HERE, "..", "ui");
const BASE = "http://sui.test";
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html" };

const stock = (sym, name, digest) => ({ symbol: sym, name, ref: "stock:" + sym, last: 100, chg_pct: 0.5, currency: "INR",
  digest, digest_time: "18:00" });
const D = (t) => ({ title: t, take: "Take for " + t, at: "2026-12-04T10:00:00+05:30", status: "strengthening", points: [] });
const STATE = (masked) => ({ redacted: masked, generated_at: "2026-12-04T11:00:00+05:30", notes: {},
  markets: { india: { name: "India", currency: "INR", stocks: [stock("AAA", "Alpha", D("Alpha digest headline")),
    stock("M&M.NS", "Mahindra", D("Mahindra digest headline")), stock("ZZZ", "Zed", null)] } } });

async function open(browser, hash, masked, width = 1280) {
  const ctx = await browser.newContext({ viewport: { width, height: 800 } });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.route(BASE + "/**", async (route) => {
    const u = new URL(route.request().url());
    if (u.pathname === "/api/state") return route.fulfill({ json: STATE(masked) });
    if (u.pathname.startsWith("/api/")) return route.fulfill({ json: {} });
    let f = u.pathname === "/equity/" || u.pathname === "/" ? path.join(UI, "index.html")
      : u.pathname.startsWith("/_shared/") ? path.join(ROOT, u.pathname) : path.join(UI, u.pathname);
    if (!fs.existsSync(f) || fs.statSync(f).isDirectory()) return route.fulfill({ status: 404, body: "" });
    return route.fulfill({ body: fs.readFileSync(f), contentType: TYPES[path.extname(f)] || "text/plain" });
  });
  await page.goto(BASE + "/equity/" + hash);
  await page.waitForSelector(".eqrow", { timeout: 8000 });
  await page.waitForTimeout(400);
  return { page, errors, ctx };
}
const selected = (page) => page.evaluate(() => (document.querySelector(".eqrow.sel") || {}).dataset?.ref || "");
const digestOpen = (page) => page.evaluate(() => { const f = document.querySelector('.eqfold[data-fold="digest"]'); return f ? f.open : null; });

let failed = 0;
const check = (name, ok, extra = "") => { console.log((ok ? "ok   " : "FAIL ") + name + (ok ? "" : "  " + extra)); if (!ok) failed++; };
const browser = await chromium.launch();
try {
  let r = await open(browser, "#digest-M%26M.NS", false);
  check("digest hash selects that stock", (await selected(r.page)) === "stock:M&M.NS", await selected(r.page));
  check("digest part is open", (await digestOpen(r.page)) === true);
  check("digest shows its headline", await r.page.locator("#detail .dgt").innerText() === "Mahindra digest headline");
  check("highlight class is set", await r.page.evaluate(() => !!document.querySelector('.eqfold[data-fold="digest"].hit')));
  check("digest fold is in view", await r.page.evaluate(() => { const b = document.querySelector('.eqfold[data-fold="digest"]').getBoundingClientRect(); return b.top < innerHeight && b.bottom > 0; }));
  check("no page error", r.errors.length === 0, r.errors.join("; "));
  await r.ctx.close();

  r = await open(browser, "#digest-M%26M.NS", false, 390);
  check("phone width: stock selected, digest in its inline panel", (await selected(r.page)) === "stock:M&M.NS" && await r.page.locator(".inline-detail .eqfold[data-fold=digest][open]").count() === 1);
  await r.ctx.close();

  r = await open(browser, "#stock-ZZZ", false);
  check("stock hash selects the stock", (await selected(r.page)) === "stock:ZZZ");
  await r.ctx.close();

  r = await open(browser, "#digest-NOPE", false);
  check("unknown ticker: page normal, first stock shown, no error", (await selected(r.page)) === "stock:AAA" && r.errors.length === 0, r.errors.join("; "));
  await r.ctx.close();

  r = await open(browser, "#digest-%E0%A4%A", false);
  check("bad percent code: no error", r.errors.length === 0, r.errors.join("; "));
  await r.ctx.close();

  r = await open(browser, "", false);
  check("no hash: first stock, nothing highlighted", (await selected(r.page)) === "stock:AAA" && !(await r.page.evaluate(() => !!document.querySelector(".eqfold.hit"))));
  await r.ctx.close();

  r = await open(browser, "#digest-AAA", true);
  check("signed-out visitor: same page, no error", (await selected(r.page)) === "stock:AAA" && r.errors.length === 0, r.errors.join("; "));
  await r.ctx.close();
} finally { await browser.close(); }
process.exit(failed ? 1 : 0);
