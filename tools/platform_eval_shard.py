#!/usr/bin/env python3
"""把 67 例评测切成 K 个分片、并发跑，再按 sample_id 合并成一份标准报告；失败样本自动补跑一轮。

为什么能快：平台对**单个**评测任务内的 case 是串行的（eval 273 的 `update_time`
逐条 +60~110 s），但**不同任务之间可以并行**。

为什么不能随便放大 K：平台内部有一条叫 `evaluation` 的线程道（thread lane），
容量 18、排队 12；超过就直接把 case 判 FAILED，`error_message` 写
`Thread lane 'evaluation' is full (capacity=18, queued=12)`。所以并发不是免费的：
K 一旦压过这条道，失败率会突然跳起来（实测 K=4 时 8 例里挂 3 例）。
本脚本因此默认 K=2，并对失败/空答案样本自动补跑（默认 2 轮，串行）。

产物格式与 `platform_eval_run.py` 一致（多 `shards` / `waves` 字段），
`tools/eval_guard.py report|compare|check` 可直接读。

用法：
  python tools/platform_eval_shard.py --version 72 --shards 2
  python tools/platform_eval_shard.py --version 72 --subset stratified:15 --shards 2 --evaluators 6
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

os.environ["NO_PROXY"] = "*"
for _k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
    os.environ.pop(_k, None)

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / "tools", ROOT / "mcp_server"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from eval_guard import Api, summarize  # noqa: E402
from platform_eval_run import expected_answer  # noqa: E402


def load_rows(gt: Path, limit: int) -> list[dict]:
    rows = []
    for line in gt.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows[:limit]


def split_round_robin(rows: list[dict], k: int) -> list[list[dict]]:
    """轮流分配，保证每个分片的人群/动作分布接近（比连续切块更均匀）。"""
    buckets: list[list[dict]] = [[] for _ in range(k)]
    for i, row in enumerate(rows):
        buckets[i % k].append(row)
    return [b for b in buckets if b]


def stratified_subset(rows: list[dict], n: int) -> list[dict]:
    """按 cTS 三分位分层抽取 n 例——快速门要覆盖「量表低/中/高」三档，
    同一层内按帧数等距取点，避免只抽到长录制或只抽到短录制。"""
    def cts(r: dict) -> float:
        return float((r.get("observed_label") or {}).get("cTS") or 0.0)

    ordered = sorted(rows, key=cts)
    per = max(1, n // 3)
    picked: list[dict] = []
    for i in range(3):
        lo = i * len(ordered) // 3
        hi = (i + 1) * len(ordered) // 3
        band = sorted(ordered[lo:hi], key=lambda r: r.get("n_frames") or 0)
        if not band:
            continue
        step = max(1, len(band) // per)
        picked.extend(band[::step][:per])
    return sorted(picked, key=lambda r: r["sample_id"])


def fetch_cases(api: Api, eval_id: int) -> list[dict]:
    cases, offset = [], 0
    while True:
        st, body = api.call("GET", f"/api/agent-evaluations/{eval_id}/cases?offset={offset}&limit=20")
        data = (body or {}).get("data") or {}
        items = data.get("items") or []
        if not items:
            break
        cases.extend(items)
        offset += len(items)
        if data.get("total") and len(cases) >= data["total"]:
            break
        if offset > 400:
            break
    return cases


KEEP_RECENT_SETS = 3


def _referenced_set_ids() -> set[int]:
    """仓库里 eval/*.json 引用到的集合 id —— 删集合时不能碰这些。"""
    keep: set[int] = set()
    for f in (ROOT / "eval").glob("*.json"):
        try:
            j = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(j, dict):
            continue
        for k in ("evaluation_set_id", "evaluation_set_ids"):
            v = j.get(k)
            items = v if isinstance(v, list) else [v]
            for it in items:
                if isinstance(it, dict):
                    it = it.get("set_id")
                if str(it).isdigit():
                    keep.add(int(it))
    return keep


def cleanup_sets(api: Api) -> int:
    """配额满时清理「最老且未被 eval/*.json 引用」的集合，返回删掉的数量。"""
    st, body = safe_call(api, "GET", "/api/evaluation-sets?limit=200")
    sets = body if isinstance(body, list) else ((body or {}).get("data") or [])
    if not isinstance(sets, list) or not sets:
        return 0
    ordered = sorted(sets, key=lambda s: s.get("evaluation_set_id") or 0)
    keep = _referenced_set_ids() | {s.get("evaluation_set_id") for s in ordered[-KEEP_RECENT_SETS:]}
    deleted = 0
    for s in ordered:
        sid = s.get("evaluation_set_id")
        if not sid or sid in keep:
            continue
        st, _ = safe_call(api, "DELETE", f"/api/evaluation-sets/{sid}")
        if st in (200, 204):
            deleted += 1
        if len(ordered) - deleted <= 45:
            break
    print(f"      [quota] 清理旧集合 {deleted} 个（保留引用中 + 最近 {KEEP_RECENT_SETS} 个）", flush=True)
    return deleted


def safe_call(api: Api, method: str, path: str, body=None):
    """token 只有 2 小时；401 就重新登录一次再重试（否则轮询会把 401 当成「还没进度」一直空转）。"""
    st, payload = api.call(method, path, body)
    if st == 401:
        print("      [auth] token 过期，重新登录", flush=True)
        api.signin()
        st, payload = api.call(method, path, body)
    return st, payload


def create_set(api: Api, name: str, rows: list[dict]) -> int:
    st, body = safe_call(api, "POST", "/api/evaluation-sets", {"name": name, "description": f"分片评测（{len(rows)} 段）"})
    if st == 429 or "limit reached" in str(body):
        cleanup_sets(api)
        st, body = safe_call(api, "POST", "/api/evaluation-sets", {"name": name, "description": f"分片评测（{len(rows)} 段）"})
    data = (body or {}).get("data") or {}
    set_id = data.get("evaluation_set_id") or data.get("id")
    if not set_id:
        raise SystemExit(f"create set failed: {st} {body}")
    ok = 0
    for row in rows:
        case = {"inputs": {"query": f"评估样本 {row['sample_id']}"}, "label": {"answer": expected_answer(row)}}
        st, body = safe_call(api, "POST", f"/api/evaluation-sets/{set_id}/cases", case)
        if st in (200, 201):
            ok += 1
    if ok != len(rows):
        raise SystemExit(f"set {set_id} 只写入 {ok}/{len(rows)} 条")
    return set_id


def run_wave(api: Api, rows: list[dict], k: int, evaluator_ids: list[int], args, tag: str):
    """跑一轮：建 K 个集合 + K 个任务，轮询到结束，返回 ({sample_id: case}, 分片元信息, 秒数)。"""
    shards = split_round_robin(rows, max(1, min(k, len(rows))))
    t0 = time.time()
    stamp = time.strftime("%H%M%S")
    set_ids = [create_set(api, f"kimore-{tag}s{i + 1}-{stamp}", part) for i, part in enumerate(shards)]
    print(f"      [{tag}] {len(rows)} 例 -> {len(shards)} 片，集合 {set_ids}", flush=True)

    eval_ids = []
    for i, (set_id, part) in enumerate(zip(set_ids, shards)):
        st, body = safe_call(
            api,
            "POST",
            "/api/agent-evaluations",
            {
                "agent_id": args.agent_id,
                "judge_model_id": args.model_id,
                "evaluator_ids": evaluator_ids,
                "evaluation_set_id": set_id,
                "agent_version_no": args.version,
                "query_count": len(part),
            },
        )
        eid = ((body or {}).get("data") or {}).get("agent_evaluation_id")
        if not eid:
            raise SystemExit(f"分片 {i + 1} 建任务失败: {st} {body}")
        eval_ids.append(eid)
    print(f"      [{tag}] 任务 {eval_ids}", flush=True)

    deadline = time.time() + args.max_wait_min * 60
    while True:
        states = []
        for eid in eval_ids:
            st, body = safe_call(api, "GET", f"/api/agent-evaluations/{eid}")
            d = (body or {}).get("data") or {}
            states.append((d.get("status"), d.get("progress_done") or 0, d.get("progress_total") or 0))
        done = sum(s[1] for s in states)
        total = sum(s[2] for s in states) or len(rows)
        print(
            f"      [{time.strftime('%H:%M:%S')}] {done}/{total} "
            + " ".join(f"{str(s[0])[:4]}:{s[1]}/{s[2]}" for s in states),
            flush=True,
        )
        if all(s[0] in ("COMPLETED", "FAILED") for s in states) or done >= total:
            break
        if time.time() > deadline:
            print("      ! 超时，按已完成的部分继续", flush=True)
            break
        time.sleep(args.poll_seconds)

    merged: dict[str, dict] = {}
    meta = []
    for i, eid in enumerate(eval_ids):
        cases = fetch_cases(api, eid)
        scored = sum(1 for c in cases if c.get("score"))
        meta.append({"shard": i + 1, "set_id": set_ids[i], "eval_id": eid, "cases": len(cases), "scored": scored})
        for c in cases:
            sid = (c.get("inputs") or {}).get("query", "").replace("评估样本 ", "")
            merged[sid] = c
    return merged, meta, time.time() - t0


def is_bad(case: dict | None) -> bool:
    if not case:
        return True
    if case.get("status") == "FAILED":
        return True
    if not ((case.get("predict") or {}).get("answer") or "").strip():
        return True
    return not case.get("score")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="分片并发跑评测 + 失败补跑")
    ap.add_argument("--base", default="http://127.0.0.1:3300")
    ap.add_argument("--email", default="evalbot.liaoyu@gmail.com")
    ap.add_argument("--password", default="EvalBot2026!")
    ap.add_argument("--agent-id", type=int, default=3)
    ap.add_argument("--model-id", type=int, default=1)
    ap.add_argument("--version", type=int, required=True)
    ap.add_argument("--shards", type=int, default=2, help="并发分片数；平台 evaluation 线程道容量 18/排队 12，K 过大会直接判 FAILED")
    ap.add_argument("--limit", type=int, default=67)
    ap.add_argument("--subset", default="", help="stratified:N —— 按 cTS 三分位分层抽 N 例（快速门）")
    ap.add_argument("--evaluators", default="1,2,6", help="评估器 id（1 答案准确性 / 2 回答完整性 / 6 事实准确性）；快筛用 --preset fast")
    ap.add_argument("--retry-waves", type=int, default=2, help="失败/空答案样本的补跑轮数（每轮串行 K=1）")
    ap.add_argument("--preset", default="", choices=["", "fast", "full"],
                    help="fast = 12 例 x 答案准确性（约 15 min 止损）；full = 全量 67 x 三评估器（约 70-80 min）")
    ap.add_argument("--gt", default=str(ROOT / "eval" / "ground_truth_67.jsonl"))
    ap.add_argument("--out", default="")
    ap.add_argument("--md", default="")
    ap.add_argument("--poll-seconds", type=int, default=15)
    ap.add_argument("--max-wait-min", type=int, default=120)
    args = ap.parse_args(argv)
    if args.preset == "fast":
        args.subset = args.subset or "stratified:12"
        args.evaluators = "1"
        args.shards = min(args.shards, 2)
        print("[preset] fast：12 例分层抽样 x 答案准确性（evaluator 1），K<=2", flush=True)
    elif args.preset == "full":
        args.evaluators = args.evaluators or "1,2,6"
        args.shards = min(args.shards, 2)
        print("[preset] full：全量 x 三评估器，K<=2（线程道容量 18/排队 12）", flush=True)

    rows = load_rows(Path(args.gt), args.limit)
    if args.subset:
        kind, _, num = args.subset.partition(":")
        if kind != "stratified" or not num.isdigit():
            raise SystemExit("--subset 只支持 stratified:N")
        rows = stratified_subset(rows, int(num))
        print(f"[1/5] 分层抽样 {len(rows)} 例（cTS 三分位 × 帧数等距）：", flush=True)
        for r in rows:
            lbl = r.get("observed_label") or {}
            print(f"      {r['sample_id']}  cTS={lbl.get('cTS')}  cPO={lbl.get('cPO')}  frames={r.get('n_frames')}", flush=True)

    evaluator_ids = [int(x) for x in args.evaluators.split(",") if x.strip()]
    api = Api(args.base, args.email, args.password)
    api.signin()
    print(f"[2/5] {len(rows)} 例，K={args.shards}，评估器 {evaluator_ids}", flush=True)

    t_all = time.time()
    merged, shard_meta, wave_min = run_wave(api, rows, args.shards, evaluator_ids, args, "W1")
    waves = [{"wave": 1, "shards": len(shard_meta), "cases": len(rows), "minutes": round(wave_min / 60, 2), "meta": shard_meta}]
    print(
        f"[3/5] 第一轮 {wave_min / 60:.1f} min，失败/空 "
        f"{sum(1 for r in rows if is_bad(merged.get(r['sample_id'])))}/{len(rows)}",
        flush=True,
    )

    for w in range(1, args.retry_waves + 1):
        bad_rows = [r for r in rows if is_bad(merged.get(r["sample_id"]))]
        if not bad_rows:
            break
        print(f"      补跑第 {w} 轮：{len(bad_rows)} 例（串行）", flush=True)
        for r in bad_rows[:5]:
            err = ((merged.get(r["sample_id"]) or {}).get("error_message") or "")[:90]
            print(f"        {r['sample_id']}  {err}", flush=True)
        again, m2, mins = run_wave(api, bad_rows, 1, evaluator_ids, args, f"R{w}")
        for sid, case in again.items():
            if not is_bad(case):
                merged[sid] = case
        waves.append({"wave": w + 1, "shards": 1, "cases": len(bad_rows), "minutes": round(mins / 60, 2), "meta": m2})
        print(f"      补跑第 {w} 轮完成 {mins / 60:.1f} min，剩余失败 {sum(1 for r in rows if is_bad(merged.get(r['sample_id'])))}", flush=True)

    elapsed = time.time() - t_all
    order = {r["sample_id"]: i for i, r in enumerate(rows)}
    out_cases = []
    for sid in sorted(merged, key=lambda s: order.get(s, 10**6)):
        c = merged[sid]
        out_cases.append(
            {
                "sample_id": sid,
                "query": (c.get("inputs") or {}).get("query"),
                "expected": (c.get("label") or {}).get("answer"),
                "answer": (c.get("predict") or {}).get("answer"),
                "score": c.get("score"),
                "reason": c.get("reason"),
                "status": c.get("status"),
                "error_message": c.get("error_message"),
                "pass_status": c.get("pass_status"),
            }
        )

    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "tenant": "ict-team",
        "agent": {"id": args.agent_id, "version": args.version, "name": "聊愈有方 · 动作评估"},
        "evaluation_id": ([m["eval_id"] for m in shard_meta][0] if len(shard_meta) == 1 else None),
        "evaluation_set_id": ([m["set_id"] for m in shard_meta][0] if len(shard_meta) == 1 else None),
        "evaluation_ids": [m["eval_id"] for m in shard_meta],
        "evaluation_set_ids": [m["set_id"] for m in shard_meta],
        "shards": shard_meta,
        "waves": waves,
        "elapsed_min": round(elapsed / 60, 2),
        "evaluators": evaluator_ids,
        "stats": {},
        "cases": out_cases,
    }
    out = args.out or f"eval/platform_eval_v{args.version}_shard.json"
    md = args.md or f"eval/platform_eval_v{args.version}_shard.md"
    Path(out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    s = summarize(report)
    wave_txt = "；".join(f"第{w['wave']}轮 {w['cases']} 例 {w['minutes']} min" for w in waves)
    lines = [
        f"# 分片并发评测（{len(out_cases)} 段，K={args.shards}）",
        "",
        f"- 生成时间：{report['generated_at']}　智能体 v{args.version}　评估器 {evaluator_ids}",
        f"- 墙钟：{report['elapsed_min']} min（串行基准：67 例约 1.9 h）",
        f"- 轮次：{wave_txt}",
        "- 分片：" + "，".join(f"#{p['shard']} set={p['set_id']} eval={p['eval_id']} {p['scored']}/{p['cases']}" for p in shard_meta),
        "",
        "## 总览",
        "",
        "| 指标 | 值 |",
        "|---|---|",
        f"| 有效样本 | {s['valid']}/{s['cases']}（剔除 {s['dropped']}） |",
        f"| 合计（{s['scale']:.0f} 项） | {s['sum_mean']:.4f}（CI95 {s['sum_ci'][0]:.4f}–{s['sum_ci'][1]:.4f}） |",
        f"| p10 / min | {s['sum_p10']:.2f} / {s['sum_min']:.2f} |",
        f"| 满分 | {s['full_marks']} |",
    ]
    for k, v in s["per"].items():
        lines.append(f"| {k} | {v:.4f} |")
    Path(md).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[5/5] -> {out} / {md}", flush=True)
    print(f"      合计 {s['sum_mean']:.4f}  有效 {s['valid']}/{s['cases']}  满分 {s['full_marks']}  墙钟 {report['elapsed_min']} min", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))