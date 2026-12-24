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

// 22 Dec 2026, a fresh judge's findings: two assets, one with an older price and a price signal on; a stock with his own target
const CARD = (o) => ({ signal: "Hold", meaning: "m", confidence: 72, checks: [], points: [], watch: [], outlook: o });
const asset = (sym, day) => ({ symbol: sym, name: sym, ref: "asset:" + sym, group: "REITs", kind: "reit", price: 100, price_date: day,
  rules: [], closes: [], signal: { on: true }, card: CARD(null) });
const JUDGED = (masked) => {
  const s = STATE(masked);
  s.markets.india.stocks[0].card = CARD({ low_pct: 20, mid_pct: 20, high_pct: 20, horizon: "no set date", low: 120, mid: 120, high: 120, base: 100,
    unit: "INR", text: "My own target, not a forecast.", forecasts: [] });
  s.markets.india.stocks[0].card.changed = { since: "2026-12-21" };
  s.markets.india.stocks[2].card = { ...CARD(null), case: { signal: "Hold", strength: null, unscored: "bank", why: "w" } };
  s.chance = { pass: [], near: [{ symbol: "AAA", name: "Alpha", why: "Two short words.", change: "One result." }], checked: 3, date: "2026-12-20" };
  s.assets = { items: [asset("GOLDBEES", "2026-12-03"), asset("EMBASSY", "2026-12-01")] };
  if (masked) s.assets.items[1].card.for = [{ text: "\u2063hidden words" }, { text: "A plain point" }];
  return s;
};

async function open(browser, hash, masked, width = 1280, state = STATE) {
  const ctx = await browser.newContext({ viewport: { width, height: 800 } });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.route(BASE + "/**", async (route) => {
    const u = new URL(route.request().url());
    if (u.pathname === "/api/state") return route.fulfill({ json: state(masked) });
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

  r = await open(browser, "", true, 1280, JUDGED);
  check("a visitor starts on the first stock of the list, its tab marked", (await selected(r.page)) === "stock:AAA"
    && await r.page.locator('#splits [data-k=india][aria-selected=true]').count() === 1, await selected(r.page));
  const shown = (q) => r.page.evaluate((x) => [...document.querySelectorAll(x)].filter((e) => e.offsetParent).length, q);
  check("a visitor sees no dial, no older page, no key hints, no empty news", await shown("#dialbtn, a[href='/classic.html'], #keys") === 0 && !(await r.page.locator("#news").isVisible()));
  check("the top line says what the page is", /^One word for each stock and fund I follow, and the reasons\. The word comes from the fixed checks of this page.*Decision support, not advice\.$/.test(await r.page.locator("#sum").innerText()));
  check("the name comes first, the code after it", /^Alpha\s+AAA/.test(await r.page.locator('.eqrow[data-ref="stock:AAA"] .t').innerText()));
  check("the rare chance box is one line until it is opened", (await r.page.locator("#chance").innerText()).replace(/\s+/g, " ").trim() === "New money today Nothing on this page is a buy. No single stock is a rare chance."
    && await r.page.locator("#chance .near").isHidden(), await r.page.locator("#chance").innerText());
  check("no number is said, with the reason, in the row", /Not scored\s+bank/.test(await r.page.locator('.eqrow[data-ref="stock:ZZZ"]').innerText()), await r.page.locator('.eqrow[data-ref="stock:ZZZ"]').innerText());
  check("every card says what changed", /What changed\s+First scored on 21 Dec 2026\./.test(await r.page.locator("#detail .scard").innerText()), await r.page.locator("#detail .scard").innerText());
  await r.page.locator('.eqrow[data-ref="asset:EMBASSY"]').click();
  check("a locked part is left out, never shown as Private", !/private/i.test(await r.page.locator("#detail").innerText()) && !(await r.page.locator("#detail").innerText()).includes("hidden words") && await r.page.locator("#detail .sui-locked").count() === 0
    && (await r.page.locator("#detail").innerText()).includes("A plain point"), await r.page.locator("#detail").innerText());
  check("a price signal does not colour the Assets count", await r.page.locator('#splits [data-k=assets] .hot').count() === 0);
  check("only the older price carries its day", (await r.page.locator("#alist .pri").allInnerTexts()).join() === "Price of 1 Dec", (await r.page.locator("#alist .pri").allInnerTexts()).join());
  await r.ctx.close();

  r = await open(browser, "", false, 1280, JUDGED);
  check("no empty sentence in the full research", !/No thesis recorded|Not available yet|Nothing recorded|No headlines/.test(await r.page.evaluate(() => document.querySelector("#detail").textContent)));
  check("the owner still starts on the first stock", (await selected(r.page)) === "stock:AAA");
  check("his own target is named as one, once", (await r.page.locator("#detail .scard").innerText()).split("not a forecast").length === 2);
  await r.ctx.close();

  r = await open(browser, "", false, 390, JUDGED);
  const row = r.page.locator('.eqrow[data-ref="stock:AAA"]');
  await row.click({ position: { x: 20, y: 10 } });
  const opened = await r.page.locator(".inline-detail").count();
  await r.page.locator(".inline-detail h2").click();
  const kept = await r.page.locator(".inline-detail").count();
  await row.click({ position: { x: 20, y: 10 } });
  check("phone: a second tap closes the card, a tap inside does not", opened === 1 && kept === 1 && await r.page.locator(".inline-detail").count() === 0 && !(await selected(r.page)));
  await row.click({ position: { x: 20, y: 10 } });
  check("phone: a third tap opens it again", await r.page.locator(".inline-detail").count() === 1);
  await r.page.goBack();
  await r.page.waitForTimeout(200);
  check("phone: Back closes the card and stays on the page", await r.page.locator(".inline-detail").count() === 0 && r.page.url().includes("/equity/") && r.errors.length === 0, r.page.url() + r.errors.join());
  const last = r.page.locator("#splits [data-k]").last();
  await last.click();
  await r.page.waitForTimeout(900);
  const top = await r.page.evaluate(() => document.querySelector("#alist").closest("section, .sui-panel, .panel, div").getBoundingClientRect().top);
  check("phone: the last tab brings its group to the top", top > -40 && top < 260, String(top));
  await r.ctx.close();
} finally { await browser.close(); }
process.exit(failed ? 1 : 0);
