#!/usr/bin/env python3
"""study-ops: the bookkeeping half of a Socratic tutor.

The AI asks the questions. This script keeps the records and makes the calls
that should not depend on how generous a model feels today: which level a
learner has earned, what is due for review, and what to study next.

Files are canonical. Every judgement is replayed from `log.jsonl`, so the
same log always produces the same skill map.

Standard library only. Python 3.10+.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

VERSION = "0.1.0"
ROOT = Path(__file__).resolve().parent

KINDS = {
    "diagnostic": "placement question at the start (use --level to place)",
    "probe": "question right after something was taught",
    "recall": "unprompted recall, asked later without warning",
    "review": "spaced review that came due",
    "edge": "edge case or devil's-advocate question",
    "teach": "learner explains it as if teaching someone",
    "exam": "final mixed assessment",
    "told": "tutor gave the answer after repeated misses",
}
RESULTS = ("pass", "partial", "fail")
# Unprompted checks: a level only rises if at least one pass came from these.
UNPROMPTED = {"recall", "review", "exam"}
# Failing one of these costs a level: the learner had it and lost it.
COSTLY = {"recall", "review", "exam"}
# Days until the next review, by level reached.
BASE_INTERVAL = {0: 0, 1: 1, 2: 1, 3: 2, 4: 7, 5: 21}
MAX_INTERVAL = 90
MODES = ("quick", "strict")
# quick: read the article first, start at level 1, every pass is worth one level up to the target.
QUICK_START = 1
# Questions answered from memory: the panel hides the source until the answer is recorded.
CLOSED_BOOK = {"diagnostic", "recall", "review", "edge", "teach", "exam"}
LEVEL_NAMES = {
    0: "没听过",
    1: "听说过",
    2: "能跟上",
    3: "提示下能做",
    4: "能独立做",
    5: "能教别人",
}


# ---------------------------------------------------------------- paths

def data_root() -> Path:
    env = os.environ.get("STUDY_OPS_DATA")
    return Path(env).expanduser().resolve() if env else ROOT / "data"


def topics_dir() -> Path:
    return data_root() / "topics"


def topic_dir(topic: str) -> Path:
    if not topic or "/" in topic or "\\" in topic or topic.startswith("."):
        die(f"主题名不能为空，不能含斜杠，不能以点开头：{topic!r}")
    return topics_dir() / topic


def today() -> dt.date:
    env = os.environ.get("STUDY_OPS_TODAY")
    return dt.date.fromisoformat(env) if env else dt.date.today()


def die(msg: str, code: int = 1) -> None:
    print(f"错误：{msg}", file=sys.stderr)
    sys.exit(code)


def emit(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


# ---------------------------------------------------------------- sources

def _to_text(src: Path) -> str:
    suffix = src.suffix.lower()
    if suffix in (".md", ".markdown", ".txt", ".text"):
        return src.read_text(encoding="utf-8", errors="replace")
    if suffix in (".html", ".htm"):
        raw = src.read_text(encoding="utf-8", errors="replace")
        raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", raw)
        raw = re.sub(r"(?i)<br\s*/?>|</p>|</h[1-6]>|</li>|</div>", "\n", raw)
        raw = re.sub(r"(?i)<h([1-6])[^>]*>", lambda m: "\n" + "#" * int(m[1]) + " ", raw)
        return html.unescape(re.sub(r"<[^>]+>", "", raw))
    if suffix == ".pdf":
        exe = shutil.which("pdftotext")
        if not exe:
            die("读 PDF 需要 pdftotext（poppler）。macOS：brew install poppler；或先自己转成 .md/.txt 再加。")
        out = subprocess.run([exe, "-layout", str(src), "-"], capture_output=True, text=True)
        if out.returncode != 0:
            die(f"pdftotext 失败：{out.stderr.strip()}")
        return out.stdout
    die(f"不支持的格式：{src.suffix}（支持 .md .txt .html .pdf）")
    return ""


def _headings(lines: list[str]) -> list[tuple[int, int, str]]:
    found = []
    for i, line in enumerate(lines, 1):
        m = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if m:
            found.append((i, len(m[1]), m[2]))
    return found


def write_index(tdir: Path) -> Path:
    sdir = tdir / "sources"
    parts = [f"# 材料索引\n\n引用格式：`文件名:起始行-结束行`。行号以本目录里的文件为准。\n"]
    for f in sorted(sdir.glob("*")):
        if f.name == "INDEX.md" or not f.is_file():
            continue
        lines = f.read_text(encoding="utf-8").splitlines()
        parts.append(f"\n## {f.name}（共 {len(lines)} 行）\n")
        heads = _headings(lines)
        if heads:
            for ln, depth, title in heads:
                parts.append(f"{'  ' * (depth - 1)}- 第 {ln} 行 {title}")
        else:
            for start in range(1, len(lines) + 1, 200):
                end = min(start + 199, len(lines))
                first = next((l.strip() for l in lines[start - 1:end] if l.strip()), "")
                parts.append(f"- 第 {start}–{end} 行：{first[:40]}")
    out = sdir / "INDEX.md"
    out.write_text("\n".join(parts) + "\n", encoding="utf-8")
    return out


def cmd_add(a) -> None:
    tdir = topic_dir(a.topic)
    sdir = tdir / "sources"
    sdir.mkdir(parents=True, exist_ok=True)
    existing = [f for f in sdir.glob("*") if f.name != "INDEX.md"]
    n = len(existing)
    added = []
    for p in a.files:
        src = Path(p).expanduser()
        if not src.is_file():
            die(f"找不到文件：{src}")
        n += 1
        stem = re.sub(r"[\\/:*?\"<>|\s]+", "-", src.stem).strip("-") or "source"
        dest = sdir / f"{n:02d}-{stem}.md"
        dest.write_text(_to_text(src), encoding="utf-8")
        added.append(dest.name)
    idx = write_index(tdir)
    (tdir / "log.jsonl").touch()
    emit({"topic": a.topic, "added": added, "index": str(idx),
          "next": "读 INDEX.md，按 modes/add.md 拆出子技能，写 map.json，再跑 check"})


def cmd_cite(a) -> None:
    f = topic_dir(a.topic) / "sources" / a.file
    if not f.is_file():
        die(f"没有这个材料文件：{a.file}")
    lines = f.read_text(encoding="utf-8").splitlines()
    start, end = max(1, a.start), min(len(lines), a.end)
    if start > end:
        die(f"行号超出范围：文件共 {len(lines)} 行")
    for i in range(start, end + 1):
        print(f"{i:>6}  {lines[i - 1]}")


# ---------------------------------------------------------------- map

def load_map(topic: str) -> dict:
    p = topic_dir(topic) / "map.json"
    if not p.is_file():
        die(f"主题「{topic}」还没有 map.json。先按 modes/add.md 拆技能图。")
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        die(f"map.json 不是合法 JSON：{e}")
    return {}


def mode_of(m: dict) -> str:
    return m.get("mode", "quick")


def target_of(m: dict) -> int:
    return m.get("target", 3 if mode_of(m) == "quick" else 4)


def validate_map(topic: str, m: dict) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    subs = m.get("subskills")
    if not isinstance(subs, list) or not subs:
        return ["map.json 里要有非空的 subskills 列表"], warnings
    if mode_of(m) not in MODES:
        errors.append("mode 只能是 quick 或 strict")
    if target_of(m) not in (2, 3, 4, 5):
        errors.append("target 只能是 2～5")
    lo, hi = (2, 8) if mode_of(m) == "quick" else (3, 12)
    if not lo <= len(subs) <= hi:
        warnings.append(f"子技能有 {len(subs)} 个；{'快速档每篇挑 2～4 个最快' if mode_of(m) == 'quick' else '严格档一轮学 4～10 个最合适'}")
    sdir = topic_dir(topic) / "sources"
    seen = set()
    for s in subs:
        sid = s.get("id")
        if not sid or not re.fullmatch(r"[A-Za-z0-9_-]+", str(sid)):
            errors.append(f"子技能 id 只能用字母、数字、下划线和短横：{sid!r}")
            continue
        if sid in seen:
            errors.append(f"子技能 id 重复：{sid}")
        seen.add(sid)
        if not s.get("name"):
            errors.append(f"{sid} 没有 name")
        cites = s.get("cite") or []
        if not cites:
            warnings.append(f"{sid} 没有挂原文出处（cite），出题时没法对回材料")
        for c in cites:
            f = sdir / str(c.get("file", ""))
            rng = c.get("lines") or []
            if not f.is_file():
                errors.append(f"{sid} 引用的材料不存在：{c.get('file')}")
                continue
            total = len(f.read_text(encoding="utf-8").splitlines())
            if len(rng) != 2 or not all(isinstance(x, int) for x in rng) or not 1 <= rng[0] <= rng[1] <= total:
                errors.append(f"{sid} 的行号 {rng} 不对：{c.get('file')} 共 {total} 行")
    return errors, warnings


def cmd_check(a) -> None:
    m = load_map(a.topic)
    errors, warnings = validate_map(a.topic, m)
    emit({"topic": a.topic, "ok": not errors, "errors": errors, "warnings": warnings,
          "subskills": len(m.get("subskills") or [])})
    if errors:
        sys.exit(1)


# ---------------------------------------------------------------- log & replay

def read_log(topic: str) -> list[dict]:
    p = topic_dir(topic) / "log.jsonl"
    if not p.is_file():
        return []
    events = []
    for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            die(f"log.jsonl 第 {n} 行不是合法 JSON")
    return events


def _fresh(level: int = 0) -> dict:
    return {"level": level, "placed": False, "passes": [], "events": 0, "due": None,
            "interval": 0, "last": None, "misconceptions": []}


def replay(m: dict, events: list[dict]) -> dict:
    """Recompute every subskill's state from the log. Pure function."""
    quick = mode_of(m) == "quick"
    target = target_of(m)
    state = {s["id"]: _fresh(QUICK_START if quick else 0) for s in m["subskills"]}
    for e in events:
        st = state.get(e.get("subskill"))
        if st is None:
            continue
        day = dt.date.fromisoformat(e["date"])
        kind, result = e["kind"], e["result"]
        st["events"] += 1
        st["last"] = e["date"]
        if e.get("misconception"):
            st["misconceptions"].append({"date": e["date"], "text": e["misconception"]})
        if kind == "diagnostic":
            if e.get("level") is not None:
                st["level"] = int(e["level"])
            st["placed"] = True
            st["passes"] = []
        elif kind == "told":
            st["due"] = day.isoformat()
            continue
        elif result == "pass":
            st["passes"].append(kind)
            lv = st["level"]
            kinds = set(st["passes"])
            if quick and lv < target:
                st["level"], st["passes"] = lv + 1, []
            elif lv < 4 and len(st["passes"]) >= 2 and kinds & UNPROMPTED:
                st["level"], st["passes"] = lv + 1, []
            elif lv == 4 and {"edge", "teach"} <= kinds:
                st["level"], st["passes"] = 5, []
        elif kind in COSTLY:
            st["level"] = max(0, st["level"] - 1)
            st["passes"] = []
        # schedule
        if result != "pass":
            st["interval"] = 1 if kind != "diagnostic" else BASE_INTERVAL[st["level"]]
        else:
            base = BASE_INTERVAL[st["level"]]
            st["interval"] = min(MAX_INTERVAL, max(base, st["interval"] * 2)) if kind == "review" else base
        st["due"] = (day + dt.timedelta(days=st["interval"])).isoformat()
    return state


