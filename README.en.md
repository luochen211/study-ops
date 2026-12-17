# study-ops

A Socratic tutor that teaches you a book you choose, one question at a time, while a script does the bookkeeping.

[中文说明](README.md)

## Why

Jane Street's [socratic-tutor](https://github.com/janestreet/agent_skills) skill showed that an AI teaches better by asking than by lecturing. study-ops adds three things it leaves out:

- **Grounded in your material.** Sources are added with line numbers; every subskill cites the lines it comes from, and questions and explanations point back to them.
- **Progress lives in local files.** Each answer is one line in `log.jsonl`. Close the window, come back next week, and due reviews come first.
- **Levels are computed, not granted.** The AI records what was asked and how the learner did; `study.py` replays the log to decide levels and review dates, so the same log always yields the same skill map.

The shape follows [career-ops](https://github.com/santifer/career-ops): clone the repo, open your AI coding tool inside it, and the rules in `AGENTS.md` and `modes/` drive the session.

## Quick start

Python 3.10+, no dependencies (`pdftotext` for PDFs).

```bash
git clone https://github.com/luochen211/study-ops.git
cd study-ops
python3 study.py example   # sample topic: the first three chapters of Sun Tzu
```

Open Claude Code or Codex in the folder and say "teach me Sun Tzu", or point it at your own file. The prompts are written in Chinese; the tutor replies in the language you use.

## Level rules

- Up one level: two passes at the current level, at least one of them unprompted (a later recall, a due review, or the exam).
- A partly correct answer counts as a miss.
- Level 5: pass an edge case and teach it back, starting from level 4.
- Failing a recall, review or exam question drops one level and schedules the subskill for tomorrow.
- Review intervals by level: 1, 1, 2, 7, 21 days; each passed review doubles the interval, up to 90 days.

See `replay()` in `study.py` and the tests in `tests/`.

## License

MIT. The teaching method is adapted from Jane Street's socratic-tutor (MIT); see [NOTICE.md](NOTICE.md).
