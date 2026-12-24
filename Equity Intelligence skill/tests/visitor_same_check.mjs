// What a visitor sees of a stock he owns and of one he does not, drawn in a real browser from two public copies of the same
// made-up data (test_visitor_same.py): the HTML must be the same to the letter.
//   node tests/visitor_same_check.mjs <file.json: {held, free}>      (needs Playwright + Chromium)
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const HERE = path.dirname(fileURLToPath(import.meta.url)), ROOT = path.resolve(HERE, "..", ".."), UI = path.join(HERE, "..", "ui");
const BASE = "http://sui.test", TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html" };
const states = JSON.parse(fs.readFileSync(process.argv[2], "utf-8"));
const browser = await chromium.launch(), out = {};
for (const page_ of ["index.html", "classic.html"]) for (const width of [1920, 390]) for (const which of ["held", "free"]) {
  const ctx = await browser.newContext({ viewport: { width, height: 1000 } }), page = await ctx.newPage(), errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.route(BASE + "/**", async (route) => {
    const u = new URL(route.request().url());
    if (u.pathname === "/api/state") return route.fulfill({ json: { ...states[which], redacted: true } });
    if (u.pathname.startsWith("/api/")) return route.fulfill({ json: {} });
    const f = u.pathname === "/equity/" ? path.join(UI, page_) : u.pathname.startsWith("/_shared/") ? path.join(ROOT, u.pathname) : path.join(UI, u.pathname.replace(/^\/equity/, ""));
    if (!fs.existsSync(f) || fs.statSync(f).isDirectory()) return route.fulfill({ status: 404, body: "" });
    return route.fulfill({ body: fs.readFileSync(f), contentType: TYPES[path.extname(f)] || "text/plain" });
  });
  await page.goto(BASE + "/equity/#stock-ITC");
  await page.waitForFunction(() => document.body.innerText.includes("ITC"), null, { timeout: 8000 });
  await page.waitForTimeout(500);
  await page.evaluate(() => document.querySelectorAll("details").forEach((d) => { d.open = true; }));
  const html = await page.evaluate(() => (document.querySelector("main") || document.body).outerHTML + (document.querySelector("#splits") || {}).outerHTML);
  (out[`${page_} ${width}`] ||= []).push(html);
  if (errors.length) { console.log("page error:", errors.join(" | ")); process.exitCode = 1; }
  await ctx.close();
}
await browser.close();
for (const [k, [a, b]] of Object.entries(out)) {
  let i = 0; while (i < a.length && a[i] === b[i]) i++;
  const same = a === b, seen = a.includes("ITC") && a.length > 3000;
  console.log(same && seen ? "ok  " : "FAIL", k, same ? (seen ? "" : "the stock was not drawn") : `\n  held: ${a.slice(Math.max(0, i - 80), i + 120)}\n  free: ${b.slice(Math.max(0, i - 80), i + 120)}`);
  if (!same || !seen) process.exitCode = 1;
}