def summarize(topic: str) -> dict:
    m = load_map(topic)
    events = read_log(topic)
    state = replay(m, events)
    target = target_of(m)
    quick = mode_of(m) == "quick"
    t = today().isoformat()
    rows, due, focus = [], [], None
    for s in m["subskills"]:
        st = state[s["id"]]
        started = st["events"] > 0
        is_due = started and st["due"] is not None and st["due"] <= t
        if is_due:
            due.append(s["id"])
        if focus is None and st["level"] < target:
            focus = s["id"]
        rows.append({"id": s["id"], "name": s["name"], "level": st["level"], "started": started,
                     "due": st["due"], "is_due": is_due, "passes_toward_next": st["passes"],
                     "misconceptions": st["misconceptions"][-3:], "cite": s.get("cite", [])})
    placed = any(state[s["id"]]["placed"] for s in m["subskills"])
    all_target = all(r["level"] >= target for r in rows)
    exam_events = [e for e in events if e["kind"] == "exam"]
    last_reach = max((e["date"] for e in events), default=None)
    exam_ok = all_target and rows and all(
        any(e["subskill"] == r["id"] and e["result"] == "pass" for e in exam_events) for r in rows)
    overall = round(100 * sum(r["level"] for r in rows) / (5 * len(rows))) if rows else 0
    if quick:
        phase = "done" if all_target else "learn"
    elif not placed:
        phase = "diagnostic"
    elif exam_ok:
        phase = "done"
    elif all_target:
        phase = "exam"
    else:
        phase = "learn"
    return {"topic": topic, "title": m.get("title", topic), "goal": m.get("goal", ""),
            "mode": mode_of(m), "target": target, "today": t, "phase": phase, "overall": overall,
            "due": due, "focus": focus, "subskills": rows, "events": len(events),
            "last_activity": last_reach}


