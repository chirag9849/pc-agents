// Optional site extras. This copy has none: every hook below does nothing, so the site works as it is.
// src/index.js imports these names; a site that adds its own pages can replace this file.

export function setup(_sql) {}
export const isRdApi = (_path) => false;
export const isRdPage = (_path) => false;
export async function rdRoute(_hub, _req, _url) {
  return new Response(JSON.stringify({ error: "route" }), { status: 404, headers: { "content-type": "application/json" } });
}
export async function rdPage(req, env) { return env.ASSETS.fetch(req); }
