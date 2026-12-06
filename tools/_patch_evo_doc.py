from pathlib import Path

p = Path("docs/EVOLUTION.md")
t = p.read_text(encoding="utf-8")

t = t.replace(
    "- 日志 20 条：16 条历史（v54→v74）+ 1 条工具自测 + 1 条基线快照 + P0-4/P0-6 两条；`retain / rollback / inconclusive = 17 / 2 / 1`。",
    "- 日志 21 条：16 条历史（v54→v74）+ 1 条工具自测 + 1 条基线快照 + P0-4/P0-6 两条 + 距离族相对阈值一条（EV-0021）；`retain / rollback / inconclusive = 18 / 2 / 1`。",
)

anchor = "| v74 | **2.8060** | **37** | 口径完整性三处补丁（EV-0020） |"
assert anchor in t
t = t.replace(
    anchor,
    anchor
    + "\n| v74 + 相对阈值 | 未跑（有意） | — | 距离族 18%/14.5%/13%（EV-0021）：67 段报告内容零变化，目标行为出现 0 次 |",
    1,
)

marker = "- 当前线上 **v74**；基线快照 `EV-0015`"
assert marker in t
t = t.replace(
    marker,
    "- 当前线上 **v74**（工具侧已升级到 criteria_version 1.2，阈值只影响 `query_criteria` 的口径表，不改变报告里的偏离项）；基线快照 `EV-0015`",
    1,
)

p.write_text(t, encoding="utf-8", newline="\n")
print("evolution doc patched")