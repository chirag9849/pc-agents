/* hidden_draw.js: lets Outlook draw its message list in the bridge's own HIDDEN background tab (so Outlook can
   be read in the user's main browser with no window or strip on screen).

   Brave does not draw pages in tabs that aren't on screen: no animation frames, no resize or visibility
   signals. Outlook waits for those, so in a hidden tab it shows nothing (tested: 0 rows in 90 s). This script
   gives the page plain stand-ins (page "visible", animation frames and size/visibility observers driven by
   timers), after which Outlook drew its list in ~3 s (tested in a hidden tab of a minimized Brave).

   It runs ONLY in a tab whose address carries ?sui-bridge=1, which only the Portal Bridge's own mail / mailpin /
   calendar jobs open (calendar since 1.4.0: the week view needs the same stand-ins).
   In the user's own Outlook tabs it returns at once and changes nothing. It reads nothing and sends nothing:
   the read itself is lib.mailRows, injected afterwards like every other bridge read.
   Declared in manifest.json: world MAIN, run_at document_start, Outlook /mail/ and /calendar/ pages only. */
(() => {
  try {
    if (!new URLSearchParams(location.search).has("sui-bridge")) return;
    const D = Document.prototype;
    Object.defineProperty(D, "hidden", { get() { return false; }, configurable: true });
    Object.defineProperty(D, "visibilityState", { get() { return "visible"; }, configurable: true });
    D.hasFocus = () => true;
    let n = 0;
    const frames = new Map();
    window.requestAnimationFrame = (cb) => {
      const h = ++n;
      frames.set(h, setTimeout(() => { frames.delete(h); cb(performance.now()); }, 16));
      return h;
    };
    window.cancelAnimationFrame = (h) => { clearTimeout(frames.get(h)); frames.delete(h); };
    window.ResizeObserver = class {
      constructor(cb) { this.cb = cb; this.els = new Map(); this.t = setInterval(() => this.tick(), 100); }
      observe(el) { this.els.set(el, null); setTimeout(() => this.tick(), 0); }
      unobserve(el) { this.els.delete(el); }
      disconnect() { this.els.clear(); clearInterval(this.t); }
      tick() {
        const out = [];
        for (const [el, prev] of this.els) {
          const r = el.getBoundingClientRect();
          const k = r.width + "x" + r.height;
          if (k === prev) continue;
          this.els.set(el, k);
          const s = [{ inlineSize: r.width, blockSize: r.height }];
          out.push({ target: el, contentRect: r, borderBoxSize: s, contentBoxSize: s, devicePixelContentBoxSize: s });
        }
        if (out.length) this.cb(out, this);
      }
    };
    window.IntersectionObserver = class {
      constructor(cb) { this.cb = cb; }
      observe(el) {
        setTimeout(() => {
          const r = el.getBoundingClientRect();
          this.cb([{ target: el, isIntersecting: true, intersectionRatio: 1, boundingClientRect: r,
            intersectionRect: r, rootBounds: null, time: performance.now() }], this);
        }, 0);
      }
      unobserve() {}
      disconnect() {}
      takeRecords() { return []; }
    };
  } catch (e) { /* never break Outlook */ }
})();