def _width(s: str) -> int:
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def _fit(s: str, width: int) -> str:
    """Pad or cut `s` to `width` terminal columns (CJK counts as two)."""
    if _width(s) > width:
        while _width(s) > width - 1:
            s = s[:-1]
        s += "…"
    return s + " " * (width - _width(s))


def bar(level: int) -> str:
    return "█" * (level * 2) + "░" * (10 - level * 2)


def render_status(s: dict) -> str:
    out = [_fit(f"主题：{s['title']}", 38) + f"总进度 [{bar(round(s['overall'] / 20))}] {s['overall']}%",
           "-" * 72]
    for r in s["subskills"]:
        mark = ""
        if r["level"] >= s["target"]:
            mark = "  ✓ 达标"
        if r["id"] == s["focus"]:
            mark = "  ← 当前重点"
        if r["is_due"]:
            mark += "  ⟳ 今天复习"
        out.append(f"{_fit(r['id'], 10)}{_fit(r['name'], 34)} [{bar(r['level'])}]  {r['level']}/5{mark}")
    out.append("-" * 72)
    phase = {"diagnostic": "还没诊断：先问 3～5 题定起点", "learn": "学习中",
             "exam": "全部达标：可以结业考了", "done": "已结业"}[s["phase"]]
    mode = "快速档" if s["mode"] == "quick" else "严格档"
    out.append(f"{mode}　阶段：{phase}　目标：每项 {s['target']}/5　今天到期：{len(s['due'])} 项")
    return "\n".join(out)


def cmd_status(a) -> None:
    s = summarize(a.topic)
    if a.json:
        emit(s)
    else:
        print(render_status(s))


