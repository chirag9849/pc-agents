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
  // Guardian task controls (OWNER_ACTIONS.md section 11)
  ...(() => {
    const g = (action, ref, args) => ({ agent: "guardian", ref, action, args });
    return [
      [true, g("addtask", "task:new", { task: "Call Sam" })],
      [true, g("addtask", "task:new", { task: "Call Sam", date: "2026-12-14", time: "15:30", notes: "line one\nline two", list: "MTIzNDU2Nzg5MDEyMzQ1Njc4OTA", parent: "ab12cd34ef", req: "abcdefgh", title: "Call Sam" })],
      [true, g("addtask", "task:new", { task: "x", date: "2099-01-01" })],
      [false, g("addtask", "task:new", {})],
      [false, g("addtask", "task:new", { task: "   " })],
      [false, g("addtask", "task:new", { task: "x".repeat(161) })],
      [false, g("addtask", "task:new", { task: "a\nb" })],
      [false, g("addtask", "task:12", { task: "x" })],
      [false, g("addtask", "stock:new", { task: "x" })],
      [false, g("addtask", "task:new", { task: "x", date: "2026-02-30" })],
      [false, g("addtask", "task:new", { task: "x", date: "14/12/2026" })],
      [false, g("addtask", "task:new", { task: "x", date: "1999-12-31" })],
      [false, g("addtask", "task:new", { task: "x", time: "15:30" })],
      [false, g("addtask", "task:new", { task: "x", date: "2026-12-14", time: "24:00" })],
      [false, g("addtask", "task:new", { task: "x", date: "2026-12-14", time: "9:30" })],
      [false, g("addtask", "task:new", { task: "x", notes: "n".repeat(1001) })],
      [false, g("addtask", "task:new", { task: "x", notes: "bad\u0000" })],
      [false, g("addtask", "task:new", { task: "x", list: "a b" })],
      [false, g("addtask", "task:new", { task: "x", list: "../x" })],
      [false, g("addtask", "task:new", { task: "x", parent: "x".repeat(121) })],
      [false, g("addtask", "task:new", { task: "x", req: "ABC" })],
      [false, g("addtask", "task:new", { task: "x", extra: 1 })],
      [false, g("addtask", "task:new", { task: 5 })],
      [true, g("edittask", "task:ab12cd34ef", { task: "New name" })],
      [true, g("edittask", "task:ab12cd34ef", { date: "", time: "", notes: "" })],
      [true, g("edittask", "task:ab12cd34ef", { time: "07:05", req: "abcdefgh" })],
      [false, g("edittask", "task:ab12cd34ef", {})],
      [false, g("edittask", "task:ab12cd34ef", { req: "abcdefgh" })],
      [false, g("edittask", "task:ab12cd34ef", { task: "" })],
      [false, g("edittask", "task:new", { task: "x" })],
      [false, g("edittask", "mail:ab12", { task: "x" })],
      [false, g("edittask", "task:ab12cd34ef", { list: "L1" })],
      [true, g("donetask", "task:ab12cd34ef", { done: true })],
      [true, g("donetask", "task:ab12cd34ef", { done: false, req: "abcdefgh" })],
      [false, g("donetask", "task:ab12cd34ef", {})],
      [false, g("donetask", "task:ab12cd34ef", { done: "yes" })],
      [false, g("donetask", "task:ab12cd34ef", { done: 1 })],
      [true, g("movetask", "task:ab12cd34ef", { list: "L2-x_y" })],
      [false, g("movetask", "task:ab12cd34ef", {})],
      [false, g("movetask", "task:ab12cd34ef", { list: "" })],
      [false, g("movetask", "task:ab12cd34ef", { list: "a/b" })],
      [false, g("movetask", "task:ab12cd34ef", { list: "L2", after: "task:x" })],
      [false, { agent: "equity", ref: "task:ab12cd34ef", action: "donetask", args: { done: true } }],
      [true, g("move", "task:ab12cd34ef", { after: "task:cd34" })],            // the order action that was already there
    ];
  })(),
  // Equity stock controls (OWNER_ACTIONS.md section 12)
  ...(() => {
    const e = (action, ref, args) => ({ agent: "equity", ref, action, args });
    const buy = { op: "buy", qty: 10, price: 101.5, date: "2026-12-10" };
    return [
      [true, e("position", "stock:ITC", buy)],
      [true, e("position", "stock:M&M", { ...buy, req: "abcdefgh", title: "M&M" })],
      [true, e("position", "stock:ITC", { ...buy, op: "sell", remove: true })],
      [true, e("position", "stock:ITC", { ...buy, op: "sell", remove: false })],
      [false, e("position", "stock:ITC", { ...buy, op: "hold" })],
      [false, e("position", "stock:ITC", { ...buy, remove: true })],            // remove only on a sell
      [false, e("position", "stock:ITC", { ...buy, op: "sell", remove: "yes" })],
      [false, e("position", "stock:ITC", { ...buy, qty: 0 })],
      [false, e("position", "stock:ITC", { ...buy, qty: -3 })],
      [false, e("position", "stock:ITC", { ...buy, qty: "10" })],
      [false, e("position", "stock:ITC", { ...buy, qty: 1e12 })],
      [false, e("position", "stock:ITC", { ...buy, qty: Infinity })],
      [false, e("position", "stock:ITC", { ...buy, price: 0 })],
      [false, e("position", "stock:ITC", { ...buy, price: "x" })],
      [false, e("position", "stock:ITC", { op: "buy", qty: 1, price: 1 })],       // date is required
      [false, e("position", "stock:ITC", { ...buy, date: "2099-01-01" })],
      [false, e("position", "stock:ITC", { ...buy, date: "2026-02-30" })],
      [false, e("position", "stock:ITC", { ...buy, date: "10/12/2026" })],
      [false, e("position", "stock:ITC", { ...buy, date: "1949-12-31" })],
      [false, e("position", "stock:ITC", { ...buy, extra: 1 })],
      [false, e("position", "stock:ITC", { ...buy, req: "ABC" })],
      [false, e("position", "stock:new", buy)],
      [false, e("position", "stock:itc", buy)],
      [false, e("position", "task:12", buy)],
      [false, e("position", "stock:ITC", {})],
      [true, e("removestock", "stock:ITC", {})],
      [true, e("removestock", "stock:ITC", { sell_price: 250.5, sell_date: "2026-12-12", req: "abcdefgh", title: "ITC" })],
      [false, e("removestock", "stock:ITC", { sell_price: -1 })],
      [false, e("removestock", "stock:ITC", { sell_price: "250" })],
      [false, e("removestock", "stock:ITC", { sell_date: "2099-01-01" })],
      [false, e("removestock", "stock:ITC", { qty: 3 })],
      [false, e("removestock", "stock:new", {})],
      [false, e("removestock", "mail:ab12", {})],
      [false, { agent: "guardian", ref: "stock:ITC", action: "removestock", args: {} }],
      [true, e("restorestock", "stock:ITC", {})],
      [true, e("restorestock", "stock:ITC", { req: "abcdefgh", title: "ITC" })],
      [false, e("restorestock", "stock:ITC", { sell_price: 5 })],
      [false, e("restorestock", "stock:new", {})],
    ];
  })(),
];
let bad = 0;
for (const [want, body] of cases) {
  const got = ok(body);
  if (got !== want) { bad++; console.log("FAIL", want, JSON.stringify(body).slice(0, 120), check(body)); }
}
console.log(`${cases.length - bad}/${cases.length} worker arg checks passed`);
process.exit(bad ? 1 : 0);
