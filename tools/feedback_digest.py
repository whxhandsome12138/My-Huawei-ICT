#!/usr/bin/env python3
"""把康复师的「采纳 / 驳回」变成可读的账（进化闭环的坏例入口）。

`tools/therapist_review.py` 写 `evolution/therapist_feedback.jsonl`，本脚本读它：

    python repo/tools/feedback_digest.py                 # 打印摘要
    python repo/tools/feedback_digest.py --write         # 同时写 docs/therapist_feedback.md
    python repo/tools/feedback_digest.py --check         # CI 闸门：字段与规则校验，不合规退出码 1

规则（与 `docs/EVOLUTION.md` 的裁决口径一致）
--------------------------------------------
- `verdict` 只能是 `adopt` / `reject`；
- `reject` 必须带 `reason_code` 或 `reason`（否则这条反馈无法用于改什么）；
- `report` 必须是 `*.md` 报告名，`sample_id` 由报告名派生，不手填；
- 同一 `report` 可以有多条（先采纳后驳回是有信息量的，不合并）。

驳回不是「扣分」，是**候选改动**：`reason_code=number_wrong` 指向读数/口径，
`missing_section` 指向结构，`wrong_tone` / `too_long` 指向表达。三类改动的作用域不同
（见 `docs/EVOLUTION.md` 的作用域表），所以摘要按原因分组，而不是只给一个采纳率。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
FEEDBACK = Path(__import__("os").environ.get("LYF_FEEDBACK") or (REPO / "evolution" / "therapist_feedback.jsonl"))
OUT_MD = REPO / "docs" / "therapist_feedback.md"

VERDICTS = ("adopt", "reject")
REASON_CODES = {
    "number_wrong": "数字或读数写错",
    "missing_section": "该说的没说（缺节）",
    "wrong_tone": "语气或措辞不合适",
    "too_long": "太长 / 太啰嗦",
    "unit_or_term": "单位或术语用错",
    "other": "其它",
}
# 原因 → 改动作用域（对应 docs/EVOLUTION.md 的九作用域）
SCOPE = {
    "number_wrong": "mcp_tool / thresholds",
    "missing_section": "prompt / skill",
    "wrong_tone": "reference / context_profile",
    "too_long": "prompt",
    "unit_or_term": "reference",
    "other": "prompt",
}


def load(path: Path | None = None) -> tuple[list[dict], list[str]]:
    p = Path(path or FEEDBACK)
    rows: list[dict] = []
    bad: list[str] = []
    if not p.is_file():
        return rows, [f"没有反馈文件：{p}（还没人复核过，属正常）"]
    for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError as exc:
            bad.append(f"第 {i} 行不是 JSON：{exc}")
            continue
        row["_line"] = i
        rows.append(row)
    return rows, bad


def validate(rows: list[dict]) -> list[str]:
    errs: list[str] = []
    for r in rows:
        where = f"第 {r.get('_line')} 行"
        v = r.get("verdict")
        if v not in VERDICTS:
            errs.append(f"{where}：verdict={v!r} 不合法（只能是 adopt / reject）")
        rep = r.get("report") or ""
        if not rep.endswith(".md"):
            errs.append(f"{where}：report={rep!r} 不是 *.md 报告名")
        if v == "reject" and not (r.get("reason_code") or r.get("reason")):
            errs.append(f"{where}：驳回但没有 reason_code / reason，无法定位要改什么")
        rc = r.get("reason_code") or ""
        if rc and rc not in REASON_CODES:
            errs.append(f"{where}：reason_code={rc!r} 不在枚举里（{', '.join(REASON_CODES)}）")
        ts = r.get("ts") or ""
        try:
            datetime.fromisoformat(ts)
        except ValueError:
            errs.append(f"{where}：ts={ts!r} 不是 ISO 时间")
    return errs


def summarize(rows: list[dict]) -> dict:
    total = len(rows)
    verdicts = Counter(r.get("verdict") for r in rows)
    by_reason = Counter(r.get("reason_code") or "(未填)" for r in rows if r.get("verdict") == "reject")
    by_kind = Counter(r.get("kind") or "unknown" for r in rows)
    reviewers = Counter(r.get("reviewer") or "(未填)" for r in rows)
    rejected_samples = sorted({r.get("sample_id") or r.get("report") for r in rows if r.get("verdict") == "reject"})
    reviewed_reports = {r.get("report") for r in rows}
    adopt = verdicts.get("adopt", 0)
    reject = verdicts.get("reject", 0)
    return {
        "total": total,
        "adopt": adopt,
        "reject": reject,
        "adoption_rate": (adopt / total) if total else None,
        "by_reason": dict(by_reason.most_common()),
        "by_kind": dict(by_kind),
        "reviewers": dict(reviewers.most_common()),
        "rejected_samples": rejected_samples,
        "distinct_reports": len(reviewed_reports),
    }


def render_md(s: dict) -> str:
    rate = "—" if s["adoption_rate"] is None else f"{s['adoption_rate'] * 100:.0f}%"
    lines = [
        "# 康复师复核记录（`evolution/therapist_feedback.jsonl` 的摘要）",
        "",
        "> 由 `tools/feedback_digest.py --write` 生成，勿手改。原始记录一行一条，保留每一次裁决。",
        "",
        f"生成时间：{datetime.now().isoformat(timespec='seconds')}",
        "",
        "## 总量",
        "",
        "| 指标 | 值 |",
        "| :-- | :-- |",
        f"| 裁决条数 | {s['total']} |",
        f"| 采纳 | {s['adopt']} |",
        f"| 驳回 | {s['reject']} |",
        f"| 采纳率 | {rate} |",
        f"| 复核过的报告 | {s['distinct_reports']} 份 |",
        "",
        "## 驳回原因分布（→ 候选改动作用域）",
        "",
    ]
    if s["by_reason"]:
        lines += ["| 原因 | 条数 | 指向的作用域 |", "| :-- | --: | :-- |"]
        for code, n in s["by_reason"].items():
            label = REASON_CODES.get(code, "(未填)")
            lines.append(f"| {label} | {n} | `{SCOPE.get(code, 'prompt')}` |")
    else:
        lines.append("还没有驳回记录。")
    lines += ["", "## 按报告类型", ""]
    if s["by_kind"]:
        lines += ["| 类型 | 条数 |", "| :-- | --: |"]
        for kind, n in s["by_kind"].items():
            name = {"clinician": "康复师版", "layperson": "居家版"}.get(kind, kind)
            lines.append(f"| {name} | {n} |")
    else:
        lines.append("还没有记录。")
    lines += ["", "## 被驳回过的样本", ""]
    if s["rejected_samples"]:
        lines += [f"- `{x}`" for x in s["rejected_samples"]]
    else:
        lines.append("没有。")
    lines += [
        "",
        "## 怎么用",
        "",
        "1. 每条驳回都带上原因，`feedback_digest.py --check` 会在 CI 里挡住「驳回但没说原因」的记录；",
        "2. 同一原因出现 3 次以上，才算一个值得改的信号（单条可能是个人偏好）；",
        "3. 改之前先 `python tools/evolution_log.py snapshot --scope <作用域>`，改完按 `docs/EVOLUTION.md` 的两段门验：",
        "   影响面小的走影子（5–10 例），动到系统提示词的走全量 67 例；",
        "4. 采纳率高不代表报告好——只说明当前复核的人少、或者只愿意点采纳，读数字时看样本量。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="康复师复核摘要")
    ap.add_argument("--file", default=str(FEEDBACK))
    ap.add_argument("--write", action="store_true", help=f"写 {OUT_MD.relative_to(REPO)}")
    ap.add_argument("--check", action="store_true", help="校验反馈文件，不合规退出码 1")
    ap.add_argument("--json", action="store_true", help="只输出 JSON 摘要")
    args = ap.parse_args(argv)

    path = Path(args.file)
    rows, load_errs = load(path)
    errs = load_errs + validate(rows)
    s = summarize(rows)

    if not path.exists():
        # 没人复核过不是错误：空日志是初始状态，CI 不该因此变红。
        # 但 --write 仍然要落一份「空摘要」，否则文档里引用的文件不存在。
        if args.write:
            OUT_MD.parent.mkdir(parents=True, exist_ok=True)
            OUT_MD.write_text(render_md(s), encoding="utf-8", newline="\n")
            print(f"[feedback] -> {OUT_MD.relative_to(REPO)}（空摘要）")
        print(f"[feedback] OK  还没有反馈记录（{path.name} 不存在）")
        return 0

    if args.check:
        if errs:
            print("[feedback] FAIL")
            for e in errs:
                print("  -", e)
            return 1
        print(f"[feedback] OK  {s['total']} 条（采纳 {s['adopt']} / 驳回 {s['reject']}）")
        return 0

    if args.json:
        print(json.dumps(s, ensure_ascii=False, indent=2))
        for e in errs:
            print("WARN:", e, file=sys.stderr)
        return 0

    rate = "—" if s["adoption_rate"] is None else f"{s['adoption_rate'] * 100:.0f}%"
    print(f"[feedback] 裁决 {s['total']} 条：采纳 {s['adopt']} / 驳回 {s['reject']}（采纳率 {rate}）")
    print(f"[feedback] 复核过的报告 {s['distinct_reports']} 份；复核人 {s['reviewers'] or '—'}")
    if s["by_reason"]:
        print("[feedback] 驳回原因：")
        for code, n in s["by_reason"].items():
            print(f"    {REASON_CODES.get(code, '(未填)'):<12} {n:>3}  ->  {SCOPE.get(code, 'prompt')}")
    if rows:
        print("[feedback] 最近三条：")
        for r in rows[-3:][::-1]:
            v = "采纳" if r.get("verdict") == "adopt" else "驳回"
            print(f"    {r.get('ts')}  {v}  {r.get('sample_id') or r.get('report')}  {r.get('reason') or ''}")
    for e in errs:
        print("WARN:", e, file=sys.stderr)

    if args.write:
        OUT_MD.parent.mkdir(parents=True, exist_ok=True)
        OUT_MD.write_text(render_md(s), encoding="utf-8", newline="\n")
        print(f"[feedback] 已写 {OUT_MD.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))