def cmd_next(a) -> None:
    s = summarize(a.topic)
    plan = []
    if s["phase"] == "diagnostic":
        plan.append("诊断：从易到难问 3～5 题，覆盖不同子技能；每题用 record --kind diagnostic --level N 定级")
    if s["due"]:
        plan.append(f"先复习到期的：{', '.join(s['due'])}（不预告，直接问，用 --kind review 记录）")
    if s["phase"] == "learn" and s["focus"]:
        f = next(r for r in s["subskills"] if r["id"] == s["focus"])
        if s["mode"] == "quick":
            plan.append(f"快速档：问 {f['id']} {f['name']}（现在 {f['level']}/5，目标 {s['target']}）。"
                        "一道解释原因或预测，一道套到学习者自己的事上；答对一题升一级，不做诊断")
        else:
            plan.append(f"再推进当前重点 {f['id']} {f['name']}（现在 {f['level']}/5）")
    if s["phase"] == "exam":
        plan.append("全部达标：按 modes/exam.md 做结业考，每个子技能至少一题，外加一道综合题")
    if s["phase"] == "done":
        plan.append("已达标：以后只做到期复习；想吃透就把 map.json 的 mode 改成 strict" if s["mode"] == "quick"
                    else "已结业：只做到期复习；想更深就把 target 调到 5")
    emit({**{k: s[k] for k in ("topic", "title", "phase", "today", "due", "focus", "overall")},
          "plan": plan,
          "open_misconceptions": [{"id": r["id"], **mc} for r in s["subskills"] for mc in r["misconceptions"]]})


