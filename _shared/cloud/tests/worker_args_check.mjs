// The Worker's owner-act argument rules (checkOwnerAct, incl. addstock) run in node: the code between "const UNIVERSAL"
// and "function istNow" is taken from src/index.js (the Worker module itself needs the Cloudflare runtime).
// Run by test_addstock_site.WorkerArgs, or: node _shared/cloud/tests/worker_args_check.mjs _shared/cloud/src/index.js
import { readFileSync } from "node:fs";
const src = readFileSync(process.argv[2], "utf8");
const a = src.indexOf("const UNIVERSAL");
const b = src.indexOf("function istNow");
const check = new Function(src.slice(a, b) + "\nreturn checkOwnerAct;")();
const ok = (body) => typeof check(body) === "object";
const base = { agent: "equity", ref: "stock:new", action: "addstock" };
const cases = [
  [true, { ...base, args: { stock: "Zomato" } }],
  [true, { ...base, args: { stock: "AAPL", market: "us", buy_price: 180.5, qty: 3, buy_date: "2026-01-15", target: 250,
    thesis: "Line one\n\nLine two", sell_if: "x", note: "y", req: "abcdefgh", title: "AAPL" } }],
  [true, { ...base, ref: "stock:M&M", args: { stock: "M&M", qty: 5 } }],
  [true, { ...base, ref: "stock:BRK-B", args: { stock: "BRK-B" } }],
  [false, { ...base, args: {} }],
  [false, { ...base, args: { stock: "   " } }],
  [false, { ...base, args: { stock: "a".repeat(81) } }],
  [false, { ...base, args: { stock: "x", market: "uk" } }],
  [false, { ...base, args: { stock: "x", buy_price: -1 } }],
  [false, { ...base, args: { stock: "x", buy_price: "100" } }],
  [false, { ...base, args: { stock: "x", qty: 0 } }],
  [false, { ...base, args: { stock: "x", target: 1e12 } }],
  [false, { ...base, args: { stock: "x", buy_date: "2026-02-30" } }],
  [false, { ...base, args: { stock: "x", buy_date: "2099-01-01" } }],
  [false, { ...base, args: { stock: "x", buy_date: "15/01/2026" } }],
  [false, { ...base, args: { stock: "x", thesis: "t".repeat(1501) } }],
  [false, { ...base, args: { stock: "x", note: "bad\u0000" } }],
  [false, { ...base, args: { stock: "x", extra: 1 } }],
  [false, { ...base, args: { stock: "x", req: "ABC123" } }],
  [false, { ...base, ref: "stock:lower", args: { stock: "x" } }],
  [false, { ...base, ref: "task:1", args: { stock: "x" } }],
  [false, { ...base, agent: "guardian", args: { stock: "x" } }],
  [true, { agent: "equity", ref: "stock:ITC", action: "mutestock", args: {} }],
  [true, { agent: "equity", ref: "stock:ITC", action: "note", args: { text: "hi" } }],
];
let bad = 0;
for (const [want, body] of cases) {
  const got = ok(body);
  if (got !== want) { bad++; console.log("FAIL", want, JSON.stringify(body).slice(0, 120), check(body)); }
}
console.log(`${cases.length - bad}/${cases.length} worker arg checks passed`);
process.exit(bad ? 1 : 0);
