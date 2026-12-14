// A made-up chat map of any size, shaped like the export's version 2 (words, links, groups, places, space). Every
// term is built from syllables, so no real word of the owner's chats can ever be in it. Seeded: the same every run.
// Used by chatmap_page_check.mjs. Not a page file (build.py copies only chat_search/).
const SYL = "ba be bi bo bu da de di do du ka ke ki ko ku la le li lo lu ma me mi mo mu na ne ni no nu pa pe pi po pu ra re ri ro ru sa se si so su ta te ti to tu va ve vi vo vu za ze zi zo zu".split(" ");

export function fakeMap({ words = 10000, links = 40000, groups = 12, seed = 7, places = true } = {}) {
  let s = seed;
  const rnd = () => (s = s * 16807 % 2147483647) / 2147483647;
  const piece = () => { let w = ""; const n = 2 + Math.floor(rnd() * 3); for (let i = 0; i < n; i++) w += SYL[Math.floor(rnd() * SYL.length)]; return w; };
  const seen = new Set(), out = [];
  const centre = Array.from({ length: groups }, () => [rnd() * 1.2 - .6, rnd() * 1.2 - .6, rnd() * 1.2 - .6]);
  while (out.length < words) {
    const parts = rnd() < .7 ? 1 : 2 + Math.floor(rnd() * 2);
    const w = Array.from({ length: parts }, piece).join(" ");
    if (seen.has(w) || w.length > 60) continue;
    seen.add(w);
    const g = Math.min(groups - 1, Math.floor(Math.pow(rnd(), 1.4) * groups)), c = centre[g];
    const chats = 1 + Math.floor(Math.pow(rnd(), 3) * 80);
    const row = { w, weight: Math.round((0.5 + 4 * rnd()) * 1000) / 1000, chats, g };
    if (places) row.p = c.map(v => Math.max(-1, Math.min(1, Math.round((v + (rnd() - .5) * .5) * 1e4) / 1e4)));
    out.push(row);
  }
  const pairs = new Set(), L = [];
  for (let k = 0; L.length < links && k < links * 4; k++) {
    const a = Math.floor(rnd() * words);
    let b = Math.floor(rnd() * words);
    if (rnd() < .8) { for (let t = 0; t < 20 && out[b].g !== out[a].g; t++) b = Math.floor(rnd() * words); }
    if (a === b) continue;
    const key = Math.min(a, b) + "," + Math.max(a, b);
    if (pairs.has(key)) continue;
    pairs.add(key);
    L.push([a, b, 2 + Math.floor(Math.pow(rnd(), 4) * 40)]);
  }
  const names = [];
  for (let g = 0; g < groups; g++) {
    const mine = out.filter(x => x.g === g).slice(0, 2).map(x => x.w);
    names.push({ name: mine.join(" · ") || "other subjects", size: out.filter(x => x.g === g).length, chats: 50 + g });
  }
  const map = { version: 2, made: "2026-12-05T00:00:00Z", port: 8740,
    totals: { chats: 4000, words: out.length, links: L.length, groups, covered: 3500 },
    words: out, links: L, groups: names };
  if (places) map.space = { axes: [{ share: .4 }, { share: .3 }, { share: .2 }], near3d: .6, near2d: .5, kept3d: .8,
    kept2d: .7, scale: 1.2, method: "lsa-mds", from: "carry" };
  return map;
}
