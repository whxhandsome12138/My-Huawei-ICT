#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""平台评测的「一条一任务」干净口径版本。

为什么需要它
------------
`tools/platform_eval_run.py` 把 67 个 case 塞进同一个 evaluation 任务，
平台会让这些 case **共享会话上下文**：第 1 条（回放模板样本）回答里出现了
1103 / 1565 两个峰值帧号，后续 case 的模型沿用这两个数字，被判「编造」，
事实准确性被压到 0.4。四路证据（提示词无该数字、回放服务已置 null、
知识库无该数字、三个低分样本单跑全部干净）见 docs/EVALUATION.md 的 D6。

本脚本改为：**每个 case 建一个独立评测集 + 独立评测任务**，
天然隔离会话，得到未被污染的口径。

用法
----
    python tools/platform_eval_percase.py --limit 3          # 冒烟
    python tools/platform_eval_percase.py --limit 67 \
        --out eval/platform_eval_percase_67.json \
        --md  eval/platform_eval_percase_67.md
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent

# 真值与被测服务都在部署目录里（写作副本没有 eval/ground_truth_67.jsonl）
_DEPLOY = Path(r"E:\study\3u\ICT\test\My-Huawei-ICT")


def _gt_path() -> Path:
    for cand in (_DEPLOY / "eval" / "ground_truth_67.jsonl", HERE.parent / "eval" / "ground_truth_67.jsonl"):
        if cand.exists():
            return cand
    return _DEPLOY / "eval" / "ground_truth_67.jsonl"


