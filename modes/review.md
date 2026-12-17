# review：只做到期复习

先读 `modes/_shared.md`。

```bash
python3 study.py doctor --json
```

对 `due` 大于 0 的每个主题跑 `study.py next <主题>`，把 `due` 里的子技能逐个问一道题，用 `--kind review` 记录。

- 不预告答案方向，不给提示，问完就等。
- 有 `open_misconceptions` 的子技能，题目就针对那个错误理解出。
- 答错的子技能会降一级、明天再考；可以顺手问一道更窄的题帮他理清，这一题记 `probe`。

全部过完，贴一次 `status`，说明下一次复习在哪天（`record` 输出里的 `next_review`）。
