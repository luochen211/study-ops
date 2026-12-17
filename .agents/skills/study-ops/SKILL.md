---
name: study-ops
description: 苏格拉底式学习：把一本书或一份材料拆成子技能，一次问一道题地教，级别和间隔复习由 study.py 按记录推算。用户说「教我」「考我」「带我学」「继续学」「今天复习」「加一份材料」「看学习进度」时使用；只是顺口问一个概念时不用。
---

# study-ops

在仓库根目录工作。先读 `AGENTS.md`，按里面的「开场：先检查」跑 `python3 study.py doctor --json`，再按「模式分派」表读对应的 `modes/*.md`。所有模式共用 `modes/_shared.md` 的教学规则。

级别只能由 `python3 study.py record` 的输出决定，不要自己给。
