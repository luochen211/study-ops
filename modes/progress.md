# progress：看进度

```bash
python3 study.py status <主题>      # 终端里的技能图
python3 study.py dashboard          # 生成 output/dashboard.html，所有主题一页
```

技能图原样贴给学习者。进度页生成后用系统命令打开（macOS 用 `open`，Linux 用 `xdg-open`），告诉他路径。

学习者问「我哪里最弱」，看 `status --json` 里级别最低的、`misconceptions` 最多的子技能，用一两句话说，再问他要不要现在就练那一项。
