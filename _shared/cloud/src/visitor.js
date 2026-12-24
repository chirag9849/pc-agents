// Who one visitor is, for the limits (sign-in tries, phone taps, free breakdowns, wrong PINs).
// An IPv4 address counts as it is. An IPv6 home or phone line gets a whole /64, 2^64 addresses it can move through at
// will, so only the first four groups count: else every "per address" limit is no limit (found 22 Dec 2026).
export function visitorNet(ip) {
  const s = String(ip || "").trim().toLowerCase().split("%")[0];
  if (!s) return "?";
  const v4 = s.match(/^(?:::ffff:)?(\d{1,3}(?:\.\d{1,3}){3})$/);
  if (v4) return v4[1];
  if (!s.includes(":")) return s;
  const [head, tail] = s.split("::");
  const a = head ? head.split(":") : [], b = tail ? tail.split(":") : [];
  const all = s.includes("::") ? [...a, ...Array(Math.max(0, 8 - a.length - b.length)).fill("0"), ...b] : a;
  return all.slice(0, 4).map((g) => g.replace(/^0+(?=.)/, "")).join(":") + "::/64";
}
export const visitorOf = (req) => visitorNet(req.headers.get("cf-connecting-ip"));
