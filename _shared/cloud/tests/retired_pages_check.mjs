// A page taken off the site answers 404 from _worker.js itself, never from Pages' saved copies (2026-12-22).
import test from "node:test";
import assert from "node:assert/strict";
import door from "../pages/_worker.js";

const env = { ASSETS: { fetch: async () => new Response("old copy") }, API: { fetch: async () => new Response("api") } };
const get = (p) => door.fetch(new Request("https://site.test" + p), env);

for (const name of (process.env.RETIRED || "demo").split(",")) {
  test(`/${name} is gone`, async () => {
    for (const p of [`/${name}`, `/${name}/`, `/${name}/data/state_equity.json`, `/${name}/?x=1`]) {
      const r = await get(p);
      assert.equal(r.status, 404, p);
      assert.equal(r.headers.get("cache-control"), "no-store");
      assert.notEqual(await r.text(), "old copy");
    }
  });
}
test("other pages are untouched", async () => {
  assert.equal(await (await get("/equity/")).text(), "old copy");
  assert.equal(await (await get("/demonstration/")).text(), "old copy");
  assert.equal(await (await get("/api/state")).text(), "api");
});
