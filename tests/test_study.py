"""Tests for study.py. Run: python3 -m unittest discover -s tests"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import study  # noqa: E402

TOPIC = "孙子兵法"


class Base(unittest.TestCase):
    MODE = "strict"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = {"STUDY_OPS_DATA": self.tmp.name, "STUDY_OPS_TODAY": "2026-01-01"}
        self.old = {k: os.environ.get(k) for k in self.env}
        os.environ.update(self.env)
        self.run_cli("example")
        p = Path(self.tmp.name) / "topics" / TOPIC / "map.json"
        m = json.loads(p.read_text(encoding="utf-8"))
        m["mode"] = self.MODE
        if self.MODE == "strict":
            m["target"] = 4
        else:
            m.pop("target", None)
        p.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")

    def tearDown(self):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def run_cli(self, *args, expect_exit=None):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                study.main(list(args))
            except SystemExit as e:
                if expect_exit is None:
                    raise AssertionError(f"unexpected exit {e.code}: {err.getvalue()}")
                self.assertEqual(e.code, expect_exit)
                return err.getvalue()
        if expect_exit is not None:
            self.fail("expected the command to exit")
        return out.getvalue()

    def record(self, sub, kind, result, *extra, day=None):
        if day:
            os.environ["STUDY_OPS_TODAY"] = day
        return json.loads(self.run_cli("record", TOPIC, sub, "--kind", kind, "--result", result, *extra))

    def level(self, sub):
        s = study.summarize(TOPIC)
        return next(r for r in s["subskills"] if r["id"] == sub)["level"]


class LevelRules(Base):
    def test_probe_passes_alone_never_raise_a_level(self):
        for _ in range(5):
            self.record("wushi", "probe", "pass")
        self.assertEqual(self.level("wushi"), 0)

    def test_two_passes_with_one_unprompted_raise_one_level(self):
        self.record("wushi", "probe", "pass")
        out = self.record("wushi", "recall", "pass")
        self.assertEqual((out["level_before"], out["level_after"]), (0, 1))

    def test_partial_is_not_a_pass(self):
        self.record("wushi", "probe", "partial")
        self.record("wushi", "recall", "partial")
        self.assertEqual(self.level("wushi"), 0)

    def test_diagnostic_places_directly(self):
        self.record("wushi", "diagnostic", "pass", "--level", "3")
        self.assertEqual(self.level("wushi"), 3)

    def test_level_flag_rejected_outside_diagnostic(self):
        err = self.run_cli("record", TOPIC, "wushi", "--kind", "probe", "--result", "pass",
                           "--level", "4", expect_exit=1)
        self.assertIn("--level", err)

    def test_failed_review_costs_a_level_and_comes_back_tomorrow(self):
        self.record("wushi", "diagnostic", "pass", "--level", "3")
        out = self.record("wushi", "review", "fail")
        self.assertEqual(out["level_after"], 2)
        self.assertEqual(out["next_review"], "2026-01-02")

    def test_failed_probe_keeps_the_level(self):
        self.record("wushi", "diagnostic", "pass", "--level", "3")
        self.record("wushi", "probe", "fail")
        self.assertEqual(self.level("wushi"), 3)

    def test_level_five_needs_edge_and_teach(self):
        self.record("wushi", "diagnostic", "pass", "--level", "4")
        self.record("wushi", "recall", "pass")
        self.record("wushi", "review", "pass")
        self.assertEqual(self.level("wushi"), 4)
        self.record("wushi", "edge", "pass")
        self.assertEqual(self.level("wushi"), 4)
        self.record("wushi", "teach", "pass")
        self.assertEqual(self.level("wushi"), 5)

    def test_told_does_not_count(self):
        self.record("wushi", "told", "pass")
        self.record("wushi", "recall", "pass")
        self.assertEqual(self.level("wushi"), 0)


class Scheduling(Base):
    def test_review_interval_grows_after_passing_reviews(self):
        self.record("wushi", "diagnostic", "pass", "--level", "4")
        first = self.record("wushi", "review", "pass", day="2026-01-08")
        self.assertEqual(first["next_review"], "2026-01-22")  # 7 days doubled
        second = self.record("wushi", "review", "pass", day="2026-01-22")
        self.assertEqual(second["next_review"], "2026-02-19")  # doubled again

    def test_next_lists_due_reviews_first(self):
        self.record("qiji", "diagnostic", "pass", "--level", "2")
        os.environ["STUDY_OPS_TODAY"] = "2026-01-05"
        plan = json.loads(self.run_cli("next", TOPIC))
        self.assertEqual(plan["due"], ["qiji"])
        self.assertIn("复习", plan["plan"][0])

    def test_untouched_subskills_are_never_due(self):
        self.record("qiji", "diagnostic", "pass", "--level", "2")
        os.environ["STUDY_OPS_TODAY"] = "2027-01-01"
        self.assertEqual(study.summarize(TOPIC)["due"], ["qiji"])


class Phases(Base):
    def test_phases_move_from_diagnostic_to_done(self):
        self.assertEqual(study.summarize(TOPIC)["phase"], "diagnostic")
        subs = [s["id"] for s in study.load_map(TOPIC)["subskills"]]
        for sid in subs:
            self.record(sid, "diagnostic", "pass", "--level", "4")
        self.assertEqual(study.summarize(TOPIC)["phase"], "exam")
        for sid in subs:
            self.record(sid, "exam", "pass")
        self.assertEqual(study.summarize(TOPIC)["phase"], "done")

    def test_replay_is_deterministic(self):
        self.record("wushi", "probe", "pass")
        self.record("wushi", "recall", "pass", "-m", "把道理解成道德")
        a = study.summarize(TOPIC)
        b = study.summarize(TOPIC)
        self.assertEqual(a, b)
        self.assertEqual(a["subskills"][0]["misconceptions"][0]["text"], "把道理解成道德")


class Sources(Base):
    def test_add_numbers_files_and_indexes_headings(self):
        src = Path(self.tmp.name) / "notes.md"
        src.write_text("# 标题\n\n正文\n## 小节\n内容\n", encoding="utf-8")
        out = json.loads(self.run_cli("add", "新主题", str(src)))
        self.assertEqual(out["added"], ["01-notes.md"])
        index = (Path(self.tmp.name) / "topics" / "新主题" / "sources" / "INDEX.md").read_text(encoding="utf-8")
        self.assertIn("第 4 行 小节", index)

    def test_check_catches_bad_line_ranges(self):
        p = Path(self.tmp.name) / "topics" / TOPIC / "map.json"
        m = json.loads(p.read_text(encoding="utf-8"))
        m["subskills"][0]["cite"][0]["lines"] = [1, 9999]
        p.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
        out = self.run_cli("check", TOPIC, expect_exit=1)
        self.assertEqual(out, "")

    def test_example_map_passes_check(self):
        out = json.loads(self.run_cli("check", TOPIC))
        self.assertTrue(out["ok"])
        self.assertEqual(out["warnings"], [])

    def test_topic_names_cannot_escape_the_data_dir(self):
        self.run_cli("status", "../x", expect_exit=1)


class Output(Base):
    def test_dashboard_is_self_contained(self):
        out = Path(self.tmp.name) / "dash.html"
        self.run_cli("dashboard", "--out", str(out))
        page = out.read_text(encoding="utf-8")
        self.assertTrue(page.startswith("<!doctype html>"))
        self.assertIn("prefers-color-scheme:dark", page)
        self.assertNotIn("<script src", page)

    def test_status_columns_line_up_with_cjk(self):
        text = self.run_cli("status", TOPIC)
        rows = [l for l in text.splitlines() if "[" in l and "/5" in l and not l.startswith("主题")]
        cols = {study._width(l.split("[")[0]) for l in rows}
        self.assertEqual(len(cols), 1)

    def test_doctor_reports_onboarding_when_empty(self):
        os.environ["STUDY_OPS_DATA"] = str(Path(self.tmp.name) / "empty")
        report = json.loads(self.run_cli("doctor", "--json"))
        self.assertTrue(report["onboardingNeeded"])


class Panel(Base):
    def test_ask_puts_question_and_highlighted_source_on_the_panel(self):
        self.run_cli("ask", TOPIC, "wushi", "--kind", "diagnostic", "-q", "五事是哪五个", "--lines", "6-6")
        st = study.panel_state(TOPIC)
        self.assertEqual(st["current"]["question"], "五事是哪五个")
        self.assertTrue(st["closed_book"])
        self.assertEqual(st["current"]["source"], [])  # no peeking before answering
        self.assertFalse(st["answered"])
        self.record("wushi", "diagnostic", "pass", "--level", "2")
        st = study.panel_state(TOPIC)
        hits = [l["n"] for l in st["current"]["source"] if l["hit"]]
        self.assertEqual(hits, [6])

    def test_probe_shows_the_source_while_answering(self):
        self.run_cli("ask", TOPIC, "wushi", "--kind", "probe", "-q", "题", "--lines", "6-6")
        st = study.panel_state(TOPIC)
        self.assertFalse(st["closed_book"])
        self.assertTrue(st["current"]["source"])

    def test_recording_marks_the_question_answered_and_shows_level_change(self):
        self.run_cli("ask", TOPIC, "wushi", "-q", "题")
        self.record("wushi", "diagnostic", "partial", "--level", "1", "-m", "道=道德")
        st = study.panel_state(TOPIC)
        self.assertTrue(st["answered"])
        self.assertEqual((st["last"]["level_before"], st["last"]["level_after"]), (0, 1))
        self.assertEqual(st["schedule"][0]["id"], "wushi")

    def test_ask_rejects_lines_outside_the_source(self):
        self.run_cli("ask", TOPIC, "wushi", "-q", "题", "--lines", "9000-9001", expect_exit=1)

    def test_panel_serves_page_and_state(self):
        import threading, time, urllib.request, urllib.parse, socket
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
        th = threading.Thread(target=study.main, args=(["panel", TOPIC, "--port", str(port), "--no-open"],), daemon=True)
        with contextlib.redirect_stdout(io.StringIO()):
            th.start()
            time.sleep(0.5)
        base = f"http://127.0.0.1:{port}"
        page = urllib.request.urlopen(base + "/t/" + urllib.parse.quote(TOPIC)).read().decode()
        self.assertIn("学习面板", page)
        state = json.loads(urllib.request.urlopen(base + "/api/state?topic=" + urllib.parse.quote(TOPIC)).read())
        self.assertEqual(state["summary"]["topic"], TOPIC)


class QuickMode(Base):
    MODE = "quick"

    def test_starts_at_level_one_without_diagnostic(self):
        s = study.summarize(TOPIC)
        self.assertEqual(s["phase"], "learn")
        self.assertEqual({r["level"] for r in s["subskills"]}, {1})
        self.assertEqual(s["target"], 3)

    def test_each_pass_is_worth_a_level_up_to_the_target(self):
        self.assertEqual(self.record("wushi", "probe", "pass")["level_after"], 2)
        self.assertEqual(self.record("wushi", "probe", "pass")["level_after"], 3)
        self.assertEqual(self.record("wushi", "probe", "pass")["level_after"], 3)  # beyond target needs strict rules

    def test_partial_and_told_do_not_count(self):
        self.record("wushi", "probe", "partial")
        self.record("wushi", "told", "pass")
        self.assertEqual(self.level("wushi"), 1)

    def test_failed_review_still_costs_a_level(self):
        self.record("wushi", "probe", "pass")
        self.assertEqual(self.record("wushi", "review", "fail")["level_after"], 1)

    def test_done_when_every_subskill_reaches_target_without_exam(self):
        for sid in [s["id"] for s in study.load_map(TOPIC)["subskills"]]:
            self.record(sid, "probe", "pass")
            self.record(sid, "probe", "pass")
        self.assertEqual(study.summarize(TOPIC)["phase"], "done")


if __name__ == "__main__":
    unittest.main()
