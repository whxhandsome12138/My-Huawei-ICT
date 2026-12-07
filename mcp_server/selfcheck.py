#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""回放 MCP 的自动验收脚本（等于提前跑一遍 T14 联调清单）。

先起服务： python server.py --port 9100
再跑验收： python selfcheck.py --port 9100 --out reports

逐项比对 B 在交付包里声明的数值与错误语义，输出 PASS/FAIL 表，
并写出 Markdown 报告，可直接贴进 CHECKLIST_回填.md。
线上联调时只需把 --port 指向 B 的 8001，断言不用改。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
import traceback
from typing import Any, Awaitable, Callable

from mcp import ClientSession
from mcp.client.sse import sse_client

# 本机若开着系统代理（Windows WinINET / 企业代理），httpx 会读环境后把 127.0.0.1 的请求
# 也转给代理，表现是 /sse 返回 502 Bad Gateway。这里默认把回环地址排除，不动用户的代理设置。
_no_proxy = os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or ""
for _host in ("127.0.0.1", "localhost"):
    if _host not in _no_proxy:
        _no_proxy = f"{_no_proxy},{_host}" if _no_proxy else _host
os.environ["NO_PROXY"] = _no_proxy
os.environ["no_proxy"] = _no_proxy

FULL = "Es2-467acf3acb6a8191d6ef"
SECOND = "Es2-fbab3ba3e46a4ea94233"

EXPECTED_TOOLS = {
    "assess_exercise",
    "explain_deviation",
    "query_criteria",
    "plan_session",
    "list_samples",
    "search_capabilities",
    "inspect_capability",
    "record_assessment",
    "subject_history",
}
EXPECTED_PROPS = {
    "assess_exercise": {"sample_id", "mode", "include_candidates"},
    "explain_deviation": {"sample_id", "feature_id"},
    "query_criteria": {"exercise_id"},
    "plan_session": {"sample_ids"},
    "list_samples": {"exercise_id", "limit"},
    "search_capabilities": {"query", "kind", "limit"},
    "inspect_capability": {"capability_id"},
    "record_assessment": {"subject_id", "sample_id", "recorded_on", "note", "report_url"},
    "subject_history": {"subject_id", "weeks", "exercise_id"},
}

CheckFn = Callable[[], Awaitable[tuple[bool, str]]]


class Checker:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    async def check(self, section: str, name: str, fn: CheckFn) -> None:
        start = time.perf_counter()
        try:
            ok, detail = await fn()
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, f"异常：{type(exc).__name__}: {exc}"
            traceback.print_exc()
        cost = (time.perf_counter() - start) * 1000
        self.rows.append({"section": section, "name": name, "ok": ok, "detail": detail, "ms": cost})
        print(f"[{'PASS' if ok else 'FAIL'}] {section} / {name}  ({cost:.0f} ms)  {detail}")


def envelope_of(result: Any) -> dict:
    sc = getattr(result, "structuredContent", None)
    if isinstance(sc, dict) and "status" in sc:
        return sc
    for block in getattr(result, "content", []) or []:
        text = getattr(block, "text", None)
        if text:
            payload = json.loads(text)
            if isinstance(payload, dict) and "status" in payload:
                return payload
    raise AssertionError("返回里找不到统一信封（status 字段）")


def bytes_of(result: Any) -> int:
    total = 0
    for block in getattr(result, "content", []) or []:
        total += len((getattr(block, "text", "") or "").encode("utf-8"))
    return total


def feature_values(env: dict) -> dict[str, float]:
    return {f["feature_id"]: f["value"] for f in ((env.get("data") or {}).get("features") or [])}