def _load_runner():
    """复用 platform_eval_run.py 里的 Api 与 expected_answer，不重复实现。"""
    path = HERE / "platform_eval_run.py"
    spec = importlib.util.spec_from_file_location("platform_eval_run", path)
    if spec is None or spec.loader is None:  # pragma: no cover
        raise SystemExit(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RUNNER = _load_runner()


def one_case(api, row, args, ev_ids):
    """跑单条：建集 -> 建 case -> 建任务 -> 轮询 -> 取结果。"""
    sid = row["sample_id"]
    tag = time.strftime("%m%d-%H%M%S")
    st, body = api.call(
        "POST",
        "/api/evaluation-sets",
        {"name": f"pc-{sid[-8:]}-{tag}", "description": f"per-case 隔离口径 {sid}"},
    )
    data = (body or {}).get("data") or {}
    set_id = data.get("evaluation_set_id") or data.get("id")
    if not set_id:
        return {"sample_id": sid, "error": f"create set {st} {str(body)[:160]}"}

    api.call(
        "POST",
        f"/api/evaluation-sets/{set_id}/cases",
        {"inputs": {"query": f"评估样本 {sid}"}, "label": {"answer": RUNNER.expected_answer(row)}},
    )

    st, body = api.call(
        "POST",
        "/api/agent-evaluations",
        {
            "agent_id": args.agent_id,
            "judge_model_id": args.model_id,
            "evaluator_ids": ev_ids,
            "evaluation_set_id": set_id,
            "agent_version_no": args.version,
            "query_count": 1,
        },
    )
    data = (body or {}).get("data") or {}
    eval_id = data.get("agent_evaluation_id")
    if not eval_id:
        return {"sample_id": sid, "error": f"create eval {st} {str(body)[:160]}"}

    deadline = time.time() + args.case_wait_s
    while True:
        st, body = api.call("GET", f"/api/agent-evaluations/{eval_id}/stats")
        stats = (body or {}).get("data") or {}
        per = stats.get("per_evaluator") or []
        if stats.get("status") in ("COMPLETED", "FAILED"):
            break
        if per and all(p.get("count", 0) >= 1 for p in per):
            break
        if time.time() > deadline:
            return {"sample_id": sid, "error": f"timeout eval={eval_id}", "evaluation_id": eval_id}
        time.sleep(args.poll_seconds)

    st, body = api.call("GET", f"/api/agent-evaluations/{eval_id}/cases?offset=0&limit=10")
    items = ((body or {}).get("data") or {}).get("items") or []
    if not items:
        return {"sample_id": sid, "error": f"no case rows eval={eval_id}", "evaluation_id": eval_id}
    c = items[0]
    result = {
        "sample_id": sid,
        "evaluation_set_id": set_id,
        "evaluation_id": eval_id,
        "query": (c.get("inputs") or {}).get("query"),
        "expected": (c.get("label") or {}).get("answer"),
        "answer": (c.get("predict") or {}).get("answer"),
        "score": c.get("score"),
        "pass_status": c.get("pass_status"),
        "status": c.get("status"),
    }

    # 平台对「评测集」有 50 个的硬上限（429 000302 Evaluation set limit reached: 50），
    # 一条一任务会很快撞满，所以取完结果就把任务与评测集删掉，保持配额占用为 1。
    if getattr(args, "cleanup", True):
        api.call("DELETE", f"/api/agent-evaluations/{eval_id}")
        api.call("DELETE", f"/api/evaluation-sets/{set_id}")
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:3300")
    ap.add_argument("--email", default="evalbot.liaoyu@gmail.com")
    ap.add_argument("--password", default="EvalBot2026!")
    ap.add_argument("--agent-id", type=int, default=3)
    ap.add_argument("--model-id", type=int, default=1)
    ap.add_argument("--version", type=int, default=16)
    ap.add_argument("--gt", default=str(_gt_path()))
    ap.add_argument("--limit", type=int, default=3)
    ap.add_argument("--skip", type=int, default=0)
    ap.add_argument("--evaluators", default="1,2,6")
    ap.add_argument("--out", default=str(_DEPLOY / "eval" / "platform_eval_percase.json"))
    ap.add_argument("--md", default=str(_DEPLOY / "eval" / "platform_eval_percase.md"))
    ap.add_argument("--poll-seconds", type=int, default=5)
    ap.add_argument("--case-wait-s", type=int, default=300)
    ap.add_argument(
        "--cleanup",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="每条取完结果后删除该评测任务与评测集，避免撞 50 个评测集上限",
    )
    args = ap.parse_args()

    ev_ids = [int(x) for x in args.evaluators.split(",") if x.strip()]
    api = RUNNER.Api(args.base)
    api.login(args.email, args.password)
    print(f"[1/3] signed in as {args.email}", flush=True)

    rows = []
    with open(args.gt, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    rows = rows[args.skip : args.skip + args.limit]
    print(f"[2/3] per-case run over {len(rows)} rows (版本 v{args.version})", flush=True)

    cases = []
    t0 = time.time()
    for i, row in enumerate(rows, 1):
        sid = row["sample_id"]
        res = one_case(api, row, args, ev_ids)
        cases.append(res)
        sc = res.get("score") or {}
        if res.get("error"):
            print(f"  [{i}/{len(rows)}] {sid}  ! {res['error']}", flush=True)
        else:
            print(
                f"  [{i}/{len(rows)}] {sid}  "
                + " ".join(f"{k}={v}" for k, v in sc.items()),
                flush=True,
            )
        # 每跑一条就落盘，长任务中断可续
        _write(args, cases, ev_ids, partial=True)
        time.sleep(1)

    _write(args, cases, ev_ids, partial=False)
    ok = [c for c in cases if not c.get("error")]
    print(
        f"\n[done] {len(ok)}/{len(cases)} 成功，用时 {(time.time() - t0) / 60:.1f} 分钟 "
        f"-> {args.out} / {args.md}",
        flush=True,
    )
    return 0


def _write(args, cases, ev_ids, partial: bool) -> None:
    ok = [c for c in cases if not c.get("error")]
    names = ["答案准确性", "回答完整性", "事实准确性"]
    agg = {}
    for n in names:
        vals = [float((c.get("score") or {}).get(n, 0) or 0) for c in ok]
        agg[n] = {
            "avg": round(sum(vals) / len(vals), 4) if vals else None,
            "n": len(vals),
            "full": sum(1 for v in vals if v >= 0.999),
            "zero": sum(1 for v in vals if v <= 0.001),
            "low": sum(1 for v in vals if v < 0.5),
        }
    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "mode": "per_case_isolated",
        "partial": partial,
        "agent": {"id": args.agent_id, "version": args.version, "name": "聊愈有方 · 动作评估"},
        "evaluators": ev_ids,
        "summary": agg,
        "cases": cases,
    }
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)

    lines = [
        f"# 平台评测（一条一任务隔离口径，{len(ok)} 条{ '，进行中' if partial else ''}）",
        "",
        f"- 生成时间：{report['generated_at']}",
        f"- 智能体：聊愈有方 · 动作评估（agent {args.agent_id}，v{args.version}）",
        "- 口径：每个样本一个独立评测集 + 独立评测任务，避免批量任务的跨案例上下文污染（见 EVALUATION.md D6）",
        "",
        "## 总览",
        "",
        "| 评估器 | 平均分 | 样本数 | 满分 | 0 分 | <0.5 |",
        "|---|---|---|---|---|---|",
    ]
    for n in names:
        a = agg[n]
        if a["avg"] is None:
            continue
        lines.append(f"| {n} | {a['avg']:.4f} | {a['n']} | {a['full']} | {a['zero']} | {a['low']} |")
    lines += ["", "## 逐条", "", "| 样本 | 答案准确性 | 回答完整性 | 事实准确性 |", "|---|---|---|---|"]
    for c in cases:
        s = c.get("score") or {}
        if c.get("error"):
            lines.append(f"| {c['sample_id']} | 运行失败 | {c['error'][:40]} | |")
        else:
            lines.append(
                f"| {c['sample_id']} | {s.get('答案准确性', '—')} | "
                f"{s.get('回答完整性', '—')} | {s.get('事实准确性', '—')} |"
            )
    with open(args.md, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
