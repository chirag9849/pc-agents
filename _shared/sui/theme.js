/* theme.js: the site-wide dark / light switch. Loaded synchronously in <head> of every page the cloud
   build emits (build.py), so data-theme is set before the first paint and there is no dark flash in light mode.
   Choice order: localStorage "theme" ("light" | "dark"), else the system setting (prefers-color-scheme), else dark.
   - Sets <html data-theme="light|dark">; the colours live in sui.css (:root = dark, html[data-theme="light"] = light).
   - Puts a sun / moon button in the header's right-hand controls (".top .right, .ap-top .right"), else at the end of the
     header, else fixed top right. Pages with a refresh redirect get no button.
   - window.SUITheme: get(), set("light"|"dark"), toggle(), token("--sui-bg") (the computed colour, for canvases).
   - A switch he makes glides (class sui-theme-switching on <html> for 260 ms; not on load, not with reduced motion).
   - Fires "sui-theme" on document with detail { theme } on every change: canvases redraw on it. */
(function () {
  var KEY = "theme", root = document.documentElement, btn = null;
  function stored() {
    try { var v = localStorage.getItem(KEY); return v === "light" || v === "dark" ? v : null; } catch (e) { return null; }
  }
  function system() {
    try { return window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark"; } catch (e) { return "dark"; }
  }
  function get() { return root.getAttribute("data-theme") === "light" ? "light" : "dark"; }
  function paintMeta(t) {
    var m = document.querySelector('meta[name="theme-color"]');
    if (!m && document.head) { m = document.createElement("meta"); m.name = "theme-color"; document.head.appendChild(m); }
    if (m) m.content = t === "light" ? "#e9eef8" : "#020306";
  }
  var SUN = '<svg viewBox="0 0 20 20" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><circle cx="10" cy="10" r="3.6"/><path d="M10 2.2v2M10 15.8v2M2.2 10h2M15.8 10h2M4.5 4.5l1.4 1.4M14.1 14.1l1.4 1.4M4.5 15.5l1.4-1.4M14.1 5.9l1.4-1.4"/></svg>';
  var MOON = '<svg viewBox="0 0 20 20" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"><path d="M16.2 11.9A6.6 6.6 0 0 1 8.1 3.8a6.6 6.6 0 1 0 8.1 8.1z"/></svg>';
  function label() {
    if (!btn) return;
    var toLight = get() === "dark";
    btn.setAttribute("aria-label", toLight ? "Switch to light mode" : "Switch to dark mode");
    btn.title = toLight ? "Switch to light mode" : "Switch to dark mode";
    btn.innerHTML = toLight ? SUN : MOON;                  // the icon is the mode a click leads to
  }
  function set(t, remember) {
    t = t === "light" ? "light" : "dark";
    var changed = get() !== t || !root.hasAttribute("data-theme");
    if (remember && changed) glide();
    root.setAttribute("data-theme", t);
    if (remember) { try { localStorage.setItem(KEY, t); } catch (e) {} }
    paintMeta(t);
    label();
    if (changed) {
      var ev;
      try { ev = new CustomEvent("sui-theme", { detail: { theme: t } }); } catch (e) { ev = document.createEvent("CustomEvent"); ev.initCustomEvent("sui-theme", false, false, { theme: t }); }
      document.dispatchEvent(ev);
    }
  }
  // a switch he makes: colours glide for 200 ms (sui.css .sui-theme-switching), never on load, never with reduced motion
  var glideTimer = null;
  function glide() {
    try { if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return; } catch (e) {}
    root.classList.add("sui-theme-switching");
    clearTimeout(glideTimer);
    glideTimer = setTimeout(function () { root.classList.remove("sui-theme-switching"); }, 260);
  }
  function token(name) { return getComputedStyle(root).getPropertyValue(name).trim(); }

  set(stored() || system(), false);                        // before first paint

  window.SUITheme = {
    get: get,
    set: function (t) { set(t, true); },
    toggle: function () { set(get() === "dark" ? "light" : "dark", true); },
    token: token
  };

  // follow the system while he has not chosen
  try {
    var mq = window.matchMedia("(prefers-color-scheme: light)");
    var follow = function () { if (!stored()) set(system(), false); };
    if (mq.addEventListener) mq.addEventListener("change", follow); else if (mq.addListener) mq.addListener(follow);
  } catch (e) {}
  // another tab changed it
  window.addEventListener("storage", function (e) { if (e.key === KEY) set(stored() || system(), false); });

  function mount() {
    if (document.querySelector('meta[http-equiv="refresh"]')) return;          // a redirect page: nothing to switch
    if (document.querySelector(".sui-theme-toggle")) return;
    btn = document.createElement("button");
    btn.type = "button";
    btn.className = "sui-theme-toggle";
    btn.addEventListener("click", function () { window.SUITheme.toggle(); });
    var host = document.querySelector(".top .right, .ap-top .right");
    if (host) host.appendChild(btn);
    else {
      var bar = document.querySelector(".top, .ap-top, header");
      if (bar) { btn.classList.add("auto-left"); bar.appendChild(btn); }
      else { btn.classList.add("fixed"); document.body.appendChild(btn); }
    }
    label();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount); else mount();
})();
