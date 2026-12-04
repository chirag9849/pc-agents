"""Flow watchdog tests (ambition lab). No network, no real data, temp folders only.

    python3 -m unittest discover -s _shared/flow/tests
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parents[2] / "Orchestrator"))
import flow  # noqa: E402
import flowwatch as fw  # noqa: E402

TZ = ZoneInfo("Asia/Kolkata")
D0 = datetime(2026, 11, 2, tzinfo=TZ)                 # a Monday


def R(t, a, s, n=1, p=""):
    return {"t": t, "a": a, "s": s, "n": n, **({"p": p} if p else {})}


def healthy(days: int, important_every: int = 5, replans=1) -> list[dict]:
    """Mail read every 30 min; 2 mails judged an hour from 08:00 to 20:00, every 5th important; 12 India and
    12 US headlines seen a day, 4 of each judged."""
    rows, k = [], 0
    for d in range(days):
        day = D0 + timedelta(days=d)
        for i in range(48):
            rows.append(R(day + timedelta(minutes=30 * i), "guardian", "mail_read"))
        for h in range(8, 20):
            for m in (10, 40):
                k += 1
                t = day + timedelta(hours=h, minutes=m)
                rows += [R(t, "guardian", "mail_new"), R(t, "guardian", "mail_judged")]
                if k % important_every == 0:
                    rows.append(R(t, "guardian", "mail_important"))
            for mk in ("in", "us"):
                rows.append(R(day + timedelta(hours=h, minutes=20), "equity", "seen", 1, mk))
                if h % 3 == 0:
                    rows.append(R(day + timedelta(hours=h, minutes=20), "equity", "judged", 1, mk))
        for i in range(replans):
            rows.append(R(day + timedelta(hours=18, minutes=5 + i), "guardian", "ev", 1, "replan"))
    return rows


def keys(rows, now, **kw):
    return {f.key for f in fw.check(rows, now, **kw)}


class Tails(unittest.TestCase):
    def test_poisson_and_binomial(self):
        self.assertAlmostEqual(fw.poisson_cdf(0, 5.3), 0.00499, places=4)
        self.assertAlmostEqual(fw.poisson_cdf(2, 2.0), 0.6767, places=3)
        self.assertEqual(fw.poisson_cdf(-1, 3), 0.0)
        self.assertAlmostEqual(fw.binom_cdf(0, 20, 0.2), 0.0115, places=3)
        self.assertEqual(fw.binom_cdf(5, 5, 0.3), 1.0)

    def test_series_counts_by_span(self):
        s = fw.Series([(D0 + timedelta(hours=h), 2) for h in range(10)])
        self.assertEqual(s.count(D0, D0 + timedelta(hours=3)), 6)
        self.assertEqual(s.last(D0 + timedelta(hours=4, minutes=30)), D0 + timedelta(hours=4))
        self.assertIsNone(s.last(D0 - timedelta(hours=1)))


class Healthy(unittest.TestCase):
    def test_no_alarm_on_normal_days_at_any_hour(self):
        idx = fw.Index(healthy(30))
        for d in (0, 1, 5, 6, 12, 20, 29):
            for h in (3, 9, 13, 19, 23):
                self.assertEqual(keys(idx, D0 + timedelta(days=d, hours=h, minutes=50)), set(), (d, h))

    def test_nothing_after_now_is_looked_at(self):
        rows = healthy(10)
        now = D0 + timedelta(days=4, hours=12)
        self.assertEqual([f.key for f in fw.check(rows, now)],
                         [f.key for f in fw.check([r for r in rows if r["t"] <= now], now, start=D0)])

    def test_empty_log_says_nothing(self):
        self.assertEqual(fw.check([], D0), [])


class Failures(unittest.TestCase):
    """Each one is a failure from the rules book, as counts."""

    def test_mail_read_stops(self):                      # 19-21 Nov: Guardian read no mail
        rows = [r for r in healthy(10) if not (r["s"] == "mail_read" and r["t"] >= D0 + timedelta(days=9, hours=9))]
        self.assertNotIn("mail-read", keys(rows, D0 + timedelta(days=9, hours=11, minutes=30)))
        self.assertIn("mail-read", keys(rows, D0 + timedelta(days=9, hours=12, minutes=40)))

    def test_mail_judged_but_never_important(self):      # 23 Nov: the prompt rated everything "fyi"
        cut = D0 + timedelta(days=14)
        rows = [r for r in healthy(18) if not (r["s"] == "mail_important" and r["t"] >= cut)]
        self.assertNotIn("mail-important", keys(rows, cut + timedelta(hours=12)))        # 8 in a row: could be chance
        f = next(f for f in fw.check(rows, cut + timedelta(days=2, hours=20)) if f.key == "mail-important")
        self.assertIn("None of the last", f.body)

    def test_one_market_never_reaches_the_judge_from_day_one(self):    # 25 Nov: India silent for 4 days
        rows = [r for r in healthy(3) if not (r["a"] == "equity" and r["s"] == "judged" and r.get("p") == "in")]
        got = keys(rows, D0 + timedelta(days=2, hours=20))
        self.assertTrue({"news-in", "news-filter-in"} & got, got)
        self.assertFalse({"news-us", "news-filter-us"} & got, got)

    def test_weekend_quiet_is_not_an_alarm(self):
        rows = [r for r in healthy(21) if not (r["a"] == "equity" and r["t"].weekday() >= 5)]
        self.assertFalse({"news-in", "news-us"} & keys(rows, D0 + timedelta(days=20, hours=22)))   # a Sunday night

    def test_paid_calls_that_return_nothing(self):       # 24, 27, 28 Nov: thesis calls cut at max_tokens
        rows = healthy(8) + [R(D0 + timedelta(days=3, hours=6), "claude", "empty", 1, "equity:theses")]
        self.assertNotIn("claude-empty", keys(rows, D0 + timedelta(days=3, hours=7)))    # once can be a blip
        rows.append(R(D0 + timedelta(days=6, hours=6), "claude", "empty", 1, "equity:theses"))
        f = next(f for f in fw.check(rows, D0 + timedelta(days=6, hours=7)) if f.key == "claude-empty")
        self.assertIn("equity:theses x2", f.body)
        rows2 = healthy(8) + [R(D0 + timedelta(days=3, hours=6), "claude", "empty", 1, "equity:theses"),
                              R(D0 + timedelta(days=6, hours=6), "claude", "empty", 1, "guardian:mail")]
        self.assertNotIn("claude-empty", keys(rows2, D0 + timedelta(days=6, hours=7)))   # two different calls, once each

    def test_empty_calls_alarm_ends_once_the_same_call_works_again(self):
        t = D0 + timedelta(days=6, hours=6)
        rows = healthy(8) + [R(t, "claude", "empty", 1, "equity:read_research"),
                             R(t + timedelta(minutes=1), "claude", "empty", 1, "equity:read_research")]
        self.assertIn("claude-empty", keys(rows, t + timedelta(hours=1)))
        rows.append(R(t + timedelta(hours=2), "claude", "ok", 1, "equity:read_research"))
        self.assertIn("claude-empty", keys(rows, t + timedelta(hours=3)))            # one good call is not yet proof
        rows.append(R(t + timedelta(hours=4), "claude", "ok", 1, "equity:digest"))    # another call's success does not count
        self.assertIn("claude-empty", keys(rows, t + timedelta(hours=5)))
        rows.append(R(t + timedelta(hours=6), "claude", "ok", 1, "equity:read_research"))
        self.assertNotIn("claude-empty", keys(rows, t + timedelta(hours=7)))         # worked twice since: over
        rows.append(R(t + timedelta(hours=8), "claude", "empty", 1, "equity:read_research"))
        self.assertIn("claude-empty", keys(rows, t + timedelta(hours=9)))            # empty again: back

    def test_rebooking_loop(self):                       # 23 Nov: a block moved every cycle, 10 bookings a day
        rows = healthy(10) + [R(D0 + timedelta(days=9, hours=8 + i), "guardian", "ev", 1, "replan") for i in range(8)]
        self.assertNotIn("replan", keys(rows, D0 + timedelta(days=9, hours=9, minutes=30)))
        self.assertIn("replan", keys(rows, D0 + timedelta(days=9, hours=16)))

    def test_keyword_fallback_takes_over(self):
        day = D0 + timedelta(days=9)
        rows = healthy(10) + [R(day + timedelta(hours=8 + i // 2, minutes=11 + i), "guardian", "mail_keywords")
                              for i in range(16)]
        self.assertIn("mail-keywords", keys(rows, day + timedelta(hours=19)))

    def test_open_incident_keeps_the_old_normal(self):
        """Ten days of nothing important must not become the new normal while the incident is open."""
        cut = D0 + timedelta(days=14)
        rows = [r for r in healthy(30) if not (r["s"] == "mail_important" and r["t"] >= cut)]
        now = D0 + timedelta(days=29, hours=20)
        self.assertIn("mail-important", keys(rows, now, since={"mail-important": cut + timedelta(days=2)}))


def reads(days: int, last_day_until=None) -> list[dict]:
    """Mail read every 30 min from 08:00 to 23:30 only (the Guardian's reading window); the last day may stop early."""
    out = []
    for d in range(days):
        for i in range(16, 48):
            t = D0 + timedelta(days=d, minutes=30 * i)
            if d == days - 1 and last_day_until and t > D0 + timedelta(days=d) + last_day_until:
                break
            out.append(R(t, "guardian", "mail_read"))
    return out


class ReadingWindow(unittest.TestCase):
    def stale(self, rows, now):
        return "mail-read" in keys(rows, now)

    def test_no_warning_at_3am_after_a_normal_day(self):
        rows = reads(10)
        for h in (0, 1, 3, 5, 7):
            self.assertFalse(self.stale(rows, D0 + timedelta(days=9, hours=24 + h, minutes=5)), h)

    def test_no_warning_at_8_30_after_a_quiet_night(self):
        self.assertFalse(self.stale(reads(10), D0 + timedelta(days=10, hours=8, minutes=30)))

    def test_warning_by_3pm_when_the_bridge_dies_at_noon(self):
        rows = reads(10, last_day_until=timedelta(hours=12))
        now = D0 + timedelta(days=9)
        self.assertFalse(self.stale(rows, now + timedelta(hours=14, minutes=55)))
        self.assertTrue(self.stale(rows, now + timedelta(hours=15, minutes=5)))

    def test_first_warning_of_a_day_waits_for_window_start_plus_allowance(self):
        rows = reads(10)                                        # nothing at all on day 10
        self.assertFalse(self.stale(rows, D0 + timedelta(days=10, hours=10, minutes=55)))
        self.assertTrue(self.stale(rows, D0 + timedelta(days=10, hours=11, minutes=5)))

    def test_the_window_comes_from_the_guardian_config(self):
        from orchestrator import supervisor as sv
        self.assertEqual(sv.Supervisor._flow_window(), (480, 1410))        # no config.toml here: 08:00 to 23:30
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        g = Path(d.name) / "Outlook and Tasks Guardian skill"
        g.mkdir()
        (g / "config.toml").write_text('[outlook]\nbrowser_slot_start = "09:30"\n', encoding="utf-8")
        with mock.patch.object(sv, "SUBAGENTS", Path(d.name)):
            self.assertEqual(sv.Supervisor._flow_window(), (570, 1410))


class Switch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.p = [mock.patch.object(flow, "DATA", d), mock.patch.object(flow, "CONFIG", d / "config.json"),
                  mock.patch.object(flow, "LOG", d / "flow.jsonl"),
                  mock.patch.object(flow, "ALARMS", d / "alarms.jsonl")]
        for p in self.p:
            p.start()
        flow._cache["at"] = 0.0

    def tearDown(self):
        for p in self.p:
            p.stop()
        flow._cache["at"] = 0.0
        self.tmp.cleanup()

    def on(self):
        flow.CONFIG.write_text(json.dumps({"enabled": True}))
        flow._cache["at"] = 0.0

    def test_on_by_default_and_only_false_switches_it_off(self):
        self.assertTrue(flow.enabled())                       # no config file = on
        flow.CONFIG.write_text("{broken")
        flow._cache["at"] = 0.0
        self.assertTrue(flow.enabled())
        flow.CONFIG.write_text(json.dumps({"enabled": "no"}))
        flow._cache["at"] = 0.0
        self.assertTrue(flow.enabled())
        self.off()
        flow.tick("guardian", "mail_read")
        flow.alarm_event("open", id="x")
        self.assertFalse(flow.enabled())
        self.assertEqual([p.name for p in Path(self.tmp.name).iterdir()], ["config.json"])

    def test_a_test_run_never_writes_the_real_folder(self):
        with mock.patch.object(flow, "DATA", flow._REAL_DATA), mock.patch.object(flow, "LOG", self.tmp_log()):
            flow.tick("guardian", "mail_read")
            self.assertFalse(flow.LOG.exists())
            self.assertFalse(flow.live())

    def tmp_log(self):
        return Path(self.tmp.name) / "real.jsonl"

    def off(self):
        flow.CONFIG.write_text(json.dumps({"enabled": False}))
        flow._cache["at"] = 0.0

    def test_on_counts_and_prunes(self):
        self.on()
        flow.tick("guardian", "mail_judged", 3, at=D0)
        flow.tick("equity", "judged", 1, "in", at=D0 + timedelta(days=40))
        flow.tick("equity", "judged", 0, "in")
        rs = flow.rows()
        self.assertEqual([(r["a"], r["s"], r["n"], r.get("p", "")) for r in rs],
                         [("guardian", "mail_judged", 3, ""), ("equity", "judged", 1, "in")])
        self.assertEqual(flow.prune(D0 + timedelta(days=41)), 1)
        self.assertEqual(len(flow.rows()), 1)

    def test_a_broken_folder_never_raises(self):
        self.on()
        with mock.patch("builtins.open", side_effect=OSError("disk")):
            flow.tick("guardian", "mail_read")

    def _sup(self, sent):
        from orchestrator import supervisor as sv
        p = [mock.patch.object(sv, "load", return_value={}), mock.patch.object(sv, "save"),
             mock.patch.object(sv, "discover", return_value={}), mock.patch.object(sv.ledger, "record")]
        for x in p:
            x.start()
            self.addCleanup(x.stop)
        sup = sv.Supervisor(send=lambda k, t, b, hub: sent.append((k, t, b)) or "test")
        sup.agents = {"guardian": {}, "equity": {}}                # both installed and answering
        sup.s["agents"] = {"guardian": {"up": True}, "equity": {"up": True}}
        return sup

    def _run(self, sup, rows, a, b, step=5):
        """Check every `step` minutes from a to b, like the supervisor does."""
        t = a
        while t <= b:
            sup.check_flow(t, rows)
            t += timedelta(minutes=step)

    def _no_mail_rows(self, at):
        rows = healthy(12)
        cut = at - timedelta(hours=4)
        return [r for r in rows if not (r["s"] == "mail_read" and cut <= r["t"] < cut + timedelta(hours=8))]

    def _mail_gap(self):
        cut = D0 + timedelta(days=9, hours=9)
        rows = [r for r in healthy(11) if not (r["s"] == "mail_read" and cut <= r["t"] < cut + timedelta(hours=8))]
        return cut, rows

    def test_supervisor_off_does_nothing(self):
        sent = []
        sup = self._sup(sent)
        cut, rows = self._mail_gap()
        self.off()
        sup.check_flow(cut + timedelta(hours=4), rows)
        self.assertEqual((sent, sup.s["incidents"], "flow" in sup.s), ([], {}, False))

    def test_supervisor_pings_once_names_the_agent_and_records(self):
        sent = []
        sup = self._sup(sent)
        cut, rows = self._mail_gap()
        now = cut + timedelta(hours=4)
        sup.check_flow(now - timedelta(minutes=5), rows)
        sup.check_flow(now, rows)
        sup.check_flow(now + timedelta(minutes=5), rows)
        self.assertEqual([k for k, _, _ in sent], ["flow:mail-read"])           # one ping per incident
        self.assertTrue(sent[0][1].startswith("Guardian: "))
        self.assertEqual(sup.s["flow"]["alarms"], ["mail-read"])
        back = cut + timedelta(hours=9)
        self._run(sup, rows, now + timedelta(minutes=10), cut + timedelta(hours=8, minutes=40))   # reading again: waits an hour
        self.assertIn("flow:mail-read", sup.s["incidents"])
        self._run(sup, rows, cut + timedelta(hours=8, minutes=45), cut + timedelta(hours=9, minutes=50))
        self.assertEqual(sup.s["incidents"], {})
        self.assertEqual(len(sent), 1)
        evs = [(r["ev"], r.get("pinged")) for r in flow.alarm_rows()]
        self.assertEqual(evs, [("open", True), ("close", None)])

    def test_same_cause_twice_in_a_day_pings_once(self):
        sent = []
        sup = self._sup(sent)
        cut, rows = self._mail_gap()
        now = cut + timedelta(hours=4)
        sup.check_flow(now - timedelta(minutes=5), rows)
        sup.check_flow(now, rows)
        sup.s["incidents"].clear()                                 # it closed and the same break came back, same day
        sup.check_flow(now + timedelta(minutes=10), rows)
        self.assertEqual(len(sent), 1)
        self.assertEqual([r.get("pinged") for r in flow.alarm_rows() if r["ev"] == "open"], [True, False])
        sup.s["incidents"].clear()                                 # next day: a ping again
        rows2 = self._no_mail_rows(cut + timedelta(days=1, hours=4))
        self._run(sup, rows2, now + timedelta(days=1, minutes=-5), now + timedelta(days=1, minutes=45))
        self.assertEqual(len(sent), 2)

    def test_after_a_sleep_gap_no_alarm_for_a_while(self):
        sent = []
        sup = self._sup(sent)
        cut, rows = self._mail_gap()
        sup.check_flow(cut + timedelta(hours=1), rows)             # last check, then the PC sleeps
        sup.check_flow(cut + timedelta(hours=4), rows)             # wakes: the gap hides the stale mail for 30 min
        self._run(sup, rows, cut + timedelta(hours=4, minutes=5), cut + timedelta(hours=4, minutes=25))
        self.assertEqual(sent, [])
        self._run(sup, rows, cut + timedelta(hours=4, minutes=30), cut + timedelta(hours=4, minutes=40))
        self.assertEqual(len(sent), 1)


    # ---- fix round ----
    def test_switching_off_closes_every_open_flow_warning(self):
        sent = []
        sup = self._sup(sent)
        cut, rows = self._mail_gap()
        self._run(sup, rows, cut + timedelta(hours=3, minutes=55), cut + timedelta(hours=4, minutes=10))
        self.assertIn("flow:mail-read", sup.s["incidents"])
        sup.s["incidents"]["down:x"] = {"title": "t"}
        self.off()
        sup.check_flow(cut + timedelta(hours=4, minutes=20), rows)
        self.assertEqual(list(sup.s["incidents"]), ["down:x"])      # only the flow ones went

    def test_off_means_no_stale_warning_either(self):
        sent = []
        sup = self._sup(sent)
        rows = reads(10, last_day_until=timedelta(hours=12))
        self.off()
        self._run(sup, rows, D0 + timedelta(days=9, hours=15), D0 + timedelta(days=9, hours=15, minutes=20))
        self.assertEqual((sent, sup.s["incidents"]), ([], {}))

    def test_a_byte_order_mark_does_not_hide_the_off_switch(self):
        flow.CONFIG.write_bytes(b"\xef\xbb\xbf" + json.dumps({"enabled": False}).encode())
        flow._cache["at"] = 0.0
        self.assertFalse(flow.enabled())

    def test_a_long_break_does_not_warn_half_an_hour_after_wake(self):
        sent = []
        sup = self._sup(sent)
        wake = D0 + timedelta(days=9, hours=10)
        rows = [r for r in healthy(12) if r["t"] < wake - timedelta(days=2, hours=12)]    # off for 2.5 days
        sup.check_flow(wake - timedelta(days=2, hours=12), rows)
        rows += [r for r in healthy(12) if r["t"] >= wake and r["s"] in ("mail_read",)]    # mail reads again, headlines not yet
        self._run(sup, rows, wake, wake + timedelta(minutes=45))
        self.assertEqual(sent, [])
        self.assertIn("flow_wake_at", sup.s)

    def test_a_stopped_agent_is_reported_once_and_never_warns(self):
        sent = []
        sup = self._sup(sent)
        rows = [r for r in healthy(30) if r["a"] != "equity"]
        sup.s["agents"]["equity"]["up"] = False
        with mock.patch.object(__import__("orchestrator.supervisor", fromlist=["x"]).ledger, "record") as rec:
            self._run(sup, rows, D0 + timedelta(days=29, hours=9), D0 + timedelta(days=29, hours=9, minutes=20))
            self.assertEqual([k for k, _, _ in sent if "news" in k], [])
            self.assertEqual(sum("Equity is not running" in c.args[2] for c in rec.call_args_list), 1)
        self.assertNotIn("equity", [r for r in sup.s["flow"]["alarms"]])

    def test_with_the_guardian_down_the_ping_is_held_not_sent_around_his_quiet_hours(self):
        sent = []
        sup = self._sup(sent)
        sup.s["agents"]["guardian"]["up"] = False                  # hub down: ntfy would ignore quiet hours and mutes
        rows = [r for r in healthy(30) if not (r["a"] == "equity" and r.get("p") == "in" and r["t"] >= D0 + timedelta(days=27))]
        self._run(sup, rows, D0 + timedelta(days=29, hours=20), D0 + timedelta(days=29, hours=20, minutes=10))
        self.assertEqual(sent, [])
        self.assertTrue(sup.s["incidents"]["flow:news-in"]["held"])
        sup.s["agents"]["guardian"]["up"] = True                   # the hub is back: now it goes, once
        self._run(sup, rows, D0 + timedelta(days=29, hours=20, minutes=15), D0 + timedelta(days=29, hours=20, minutes=25))
        self.assertEqual([k for k, _, _ in sent], ["flow:news-in"])

    def test_small_logs_keep_the_newest_5000_lines(self):
        p = Path(self.tmp.name) / "log.jsonl"
        p.write_text("".join(f'{{"n": {i}}}\n' for i in range(5100)))
        self.assertEqual(flow.trim_lines(p, 5000), 100)
        lines = p.read_text().splitlines()
        self.assertEqual((len(lines), lines[0]), (5000, '{"n": 100}'))


class Trial(unittest.TestCase):
    def test_numbers_and_marks(self):
        import trial
        rows = [{"ev": "open", "id": "a", "key": "mail-read", "at": "2026-11-03T10:00:00+05:30", "pinged": True},
                {"ev": "close", "id": "a", "active_h": 0.4},
                {"ev": "open", "id": "b", "key": "news-in", "at": "2026-11-04T10:00:00+05:30", "pinged": True},
                {"ev": "close", "id": "b", "active_h": 5.0},
                {"ev": "open", "id": "c", "key": "news-in", "at": "2026-11-05T10:00:00+05:30", "pinged": False},
                {"ev": "open", "id": "d", "key": "replan", "at": "2026-11-05T11:00:00+05:30", "pinged": True},
                {"ev": "mark", "id": "a", "label": "false"}, {"ev": "mark", "id": "d", "label": "real"},
                {"ev": "mark", "id": "zzz", "label": "real"}, {"ev": "mark", "id": "b", "label": "maybe"}]
        self.assertEqual([trial.verdict(w) for w in trial.warnings(rows)], ["false", "real?", "open", "real"])
        flow_rows = [{"t": D0}]
        txt = trial.report(rows, flow_rows, D0 + timedelta(days=14))
        for want in ("14.0 days", "4 warnings", "1 real, 1 false", "false share of the marked ones: 50%",
                     "1 probably real", "1 still open", "3 pings"[:0]):
            self.assertIn(want, txt)
        self.assertIn("pings sent: 3; repeats kept quiet (same cause, same day): 1", txt)
        self.assertEqual(trial.report([], [], D0).splitlines()[0], "Flow watchdog trial: 0.0 days of counts, 0 warnings")

    def test_mark_command(self):
        import trial
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        with mock.patch.object(flow, "DATA", Path(d.name)), mock.patch.object(flow, "ALARMS", Path(d.name) / "a.jsonl"), \
                mock.patch.object(flow, "_cache", {"at": 0.0, "cfg": {}}):
            flow.alarm_event("open", id="x1", key="replan", pinged=True)
            self.assertEqual(trial.main(["mark", "nope", "real"]), 2)
            self.assertEqual(trial.main(["mark", "x1", "false", "wake", "from", "sleep"]), 0)
            self.assertEqual(trial.warnings(flow.alarm_rows())[0]["mark"], "false")


if __name__ == "__main__":
    unittest.main()
