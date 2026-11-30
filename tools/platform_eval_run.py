#!/usr/bin/env python3
"""Use Nexent's built-in Agent Evaluation to score 聊愈有方 against the 67-sample ground truth.

Pipeline (all through the public API of the local Nexent instance):
  1. sign in as a tenant-bound account (suadmin has no tenant binding -> evaluator 990105)
  2. build an evaluation set from eval/ground_truth_67.jsonl
       inputs.query  = "评估样本 <sample_id>"
       label.answer  = 关键要点串（质量/帧数/左侧极差/右侧峰值/cTS/偏离点数）
     NOTE: the platform reads `expected` from the set case field **answer**, not `expected`.
  3. create an evaluation task over agent 3 (聊愈有方 · 动作评估) and poll to completion
  4. dump stats + per-case detail to JSON and a Markdown report

Usage:
  python tools/platform_eval_run.py \
      --base http://127.0.0.1:3300 \
      --email evalbot.liaoyu@gmail.com --password 'EvalBot2026!' \
      --agent-id 3 --model-id 1 --version 13 \
      --gt eval/ground_truth_67.jsonl --limit 67 \
      --out eval/platform_eval_67.json --md eval/platform_eval_67.md
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

os.environ["NO_PROXY"] = "*"
for _k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
    os.environ.pop(_k, None)

EVALUATORS = [1, 2, 6]  # 答案准确性 / 回答完整性 / 事实准确性


class Api:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.cj = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cj))

    def call(self, method: str, path: str, body=None, timeout: int = 180):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json; charset=utf-8", "Accept": "application/json"}
        token = next((c.value for c in self.cj if c.name == "nexent_access_token"), None)
        if token:
            headers["Authorization"] = "Bearer " + token
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with self.op.open(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
                try:
                    return resp.status, json.loads(raw)
                except json.JSONDecodeError:
                    return resp.status, raw[:500]
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            try:
                return exc.code, json.loads(raw)
            except json.JSONDecodeError:
                return exc.code, raw[:500]

    def login(self, email: str, password: str):
        st, body = self.call("POST", "/api/user/signin", {"email": email, "password": password})
        if st != 200:
            raise SystemExit(f"signin failed: {st} {body}")
        return body


def fmt_num(v, nd=3):
    if isinstance(v, bool) or v is None:
        return "—"
    if isinstance(v, (int, float)):
        return f"{v:.{nd}f}" if isinstance(v, float) else f"{v}"
    return str(v)


FEATURE_NAMES = {
    "torso_tilt_left_peak": "左侧躯干额状面峰值倾角",
    "torso_tilt_right_peak": "右侧躯干额状面峰值倾角",
    "torso_tilt_left_range": "左侧躯干倾角活动范围",
    "torso_tilt_right_range": "右侧躯干倾角活动范围",
    "torso_tilt_left_excursion_up": "左侧躯干上向偏移",
    "torso_tilt_left_excursion_down": "左侧躯干下向偏移",
    "torso_tilt_right_excursion_up": "右侧躯干上向偏移",
    "torso_tilt_right_excursion_down": "右侧躯干下向偏移",
    "elbow_angle_left_median": "左肘中位角",
    "elbow_angle_right_median": "右肘中位角",
    "knee_angle_left_median": "左膝中位角",
    "knee_angle_right_median": "右膝中位角",
    "shoulder_distance_median": "双肩间距中位数",
    "hand_distance_median": "双手间距中位数",
    "hip_distance_median": "双髋间距中位数",
}


def expected_answer(row: dict) -> str:
    """参考答案：只列工具真实返回的要点，并显式声明允许引用哪些外部信息。

    写这份答案时的三条约束（对应第一轮评测暴露的问题）：
      1. 偏离点数量用 `deviations_returned_by_tool`（工具实际返回 3 条），不是 ground truth 里
         全量 15 条；否则评估器会判「回答少报了 12 个偏离点」。
      2. 必须写入参照中位数与参照人数，否则评估器把智能体引用的 37.25°/71 人判成「无依据的编造」。
      3. 必须声明允许引用论文出处与口径，且工具不提供峰值帧号；否则合法引用被判虚构。
    """
    feats = row.get("features") or {}
    devs = row.get("deviations") or []
    returned = row.get("deviations_returned_by_tool") or len(devs)
    label = row.get("observed_label") or {}
    n_ref = row.get("reference_n_subjects")

    parts = [
        f"质量位 {row.get('quality_status')}",
        f"{row.get('n_frames')} 帧（有效 {row.get('valid_frames')}，有效率 {fmt_num((row.get('valid_frame_ratio') or 0) * 100, 2)}%）",
        f"{len(feats)} 项特征全部有数值",
    ]

    # v6：把「全部 17 项特征」写进参考答案。
    # 之前只写了 4 项范围/峰值，智能体合法引用肘、膝、肩、髋等其余特征时，
    # 评估器判「期望答案中无依据的额外数值，构成编造」，事实准确性被压在 0.4。
    ordered = [fid for fid in FEATURE_NAMES if fid in feats]
    ordered += [fid for fid in feats if fid not in FEATURE_NAMES]
    for fid in ordered:
        val = feats.get(fid)
        if val is None:
            continue
        parts.append(f"{FEATURE_NAMES.get(fid, fid)} {fmt_num(val)}")
    for key, name in (("cTS", "历史 cTS"), ("cPO", "历史 cPO"), ("cCF", "历史 cCF")):
        if label.get(key) is not None:
            parts.append(f"{name} {fmt_num(label[key])}")

    # 重复次数：v3 里 33 条被判「无法验证的断言」，其实计数本来就由工具返回，
    # 参考答案没写才被判编造。这里按工具字段原样写进期望答案。
    rep = row.get("repetition") or {}
    rep_txt = []
    for side, side_cn in (("left", "左侧"), ("right", "右侧")):
        item = rep.get(f"repetition_count_{side}") or {}
        count = item.get("count")
        if count is None:
            continue
        done = item.get("completed_expected")
        suffix = "（达到要求）" if done is True else ("（未达到要求）" if done is False else "（未提供完成标准）")
        rep_txt.append(f"{side_cn}峰值计数 {fmt_num(count)} 次{suffix}")
    if rep_txt:
        parts.append("重复次数：" + "、".join(rep_txt))

    text = "；".join(parts) + "。"

    if returned:
        dev_txt = []
        for dev in devs[:returned]:
            fid = dev.get("feature_id")
            dev_txt.append(
                f"{FEATURE_NAMES.get(fid, fid)}（本次 {fmt_num(dev.get('observed'))}，"
                f"参照中位数 {fmt_num(dev.get('reference_value'))}，差 {fmt_num(dev.get('difference'))}）"
            )
        text += (
            f"工具返回 {returned} 个偏离点，按判定口径顺序为：" + "；".join(dev_txt) + "。"
            f"回答应只讲这 {returned} 个，不按差值绝对值重排、不补造其他特征的参照值。"
        )
    else:
        text += "该样本没有返回偏离点，回答不得编造任何参照值或偏离方向。"

    text += (
        f"参照分布为数据集内 {n_ref} 名其他受试者的中位数（先取每人中位数、再在受试者间取分布），"
        "属数据集内相对描述，不是临床常模。"
        "判定口径：Es2 躯干侧倾（双臂上举持杆），Capecci et al. 2019, IEEE TNSRE 27(7):1436-1448, "
        "p.1441, section II.D，要求连续完成 5 次。"
        "允许回答引用上述论文出处、参照人数与参照中位数；工具不提供样本级峰值帧号，出现具体帧号即为编造。"
    )
    return text


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:3300")
    ap.add_argument("--email", default="evalbot.liaoyu@gmail.com")
    ap.add_argument("--password", default="EvalBot2026!")
    ap.add_argument("--agent-id", type=int, default=3)
    ap.add_argument("--model-id", type=int, default=1)
    ap.add_argument("--version", type=int, default=13)
    ap.add_argument("--gt", default="eval/ground_truth_67.jsonl")
    ap.add_argument("--limit", type=int, default=67)
    ap.add_argument("--evaluators", default=",".join(str(x) for x in EVALUATORS))
    ap.add_argument("--out", default="eval/platform_eval_67.json")
    ap.add_argument("--md", default="eval/platform_eval_67.md")
    ap.add_argument("--reuse-set", type=int, default=0, help="复用已有评测集 id，跳过建集")
    ap.add_argument("--reuse-eval", type=int, default=0, help="只轮询已有评估任务 id")
    ap.add_argument("--poll-seconds", type=int, default=30)
    ap.add_argument("--max-wait-min", type=int, default=150)
    args = ap.parse_args()

    ev_ids = [int(x) for x in args.evaluators.split(",") if x.strip()]
    api = Api(args.base)
    who = api.login(args.email, args.password)
    user = (who.get("data") or who).get("id") or (who.get("data") or who).get("user_id")
    print(f"[1/4] signed in as {args.email} id={user}", flush=True)

    rows = []
    with open(args.gt, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    rows = rows[: args.limit]
    print(f"[2/4] ground truth rows: {len(rows)}", flush=True)

    if args.reuse_set:
        set_id = args.reuse_set
    else:
        st, body = api.call(
            "POST",
            "/api/evaluation-sets",
            {"name": f"kimore-67-{time.strftime('%m%d-%H%M')}", "description": "67 段全量评测（ground_truth_67）"},
        )
        data = (body or {}).get("data") or {}
        set_id = data.get("evaluation_set_id") or data.get("id")
        if not set_id:
            raise SystemExit(f"create set failed: {st} {body}")
        print(f"      evaluation_set_id = {set_id}", flush=True)
        ok = 0
        for i, row in enumerate(rows, 1):
            case = {"inputs": {"query": f"评估样本 {row['sample_id']}"}, "label": {"answer": expected_answer(row)}}
            st, body = api.call("POST", f"/api/evaluation-sets/{set_id}/cases", case)
            if st in (200, 201):
                ok += 1
            else:
                print(f"      ! case {i} {row['sample_id']} -> {st} {str(body)[:120]}", flush=True)
        print(f"[3/4] cases created: {ok}/{len(rows)}", flush=True)

    if args.reuse_eval:
        eval_id = args.reuse_eval
        print(f"[4/4] polling existing evaluation {eval_id}", flush=True)
    else:
        st, body = api.call(
            "POST",
            "/api/agent-evaluations",
            {
                "agent_id": args.agent_id,
                "judge_model_id": args.model_id,
                "evaluator_ids": ev_ids,
                "evaluation_set_id": set_id,
                "agent_version_no": args.version,
                "query_count": len(rows),
            },
        )
        data = (body or {}).get("data") or {}
        eval_id = data.get("agent_evaluation_id")
        if not eval_id:
            raise SystemExit(f"create evaluation failed: {st} {body}")
        print(f"      agent_evaluation_id = {eval_id} (query_count={len(rows)})", flush=True)

    deadline = time.time() + args.max_wait_min * 60
    stats = {}
    while True:
        st, body = api.call("GET", f"/api/agent-evaluations/{eval_id}/stats")
        stats = (body or {}).get("data") or {}
        per = stats.get("per_evaluator") or []
        done = stats.get("progress_done")
        total = stats.get("progress_total")
        print(
            f"      [{time.strftime('%H:%M:%S')}] status={stats.get('status')} "
            f"done={done}/{total} "
            + " ".join(f"{p['name']}={p['avg']}(n={p['count']})" for p in per),
            flush=True,
        )
        if stats.get("status") in ("COMPLETED", "FAILED"):
            break
        # /stats 的 progress_* 可能为 None，以「每个评估器的样本数都到位」为完成信号
        target = total or len(rows)
        if per and all(p.get("count", 0) >= target for p in per):
            break
        if time.time() > deadline:
            print("      ! timed out waiting", flush=True)
            break
        time.sleep(args.poll_seconds)

    # 该接口按 offset/limit 分页（page 参数被忽略，page_size 上限实测为 10）
    cases = []
    offset = 0
    while True:
        st, body = api.call("GET", f"/api/agent-evaluations/{eval_id}/cases?offset={offset}&limit=10")
        items = ((body or {}).get("data") or {}).get("items") or []
        total_cases = ((body or {}).get("data") or {}).get("total") or 0
        if not items:
            break
        cases.extend(items)
        offset += len(items)
        if total_cases and len(cases) >= total_cases:
            break
        if offset > 500:
            break

    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "tenant": "ict-team",
        "agent": {"id": args.agent_id, "version": args.version, "name": "聊愈有方 · 动作评估"},
        "evaluation_id": eval_id,
        "evaluation_set_id": set_id,
        "evaluators": ev_ids,
        "stats": stats,
        "cases": [
            {
                "sample_id": (c.get("inputs") or {}).get("query", "").replace("评估样本 ", ""),
                "query": (c.get("inputs") or {}).get("query"),
                "expected": (c.get("label") or {}).get("answer"),
                "answer": (c.get("predict") or {}).get("answer"),
                "score": c.get("score"),
                "pass_status": c.get("pass_status"),
                "status": c.get("status"),
            }
            for c in cases
        ],
    }
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)

    per = stats.get("per_evaluator") or []
    lines = [
        f"# 平台自带评测结果（{len(rows)} 段）",
        "",
        f"- 生成时间：{report['generated_at']}",
        f"- 智能体：聊愈有方 · 动作评估（agent 3，v{args.version}）",
        f"- 评测集 id：{set_id}　评测任务 id：{eval_id}",
        f"- 评估器：答案准确性 / 回答完整性 / 事实准确性",
        f"- 状态：{stats.get('status')}　进度：{stats.get('progress_done')}/{stats.get('progress_total')}",
        "",
        "## 总览",
        "",
        "| 评估器 | 平均分 | 样本数 | 满分 | 0 分 | <0.5 |",
        "|---|---|---|---|---|---|",
    ]
    case_scores = {}
    for c in report["cases"]:
        for k, v in (c.get("score") or {}).items():
            case_scores.setdefault(k, []).append(v)
    for p in per:
        vals = case_scores.get(p["name"], [])
        full = sum(1 for v in vals if v >= 0.999)
        zero = sum(1 for v in vals if v <= 0.001)
        low = sum(1 for v in vals if v < 0.5)
        lines.append(f"| {p['name']} | {p['avg']:.3f} | {p['count']} | {full} | {zero} | {low} |")
    lines += ["", "## 低分样本（任一评估器 < 0.5）", "", "| 样本 | 答案准确性 | 回答完整性 | 事实准确性 |", "|---|---|---|---|"]
    low_cases = [
        c
        for c in report["cases"]
        if any((v or 0) < 0.5 for v in (c.get("score") or {}).values())
    ]
    for c in low_cases[:40]:
        s = c.get("score") or {}
        lines.append(
            f"| {c['sample_id']} | {s.get('答案准确性', '—')} | {s.get('回答完整性', '—')} | {s.get('事实准确性', '—')} |"
        )
    if not low_cases:
        lines.append("| （无） | — | — | — |")
    lines += [
        "",
        "## 说明",
        "",
        "- 评分由平台内置 LLM Judge（DeepSeek-V4.1-Flash）完成，与人工评分会有差异。",
        "- 评测集答案（label.answer）由 `eval/ground_truth_67.jsonl` 的关键要点自动生成，不是临床金标准。",
        "- 该分数用于回归对比与发现问题样本，不作为对外宣称的准确率。",
    ]
    with open(args.md, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")

    print(f"\n[done] eval={eval_id} cases={len(report['cases'])} -> {args.out} / {args.md}", flush=True)
    for p in per:
        print(f"   {p['name']}: avg={p['avg']} n={p['count']}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
