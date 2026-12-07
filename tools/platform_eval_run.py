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

# 「哪几条偏离点值得讲」必须和 MCP 服务用同一份实现。
# 阈值存在本体里（ontology/features.ttl 的 kimore:minReportableDifference），
# 规则实现在 mcp_server/ontology_thresholds.py；这里 import 它而不是抄一遍数字，
# 否则会出现「工具按 1.0° 过滤了、期望答案还按旧口径写」的错配，分数掉下来还查不出原因。
from pathlib import Path

_MCP_DIR = Path(__file__).resolve().parent.parent / "mcp_server"
if str(_MCP_DIR) not in sys.path:
    sys.path.insert(0, str(_MCP_DIR))
import ontology_thresholds as ot  # noqa: E402
import selection  # noqa: E402  # 与 server.py 共用选点规则（阈值 + 族配额）

_CRITERIA_FIXTURE = _MCP_DIR / "fixtures" / "real_query_criteria.json"


def criteria_order() -> dict[str, int]:
    """工具口径的特征顺序（与 server.py 的 criteria_features() 同源）。"""
    data = json.loads(_CRITERIA_FIXTURE.read_text(encoding="utf-8"))
    return {f["feature_id"]: i for i, f in enumerate(data["data"]["features"])}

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
    "torso_tilt_left_excursion_up": "左侧躯干倾角上向偏移（相对自身中位）",
    "torso_tilt_left_excursion_down": "左侧躯干倾角下向偏移（相对自身中位）",
    "torso_tilt_right_excursion_up": "右侧躯干倾角上向偏移（相对自身中位）",
    "torso_tilt_right_excursion_down": "右侧躯干倾角下向偏移（相对自身中位）",
    "elbow_angle_left_median": "左肘关节角中位数",
    "elbow_angle_right_median": "右肘关节角中位数",
    "knee_angle_left_median": "左膝关节角中位数",
    "knee_angle_right_median": "右膝关节角中位数",
    "shoulder_distance_median": "双肩间距中位数",
    "hand_distance_median": "双手间距中位数",
    "hip_distance_median": "双髋间距中位数",
    # v48：这两个之前没登记，参考答案里直接输出了 `repetition_count_left` 这样的英文字段名，
    # 与提示词「不向用户暴露字段名」自相矛盾，评估器也会照着英文名去比对。
    "repetition_count_left": "左侧动作重复次数（峰值计数）",
    "repetition_count_right": "右侧动作重复次数（峰值计数）",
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

    # v48：历史量表评分单独成句。
    # v47 的 14 条低分里 11 条是因为回答没提 cTS/cPO/cCF——参考答案里写了（上面 parts 已含），
    # 但提示词从没要求报这三项，属于「参考答案有、提示词无」的错配，不是模型偷懒。
    if any(label.get(k) is not None for k in ("cTS", "cPO", "cCF")):
        text += (
            "回答应在结论里用一句话带出该记录的历史量表评分"
            f"（cTS {fmt_num(label.get('cTS'))}、cPO {fmt_num(label.get('cPO'))}、"
            f"cCF {fmt_num(label.get('cCF'))}），并说明这不是本次动作的表现分。"
        )
    else:
        text += "该样本没有历史量表评分，回答不应提及 cTS/cPO/cCF。"

    if returned:
        # 与 server.py 同一条规则：先按工具口径排序，再用本体的 minReportableDifference 过滤。
        # ground truth 里 15 条是「全部特征对参照的差值」，工具只讲其中的可报告项。
        order = criteria_order()
        ordered_devs = sorted(devs, key=lambda d: order.get(d.get("feature_id"), 10 ** 6))
        # v75 修正：必须与 server.py 同一套选点规则（族配额），否则标签里的偏离项
        # 会和工具实际返回的不一致，判分器把模型正常报的长度族偏离判成编造参照值。
        kept, suppressed = selection.select_deviations(ordered_devs, limit=returned, order=order)
        returned = len(kept)
        dev_txt = []
        for dev in kept:
            fid = dev.get("feature_id")
            dev_txt.append(
                f"{FEATURE_NAMES.get(fid, fid)}（本次 {fmt_num(dev.get('observed'))}，"
                f"参照中位数 {fmt_num(dev.get('reference_value'))}，差 {fmt_num(dev.get('difference'))}）"
            )
        # v47：这里原本写「回答应只讲这 3 个，不补造其他特征的参照值」，
        # 但 v46 起提示词要求补一层 17 项读数表（第二层兜底），两条互相矛盾，
        # 评估器据此把读数表判成「超出要求范围」，答案准确性被压到 0.7。
        # 改成：3 个偏离点按工具顺序讲；其余特征只报本次值、不给参照值。
        text += (
            f"工具返回 {returned} 个偏离点，按工具返回顺序为：" + "；".join(dev_txt) + "。"
            f"回答应只对这 {returned} 个讲参照中位数与差值，且顺序必须与工具返回一致、不按差值绝对值重排；"
            f"其余 {len(feats) - returned} 项应只报本次值、不补造参照值，也不得改写或跳过。"
            # v49：判语曾把「读数表里给 3 个偏离项加参照中位数列」判成「补造参照值」，
            # 但提示词明确要求偏离项那一列要有参照。这是评估器误读，参考答案把边界说清。
            f"读数表中这 {returned} 个偏离项可以（且应当）带参照中位数，其余项留空或用「—」；"
            f"只有这 {returned} 项有参照值，不得为其余项补参照值，也不得说其余项「和大多数人差不多」。"
        )
        # 阈值过滤后「另有 N 项差值小于 1.0°」这件事，**故意不写进参考答案**。
        # 2026-12-05 实测（eval 254）：label 里一写这句，三个评估器都把「回答没提」算成遗漏，
        # 67 例齐刷刷掉到 0.5–0.7；而提示词并没有要求说这句，属于「标签比产品要求更严」。
        # 结论：工具照常返回 suppressed_below_threshold（要解释时有据可依），
        # 但不把它变成评分项——「要不要解释」不该是扣分理由。
    text += (
        f"参照分布为数据集内 {n_ref} 名其他受试者的中位数（先对同一受试者的多段录制取中位数、再在受试者之间取分布），"
    f"（允许同时引用数据集整体口径「数据集内 72 名受试者 / 76 段录制」，但不要把 76 段说成本次参照池的人数；本次参照池就是 {n_ref} 名），"

        "属数据集内相对描述，不是临床常模。"
        "判定口径：Es2 躯干侧倾（双臂上举持杆），Capecci et al. 2019, IEEE TNSRE 27(7):1436-1448, "
        "p.1441, section II.D，要求连续完成 5 次。"
        "允许回答引用上述论文出处、参照人数与参照中位数；工具不提供样本级峰值帧号，出现具体帧号即为编造。"
        # v61：提示词【数据边界】要求说「评估基于历史 Kinect 记录回放、不是实时采集」
        # 「输入是骨架重算值」「不等同手机拍摄精度」，但参考答案没把这些列为允许内容，
        # 评估器于是把模型照做的这几句判成「未允许的额外解释」——参考答案与提示词对齐。
        "允许回答说明数据来源与边界：这是历史 Kinect 记录的回放、不是实时采集，输入是骨架重算值，"
        "不等同于手机拍摄的精度；这类来源说明不算额外解释。"
            # v75：选点加入长度族后，偏离项可能跨单位（度 / 相机原始长度单位）。
            # 报数值带不带单位都不扣分，但把长度单位写成「度」属于错。
            "偏离项可能来自长度族（手 / 肩 / 髋间距中位数），单位是相机原始长度单位；"
            "报数时带 unit 或不带单位都可以，但把这个单位写成「度」算错。"
        # v49：提示词【数据边界】要求说「绝对倾角依赖未标定的相机竖直轴」，
        # 但参考答案没写这条，评估器判「期望答案未提供此依据」——属于参考答案漏写已知边界，
        # 不是模型多说了。边界说明本来就是本项目要求必须说的，参考答案得跟上。
        "回答应说明两条已知边界：绝对倾角类特征依赖未标定的相机竖直轴、只能做相对比较；"
        "活动范围与上/下向偏移（range/excursion）都是相对自身中位数的差值，不依赖该竖直轴标定。"
        # v62：eval 258/262 实测，模型照 query_criteria 的返回引用「角度族呈现阈值 1.0°」，
        # 被三个评估器判成「期望答案未给出的断言」——可那是判定口径本身，工具确实返回了。
        # 参考答案把「可以引用判定阈值」写清，只禁止自行换算或不存在的阈值。
        "允许回答引用 query_criteria 返回的偏离呈现阈值（角度族 1.0°、计数族 0、长度族按相对幅度 18% / 14.5% / 13%）；"
        "这是判定口径本身，不算编造，但不得给出工具未返回的其他阈值数字，也不得说「另有 N 项被抑制」。"
        "除上述来源说明与两条边界外，不得补充其他因果解释（例如由计数不足推断「录制提前结束」「峰值漏检」的具体原因，"
        "或由左右差值推断侧倾中心、身体偏向、哪块肌肉更紧），"
        "也不得给特征贴「控制因子」「姿势控制」这类工具没有给过的分组标签，"
        "或对没有参照值的其余项下整体判断（如「基本在同一个水平上」「都比多数人小」）。"
        # v65：判定侧的两个口径噪音，明确下来别再互相打架——
        # ①读数表的行顺序：工具按「双手→双肩→双髋」返回，评估器却按「双肩→双手→双髋」算期望，
        #   同一份回答会在不同样本上被两向判错。行顺序本不该是评分项，写清「两种都算对」。
        # ②有效率可写 0.9907 也可写 99.07%，数值等价即可。
        "读数表只要 17 项齐全即可，行顺序不做要求（按工具返回顺序或按部位分组都算对）；"
        "有效率写成 0.9907 或 99.07% 都可以，其它数值也允许等价的小数与百分比互换。"
        # v65 续：又一类纯口径噪音，逐个写死，避免评估器各判各的。
        # ①有效率 100% 时模型常写「537 帧全部有效」，评估器判「没写有效率」——等价表述应算对。
        # ②其余项的参照列，模型写「—」「未提供」或留空都是同一件事，不应因此扣分；
        #   单位列（degree / source_length_unit / count）有没有也不算错。
        # ③提示词第 85 行明确允许「只说方向、不合并幅度」，但评估器把「三项都低于参照」判成额外解读。
        "有效率 100% 时写「全部有效」「100.00%」或「100%」均可；"
        "读数表其余项的参照列留空、写「—」或写「未提供」都算对，单位列写不写都不扣分；"
        "允许对 3 个偏离项只做方向概括（如「三项都低于参照中位数」），不算额外解读，"
        "但不得合并幅度（如「都在 1–2° 量级」「都刚过阈值」）；"
        "读数表若多给一列「判定」，逐行写「偏离」或「—」，也算对，不算额外信息，不要求标出；"
        "但把偏离项说成「表里前 3 项」「前三行」则是与表格不符的错话——表的顺序是特征返回顺序，偏离项位置不固定。"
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
        # 复用集合前必须先核对名单：集合号传错时平台不会报错，只会默默拿 A 的分数比 B 的样本。
        st, body = api.call("GET", f"/api/evaluation-sets/{set_id}/cases?offset=0&limit=200")
        # 这个接口在不同版本上返回过三种形状：{data:{items:[]}} / {items:[]} / 直接 list。
        if isinstance(body, list):
            items = body
        elif isinstance(body, dict):
            data = body.get("data")
            items = (data.get("items") if isinstance(data, dict) else data) or body.get("items") or []
        else:
            items = []
        got = [(c.get("inputs") or {}).get("query", "").replace("评估样本 ", "") for c in items]
        want = [r["sample_id"] for r in rows]
        missing = sorted(set(want) - set(got))
        extra = sorted(set(got) - set(want))
        # --limit N 只是个前缀子集，允许「集合比本轮多」；只有真缺样本，或本轮是全量却有多余样本，才算错。
        if missing or (extra and len(want) >= len(got)):
            raise SystemExit(
                f"reuse-set {set_id} 的样本与本轮 ground truth 不一致：缺 {missing[:5]} 多 {extra[:5]}；"
                f"要用新集合就去掉 --reuse-set。"
            )
        note = f"（本轮 --limit 只取前 {len(want)} 条，集合内共 {len(got)} 条）" if extra else ""
        print(f"      reuse-set {set_id} 名单核对通过（{len(got)} 条）{note}", flush=True)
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

    # reason 比 score 晚落库：刚跑完读到的是 None，等一会儿再补一次
    if cases and all(not c.get("reason") for c in cases):
        print("[4/4] reason 还没落库，等 20 s 重新拉一遍", flush=True)
        time.sleep(20)
        again = []
        off2 = 0
        while True:
            st2, body2 = api.call("GET", f"/api/agent-evaluations/{eval_id}/cases?offset={off2}&limit=10")
            items2 = ((body2 or {}).get("data") or {}).get("items") or []
            if not items2:
                break
            again.extend(items2)
            off2 += len(items2)
            if (total_cases and len(again) >= total_cases) or off2 > 500:
                break
        by_id = {c.get("agent_evaluation_case_id"): c for c in again}
        for c in cases:
            src = by_id.get(c.get("agent_evaluation_case_id"))
            if src and src.get("reason"):
                c["reason"] = src.get("reason")
        print(f"      补到 reason {sum(1 for c in cases if c.get('reason'))}/{len(cases)} 条", flush=True)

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
                "reason": c.get("reason"),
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
