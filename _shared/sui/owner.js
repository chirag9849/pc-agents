/* Owner sign-in on the public site (a design rule, _shared/cloud/LOGIN_CONTRACT.md, 2026-11-21).
   Injected by _shared/cloud/build.py into every public page (homepage + agent pages), after the
   page's own scripts. Does nothing on the PC (127.0.0.1), where everything is shown anyway.
   - A "Sign in" button in the header; a small dialog with one password field -> POST /api/login.
   - Signed in: "Signed in" + "Sign out" (POST /api/logout). GET /api/session once per page load,
     no polling (a design rule: Cloudflare's free 100,000 requests a day).
   - A slim notice for visitors: "Private details are blurred. Only <the owner> can sign in." The name is the
     word-mark's own "by <name>" (build.py); a site without one says "the owner".
   - Safety net: any text that reaches the page with a hidden value (U+2063 ...) is drawn blurred,
     even when a page set it with textContent; titles and aria-labels never show filler. */
(() => {
  const CLOUD = !["127.0.0.1", "localhost", "[::1]"].includes(location.hostname) || new URLSearchParams(location.search).has("live");
  if (!CLOUD || !window.SUI || !SUI.text) return;
  const MARK = SUI.MARK;
  const ATTRS = ["title", "aria-label", "alt", "placeholder"];
  const SKIP = new Set(["SCRIPT", "STYLE", "TEXTAREA", "NOSCRIPT"]);
  let sawLock = false;

  // ---- safety net ---------------------------------------------------------------------------
  function fixText(n) {
    const p = n.parentNode;
    if (!p || !n.data || n.data.indexOf(MARK) < 0) return;
    sawLock = true;
    if (SKIP.has(p.nodeName)) return;
    if (p.namespaceURI === "http://www.w3.org/2000/svg") {          // SVG text: blur the whole <text>
      n.data = n.data.split(MARK).join("");
      (p.closest("text") || p).classList.add("sui-locked-svg");
      return;
    }
    if (p.nodeName === "OPTION" || p.nodeName === "TITLE") { n.data = SUI.plain(n.data); return; }
    p.replaceChild(SUI.text(n.data), n);
  }
  function fixAttrs(el) {
    for (const a of ATTRS) {
      const v = el.getAttribute && el.getAttribute(a);
      if (v && v.indexOf(MARK) >= 0) { sawLock = true; el.setAttribute(a, SUI.plain(v)); }
    }
  }
  const anyLock = () => sawLock || !!document.querySelector(".sui-locked, .sui-locked-svg");
  function sweep(root) {
    if (root.nodeType === 3) return fixText(root);
    if (root.nodeType !== 1 && root.nodeType !== 11) return;
    if (root.nodeType === 1) fixAttrs(root);
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    const texts = [];
    for (let n = w.nextNode(); n; n = w.nextNode()) {
      if (n.nodeType === 3) { if (n.data.indexOf(MARK) >= 0) texts.push(n); }
      else fixAttrs(n);
    }
    texts.forEach(fixText);
  }
  new MutationObserver((recs) => {
    for (const r of recs) {
      if (r.type === "childList") r.addedNodes.forEach(sweep);
      else if (r.type === "characterData") fixText(r.target);
      else if (r.type === "attributes") fixAttrs(r.target);
    }
    if (noSession && !built && anyLock()) render(false);
  }).observe(document.documentElement, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS });
  sweep(document.documentElement);

  // ---- sign-in UI -----------------------------------------------------------------------------
  const el = (tag, attrs = {}, ...kids) => {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === "class") n.className = v;
      else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v);
    }
    n.append(...kids.filter((k) => k != null));
    return n;
  };
  const LOCK = '<svg width="14" height="14" viewBox="0 0 20 20" aria-hidden="true"><rect x="3.5" y="8.5" width="13" height="10" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M6.5 8.5V6a3.5 3.5 0 0 1 7 0v2.5" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>';
  let owner = null, noSession = false, built = false, dlg = null;

  function render(isOwner) {
    if (built) return;
    built = true;
    const host = document.querySelector(".top .right, .ap-top .right");   // homepage / agent pages
    const slot = el("span", { class: "sui-signin" + (host ? "" : " sui-signin-fixed") });
    if (host) { const live = host.querySelector(".sui-live, .sui-theme-toggle"); live ? host.insertBefore(slot, live) : host.append(slot); }
    else document.body.append(slot);
    if (isOwner) {
      slot.append(el("span", { class: "who" }, "Signed in"), el("button", { class: "sui-btn", type: "button", onclick: signOut }, "Sign out"));
      return;
    }
    slot.append(el("button", { class: "sui-btn", type: "button", onclick: openLogin }, "Sign in"));
    const note = el("div", { class: "sui-hidden-note", role: "note" });
    const by = document.querySelector(".sui-mark-by");
    const who = (by && /^by\s+(\S.*)$/i.exec(by.textContent.trim()) || [])[1] || "the owner";
    note.innerHTML = LOCK;
    note.append(el("span", {}, `Private details are blurred. Only ${who} can sign in.`), el("button", { type: "button", onclick: openLogin }, "Sign in"));
    const top = document.querySelector(".top, .ap-top, header");
    if (top) top.after(note); else document.body.prepend(note);
  }

  function openLogin() {
    if (!dlg) {
      const input = el("input", { type: "password", id: "sui-pw", name: "password", autocomplete: "current-password", required: "", enterkeyhint: "go" });
      const err = el("div", { class: "err", role: "alert", "aria-live": "assertive" });
      const go = el("button", { class: "sui-btn primary", type: "submit" }, "Sign in");
      const form = el("form", { novalidate: "" },
        el("div", { class: "hd" }, el("b", {}, "Sign in"),
          el("button", { class: "sui-btn x", type: "button", "aria-label": "Close", onclick: () => dlg.close() }, "✕")),
        el("label", { for: "sui-pw" }, "Password"), input, err, go);
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (!input.value) { err.textContent = "Type the password."; input.focus(); return; }
        go.disabled = true; err.textContent = "";
        let r = null;
        try {
          r = await fetch("/api/login", { method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ password: input.value }), credentials: "same-origin", cache: "no-store" });
        } catch (_) { /* offline */ }
        go.disabled = false;
        if (r && r.ok) { input.value = ""; location.reload(); return; }
        err.textContent = !r ? "Can't reach the site. Try again." : r.status === 401 ? "Wrong password"
          : r.status === 429 ? "Too many tries, wait an hour" : r.status === 503 || r.status === 404 ? "Login not set up yet"
          : `Couldn't sign in (${r.status})`;
        input.select();
      });
      dlg = el("dialog", { class: "sui-login", "aria-label": "Sign in" }, form);
      dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });   // click on the backdrop
      document.body.append(dlg);
    }
    dlg.querySelector(".err").textContent = "";
    if (dlg.showModal) dlg.showModal(); else dlg.setAttribute("open", "");
    dlg.querySelector("input").focus();
  }
  async function signOut(e) {
    if (e && e.target) e.target.disabled = true;
    try { await fetch("/api/logout", { method: "POST", credentials: "same-origin", cache: "no-store" }); } catch (_) {}
    location.reload();
  }

  // once per page load
  fetch("/api/session", { credentials: "same-origin", cache: "no-store" })
    .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
    .then((x) => {
      owner = !!(x && x.owner);
      document.documentElement.classList.add(owner ? "sui-owner" : "sui-visitor");
      if (!owner) document.documentElement.classList.remove("sui-owner");   // signed out since the page's state was read
      render(owner);
    })
    .catch(() => { noSession = true; if (anyLock()) render(false); });   // no login on this server yet: offer it only if something is hidden
  window.SUI.owner = () => owner;
  window.SUI.signIn = openLogin;             // the "Sign in again" toast of SUI.actions opens it
})();
