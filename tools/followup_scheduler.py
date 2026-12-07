"""随访排期：按账本算出「谁该复评了」，并把提醒落成一份可复核的清单。

它只做三件事：
  1. 从 `mcp_server/data/history.db` 读每位受试者的最后记录日与间隔；
  2. 用 `context_profile.json` 的 `cadence.assess_interval_days` 算下一次到期日；
  3. 输出 `docs/followup_due.md`（给人看）、`release/followup_due.json`（给程序读），
     加 `--stamp` 时再往 `media_share/reports/` 落一份 `followup_due_<日期>.md`，
     这样它也会出现在康复师复核页的列表里。

刻意不做的事：
  * 不自动发起评估——复评需要真人再录一次，机器不能替。
  * 不判断「该不该继续练」——只报时间与数值差，临床决定留给人。
  * 不写信/不打电话——只产出清单，送达方式由机构自己定。

用法：
    python tools/followup_scheduler.py                 # 看清单
    python tools/followup_scheduler.py --write         # 写 docs/ 与 release/
    python tools/followup_scheduler.py --stamp         # 额外落一份到报告目录
    python tools/followup_scheduler.py --json          # 给程序读
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEFAULT_DB = REPO / "mcp_server" / "data" / "history.db"
PROFILE = REPO / "context_profile.json"
OUT_MD = REPO / "docs" / "followup_due.md"
OUT_JSON = REPO / "release" / "followup_due.json"
REPORT_DIR = REPO / "media_share" / "reports"

SOON_DAYS = 3  # 三天内到期算「即将到期」，提醒才有提前量
DEFAULT_INTERVAL = 14
MIN_INTERVAL = 7
MAX_INTERVAL = 60


def ledger_path(explicit: str | None) -> Path:
    import os

    if explicit:
        return Path(explicit)
    env = os.environ.get("LYF_HISTORY_DB")
    return Path(env) if env else DEFAULT_DB


def cadence() -> dict:
    """从环境画像读复评节奏；读不到就用保守默认值。"""
    try:
        data = json.loads(PROFILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    c = data.get("cadence") or {}
    interval = c.get("assess_interval_days")
    if not isinstance(interval, int) or not (MIN_INTERVAL <= interval <= MAX_INTERVAL):
        interval = DEFAULT_INTERVAL
    return {
        "assess_interval_days": interval,
        "followup_weeks": c.get("followup_weeks"),
        "source": "context_profile.json" if c else "default",
    }


def subjects(db: Path) -> list[dict]:
    """每位受试者的最后记录日、记录数、动作。"""
    if not db.exists():
        return []
    conn = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            """
            SELECT subject_id,
                   MAX(COALESCE(recorded_on, '')) AS last_on,
                   COUNT(*) AS n,
                   GROUP_CONCAT(DISTINCT exercise_id) AS exercises,
                   GROUP_CONCAT(DISTINCT sample_id) AS samples
            FROM assessments
            GROUP BY subject_id
            ORDER BY last_on ASC, subject_id ASC
            """
        ).fetchall()
    finally:
        conn.close()

    out = []
    for sid, last_on, n, exercises, samples in rows:
        out.append(
            {
                "subject_id": sid,
                "last_recorded_on": last_on or "",
                "n_records": int(n),
                "exercises": sorted((exercises or "").split(",")) if exercises else [],
                "samples": (samples or "").split(",") if samples else [],
            }
        )
    return out


def classify(row: dict, interval: int, today: date) -> dict:
    """到期日 = 最后记录日 + 间隔；没有日期或只有一条记录时给出各自的提示。"""
    last = row["last_recorded_on"]
    item = dict(row)
    item["interval_days"] = interval

    if not last:
        item.update(
            {
                "due_on": "",
                "days_left": None,
                "status": "no_date",
                "advice": "这条记录没写评估日期，补上日期才能排期（record_assessment 的 recorded_on）。",
            }
        )
        return item

    try:
        last_d = date.fromisoformat(last)
    except ValueError:
        item.update(
            {
                "due_on": "",
                "days_left": None,
                "status": "bad_date",
                "advice": f"日期「{last}」不是 YYYY-MM-DD，排不了期。",
            }
        )
        return item

    due = last_d + timedelta(days=interval)
    days_left = (due - today).days
    if days_left < 0:
        status = "overdue"
        advice = f"已过期 {-days_left} 天，尽快安排复评。"
    elif days_left == 0:
        status = "due_today"
        advice = "今天到期。"
    elif days_left <= SOON_DAYS:
        status = "due_soon"
        advice = f"还有 {days_left} 天到期。"
    else:
        status = "ok"
        advice = f"还有 {days_left} 天。"

    if row["n_records"] == 1:
        advice += " 只有一条记录，这次复评之后才有可比的两次。"

    item.update(
        {
            "due_on": due.isoformat(),
            "days_left": days_left,
            "status": status,
            "advice": advice,
        }
    )
    return item


def build(db: Path, today: date | None = None) -> dict:
    today = today or date.today()
    cad = cadence()
    interval = cad["assess_interval_days"]
    rows = [classify(r, interval, today) for r in subjects(db)]

    order = {"overdue": 0, "due_today": 1, "due_soon": 2, "ok": 3, "bad_date": 4, "no_date": 5}
    rows.sort(key=lambda r: (order.get(r["status"], 9), r["due_on"] or "9999", r["subject_id"]))

    counts = {k: 0 for k in order}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1

    return {
        "generated_on": today.isoformat(),
        "ledger": str(db),
        "ledger_exists": db.exists(),
        "cadence": cad,
        "counts": {"total": len(rows), **counts},
        "needs_attention": counts.get("overdue", 0) + counts.get("due_today", 0) + counts.get("due_soon", 0),
        "items": rows,
    }


def render_md(data: dict) -> str:
    cad = data["cadence"]
    c = data["counts"]
    lines = [
        "# 随访排期（`mcp_server/data/history.db` 的到期清单）",
        "",
        "> 由 `tools/followup_scheduler.py --write` 生成，勿手改。",
        f"> 复评间隔取自环境画像：**{cad['assess_interval_days']} 天**"
        f"（来源 {cad['source']}，可用 `context_profile.json` 调整）；到期日 = 最后记录日 + 间隔。",
        "",
        f"生成日期：{data['generated_on']}　账本：`{Path(data['ledger']).name}`"
        f"（{'存在' if data['ledger_exists'] else '不存在'}）",
        "",
        f"**需要安排复评：{data['needs_attention']} 人**　"
        f"（过期 {c.get('overdue', 0)} / 今天到期 {c.get('due_today', 0)} / 三天内 {c.get('due_soon', 0)}）　"
        f"总计 {c['total']} 人",
        "",
    ]

    if not data["items"]:
        lines += [
            "账本里还没有记录。先用 `record_assessment` 把一次评估存下来，排期才有对象。",
            "",
            "```text",
            "record_assessment(subject_id=\"sub-001\", sample_id=\"Es2-467acf3acb6a8191d6ef\", recorded_on=\"2026-12-01\")",
            "```",
            "",
        ]
        return "\n".join(lines)

    lines += [
        "| 受试者 | 状态 | 最后记录 | 到期日 | 剩余 | 记录数 | 说明 |",
        "| :-- | :-- | :-- | :-- | --: | --: | :-- |",
    ]
    label = {
        "overdue": "**已过期**",
        "due_today": "**今天**",
        "due_soon": "三天内",
        "ok": "未到期",
        "bad_date": "日期异常",
        "no_date": "缺日期",
    }
    for r in data["items"]:
        left = "—" if r["days_left"] is None else f"{r['days_left']} 天"
        lines.append(
            f"| `{r['subject_id']}` | {label.get(r['status'], r['status'])} | "
            f"{r['last_recorded_on'] or '—'} | {r['due_on'] or '—'} | {left} | "
            f"{r['n_records']} | {r['advice']} |"
        )

    lines += [
        "",
        "## 这份清单不做什么",
        "",
        "- 不自动发起评估：复评要真人再录一次，机器不能替。",
        "- 不判断该不该继续练：只报时间与记录数，临床决定留给治疗师。",
        "- 不负责送达：怎么提醒（电话、群里、下次到店）由机构自己定。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="随访排期（到期清单）")
    ap.add_argument("--db", default=None, help="账本路径，默认 mcp_server/data/history.db")
    ap.add_argument("--out-dir", default=str(REPO), help="md/json 的输出根目录，默认仓库根")
    ap.add_argument("--write", action="store_true", help="写 docs/followup_due.md 与 release/followup_due.json")
    ap.add_argument("--stamp", action="store_true", help="再落一份到 media_share/reports/（会出现在复核页列表里）")
    ap.add_argument("--report-dir", default=str(REPORT_DIR))
    ap.add_argument("--json", action="store_true", help="只输出 JSON")
    ap.add_argument("--today", default=None, help="调试用：把今天当成某一天（YYYY-MM-DD）")
    args = ap.parse_args(argv)

    today = date.fromisoformat(args.today) if args.today else date.today()
    data = build(ledger_path(args.db), today)

    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    out_md = Path(args.out_dir) / "docs" / "followup_due.md"
    out_json = Path(args.out_dir) / "release" / "followup_due.json"
    md = render_md(data)
    if args.write:
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(md, encoding="utf-8", newline="\n")
        out_json.parent.mkdir(parents=True, exist_ok=True)
        # JSON 与 md 同一份数据；md 里有人看的说明，json 里没有
        out_json.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"[followup] -> {out_md}")
        print(f"[followup] -> {out_json}")

    if args.stamp:
        rdir = Path(args.report_dir)
        rdir.mkdir(parents=True, exist_ok=True)
        name = f"followup_due_{today.strftime('%Y%m%d')}.md"
        (rdir / name).write_text(md, encoding="utf-8", newline="\n")
        print(f"[followup] -> {rdir / name}")

    if not args.write and not args.stamp:
        sys.stdout.write(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))