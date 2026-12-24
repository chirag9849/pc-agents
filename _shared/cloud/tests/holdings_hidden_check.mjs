// Reads {state, event} on stdin and prints what src/times.js makes of them (test_holdings_hidden.py compares with redact.py).
import { hideHoldings, hideEventTimes, STOCK_PUBLIC } from "../src/times.js";
let s = ""; for await (const c of process.stdin) s += c;
const { state, events } = JSON.parse(s);
console.log(JSON.stringify({ state: hideHoldings(state), events: events.map(hideEventTimes), keys: STOCK_PUBLIC }));