def cmd_record(a) -> None:
    m = load_map(a.topic)
    ids = {s["id"] for s in m["subskills"]}
    if a.subskill not in ids:
        die(f"没有子技能 {a.subskill}；可选：{', '.join(sorted(ids))}")
    if a.level is not None and a.kind != "diagnostic":
        die("--level 只能和 --kind diagnostic 一起用：其他题的级别由记录推算，不能直接给")
    if a.level is not None and not 0 <= a.level <= 5:
        die("--level 只能是 0～5")
    before = summarize(a.topic)
    lv_before = next(r["level"] for r in before["subskills"] if r["id"] == a.subskill)
    event = {"ts": dt.datetime.now().isoformat(timespec="seconds"), "date": today().isoformat(),
             "subskill": a.subskill, "kind": a.kind, "result": a.result}
    for key in ("question", "answer", "note", "misconception"):
        val = getattr(a, key)
        if val:
            event[key] = val
    if a.level is not None:
        event["level"] = a.level
    with (topic_dir(a.topic) / "log.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(event, ensure_ascii=False) + "\n")
    after = summarize(a.topic)
    row = next(r for r in after["subskills"] if r["id"] == a.subskill)
    emit({"recorded": event, "level_before": lv_before, "level_after": row["level"],
          "changed": row["level"] != lv_before, "next_review": row["due"],
          "passes_toward_next": row["passes_toward_next"], "phase": after["phase"]})


# ---------------------------------------------------------------- live panel

def read_lines(topic: str, file: str, start: int, end: int, context: int = 0) -> list[dict]:
    f = topic_dir(topic) / "sources" / file
    if not f.is_file():
        return []
    lines = f.read_text(encoding="utf-8").splitlines()
    lo, hi = max(1, start - context), min(len(lines), end + context)
    return [{"n": i, "text": lines[i - 1], "hit": start <= i <= end} for i in range(lo, hi + 1)]


def _parse_lines(spec: str) -> list[int]:
    m = re.fullmatch(r"\s*(\d+)\s*(?:[-–~]\s*(\d+))?\s*", spec or "")
    if not m:
        die(f"--lines 的格式是 起-止，例如 712-716：{spec!r}")
    a = int(m[1])
    return [a, int(m[2] or a)]


def cmd_ask(a) -> None:
    m = load_map(a.topic)
    sub = next((s for s in m["subskills"] if s["id"] == a.subskill), None)
    if sub is None:
        die(f"没有子技能 {a.subskill}")
    cite = (sub.get("cite") or [{}])[0]
    file = a.file or cite.get("file")
    lines = _parse_lines(a.lines) if a.lines else cite.get("lines")
    if file and lines and not read_lines(a.topic, file, lines[0], lines[1]):
        die(f"引用的原文不存在：{file} {lines}")
    cur = {"ts": dt.datetime.now().isoformat(timespec="seconds"), "subskill": a.subskill,
           "kind": a.kind, "question": a.question, "file": file, "lines": lines,
           "log_len": len(read_log(a.topic))}
    (topic_dir(a.topic) / "current.json").write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
    emit({"asked": cur})


def panel_state(topic: str) -> dict:
    m = load_map(topic)
    s = summarize(topic)
    events = read_log(topic)
    names = {r["id"]: r["name"] for r in s["subskills"]}
    cur = None
    p = topic_dir(topic) / "current.json"
    if p.is_file():
        cur = json.loads(p.read_text(encoding="utf-8"))
        cur["name"] = names.get(cur.get("subskill"), "")
        cur["source"] = read_lines(topic, cur["file"], *cur["lines"], context=2) if cur.get("file") and cur.get("lines") else []
    last = None
    if events:
        e = events[-1]
        before = replay(m, events[:-1]).get(e["subskill"], {}).get("level", 0)
        after = replay(m, events).get(e["subskill"], {}).get("level", 0)
        last = {**e, "name": names.get(e["subskill"], ""), "level_before": before, "level_after": after}
    answered = bool(cur and len(events) > cur.get("log_len", len(events)))
    schedule = sorted(({"date": r["due"], "id": r["id"], "name": r["name"]} for r in s["subskills"]
                       if r["started"] and r["due"]), key=lambda x: x["date"])
    closed = bool(cur and cur.get("kind") in CLOSED_BOOK and not answered)
    if closed:
        cur["source"] = []
    return {"summary": s, "current": cur, "answered": answered, "closed_book": closed,
            "last": last, "schedule": schedule,
            "level_names": LEVEL_NAMES, "kinds": KINDS}


PANEL_HTML = r"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>学习面板</title><style>
:root{--bg:#fbfaf7;--card:#fff;--fg:#1d1c1a;--fg2:#55534d;--muted:#8a877f;--line:#e4e1d8;--accent:#b4532a;--accent-bg:#f5e9df;
--good:#3d7a4f;--good-bg:#e6f1e8;--bad:#a83a32;--bad-bg:#f6e4e2;--warn:#9a6a12;--warn-bg:#f8efd9;--track:#ece9e1;--hl:#fff4d6}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#1a1917;--card:#242320;--fg:#ece9e2;--fg2:#c4c0b6;--muted:#8f8b82;
--line:#3a3833;--accent:#e08a5f;--accent-bg:#3a2a20;--good:#7fbf8f;--good-bg:#1f3326;--bad:#e5867c;--bad-bg:#3a2321;--warn:#e0b45a;--warn-bg:#3a3020;--track:#34322d;--hl:#3b3420}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.65 -apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",system-ui,sans-serif}
main{max-width:1080px;margin:0 auto;padding:22px 16px 40px;display:grid;grid-template-columns:minmax(0,1.45fr) minmax(0,1fr);gap:18px}
header{grid-column:1/-1;display:flex;flex-wrap:wrap;align-items:baseline;gap:10px}
h1{font-size:20px;margin:0}.muted{color:var(--muted);font-size:13px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px 18px;margin:0 0 16px}
.card h2{font-size:14px;margin:0 0 10px;color:var(--fg2);font-weight:600}
.chip{display:inline-block;font-size:12px;padding:1px 9px;border-radius:999px;background:var(--accent-bg);color:var(--accent);margin-right:6px}
.chip.good{background:var(--good-bg);color:var(--good)}.chip.bad{background:var(--bad-bg);color:var(--bad)}.chip.warn{background:var(--warn-bg);color:var(--warn)}
.q{font-size:18px;line-height:1.6;margin:8px 0 4px;font-weight:600}
.src{margin:12px 0 0;border-top:1px solid var(--line);padding-top:10px;max-height:460px;overflow:auto;position:relative}
.ln{display:grid;grid-template-columns:44px minmax(0,1fr);gap:8px;padding:2px 6px;border-radius:6px;font-size:14px;color:var(--fg2)}
.ln b{font-weight:400;color:var(--muted);text-align:right;font-variant-numeric:tabular-nums}
.ln.hit{background:var(--hl);color:var(--fg)}.ln.ctx{opacity:.7;font-size:13px}
.wait{margin-top:12px;font-size:13px;color:var(--accent)}
.res{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.res .lv{font-weight:600}
.mc{margin:8px 0 0;font-size:14px;color:var(--fg2)}
.row{display:grid;grid-template-columns:minmax(0,1fr) 84px 34px;gap:8px;align-items:center;padding:6px 0;border-top:1px solid var(--line);font-size:14px}
.row:first-of-type{border-top:0}.row.cur{font-weight:600}
.track{height:7px;border-radius:4px;background:var(--track);overflow:hidden}.fill{height:100%;background:var(--accent)}.fill.ok{background:var(--good)}
.tag{font-size:11px;margin-left:4px;color:var(--warn)}.tag.f{color:var(--accent)}
ul{margin:0;padding-left:18px;font-size:14px;color:var(--fg2)}li{margin:3px 0}
.empty{color:var(--muted);font-size:14px}
@media (max-width:760px){main{grid-template-columns:minmax(0,1fr)}}
</style></head><body><main>
<header><h1 id="title">学习面板</h1><span class="muted" id="meta"></span></header>
<section><div class="card" id="current"></div><div class="card" id="last"></div></section>
<section><div class="card"><h2>技能图</h2><div id="map"></div></div>
<div class="card"><h2>还没理清的地方</h2><div id="mcs"></div></div>
<div class="card"><h2>复习日程</h2><div id="sched"></div></div></section>
</main><script>
const TOPIC=decodeURIComponent(location.pathname.split('/').filter(Boolean).pop()||'');
const KIND={diagnostic:'诊断',probe:'追问',recall:'回忆',review:'复习',edge:'边界题',teach:'讲给外行听',exam:'结业考',told:'讲解'};
const RES={pass:['答对','good'],partial:['对一半','warn'],fail:['没对','bad']};
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
let sig='';
async function tick(){
  let d;try{const r=await fetch('/api/state?topic='+encodeURIComponent(TOPIC),{cache:'no-store'});d=await r.json();}catch(e){return}
  const k=JSON.stringify(d);if(k===sig)return;sig=k;
  if(d.error){document.getElementById('current').innerHTML='<p class="empty">'+esc(d.error)+'</p>';return}
  const s=d.summary;document.getElementById('title').textContent=s.title;
  const ph={diagnostic:'诊断中',learn:'学习中',exam:'可结业考',done:s.mode==='quick'?'已学完':'已结业'}[s.phase];
  document.getElementById('meta').textContent=`${s.mode==='quick'?'快速档':'严格档'} · ${ph} · 总进度 ${s.overall}% · 目标每项 ${s.target}/5 · ${s.today}`;
  const c=d.current;let h='<h2>当前这道题</h2>';
  if(!c){h+='<p class="empty">还没有出题。</p>'}else{
    h+=`<span class="chip">${KIND[c.kind]||'提问'}</span><span class="chip">${esc(c.subskill)} ${esc(c.name)}</span>`;
    h+=`<div class="q">${esc(c.question)}</div>`;
    if(c.source&&c.source.length){h+=`<div class="muted">原文 ${esc(c.file)} 第 ${c.lines[0]}${c.lines[1]!==c.lines[0]?'–'+c.lines[1]:''} 行</div><div class="src">`+
      c.source.filter(l=>l.hit||l.text.trim()).map(l=>{const tx=l.hit?l.text:(l.text.length>48?l.text.slice(0,48)+'…':l.text);
        return `<div class="ln${l.hit?' hit':' ctx'}"><b>${l.n}</b><span>${esc(tx)||'&nbsp;'}</span></div>`}).join('')+'</div>'}
    if(d.closed_book)h+='<p class="muted" style="margin-top:12px">这题凭记忆答，原文在你答完后显示，到时可以对照。</p>';
    h+=d.answered?'<div class="wait">已作答，判定见下方；上面是这题考的原文</div>':'<div class="wait">在对话里回答，这里会自动更新</div>'}
  document.getElementById('current').innerHTML=h;
  const box=document.querySelector('.src'),hit=box&&box.querySelector('.hit');if(hit)box.scrollTop=hit.offsetTop-box.offsetTop-40;
  const L=d.last;let g='<h2>上一题</h2>';
  if(!L){g+='<p class="empty">还没有记录。</p>'}else{
    const [rt,rc]=RES[L.result]||[L.result,''];
    const mv=L.level_after>L.level_before?`<span class="lv" style="color:var(--good)">${L.level_before} → ${L.level_after} 级 ↑</span>`:
      L.level_after<L.level_before?`<span class="lv" style="color:var(--bad)">${L.level_before} → ${L.level_after} 级 ↓</span>`:`<span class="muted">保持 ${L.level_after} 级</span>`;
    g+=`<div class="res"><span class="chip ${rc}">${rt}</span><span class="chip">${KIND[L.kind]||L.kind}</span><span>${esc(L.name)}</span>${mv}</div>`;
    if(L.question)g+=`<p class="mc">题：${esc(L.question)}</p>`;
    if(L.misconception)g+=`<p class="mc">记下的误解：${esc(L.misconception)}</p>`;
    if(L.note)g+=`<p class="mc">备注：${esc(L.note)}</p>`}
  document.getElementById('last').innerHTML=g;
  document.getElementById('map').innerHTML=s.subskills.map(r=>{
    const ok=r.level>=s.target?' ok':'';const cur=c&&c.subskill===r.id?' cur':'';
    let t='';if(r.id===s.focus)t+='<span class="tag f">重点</span>';if(r.is_due)t+='<span class="tag">今天复习</span>';
    return `<div class="row${cur}"><div>${esc(r.name)}${t}</div><div class="track" title="${esc(d.level_names[r.level])}"><div class="fill${ok}" style="width:${r.level*20}%"></div></div><div>${r.level}/5</div></div>`}).join('');
  const mcs=s.subskills.flatMap(r=>r.misconceptions.map(m=>`<li><b>${esc(r.id)}</b> ${esc(m.text)} <span class="muted">${m.date}</span></li>`));
  document.getElementById('mcs').innerHTML=mcs.length?'<ul>'+mcs.join('')+'</ul>':'<p class="empty">暂无</p>';
  document.getElementById('sched').innerHTML=d.schedule.length?'<ul>'+d.schedule.map(x=>`<li>${x.date} · ${esc(x.id)} ${esc(x.name)}</li>`).join('')+'</ul>':'<p class="empty">诊断后才有复习日程</p>';
}
tick();setInterval(tick,2000);
</script></body></html>"""


def cmd_panel(a) -> None:
    import http.server
    import socket
    import urllib.parse
    import webbrowser

    load_map(a.topic)

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, body: bytes, ctype: str, code: int = 200):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            url = urllib.parse.urlparse(self.path)
            if url.path == "/api/state":
                topic = urllib.parse.parse_qs(url.query).get("topic", [a.topic])[0] or a.topic
                try:
                    state = panel_state(topic)
                except SystemExit:
                    state = {"error": f"读不到主题「{topic}」"}
                self._send(json.dumps(state, ensure_ascii=False).encode(), "application/json; charset=utf-8")
            elif url.path.startswith("/t/"):
                self._send(PANEL_HTML.encode(), "text/html; charset=utf-8")
            else:
                self.send_response(302)
                self.send_header("Location", "/t/" + urllib.parse.quote(a.topic))
                self.end_headers()

    port = a.port
    if port == 0:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/t/{urllib.parse.quote(a.topic)}"
    print(url, flush=True)
    if not a.no_open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


# ---------------------------------------------------------------- doctor & list

def list_topics() -> list[str]:
    d = topics_dir()
    return sorted(p.name for p in d.iterdir() if p.is_dir() and not p.name.startswith(".")) if d.is_dir() else []


def cmd_doctor(a) -> None:
    topics, problems, due_total = [], [], 0
    for t in list_topics():
        has_map = (topic_dir(t) / "map.json").is_file()
        item = {"topic": t, "has_map": has_map}
        if has_map:
            errors, _ = validate_map(t, load_map(t))
            if errors:
                problems.append({"topic": t, "errors": errors})
            else:
                s = summarize(t)
                item.update(phase=s["phase"], due=len(s["due"]), overall=s["overall"])
                due_total += len(s["due"])
        topics.append(item)
    report = {"version": VERSION, "data_root": str(data_root()), "python": sys.version.split()[0],
              "onboardingNeeded": not topics, "topics": topics, "due_total": due_total,
              "problems": problems, "pdftotext": bool(shutil.which("pdftotext"))}
    if a.json:
        emit(report)
    else:
        print(f"study-ops {VERSION}　数据目录：{report['data_root']}")
        if not topics:
            print("还没有主题。用 python3 study.py add <主题> <材料文件> 开始，或在 AI 里说「我想学 …」。")
        for t in topics:
            extra = f"　阶段 {t.get('phase')}　进度 {t.get('overall')}%　今天到期 {t.get('due')}" if t.get("phase") else "　（还没有技能图）"
            print(f"- {t['topic']}{extra}")
        for p in problems:
            print(f"! {p['topic']}：{'；'.join(p['errors'])}")


def cmd_example(a) -> None:
    src = ROOT / "examples" / "sunzi"
    name = a.topic
    tdir = topic_dir(name)
    if (tdir / "map.json").exists():
        die(f"主题「{name}」已经存在：{tdir}")
    (tdir / "sources").mkdir(parents=True, exist_ok=True)
    shutil.copy(src / "孙子兵法-前三篇.md", tdir / "sources" / "01-孙子兵法-前三篇.md")
    shutil.copy(src / "map.json", tdir / "map.json")
    (tdir / "log.jsonl").touch()
    write_index(tdir)
    emit({"topic": name, "path": str(tdir), "next": "在 AI 里说「教我孙子兵法」，或运行 python3 study.py status " + name})


# ---------------------------------------------------------------- dashboard

CSS = """
:root{--bg:#fbfaf7;--card:#fff;--fg:#1d1c1a;--fg2:#55534d;--muted:#8a877f;--line:#e4e1d8;
--accent:#b4532a;--accent-bg:#f5e9df;--good:#3d7a4f;--good-bg:#e6f1e8;--warn:#9a6a12;--warn-bg:#f8efd9;--track:#ece9e1}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#1a1917;--card:#242320;--fg:#ece9e2;
--fg2:#c4c0b6;--muted:#8f8b82;--line:#3a3833;--accent:#e08a5f;--accent-bg:#3a2a20;--good:#7fbf8f;--good-bg:#1f3326;
--warn:#e0b45a;--warn-bg:#3a3020;--track:#34322d}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",system-ui,sans-serif}
main{max-width:880px;margin:0 auto;padding:28px 16px 48px}
h1{font-size:24px;margin:0 0 4px}.sub{color:var(--muted);margin:0 0 24px}
.topic{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px 20px;margin:0 0 18px}
.topic h2{font-size:18px;margin:0}.goal{color:var(--fg2);margin:4px 0 12px;font-size:14px}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 14px}
.chip{font-size:13px;padding:2px 10px;border-radius:999px;background:var(--accent-bg);color:var(--accent)}
.chip.good{background:var(--good-bg);color:var(--good)}.chip.warn{background:var(--warn-bg);color:var(--warn)}
.row{display:grid;grid-template-columns:minmax(0,1fr) 120px 44px;gap:10px;align-items:center;padding:6px 0;border-top:1px solid var(--line)}
.row:first-of-type{border-top:0}
.name{overflow-wrap:anywhere}.name small{color:var(--muted);margin-left:6px}
.track{height:8px;border-radius:4px;background:var(--track);overflow:hidden}
.fill{height:100%;background:var(--accent)}.fill.ok{background:var(--good)}
.lv{text-align:right;font-variant-numeric:tabular-nums;color:var(--fg2)}
.tag{font-size:12px;margin-left:6px;color:var(--warn)}.tag.focus{color:var(--accent)}
details{margin-top:12px}summary{cursor:pointer;color:var(--fg2);font-size:14px}
ul{margin:8px 0 0;padding-left:20px;color:var(--fg2);font-size:14px}
.empty{color:var(--muted)}
@media (max-width:520px){.row{grid-template-columns:minmax(0,1fr) 64px 40px}}
"""


def cmd_dashboard(a) -> None:
    blocks = []
    for t in list_topics():
        if not (topic_dir(t) / "map.json").is_file():
            continue
        errors, _ = validate_map(t, load_map(t))
        if errors:
            continue
        s = summarize(t)
        phase = {"diagnostic": "待诊断", "learn": "学习中", "exam": "可结业考", "done": "已结业"}[s["phase"]]
        chips = [f'<span class="chip">{phase}</span>', f'<span class="chip">总进度 {s["overall"]}%</span>']
        chips.append(f'<span class="chip warn">今天复习 {len(s["due"])} 项</span>' if s["due"]
                     else '<span class="chip good">今天没有到期复习</span>')
        rows = []
        for r in s["subskills"]:
            tag = ""
            if r["id"] == s["focus"]:
                tag += '<span class="tag focus">当前重点</span>'
            if r["is_due"]:
                tag += '<span class="tag">今天复习</span>'
            ok = " ok" if r["level"] >= s["target"] else ""
            rows.append(f'<div class="row"><div class="name">{html.escape(r["name"])}<small>{html.escape(r["id"])}</small>{tag}</div>'
                        f'<div class="track" title="{LEVEL_NAMES[r["level"]]}"><div class="fill{ok}" style="width:{r["level"] * 20}%"></div></div>'
                        f'<div class="lv">{r["level"]}/5</div></div>')
        mcs = [f'<li>{html.escape(r["name"])}：{html.escape(mc["text"])}（{mc["date"]}）</li>'
               for r in s["subskills"] for mc in r["misconceptions"]]
        recent = [e for e in read_log(t)][-8:][::-1]
        rec = [f'<li>{e["date"]} · {html.escape(e["subskill"])} · {e["kind"]} · {e["result"]}'
               f'{(" · " + html.escape(e["question"][:60])) if e.get("question") else ""}</li>' for e in recent]
        blocks.append(
            f'<section class="topic"><h2>{html.escape(s["title"])}</h2>'
            f'<p class="goal">{html.escape(s["goal"])}</p><div class="chips">{"".join(chips)}</div>'
            f'{"".join(rows)}'
            f'<details{" open" if mcs else ""}><summary>还没理清的地方（{len(mcs)}）</summary><ul>{"".join(mcs) or "<li class=empty>暂无</li>"}</ul></details>'
            f'<details><summary>最近的问答记录</summary><ul>{"".join(rec) or "<li class=empty>暂无</li>"}</ul></details></section>')
    body = "".join(blocks) or '<p class="empty">还没有主题。在 AI 里说「我想学 …」，或运行 python3 study.py add。</p>'
    page = (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>study-ops 进度</title>'
            f'<style>{CSS}</style></head><body><main><h1>学习进度</h1>'
            f'<p class="sub">{today().isoformat()} · 级别由问答记录推算：0 没听过 · 1 听说过 · 2 能跟上 · 3 提示下能做 · 4 能独立做 · 5 能教别人</p>'
            f'{body}</main></body></html>')
    out = Path(a.out) if a.out else ROOT / "output" / "dashboard.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    print(out)


# ---------------------------------------------------------------- cli

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="study.py", description="study-ops：苏格拉底式学习的记账脚本")
    p.add_argument("--version", action="version", version=VERSION)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("doctor", help="检查环境和所有主题")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_doctor)

    s = sub.add_parser("add", help="给主题加材料（.md .txt .html .pdf），生成带行号的索引")
    s.add_argument("topic")
    s.add_argument("files", nargs="+")
    s.set_defaults(fn=cmd_add)

    s = sub.add_parser("cite", help="按行号打印材料原文，出题和讲解前核对用")
    s.add_argument("topic")
    s.add_argument("file")
    s.add_argument("start", type=int)
    s.add_argument("end", type=int)
    s.set_defaults(fn=cmd_cite)

    s = sub.add_parser("check", help="校验 map.json：id、出处文件、行号范围")
    s.add_argument("topic")
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("status", help="打印技能图")
    s.add_argument("topic")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_status)

    s = sub.add_parser("next", help="这次该做什么：到期复习、当前重点、没理清的地方")
    s.add_argument("topic")
    s.set_defaults(fn=cmd_next)

    s = sub.add_parser("record", help="记一题的结果；级别和下次复习由脚本推算")
    s.add_argument("topic")
    s.add_argument("subskill")
    s.add_argument("--kind", required=True, choices=sorted(KINDS))
    s.add_argument("--result", required=True, choices=RESULTS)
    s.add_argument("--level", type=int, help="只在 --kind diagnostic 时用：诊断定级 0～5")
    s.add_argument("--question", "-q")
    s.add_argument("--answer", "-a", help="学习者原话的摘要")
    s.add_argument("--misconception", "-m", help="暴露出来的错误理解，一句话")
    s.add_argument("--note")
    s.set_defaults(fn=cmd_record)

    s = sub.add_parser("ask", help="出题前调用：把题目和要考的原文写进学习面板")
    s.add_argument("topic")
    s.add_argument("subskill")
    s.add_argument("--question", "-q", required=True)
    s.add_argument("--kind", default="probe", choices=sorted(KINDS))
    s.add_argument("--file", help="材料文件名，默认用子技能挂的第一个出处")
    s.add_argument("--lines", help="这道题考的原文行号，如 712-716；默认用子技能的出处范围")
    s.set_defaults(fn=cmd_ask)

    s = sub.add_parser("panel", help="开一个本地学习面板（网页），每 2 秒刷新")
    s.add_argument("topic")
    s.add_argument("--port", type=int, default=8765, help="端口，0 表示随机")
    s.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    s.set_defaults(fn=cmd_panel)

    s = sub.add_parser("example", help="装上示例主题《孙子兵法》前三篇，试用一下")
    s.add_argument("topic", nargs="?", default="孙子兵法")
    s.set_defaults(fn=cmd_example)

    s = sub.add_parser("dashboard", help="生成本地 HTML 进度页")
    s.add_argument("--out")
    s.set_defaults(fn=cmd_dashboard)
    return p


def main(argv=None) -> None:
    args = build_parser().parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
