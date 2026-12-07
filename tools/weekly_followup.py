#!/usr/bin/env python3
"""每周随访流水线：把「到期名单」变成「一条真被使用过的调用」。

为什么有它
----------
随访账本（`docs/DEPLOYMENT.md` §15）记了谁做过什么，随访排期（§17）算出这周谁该复评，
但这两样都不产生「外部系统真的调了智能体」的痕迹。赛题第 5 步（智能体使用）要的正是这个痕迹。

所以这个脚本每周跑一次，做三件事：

1. 读账本，找出 overdue / due_today / due_soon 的人；
2. 对每个人，用北向 API（`/nb/v1/chat/run`）问一次「他这次和上次比怎么样」——
   走的是和第 5 步完全一样的入口与 Key，会记进 Key 的使用次数；
3. 把回答汇总成一份给康复师看的周报，落在 `release/weekly/`，
   并在 `latest.json` 里保留结构化的每条结果（含工具调用次数、耗时）。

它不发起评估、不改账本、不给结论。复评要真人再录一次（见 §17.6）。

用法
----
    python repo/tools/weekly_followup.py                    # 看这周会问谁（不调用）
    python repo/tools/weekly_followup.py --apply            # 真调用北向 API
    python repo/tools/weekly_followup.py --apply --limit 2  # 只跑前两个，试水
    python repo/tools/weekly_followup.py --subject sub-A01  # 只跑指定的人
    python repo/tools/weekly_followup.py --check            # CI：latest.json 结构自检

数据边界
--------
只发去标识编号（`sub-001`）、样本编号（`Es2-...`）与日期，不发姓名、电话、病历；
回答里也可能出现「建议就医」这类红旗提示，周报原样保留，不做二次加工。
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import sys
import time
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
OUT_DIR = REPO / "release" / "weekly"
LATEST = OUT_DIR / "latest.json"

AGENT = os.environ.get("LYF_AGENT_NAME", "yaoheng_assess")
KEY_FILE = Path(os.environ.get("TEMP") or "/tmp") / "nexent_api_key.txt"
BASE = os.environ.get("NEXENT_BASE", "http://127.0.0.1:3300")


def read_key() -> str:
    key = (os.environ.get("NEXENT_API_KEY") or "").strip()
    if key:
        return key
    if KEY_FILE.exists():
        return KEY_FILE.read_text(encoding="utf-8").strip()
    raise SystemExit(
        "没有北向 API Key。先把 Key 写进 %s，或设环境变量 NEXENT_API_KEY。" % KEY_FILE
    )


def ask(query: str, key: str, timeout: int = 180) -> dict:
    """调一次北向 API，返回 {answer, tools, elapsed_s, conversation_id}。"""
    u = urlparse(BASE)
    body = json.dumps({"agent_name": AGENT, "query": query}, ensure_ascii=False).encode("utf-8")
    conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=timeout)

    started = time.time()
    conn.request(
        "POST",
        "/nb/v1/chat/run",
        body=body,
        headers={
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        },
    )
    resp = conn.getresponse()
    if resp.status != 200:
        detail = resp.read().decode("utf-8", "replace")[:300]
        conn.close()
        raise RuntimeError("北向 API 返回 %s：%s" % (resp.status, detail))

    tools: list[str] = []
    answer_parts: list[str] = []
    conversation_id = None
    event = ""
    buf = b""

    while True:
        chunk = resp.read1(4096)
        if not chunk:
            break
        buf += chunk
        while b"\n\n" in buf:
            raw, buf = buf.split(b"\n\n", 1)
            lines = raw.decode("utf-8", "replace").splitlines()
            data_line = ""
            ev = event
            for line in lines:
                if line.startswith("event:"):
                    ev = line[6:].strip()
                elif line.startswith("data:"):
                    data_line += line[5:].strip()
            event = ""
            if not data_line:
                continue
            try:
                payload = json.loads(data_line)
            except json.JSONDecodeError:
                continue
            kind = ev or payload.get("type") or ""
            if kind == "conversation_created":
                conversation_id = payload.get("conversation_id")
            elif kind == "tool":
                name = payload.get("tool_name") or (payload.get("tool") or {}).get("name")
                if name:
                    tools.append(name)
            elif kind == "final_answer":
                text = payload.get("content") or payload.get("answer") or payload.get("text") or ""
                if isinstance(text, str):
                    answer_parts.append(text)

    conn.close()
    answer = "".join(answer_parts).strip()
    return {
        "answer": answer,
        "tools": tools,
        "elapsed_s": round(time.time() - started, 1),
        "conversation_id": conversation_id,
    }


def build_query(item: dict) -> str:
    sid = item.get("subject_id") or "?"
    samples = item.get("samples") or []
    sample = item.get("latest_sample_id") or item.get("sample_id") or (samples[-1] if samples else "（账本里没有样本编号）")
    return (
        "受试者 {sid}，最近一次评估样本是 {sample}（最后记录 {day}，记录 {n} 条）。"
        "请只讲三件事：一、这次报告呈现的偏离项是哪几项、数值与单位各是什么；"
        "二、与上一次相比哪些特征变化了（只有一条记录就说「没有上一次」）；"
        "三、下次复评前要提醒他什么。"
        "不要下诊断、不要给动作处方与组数次数，如果出现红旗信号，把「先当面就医」放最前面。"
    ).format(
        sid=sid,
        sample=sample,
        day=item.get("last_recorded_on") or "？",
        n=item.get("n_records", 0),
    )


def due_items(today: date) -> list[dict]:
    sys.path.insert(0, str(HERE))
    import followup_scheduler  # noqa: WPS433

    db = followup_scheduler.ledger_path(None)
    data = followup_scheduler.build(Path(db), today)
    keep = {"overdue", "due_today", "due_soon"}
    rows = [r for r in data.get("items", []) if r.get("status") in keep]
    return rows


def render_md(stamp: str, rows: list[dict], results: list[dict], dry: bool) -> str:
    lines = [
        "# 周随访汇总 · %s" % stamp,
        "",
        "来源：随访账本 + 北向 API（`/nb/v1/chat/run`，与第 5 步同一入口）。",
        "本文件由 `tools/weekly_followup.py` 生成，" + ("**干跑模式：没有真的调用**。" if dry else "每次调用都会记进 API Key 的使用次数。"),
        "",
        "## 这周该复评的人（%d）" % len(rows),
        "",
        "| 受试者 | 状态 | 最后记录 | 到期 | 剩余天数 | 记录数 |",
        "| :-- | :-- | :-- | :-- | --: | --: |",
    ]
    label = {"overdue": "已过期", "due_today": "今天", "due_soon": "三天内"}
    for r in rows:
        lines.append(
            "| `{}` | {} | {} | {} | {} | {} |".format(
                r.get("subject_id", "?"),
                label.get(r.get("status"), r.get("status")),
                r.get("last_recorded_on") or "—",
                r.get("due_on") or "—",
                r.get("days_left", "—"),
                r.get("n_records", 0),
            )
        )
    if not rows:
        lines.append("| — | 没有到期的人 | — | — | — | — |")

    lines += ["", "## 智能体怎么说的", ""]
    if dry:
        lines.append("干跑模式：下面只列出会被问的问题，没有调用。")
        lines.append("")
        for r in rows:
            lines.append("- `{}`：{}".format(r.get("subject_id"), build_query(r).replace("\n", " ")[:160] + "…"))
    else:
        for item in results:
            lines.append("### `{}`".format(item["subject_id"]))
            lines.append("")
            lines.append(
                "- 工具调用：{} · 耗时 {} s · conversation {}".format(
                    ", ".join(item.get("tools") or []) or "（无）",
                    item.get("elapsed_s"),
                    item.get("conversation_id"),
                )
            )
            if item.get("error"):
                lines.append("- **失败**：{}".format(item["error"]))
                lines.append("")
                continue
            answer = (item.get("answer") or "").strip()
            lines.append("")
            lines.append(answer if answer else "（模型没有返回文本）")
            lines.append("")
    lines += [
        "## 边界",
        "",
        "- 这不是新的评估结论，只是把账本里已有的事实复述一遍；复评要真人再录一次。",
        "- 周报不改账本、不改技能、不改阈值。",
        "- 出现红旗信号时以「先当面就医」为准，周报不做二次加工。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真的调用北向 API（默认只看会问谁）")
    ap.add_argument("--limit", type=int, default=0, help="最多跑几个人")
    ap.add_argument("--subject", action="append", default=[], help="只跑指定受试者，可多次")
    ap.add_argument("--db", default="", help="账本路径（默认走 followup_scheduler 的解析）")
    ap.add_argument("--today", default="", help="调试用：把今天当成某一天 YYYY-MM-DD")
    ap.add_argument("--out-dir", default=str(OUT_DIR))
    ap.add_argument("--timeout", type=int, default=180)
    ap.add_argument("--check", action="store_true", help="只校验 latest.json 结构")
    args = ap.parse_args(argv)

    if args.db:
        os.environ["LYF_HISTORY_DB"] = args.db

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    latest = out_dir / "latest.json"

    if args.check:
        if not latest.exists():
            print("[weekly] 还没有 latest.json，跳过（首次运行后生成）")
            return 0
        data = json.loads(latest.read_text(encoding="utf-8"))
        problems = []
        if "stamp" not in data:
            problems.append("缺 stamp")
        if not isinstance(data.get("items"), list):
            problems.append("items 不是数组")
        for item in data.get("items", []):
            if "subject_id" not in item:
                problems.append("条目缺 subject_id")
            if "tools" in item and not isinstance(item["tools"], list):
                problems.append("tools 不是数组")
        if problems:
            print("[weekly] FAIL " + " / ".join(problems))
            return 1
        print("[weekly] OK  {} 条（{}）".format(len(data["items"]), data["stamp"]))
        return 0

    today = date.fromisoformat(args.today) if args.today else date.today()
    rows = due_items(today)
    if args.subject:
        rows = [r for r in rows if r.get("subject_id") in set(args.subject)]
    if args.limit:
        rows = rows[: args.limit]

    stamp = datetime.now().strftime("%Y-%m-%d")
    results: list[dict] = []
    if args.apply and rows:
        key = read_key()
        for r in rows:
            sid = r.get("subject_id", "?")
            print("[weekly] {} …".format(sid), flush=True)
            entry = {"subject_id": sid, "query": build_query(r)}
            try:
                got = ask(entry["query"], key, timeout=args.timeout)
                entry.update(got)
            except Exception as exc:  # noqa: BLE001
                entry["error"] = "{}: {}".format(type(exc).__name__, exc)
            print(
                "[weekly]   {} · symbols={} · {} s".format(
                    "FAIL" if entry.get("error") else "OK",
                    len(entry.get("tools") or []),
                    entry.get("elapsed_s", "-"),
                ),
                flush=True,
            )
            results.append(entry)

    md = render_md(stamp, rows, results, dry=not args.apply)
    md_path = out_dir / "weekly_{}.md".format(datetime.now().strftime("%Y%m%d"))
    md_path.write_text(md + "\n", encoding="utf-8", newline="\n")

    payload = {
        "stamp": stamp,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "applied": bool(args.apply),
        "agent": AGENT,
        "base": BASE,
        "due": [
            {
                "subject_id": r.get("subject_id"),
                "status": r.get("status"),
                "last_recorded_on": r.get("last_recorded_on"),
                "due_on": r.get("due_on"),
                "days_left": r.get("days_left"),
                "n_records": r.get("n_records"),
            }
            for r in rows
        ],
        "items": results,
        "markdown": str(md_path.relative_to(REPO)).replace("\\", "/") if md_path.is_relative_to(REPO) else str(md_path),
    }
    latest.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    print("[weekly] 到期 {} 人 · {} · {}".format(len(rows), "已调用" if args.apply else "干跑", md_path.name))
    if not args.apply:
        print("[weekly] 要真调用加 --apply（会消耗 API Key 的次数）")
    bad = [x for x in results if x.get("error")]
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())