async def run(port: int, out_dir: str, host: str = "127.0.0.1") -> int:
    url = f"http://{host}:{port}/sse"
    ck = Checker()

    async with sse_client(url) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            tools = await session.list_tools()

            async def t_tools() -> tuple[bool, str]:
                names = {t.name for t in tools.tools}
                return names == EXPECTED_TOOLS, f"get={sorted(names)}"

            await ck.check("A 发现", "七个工具全部暴露（5 冻结 + 2 目录）", t_tools)

            async def t_props() -> tuple[bool, str]:
                bad = []
                for tool in tools.tools:
                    props = set((tool.inputSchema or {}).get("properties", {}))
                    if props != EXPECTED_PROPS.get(tool.name, props):
                        bad.append(f"{tool.name}:{sorted(props)}")
                return not bad, "参数集一致" if not bad else f"不一致 {bad}"

            await ck.check("A 发现", "inputSchema 参数集与冻结契约一致", t_props)

            async def call(name: str, args: dict) -> dict:
                return envelope_of(await session.call_tool(name, args))

            # ---------------- B 逐个工具调用 ----------------
            async def t_list() -> tuple[bool, str]:
                env = await call("list_samples", {})
                d = env["data"]
                ok = env["status"] == "ok" and d["total_available"] == 77 and len(d["samples"]) == 5
                return ok, f"status={env['status']} samples={len(d['samples'])} total={d['total_available']}"

            await ck.check("B 工具", "list_samples 默认 5 条 / total=77", t_list)

            async def t_list_limit() -> tuple[bool, str]:
                env = await call("list_samples", {"limit": 2})
                return len(env["data"]["samples"]) == 2, f"samples={len(env['data']['samples'])}"

            await ck.check("B 工具", "list_samples limit=2 生效", t_list_limit)

            async def t_assess() -> tuple[bool, str]:
                raw = await session.call_tool("assess_exercise", {"sample_id": FULL})
                env = envelope_of(raw)
                vals = feature_values(env)
                # B 1.0.0 起左侧已按作者口径取负（feat_extract_Ex2.m:26），
                # 因此左峰为 +26.497；这里只钉住不随符号变化的量与总量，见 §5.1。
                # deviations 取工具默认的前 3 条（MAX_EVIDENCE_ITEMS）。
                ok = (
                    env["status"] == "ok"
                    and len(vals) == 17
                    and abs(vals.get("torso_tilt_left_range", 0) - 37.489) < 1e-6
                    and abs(vals.get("torso_tilt_right_peak", 0) - 20.901) < 1e-6
                    and env["data"]["observed_label"]["cTS"] == 45.0
                    and env["data"]["predicted_score"] is None
                    and 1 <= len(env["data"]["deviations"]) <= 5
                )
                return ok, f"features={len(vals)} left_range={vals.get('torso_tilt_left_range')} cTS={env['data']['observed_label']['cTS']} dev={len(env['data']['deviations'])} bytes={bytes_of(raw)}"

            await ck.check("B 工具", "assess_exercise 17 特征 + cTS + predicted=null", t_assess)

            async def t_assess_label() -> tuple[bool, str]:
                env = await call("assess_exercise", {"sample_id": FULL, "mode": "observed_label"})
                d = env["data"]
                ok = env["status"] == "ok" and d["mode"] == "observed_label" and d["features"] == [] and d["observed_label"]["cTS"] == 45.0
                return ok, f"mode={d['mode']} features={len(d['features'])} cTS={d['observed_label']['cTS']}"

            await ck.check("B 工具", "assess_exercise mode=observed_label", t_assess_label)

            async def t_assess_second() -> tuple[bool, str]:
                # 11-24 交付后 tracking 掩码由 code==2 放宽为 code>=1（见 configs/pipeline.json
                # 的 feature_mask 实测说明），这一条已由 partial 11/17 变为 ok 17/17。
                env = await call("assess_exercise", {"sample_id": SECOND})
                vals = feature_values(env)
                ok = env["status"] == "ok" and len(vals) == 17 and abs(vals.get("torso_tilt_left_range", 0) - 25.653) < 1e-6
                return ok, f"status={env['status']} features={len(vals)} left_range={vals.get('torso_tilt_left_range')}"

            await ck.check("B 工具", "assess_exercise 样本#2 完整 17 特征", t_assess_second)

            async def t_explain() -> tuple[bool, str]:
                env = await call("explain_deviation", {"sample_id": FULL})
                items = env["data"]["evidence"]
                ok = env["status"] == "ok" and len(items) == 3 and all("reference" in i for i in items)
                return ok, f"evidence={len(items)} not_evidence_of={len(env['data'].get('not_evidence_of', []))}"

            await ck.check("B 工具", "explain_deviation 返回 3 条证据 + 参照分位", t_explain)

            async def t_explain_filter() -> tuple[bool, str]:
                env = await call("explain_deviation", {"sample_id": FULL, "feature_id": "torso_tilt_right_peak"})
                items = env["data"]["evidence"]
                # 参照重建（前 29 帧截断）后右侧峰参照中位由 24.969 变 24.858，差值 −4.066
                ok = len(items) == 1 and items[0]["feature_id"] == "torso_tilt_right_peak" and abs(items[0]["difference"] + 4.066) < 1e-6
                return ok, f"evidence={len(items)} diff={items[0]['difference'] if items else None}"

            await ck.check("B 工具", "explain_deviation feature_id 过滤", t_explain_filter)

            async def t_criteria() -> tuple[bool, str]:
                env = await call("query_criteria", {"exercise_id": "Es2"})
                d = env["data"]
                ok = env["status"] == "ok" and len(d["features"]) == 17 and d["expected_repetitions"] == 5 and len(d["unavailable"]) == 5
                return ok, f"features={len(d['features'])} reps={d['expected_repetitions']} unavailable={len(d['unavailable'])}"

            await ck.check("B 工具", "query_criteria Es2 口径完整", t_criteria)

            async def t_plan() -> tuple[bool, str]:
                env = await call("plan_session", {"sample_ids": [FULL, SECOND]})
                d = env["data"]
                ok = env["status"] == "ok" and len(d["records"]) == 2 and len(d["not_provided"]) == 4
                return ok, f"records={len(d['records'])} not_provided={len(d['not_provided'])}"

            await ck.check("B 工具", "plan_session 两条记录可比", t_plan)

            async def t_threshold_rule() -> tuple[bool, str]:
                # 规则细节只在 query_criteria（判定标准）里，评估响应只声明「生效」。
                env = await call("query_criteria", {"exercise_id": "Es2"})
                rule = env["data"].get("deviation_rule") or {}
                thr = rule.get("thresholds") or {}
                modes = rule.get("threshold_modes") or {}
                abs_thr = {k: v for k, v in thr.items() if modes.get(k, "absolute") == "absolute"}
                rel_thr = {k: v for k, v in thr.items() if modes.get(k) == "relative_percent"}
                ok = (
                    rule.get("applied") is True
                    and str(rule.get("source", "")).endswith("ontology/features.ttl")
                    and rule.get("criteria_version") == "1.2"
                    and len(thr) == 15
                    and all(abs(float(v) - 1.0) < 1e-9 for v in abs_thr.values())
                    and len(abs_thr) == 12
                    and rel_thr == {
                        "hand_distance_median": 18.0,
                        "shoulder_distance_median": 13.0,
                        "hip_distance_median": 14.5,
                    }
                    and (rule.get("undefined_features") or []) == []
                    and (rule.get("boolean_features") or [])
                    == ["repetition_count_left", "repetition_count_right"]
                )
                return ok, (
                    f"applied={rule.get('applied')} ver={rule.get('criteria_version')} "
                    f"abs={len(abs_thr)} rel={len(rel_thr)} boolean={len(rule.get('boolean_features') or [])} "
                    f"pending={len(rule.get('undefined_features') or [])}"
                )

            await ck.check("B 工具", "阈值来自本体 features.ttl（12 绝对 / 3 相对 / 2 布尔 / 0 待定）", t_threshold_rule)

            async def t_relative_threshold() -> tuple[bool, str]:
                # 相对幅度阈值：同一特征只用 |Δ|/|参照| 判定。
                # 手间距 18%：5% 的差要被挡下，30% 的差要留下；两者绝对单位相同，结果必须相反。
                import ontology_thresholds as ot

                tbl = ot.load()
                small = {"feature_id": "hand_distance_median", "observed": 105.0, "reference_value": 100.0,
                         "difference": 5.0, "direction": "above_reference"}
                big = {"feature_id": "hand_distance_median", "observed": 130.0, "reference_value": 100.0,
                       "difference": 30.0, "direction": "above_reference"}
                sel_s, sup_s = ot.select_reportable([small], table=tbl)
                sel_b, sup_b = ot.select_reportable([big], table=tbl)
                ann = ot.annotate([small], table=tbl)[0]
                ok = (
                    not sel_s and sup_s and sup_s[0].get("threshold_mode") == "relative_percent"
                    and sel_b and not sup_b
                    and ann.get("reportable") is False
                    and abs(float(ann.get("observed_relative_percent") or 0) - 5.0) < 1e-6
                )
                return ok, f"5%->sup={len(sup_s)} 30%->sel={len(sel_b)} rel={ann.get('observed_relative_percent')}"

            await ck.check("B 工具", "相对阈值按 |Δ|/参照 判定（5% 挡下 / 30% 留下）", t_relative_threshold)

            async def t_family_quota() -> tuple[bool, str]:
                # 按族配额选点：长度族在 criteria 顺序里排在角度族之后，没有配额时永远进不了前 3。
                # Es2-099f0f68b24e82697bc2 的手间距相对差 23.8%（> 18%），启用配额后必须出现在偏离项里。
                env = await call("assess_exercise", {"sample_id": "Es2-099f0f68b24e82697bc2"})
                d = env["data"]
                fids = [x["feature_id"] for x in (d.get("deviations") or [])]
                rule = d.get("deviation_rule") or {}
                fams = {("length" if f.startswith(("hand_distance", "shoulder_distance", "hip_distance")) else "angle")
                        for f in fids}
                ok = (
                    len(fids) == 3
                    and "hand_distance_median" in fids
                    and fams == {"angle", "length"}
                    and str(rule.get("selection") or "").startswith("family_quota")
                    and sum(1 for f in fids if f.startswith(("hand_distance", "shoulder_distance", "hip_distance"))) == 1
                )
                return ok, f"devs={fids} selection={rule.get('selection')}"

            await ck.check("B 工具", "按族配额选点（角度 2 + 长度 1，长度族不再被顺序挤掉）", t_family_quota)

            async def t_explain_length_family() -> tuple[bool, str]:
                # 长度族进入偏离项之后，explain_deviation 必须能给它的证据（此前一律回「证据里没有该特征」）。
                env = await call("explain_deviation",
                                 {"sample_id": "Es2-099f0f68b24e82697bc2", "feature_id": "hand_distance_median"})
                d = env["data"]
                ev = d.get("evidence") or []
                ok = bool(ev) and any(x.get("feature_id") == "hand_distance_median" for x in ev)
                return ok, f"evidence={len(ev)}"

            await ck.check("B 工具", "长度族偏离可被 explain_deviation 解释（不再一律「证据里没有」）",
                           t_explain_length_family)

            async def t_candidates_view() -> tuple[bool, str]:
                # 只读候选视图：默认响应不许出现 candidates（否则模型会复述阈值与被抑制项，
                # 2026-12-05 eval 254/255 已复现过齐刷刷掉分）；显式开启时要把候选摊开，
                # 且默认 3 项必须全部落在 selected 里。
                plain = await call("assess_exercise", {"sample_id": "Es2-099f0f68b24e82697bc2"})
                pd = plain["data"]
                if "candidates" in pd:
                    return False, "默认响应里出现了 candidates（会诱发复述阈值）"
                if (pd.get("deviation_rule") or {}).get("candidates_included") is not False:
                    return False, "默认响应 candidates_included 不是 False"
                env = await call("assess_exercise",
                                 {"sample_id": "Es2-099f0f68b24e82697bc2", "include_candidates": True})
                d = env["data"]
                cands = d.get("candidates") or []
                devs = [x["feature_id"] for x in (d.get("deviations") or [])]
                selected = [c["feature_id"] for c in cands if c.get("selected")]
                reasons = {c.get("suppressed_reason") for c in cands if not c.get("selected")}
                ok = (
                    len(cands) == 15
                    and set(devs) <= set(selected)
                    and len(devs) == 3
                    and (d.get("deviation_rule") or {}).get("candidates_included") is True
                    and "below_min_reportable_difference" in reasons
                    and all(c.get("evidence_id") for c in cands)
                    and all(c.get("threshold", {}).get("status") for c in cands)
                )
                return ok, f"candidates={len(cands)} selected={len(selected)} devs={devs} reasons={sorted(x for x in reasons if x)}"

            await ck.check("B 工具", "只读候选视图（默认不给 / 开启后 15 项带阈值与排除原因）",
                           t_candidates_view)

            async def t_threshold_filtering() -> tuple[bool, str]:
                # c-0001 的原始场景：左侧峰值 +0.027°、左侧活动范围 +0.239° 差值太小，
                # 1.0° 阈值下不该再出现在 deviations 里；同时评估响应不吐被抑制项明细。
                # rule 里允许出现 selection（族配额口径），但阈值数值与被抑制项明细仍不许出现。
                env = await call("assess_exercise", {"sample_id": FULL})
                d = env["data"]
                fids = [x["feature_id"] for x in (d.get("deviations") or [])]
                rule = d.get("deviation_rule") or {}
                ok = (
                    "torso_tilt_left_peak" not in fids
                    and "torso_tilt_left_range" not in fids
                    and set(rule) == {"applied", "criteria_version", "source", "selection", "candidates_included"}
                    and "suppressed_below_threshold" not in d
                    and len(fids) == 3
                )
                return ok, f"dev={fids} rule_keys={sorted(rule)}"

            await ck.check("B 工具", "0.027° 不再当偏离点 / 规则只声明不展开", t_threshold_filtering)

            # ---------------- C 五类失败路径 ----------------
            async def t_not_found() -> tuple[bool, str]:
                env = await call("assess_exercise", {"sample_id": "Es2-ffffffffffffffffffff"})
                e = env["error"] or {}
                ok = env["status"] == "error" and e.get("code") == "SAMPLE_NOT_FOUND" and e.get("retryable") is False
                return ok, f"code={e.get('code')} retryable={e.get('retryable')}"

            await ck.check("C 失败", "未知 ID → SAMPLE_NOT_FOUND", t_not_found)

            async def t_traversal() -> tuple[bool, str]:
                env = await call("assess_exercise", {"sample_id": "../../Kimore"})
                e = env["error"] or {}
                return e.get("code") == "INVALID_ARGUMENT", f"code={e.get('code')}"

            await ck.check("C 失败", "路径穿越 → INVALID_ARGUMENT", t_traversal)

            async def t_model() -> tuple[bool, str]:
                env = await call("assess_exercise", {"sample_id": FULL, "mode": "baseline_prediction"})
                e = env["error"] or {}
                ok = e.get("code") == "MODEL_UNAVAILABLE" and e.get("retryable") is False
                return ok, f"code={e.get('code')} retryable={e.get('retryable')}"

            await ck.check("C 失败", "预测模式 → MODEL_UNAVAILABLE", t_model)

            async def t_unsupported() -> tuple[bool, str]:
                env = await call("query_criteria", {"exercise_id": "Es9"})
                e = env["error"] or {}
                return e.get("code") == "UNSUPPORTED_EXERCISE", f"code={e.get('code')}"

            await ck.check("C 失败", "未接入动作 → UNSUPPORTED_EXERCISE", t_unsupported)

            async def t_dup() -> tuple[bool, str]:
                env = await call("plan_session", {"sample_ids": [FULL, FULL]})
                e = env["error"] or {}
                return e.get("code") == "INVALID_ARGUMENT", f"code={e.get('code')}"

            await ck.check("C 失败", "重复 ID → INVALID_ARGUMENT", t_dup)

            async def t_unknown_feature() -> tuple[bool, str]:
                # 原先用"样例 2 没有参照"触发 partial；样例 2 现在有完整参照，
                # 改测同一条业务错误路径：未知 feature_id 必须走 error.code 而不是协议异常。
                env = await call("explain_deviation", {"sample_id": SECOND, "feature_id": "no_such_feature"})
                e = env.get("error") or {}
                ok = env["status"] == "error" and e.get("code") == "FEATURE_UNAVAILABLE" and e.get("retryable") is False
                return ok, f"status={env['status']} code={e.get('code')}"

            await ck.check("C 失败", "未知 feature_id → FEATURE_UNAVAILABLE（不抛异常）", t_unknown_feature)

            # ---------------- D 能力目录（P0-1） ----------------
            async def t_search_video() -> tuple[bool, str]:
                env = await call("search_capabilities", {"query": "视频质量"})
                ids = [r["id"] for r in (env.get("data") or {}).get("results", [])]
                ok = env["status"] == "ok" and "tool.check_video_capture" in ids
                return ok, f"top={ids[:3]}"

            await ck.check("D 能力目录", "检索「视频质量」命中 check_video_capture", t_search_video)

            async def t_search_skill() -> tuple[bool, str]:
                env = await call("search_capabilities", {"query": "随访", "kind": "skill"})
                ids = [r["id"] for r in (env.get("data") or {}).get("results", [])]
                bad_kind = [r["kind"] for r in (env.get("data") or {}).get("results", []) if r["kind"] != "skill"]
                ok = bool(ids) and not bad_kind and all(i.startswith("skill.") for i in ids)
                return ok, f"ids={ids[:3]} kinds={set(bad_kind) or 'skill only'}"

            await ck.check("D 能力目录", "kind=skill 过滤生效且命中 S4_followup", t_search_skill)

            async def t_search_feature() -> tuple[bool, str]:
                env = await call("search_capabilities", {"query": "躯干", "kind": "feature", "limit": 10})
                rows = (env.get("data") or {}).get("results", [])
                ok = len(rows) >= 4 and all(str(r["id"]).startswith("feature.") for r in rows)
                return ok, f"n={len(rows)} 例={[r['name'] for r in rows[:3]]}"

            await ck.check("D 能力目录", "17 个特征可按中文标签检索", t_search_feature)

            async def t_inspect_tool() -> tuple[bool, str]:
                env = await call("inspect_capability", {"capability_id": "tool.assess_exercise"})
                cap = (env.get("data") or {}).get("capability") or {}
                rel = (env.get("data") or {}).get("related") or []
                exposes = [r for r in rel if r["relation"] == "exposes"]
                ok = (
                    env["status"] == "ok"
                    and cap.get("kind") == "tool"
                    and any(i["name"] == "sample_id" for i in cap.get("inputs") or [])
                    and len(exposes) == 17
                )
                return ok, f"inputs={len(cap.get('inputs') or [])} exposes={len(exposes)} related={len(rel)}"

            await ck.check("D 能力目录", "inspect 工具卡片含入参与 17 条 exposes 边", t_inspect_tool)

            async def t_inspect_bare() -> tuple[bool, str]:
                env = await call("inspect_capability", {"capability_id": "assess_exercise"})
                cap = (env.get("data") or {}).get("capability") or {}
                ok = env["status"] == "ok" and cap.get("id") == "tool.assess_exercise"
                return ok, f"id={cap.get('id')}"

            await ck.check("D 能力目录", "允许用裸工具名 inspect", t_inspect_bare)

            async def t_inspect_skill() -> tuple[bool, str]:
                env = await call("inspect_capability", {"capability_id": "skill.S2_assess_explain"})
                cap = (env.get("data") or {}).get("capability") or {}
                rel = (env.get("data") or {}).get("related") or []
                uses = [r["id"] for r in rel if r["relation"] == "uses_tool"]
                ok = cap.get("id") == "skill.S2_assess_explain" and "tool.assess_exercise" in uses
                return ok, f"uses_tool={len(uses)}"

            await ck.check("D 能力目录", "inspect 技能卡片含 uses_tool 边", t_inspect_skill)

            async def t_inspect_missing() -> tuple[bool, str]:
                env = await call("inspect_capability", {"capability_id": "tool.not_a_thing"})
                e = env.get("error") or {}
                return e.get("code") == "CAPABILITY_NOT_FOUND", f"code={e.get('code')}"

            await ck.check("D 能力目录", "未知能力 → CAPABILITY_NOT_FOUND", t_inspect_missing)

            async def t_search_empty() -> tuple[bool, str]:
                env = await call("search_capabilities", {"query": "   "})
                e = env.get("error") or {}
                return e.get("code") == "INVALID_ARGUMENT", f"code={e.get('code')}"

            await ck.check("D 能力目录", "空 query → INVALID_ARGUMENT", t_search_empty)

            async def t_catalog_counts() -> tuple[bool, str]:
                env = await call("search_capabilities", {"query": "评估"})
                counts = (env.get("data") or {}).get("catalog_counts") or {}
                expect = {"tool": 14, "skill": 6, "feature": 17, "class": 12}
                ok = all(counts.get(k) == v for k, v in expect.items())
                return ok, f"counts={counts}"

            await ck.check("D 能力目录", "目录规模 = 14 工具 / 6 技能 / 17 特征 / 12 类", t_catalog_counts)

            async def t_class_boundary() -> tuple[bool, str]:
                """本体类必须带「不承载 / 误用后果」两条注解，否则质量卡的风险披露会退回 1 分。"""
                ids = [
                    "class.Exercise", "class.Feature", "class.Assessment", "class.ReferenceDistribution",
                    "class.Deviation", "class.Evidence", "class.Plan", "class.Skill",
                    "class.SignConvention", "class.Dataset", "class.LabelScheme", "class.Tool",
                ]
                missing = []
                for cid in ids:
                    env = await call("inspect_capability", {"capability_id": cid})
                    prov = (((env.get("data") or {}).get("capability") or {}).get("provenance")) or {}
                    if not prov.get("does_not_carry") or not prov.get("misuse_consequence"):
                        missing.append(cid)
                return not missing, f"12 类齐全={not missing} 缺={missing}"

            await ck.check("D 能力目录", "12 个本体类都带不承载/误用后果注解", t_class_boundary)

            async def t_multimodal_boundary() -> tuple[bool, str]:
                """多模态工具（analyze_image / analyze_video / analyze_audio）只做描述、不产读数，
                边界必须写在目录里，否则模型会拿定性形容当测量结论。"""
                ids = ["tool.analyze_image", "tool.analyze_video", "tool.analyze_audio"]
                missing = []
                for cid in ids:
                    env = await call("inspect_capability", {"capability_id": cid})
                    cap = ((env.get("data") or {}).get("capability")) or {}
                    prov = cap.get("provenance") or {}
                    if not prov.get("does_not_carry") or not prov.get("misuse_consequence"):
                        missing.append(cid)
                    elif "class.Evidence" not in (cap.get("provides") or []):
                        missing.append(cid + "(未锚定 Evidence)")
                return not missing, f"3 个多模态工具齐全={not missing} 缺={missing}"

            await ck.check("D 能力目录", "多模态工具带不承载/误用后果注解并锚定 Evidence", t_multimodal_boundary)

            # ------------------------------------------------------------------
            # E 随访账本：能存、能取、能拒（去标识是硬校验，不是提示语）
            # ------------------------------------------------------------------
            subject = "sc-probe"
            today = time.strftime("%Y-%m-%d")
            yesterday = time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))

            async def t_ledger_roundtrip() -> tuple[bool, str]:
                first = await call("record_assessment", {"subject_id": subject, "sample_id": FULL, "recorded_on": yesterday})
                d1 = first.get("data") or {}
                second = await call("record_assessment", {"subject_id": subject, "sample_id": SECOND, "recorded_on": today})
                d2 = second.get("data") or {}
                hist = await call("subject_history", {"subject_id": subject, "weeks": 12})
                h = hist.get("data") or {}
                ok = (
                    first["status"] == "ok"
                    and second["status"] == "ok"
                    and d2.get("records_for_subject") == 2
                    and h.get("n_records") == 2
                    and len(h.get("changes") or []) > 0
                )
                return ok, f"records={h.get('n_records')} changes={len(h.get('changes') or [])}"

            await ck.check("E 随访账本", "记录两次后可取回时间线与跨次差值", t_ledger_roundtrip)

            async def t_ledger_idempotent() -> tuple[bool, str]:
                env = await call("record_assessment", {"subject_id": subject, "sample_id": FULL, "recorded_on": yesterday})
                d = env.get("data") or {}
                ok = d.get("created") is False and d.get("replaced") is True and d.get("records_for_subject") == 2
                return ok, f"created={d.get('created')} replaced={d.get('replaced')} n={d.get('records_for_subject')}"

            await ck.check("E 随访账本", "同一 sample_id 重复记录是覆盖而非新增", t_ledger_idempotent)

            async def t_ledger_deid() -> tuple[bool, str]:
                env = await call("record_assessment", {"subject_id": "zhangsan@example.com", "sample_id": FULL})
                e = env.get("error") or {}
                ok = e.get("code") == "INVALID_ARGUMENT" and "邮箱" in (e.get("message") or "")
                return ok, f"code={e.get('code')}"

            await ck.check("E 随访账本", "邮箱形态的 subject_id 被拒（去标识硬校验）", t_ledger_deid)

            async def t_ledger_unknown_sample() -> tuple[bool, str]:
                env = await call("record_assessment", {"subject_id": subject, "sample_id": "Es2-00000000000000000000"})
                e = env.get("error") or {}
                return e.get("code") == "SAMPLE_NOT_FOUND", f"code={e.get('code')}"

            await ck.check("E 随访账本", "未知 sample_id → SAMPLE_NOT_FOUND", t_ledger_unknown_sample)

            async def t_ledger_report_url() -> tuple[bool, str]:
                url = "media_share/reports/sc-probe_clinician.pdf"
                env = await call(
                    "record_assessment",
                    {"subject_id": subject, "sample_id": FULL, "recorded_on": yesterday, "report_url": url},
                )
                if env.get("status") != "ok":
                    return False, f"record status={env.get('status')}"
                hist = await call("subject_history", {"subject_id": subject, "weeks": 12})
                recs = (hist.get("data") or {}).get("records") or []
                got = [r.get("report_url") for r in recs if r.get("sample_id") == FULL]
                return (got == [url]), f"report_url={got}"

            await ck.check("E 随访账本", "报告链接随记录落库并可回读（下次复评能直接翻到上次报告）", t_ledger_report_url)

            async def t_plan_session_many() -> tuple[bool, str]:
                ids = [
                    "Es2-099f0f68b24e82697bc2",
                    "Es2-467acf3acb6a8191d6ef",
                    "Es2-446ffdeee3d1f3c5e738",
                    "Es2-c149ce6b79d5bea4d267",
                    "Es2-cf07c9a6cc350b8b0f1d",
                    SECOND,
                ]
                env = await call("plan_session", {"sample_ids": ids})
                d = env.get("data") or {}
                many = len(d.get("requested_sample_ids") or []) == 6
                e = await call("plan_session", {"sample_ids": ids[:6] + [ids[0]]})
                return (
                    env.get("status") in ("ok", "partial") and many and e.get("status") == "error"
                    and (e.get("error") or {}).get("code") == "INVALID_ARGUMENT"
                ), f"n=6 status={env.get('status')} requested={len(d.get('requested_sample_ids') or [])}"

            await ck.check("E 随访账本", "plan_session 支持 6 条（同一录制重复提交直接拒）", t_plan_session_many)

    passed = sum(1 for r in ck.rows if r["ok"])
    total = len(ck.rows)
    print(f"\n===== {passed}/{total} PASS =====")

    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "replay_selfcheck.md")
    lines = [
        "# 回放 MCP 自动验收报告",
        "",
        f"- 生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 端点：http://127.0.0.1:{port}/sse",
        f"- 结论：**{passed}/{total} 通过**",
        "",
        "| 分组 | 检查项 | 结果 | 说明 | 耗时(ms) |",
        "| :-- | :-- | :-- | :-- | --: |",
    ]
    for r in ck.rows:
        lines.append(f"| {r['section']} | {r['name']} | {'PASS' if r['ok'] else '**FAIL**'} | {r['detail']} | {r['ms']:.0f} |")
    lines += [
        "",
        "> 本报告由 `selfcheck.py` 针对**离线回放服务**生成，不等于线上联调结论；",
        "> 线上联调时把 `--port` 指向 B 的 8001，其余断言不变。",
    ]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"report: {path}")
    return 0 if passed == total else 1


def main() -> None:
    parser = argparse.ArgumentParser(description="回放 MCP 自动验收")
    parser.add_argument("--port", type=int, default=9100)
    parser.add_argument("--host", default="127.0.0.1", help="MCP 主机；测 B 的服务时填他的私网 IP")
    parser.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "reports"))
    args = parser.parse_args()
    sys.exit(asyncio.run(run(args.port, args.out, args.host)))


if __name__ == "__main__":
    main()
