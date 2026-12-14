// Optional site extras. This copy has none: every hook below does nothing, so the site works as it is.
// src/index.js imports these names; a site that adds its own owner-only pages can replace this file.

export function setup(_sql) {}
export const isJobsApi = (_path) => false;
export const isJobsPage = (_path) => false;
export async function jobsRoute(_hub, _req, _url) {
  return new Response(JSON.stringify({ error: "route" }), { status: 404, headers: { "content-type": "application/json" } });
}
export function jobsIntake(_hub, _list) { return 0; }
export async function jobsPage(req, env) { return env.ASSETS.fetch(req); }
