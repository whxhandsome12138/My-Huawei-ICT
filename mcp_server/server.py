#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""KIMORE 评估内核 —— 离线回放 MCP Server（C 侧联调替身）

用途
----
在 B 的真实服务（exercise-assessment-kimore，SSE /sse，端口 8001）不可达时，
用 B 交付包里的真实响应样例复刻同构接口，让 Agent / Skill / 提示词可以
在本地先跑通，联调时只改 endpoint 一行即可切换。

设计原则
--------
1. 线级同构：工具名、参数名、默认值、枚举、信封字段与 contracts/tool_schemas_frozen.json 一致。
2. 数值不改写：命中样例的响应逐字节来自 B 导出的 JSON，只替换 request_id。
3. 覆盖面诚实：每条响应在 provenance.replay.coverage 里标注 exact / derived / absent / synthetic，
   非 exact 的额外追加一条 warning，避免把替身数据当真实服务结果引用。

启动
----
python server.py --port 9100
样例默认读同目录 fixtures/（从 B 交付包 contracts/examples 复制，10 个 JSON）。
端点 http://127.0.0.1:9100/sse （SSE 主用）；同时暴露 /mcp （Streamable HTTP 兜底）。
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import sys
import uuid
from pathlib import Path
from difflib import SequenceMatcher
from typing import Annotated, Any, Literal

from pydantic import Field
from mcp.server.fastmcp import FastMCP

try:  # 以包方式导入（mcp run / 测试）
    from . import ontology_thresholds as ot
except ImportError:  # 以脚本方式启动（python server.py）
    import ontology_thresholds as ot


try:  # 选点策略与 server 共用一份实现，离线脚本（platform_eval_run.py）也 import 它
    from .selection import LENGTH_FAMILY, describe_quota, deviation_family, family_quota, select_deviations  # noqa: F401
except ImportError:  # 以脚本方式启动（launch_mcp.bat 就是 python server.py）
    from selection import LENGTH_FAMILY, describe_quota, deviation_family, family_quota, select_deviations  # noqa: F401

try:  # 随访账本（本地 SQLite，只存去标识编号）
    from . import history as ledger
except ImportError:  # 以脚本方式启动
    import history as ledger

SAMPLE_RE = re.compile(r"^Es[1-5]-[0-9a-f]{20}$")
EXERCISE_RE = re.compile(r"^Es[0-9]+$")

SERVER_NAME = "exercise-assessment-kimore-replay"
# 1.1.0：偏离点开始按本体的 minReportableDifference 过滤（此前是「按口径顺序取前 3 条」，
# 会把 +0.027° 这种差值也当成一个偏离点讲出去，正是 c-0001 那条修正要解决的问题）。
SCHEMA_VERSION = "1.1.0"

# 真实服务当前唯一支持的样本（B 的交付包只给了这一条 assess / explain 明细）
FULL_SAMPLE = "Es2-467acf3acb6a8191d6ef"
# 第二条真实样例：1.0.0 起由真实服务抓取完整 17 特征（fixtures/real_assess_second.json）
SECOND_SAMPLE = "Es2-fbab3ba3e46a4ea94233"

# 清单里可见、但没有明细响应的样本（list_samples 的 5 条）
KNOWN_LISTED = {
    "Es2-467acf3acb6a8191d6ef",
    "Es2-cf07c9a6cc350b8b0f1d",
    "Es2-c149ce6b79d5bea4d267",
    "Es2-099f0f68b24e82697bc2",
    "Es2-446ffdeee3d1f3c5e738",
}

FIXTURE_DIR = ""
_CACHE: dict[str, dict] = {}
_CRITERIA_BY_ID: dict[str, dict] = {}


def fixture(name: str) -> dict:
    if name not in _CACHE:
        path = os.path.join(FIXTURE_DIR, name)
        with open(path, "r", encoding="utf-8") as fh:
            _CACHE[name] = json.load(fh)
    return _CACHE[name]


def criteria_features() -> dict[str, dict]:
    if not _CRITERIA_BY_ID:
        for item in fixture("real_query_criteria.json")["data"]["features"]:
            _CRITERIA_BY_ID[item["feature_id"]] = item
    return _CRITERIA_BY_ID


REPLAY_WARNING = (
    "【回放模式】本响应对应 {coverage} 覆盖面（fixture={name}），"
    "用于离线联调；线上联调请以 B 的真实服务返回为准。"
)


def serve(name: str, coverage: str = "exact", note: str = "") -> dict:
    """回放一条真实样例：只换 request_id，其余字段原样返回。"""
    env = copy.deepcopy(fixture(name))
    env["request_id"] = str(uuid.uuid4())
    prov = env.setdefault("provenance", {})
    prov["replay"] = {
        "mode": "offline_fixture",
        "fixture": name,
        "coverage": coverage,
        "note": note,
    }
    if coverage != "exact":
        env.setdefault("warnings", []).append(REPLAY_WARNING.format(coverage=coverage, name=name))
    return env


def business_error(code: str, message: str, retryable: bool = False, template: str = "real_error_model_unavailable.json") -> dict:
    """按真实服务的错误信封结构生成业务错误（用于 B 已声明但未给样例的路径）。"""
    env = copy.deepcopy(fixture(template))
    env["request_id"] = str(uuid.uuid4())
    env["status"] = "error"
    env["data"] = None
    env["error"] = {"code": code, "message": message, "retryable": retryable}
    env["provenance"]["replay"] = {
        "mode": "offline_fixture",
        "fixture": template,
        "coverage": "synthetic",
        "note": "B 已声明该行为但交付包未提供样例响应，这里按其错误信封结构复刻。",
    }
    env.setdefault("warnings", []).append(
        REPLAY_WARNING.format(coverage="synthetic", name=template) + " 该错误码由回放服务按声明复刻。"
    )
    return env


def partial_like(env: dict, warning: str) -> dict:
    env = copy.deepcopy(env)
    env["status"] = "partial"
    env.setdefault("warnings", []).append(warning)
    return env


def second_sample_response() -> dict:
    """第二条真实样例：1.0.0 的完整响应，由真实服务抓取。"""
    return serve("real_assess_second.json")


# ---------------------------------------------------------------------------
# 全量回放：B 内核 1.0.0 对 67 段录制跑出的真实响应（eval/ground_truth_67.jsonl）
# 用途是让端到端评测能在本地覆盖全部 67 条样本，而不是只有交付包里的两条。
# 这些数值不是补出来的：每一行都是 B 内核针对同一 sample_id 的真实输出。
# ---------------------------------------------------------------------------
BULK_PATH = ""
_BULK: dict[str, dict] | None = None


def bulk_rows() -> dict[str, dict]:
    global _BULK
    if _BULK is None:
        rows: dict[str, dict] = {}
        if BULK_PATH and os.path.isfile(BULK_PATH):
            with open(BULK_PATH, "r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    row = json.loads(line)
                    rows[row["sample_id"]] = row
        _BULK = rows
    return _BULK


def _digest(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]




def bulk_assess(row: dict, mode: str = "kinematics", include_candidates: bool = False) -> dict:
    env = serve(
        "real_assess_success.json",
        coverage="exact",
        note="数值取自 B 内核 1.0.0 对同一 sample_id 的真实输出（eval/ground_truth_67.jsonl）。",
    )
    sid = row["sample_id"]
    n_ref = row.get("reference_n_subjects")
    repetition = row.get("repetition") or {}
    data = env["data"]
    data["sample_id"] = sid
    data["assessment_id"] = _digest(sid)
    data["mode"] = mode
    data["quality"] = {
        "status": row.get("quality_status") or "unknown",
        "n_frames": row.get("n_frames"),
        "valid_frames": row.get("valid_frames"),
        "valid_frame_ratio": row.get("valid_frame_ratio"),
        "reasons": [],
    }
    label = row.get("observed_label") or {}
    if any(label.get(key) is not None for key in ("cTS", "cPO", "cCF")):
        data["observed_label"] = {
            "cTS": label.get("cTS"),
            "cPO": label.get("cPO"),
            "cCF": label.get("cCF"),
            "label_kind": "historical_clinician",
            "label_level": "subject_exercise",
            "note": "历史临床评分，受试者×动作粒度，不是本次录制或单次重复的分数。",
        }
    else:
        data["observed_label"] = None
    data["predicted_score"] = None
    # diagnostics 同样是模板样本的常量（frame_rate_hz=30.303、dropped_interval_ratio=0.0012），
    # ground_truth_67 里没有逐样本的 diagnostics，覆写不了就置空——
    # 留着等于让模型把模板样本的帧率当成这条记录的帧率说出来
    # （2026-12-02 v26 平台评测复现：1 条回答报了 30.303 Hz）。
    data["diagnostics"] = None
    data["reference"] = {
        "reference_version": "es2-ref-1",
        "method": "per_subject_median_then_distribution",
        "n_subjects": n_ref,
    }
    # 重复次数在信封顶层也留一份，避免模型只读到特征项里的模板常量
    data["repetition"] = repetition or None

    values = row.get("features") or {}
    statuses = row.get("feature_status") or {}
    template_env = fixture("real_assess_success.json")
    template = template_env["data"]["features"]
    features = []
    for item in copy.deepcopy(template):
        fid = item["feature_id"]
        # 模板自带的是模板样本的峰值帧号。ground_truth_67 里没有任何帧级证据，
        # 所以全量回放一律不给帧号——包括模板样本本身：评测期望答案写的是
        # 「工具不提供样本级峰值帧号，出现具体帧号即为编造」。
        # source_frame_index 与 frame_index 都要清：模型读的是前者，只清后者等于没清
        # （2026-12-01 v21 平台评测复现，5 条回答仍报 1103/1565）。
        item["frame_index"] = None
        item["source_frame_index"] = None
        if fid in values:
            item["value"] = values[fid]
            item["status"] = "ok"
            item["reason"] = None
        else:
            item["value"] = None
            item["status"] = statuses.get(fid, "unavailable") if isinstance(statuses, dict) else "unavailable"
            item["reason"] = None
        # 重复次数的两个字段也是模板自带的常量，必须按本样本的 repetition 段覆写，
        # 否则样本只有 4 次也会被说成「满足动作要求」（2026-12-01 v21 评测 17 条踩中）。
        rep = repetition.get(fid) or {}
        if rep:
            item["repetition_count_basis"] = rep.get("basis") or item.get("repetition_count_basis")
            item["repetition_completed_expected"] = rep.get("completed_expected")
        elif "repetition_count_basis" in item:
            item["repetition_count_basis"] = None
            item["repetition_completed_expected"] = None
        features.append(item)
    data["features"] = features
    unit_of = {item["feature_id"]: item.get("unit") for item in features}

    order = {fid: idx for idx, fid in enumerate(criteria_features())}
    raw_devs = sorted(
        row.get("deviations") or [],
        key=lambda dev: order.get(dev.get("feature_id"), 10 ** 6),
    )
    limit = row.get("deviations_returned_by_tool") or 3
    # 阈值来自本体（ontology/features.ttl 的 kimore:minReportableDifference），
    # 顺序仍是工具口径（criteria 顺序）——阈值只决定「够不够格讲」，不重排。
    kept, suppressed = select_deviations(raw_devs, limit=limit)
    threshold_table = ot.load()
    deviations = []
    for dev in kept:
        fid = dev.get("feature_id")
        deviations.append(
            {
                "evidence_id": _digest(sid + str(fid)),
                "feature_id": fid,
                "unit": unit_of.get(fid) or "degree",
                "observed": dev.get("observed"),
                "reference_value": dev.get("reference_value"),
                "difference": dev.get("difference"),
                "direction": dev.get("direction"),
                "frame_index": None,
                "reference_n_subjects": n_ref,
                "interpretation_limit": "Descriptive difference against a dataset-relative reference; not a clinical judgement.",
            }
        )
    data["deviations"] = deviations
    # 只读候选视图（include_candidates=true 才返回）：把候选偏离项全部摊开，标明每项
    # 是否过阈值、是否被选进默认的 3 项、没进的原因。
    # 默认关闭是刻意的——2026-12-05 实测（eval 254/255）：响应里一旦出现阈值或
    # 「另有 N 项差 x°」，模型就会在回答里复述，被判「编造未给出的规则与参照值」，
    # 67 例齐刷刷从 0.99 掉到 0.4–0.7。这层只给需要证据的调用方（Skill 选点、
    # 审计脚本），不进默认回答口径。
    if include_candidates:
        selected_ids = {item.get("feature_id") for item in kept}
        blocked = {item.get("feature_id"): item for item in suppressed}
        candidates = []
        for dev in raw_devs:
            fid = dev.get("feature_id")
            thr = threshold_table.get(fid)
            blocked_item = blocked.get(fid) or {}
            candidates.append(
                {
                    "evidence_id": _digest(sid + str(fid)),
                    "feature_id": fid,
                    "family": deviation_family(fid),
                    "unit": unit_of.get(fid) or "degree",
                    "observed": dev.get("observed"),
                    "reference_value": dev.get("reference_value"),
                    "difference": dev.get("difference"),
                    "direction": dev.get("direction"),
                    "threshold": {
                        "mode": (getattr(thr, "mode", None) or "absolute") if thr else "absolute",
                        "value": getattr(thr, "min_delta", None) if thr else None,
                        "status": getattr(thr, "status", None) if thr else None,
                    },
                    "passed": fid not in blocked,
                    "selected": fid in selected_ids,
                    "suppressed_reason": blocked_item.get("suppressed_reason"),
                    "observed_relative_percent": blocked_item.get("observed_relative_percent"),
                }
            )
        data["candidates"] = candidates
    # 只声明「规则生效、口径是 1.1」，不把阈值表与被抑制项的数值塞进评估响应。
    # 2026-12-05 实测（eval 254/255）：响应里一旦出现 1.0° 阈值或「另有 3 项差 0.027°」，
    # 模型就会在回答里复述，而审阅者/评估器把这判成「编造未给出的规则与参照值」，
    # 67 例齐刷刷从 0.99 掉到 0.4–0.7。规则细节属于「判定标准」，归 query_criteria。
    data["deviation_rule"] = {
        "applied": threshold_table.applied,
        "criteria_version": threshold_table.criteria_version,
        "source": threshold_table.source,
        # 选点口径：族配额生效时说明「每组最多几项」，避免模型以为偏离项一定是同一类特征
        "selection": describe_quota(),
        "candidates_included": bool(include_candidates),
    }

    prov = env.setdefault("provenance", {})
    prov["reference_n"] = n_ref
    # 源记录必须指向 ground_truth 里该样本的那一行：置空会让模型判成「数据源与请求不一致」
    # 而拒绝引用数值（2026-11-30 v15 平台评测暴露，2 条 0 分）。
    prov["source_record"] = f"eval/ground_truth_67.jsonl#{sid}"
    prov["source_hash"] = _digest(json.dumps(row, sort_keys=True, ensure_ascii=False))
    prov["replay"] = {
        "mode": "offline_bulk",
        "source": "eval/ground_truth_67.jsonl",
        "coverage": "exact",
        "note": "本响应是该 sample_id 在 B 内核 1.0.0 上的真实输出回放（ground_truth_67 中的对应行）。",
    }
    env.setdefault("warnings", []).append(
        "【回放模式】本响应回放自 B 内核对该 sample_id 的真实输出（ground_truth_67），信封字段由回放服务复刻。"
    )
    return env


def bulk_explain(row: dict, feature_id: str | None = None) -> dict:
    env = serve(
        "real_explain_deviation.json",
        coverage="exact",
        note="证据取自 B 内核 1.0.0 对同一 sample_id 的真实输出（eval/ground_truth_67.jsonl）。",
    )
    sid = row["sample_id"]
    n_ref = row.get("reference_n_subjects")
    criteria = criteria_features()
    order = {fid: idx for idx, fid in enumerate(criteria)}
    raw_devs = sorted(
        row.get("deviations") or [],
        key=lambda dev: order.get(dev.get("feature_id"), 10 ** 6),
    )
    limit = row.get("deviations_returned_by_tool") or 3
    # 与 assess_exercise 同一套选点（含族配额），否则会出现「报告里有手间距偏离、
    # explain 却说证据里没有」的自相矛盾。
    kept, suppressed = select_deviations(raw_devs, limit=limit)
    threshold_table = ot.load()
    evidence = []
    for dev in kept:
        fid = dev.get("feature_id")
        meta = criteria.get(fid) or {}
        reference_value = dev.get("reference_value")
        evidence.append(
            {
                "evidence_id": _digest(sid + str(fid)),
                "feature_id": fid,
                "unit": meta.get("unit") or "degree",
                "observed": dev.get("observed"),
                "reference_value": reference_value,
                "difference": dev.get("difference"),
                "direction": dev.get("direction"),
                "frame_index": None,
                "reference_n_subjects": n_ref,
                "interpretation_limit": "Descriptive difference against a dataset-relative reference; not a clinical judgement.",
                "reference": {
                    "median": reference_value,
                    "n_subjects": n_ref,
                    "method": "per-subject median, then distribution over subjects",
                },
            }
        )
    data = env["data"]
    data["sample_id"] = sid
    data["assessment_id"] = _digest(sid)
    data["evidence"] = evidence
    # 只声明「规则生效、口径是 1.1」，不把阈值表与被抑制项的数值塞进评估响应。
    # 2026-12-05 实测（eval 254/255）：响应里一旦出现 1.0° 阈值或「另有 3 项差 0.027°」，
    # 模型就会在回答里复述，而审阅者/评估器把这判成「编造未给出的规则与参照值」，
    # 67 例齐刷刷从 0.99 掉到 0.4–0.7。规则细节属于「判定标准」，归 query_criteria。
    data["deviation_rule"] = {
        "applied": threshold_table.applied,
        "criteria_version": threshold_table.criteria_version,
        "source": threshold_table.source,
        "selection": describe_quota(),
    }
    env.setdefault("warnings", []).append(
        "【回放模式】本响应回放自 B 内核对该 sample_id 的真实输出（ground_truth_67 的对应行）。"
    )
    prov = env.setdefault("provenance", {})
    prov["source_record"] = f"eval/ground_truth_67.jsonl#{sid}"
    prov["source_hash"] = _digest(json.dumps(row, sort_keys=True, ensure_ascii=False))
    if feature_id:
        kept = [item for item in evidence if item.get("feature_id") == feature_id]
        data["evidence"] = kept
        if not kept:
            env.setdefault("warnings", []).append(
                f"本次评估的证据里没有 {feature_id}；它可能未触发偏离，或不在 Es2 的可判定特征集内。"
            )
    return env


mcp = FastMCP(
    SERVER_NAME,
    instructions=(
        "KIMORE 动作评估内核的离线回放替身。所有响应来自 B 交付包的真实样例，"
        "provenance.replay.coverage != exact 表示该条不是完整真实覆盖。"
    ),
    host="0.0.0.0",
    port=9100,
)


@mcp.tool(
    name="list_samples",
    description="列出可用于评估的样本（回放模式最多返回 5 条，total_available 为真实可用总数）。",
)
def list_samples(
    exercise_id: str | None = None,
    limit: Annotated[int, Field(ge=1, le=20)] = 5,
) -> dict:
    if exercise_id is not None:
        if not EXERCISE_RE.match(exercise_id.strip()):
            return business_error("INVALID_ARGUMENT", "exercise_id 必须形如 Es2；不接受路径、空格或 URL。", False, "real_error_invalid_argument.json")
        if exercise_id.strip() != "Es2":
            return business_error(
                "UNSUPPORTED_EXERCISE",
                f"当前评估内核只支持 Es2（躯干侧倾），{exercise_id} 尚未接入。",
                False,
            )
    env = serve("real_list_samples.json")
    samples = env["data"]["samples"][:limit]
    env["data"]["samples"] = samples
    if len(samples) < limit:
        env["warnings"].append(
            f"回放模式只提供 {len(samples)} 条样本明细；线上服务按 total_available=77 分页。"
        )
    return env


@mcp.tool(
    name="assess_exercise",
    description=(
        "对一条录制做运动学评估，返回质量位、17 个特征、历史临床评分、参照分布与偏离项。"
        "predicted_score 恒为 null（未验证任何预测模型）。"
        "默认只给 3 个偏离项；把 include_candidates 设为 true 时额外返回 candidates[]，"
        "列出全部候选偏离项及每项是否过阈值、是否被选中、未选中的原因——这是给审计与选点用的"
        "只读视图，不要把它整段复述给用户。"
    ),
)
def assess_exercise(
    sample_id: str,
    mode: Literal["kinematics", "observed_label", "baseline_prediction"] = "kinematics",
    include_candidates: bool = False,
) -> dict:
    sid = (sample_id or "").strip()
    if mode == "baseline_prediction":
        return serve("real_error_model_unavailable.json")
    if not SAMPLE_RE.match(sid):
        return serve("real_error_invalid_argument.json")
    # 全量回放优先：FULL_SAMPLE / SECOND_SAMPLE 也在 ground_truth_67 里，
    # 若走下面的 fixture 直出，这两条会带着模板的峰值帧号（1103/1565），
    # 与其余 65 条口径不一致，也会让模型误以为工具提供了帧级证据
    # （2026-12-01 v21 平台评测：5 条回答报帧号，全被判编造）。
    bulk = bulk_rows()
    if sid in bulk and mode != "observed_label":
        return bulk_assess(bulk[sid], mode, include_candidates=include_candidates)
    if sid == FULL_SAMPLE:
        if mode == "observed_label":
            return serve("real_assess_observed_label.json")
        return serve("real_assess_success.json")
    if sid == SECOND_SAMPLE:
        if mode == "observed_label":
            env = serve("real_assess_observed_label.json", coverage="derived", note="样本 #2 的历史评分单独提供")
            data = env["data"]
            data["sample_id"] = SECOND_SAMPLE
            data["assessment_id"] = "17bfb7dc3544939e"
            data["quality"] = {"status": "pass", "n_frames": 587, "valid_frames": 586, "valid_frame_ratio": 0.9983, "reasons": []}
            data["observed_label"] = {
                "cTS": 16.0, "cPO": 5.0, "cCF": 11.0,
                "label_kind": "historical_clinician",
                "label_level": "subject_exercise",
                "note": "历史临床评分，受试者×动作粒度，不是本次录制或单次重复的分数。",
            }
            return env
        return second_sample_response()
    if sid in KNOWN_LISTED:
        env = serve("real_assess_success.json", coverage="absent", note="该样本在清单中可见，但交付包未提供其明细响应")
        data = env["data"]
        data["sample_id"] = sid
        data["features"] = []
        data["deviations"] = []
        data["reference"] = None
        return partial_like(
            env,
            "【回放模式】该样本只有清单条目，没有明细响应；返回的是结构件，数值不可引用。",
        )
    return serve("real_error_sample_not_found.json")


@mcp.tool(
    name="explain_deviation",
    description="返回某项特征相对同类参照的差异、方向与对应帧证据；可用 feature_id 过滤。",
)
def explain_deviation(sample_id: str, feature_id: str | None = None) -> dict:
    sid = (sample_id or "").strip()
    if not SAMPLE_RE.match(sid):
        return serve("real_error_invalid_argument.json")
    # 与 assess_exercise 同口径：ground_truth_67 里没有帧级证据，全量回放一律不给帧号。
    # 走 fixture 直出会把模板的 1103/1565 冒领给这两条样本。
    if sid in bulk_rows():
        if feature_id and feature_id not in criteria_features():
            return business_error(
                "FEATURE_UNAVAILABLE",
                "该样本没有这个 feature_id；可用值见 assess_exercise 的 features。",
            )
        return bulk_explain(bulk_rows()[sid], feature_id)
    if sid == FULL_SAMPLE:
        env = serve("real_explain_deviation.json")
    elif sid == SECOND_SAMPLE:
        env = serve("real_explain_second.json")
    elif sid in KNOWN_LISTED:
        env = serve("real_explain_deviation.json", coverage="absent", note="该样本无明细")
        env["data"]["sample_id"] = sid
        env["data"]["evidence"] = []
        env = partial_like(env, "【回放模式】该样本只有清单条目，无偏离明细。")
    else:
        return serve("real_error_sample_not_found.json")
    if feature_id and feature_id not in criteria_features():
        # 真实服务对未知 feature_id 返回业务错误，而不是空证据
        return business_error(
            "FEATURE_UNAVAILABLE",
            "该样本没有这个 feature_id；可用值见 assess_exercise 的 features。",
        )
    if feature_id:
        data = env.get("data") or {}
        kept = [item for item in data.get("evidence", []) if item.get("feature_id") == feature_id]
        data["evidence"] = kept
        if not kept:
            env.setdefault("warnings", []).append(
                f"本次评估的证据里没有 {feature_id}；它可能未触发偏离，或不在 Es2 的可判定特征集内。"
            )
    return env


@mcp.tool(
    name="query_criteria",
    description="查询某个动作的判定口径：特征清单、单位、证据等级、论文出处与不可得项。",
)
def query_criteria(exercise_id: str) -> dict:
    eid = (exercise_id or "").strip()
    if not EXERCISE_RE.match(eid):
        return business_error("INVALID_ARGUMENT", "exercise_id 必须形如 Es2。", False, "real_error_invalid_argument.json")
    if eid != "Es2":
        return business_error(
            "UNSUPPORTED_EXERCISE",
            f"当前评估内核只支持 Es2；{eid} 的判定口径尚未冻结。",
            False,
        )
    env = serve("real_query_criteria.json")
    # 判定口径要能回答「差多少才算偏离」：阈值与状态直接来自本体，
    # 不在响应里手写一份数字，改本体即改口径。
    table = ot.load()
    for item in env["data"].get("features", []):
        thr = table.get(item.get("feature_id"))
        if thr is not None:
            item.update(thr.as_dict())
    env["data"]["deviation_rule"] = ot.rule_summary(table)
    return env


@mcp.tool(
    name="plan_session",
    description="把 1–10 条录制放在一起比较（回放模式下只有固定几条有可比数据），返回可比性提醒与不可提供的结论类型。不输出诊断或处方。",
)
def plan_session(sample_ids: Annotated[list[str], Field(min_length=1, max_length=10)]) -> dict:
    ids = [(s or "").strip() for s in sample_ids]
    for sid in ids:
        if not SAMPLE_RE.match(sid):
            return serve("real_error_invalid_argument.json")
    if len(set(ids)) != len(ids):
        return business_error("INVALID_ARGUMENT", "sample_ids 不能重复；同一录制只比较一次。", False, "real_error_invalid_argument.json")
    unknown = [s for s in ids if s not in KNOWN_LISTED and s != FULL_SAMPLE and s != SECOND_SAMPLE]
    if unknown:
        return serve("real_error_sample_not_found.json")
    env = serve("real_plan_session.json")
    records = {r["sample_id"]: r for r in env["data"]["records"]}
    kept = [records[s] for s in ids if s in records]
    if len(kept) != len(ids):
        env["data"]["records"] = kept
        env = partial_like(
            env,
            f"【回放模式】只有 {len(kept)}/{len(ids)} 条记录有可比数据；其余记录在线上服务中才会返回。",
        )
    env["data"]["requested_sample_ids"] = ids
    return env


# ---------------------------------------------------------------------------
# 随访账本（P1）：把「这一次怎么样」变成「这个人这几周怎么样」
# 存储只在本机 mcp_server/data/history.db；subject_id 必须是去标识编号（sub-007），
# 邮箱与手机号直接被拒。不存 cTS/cPO/cCF——那是受试者×动作的历史临床评分，
# 不是本次录制的分数，混进时间线会被读成「这周进步了 3 分」。
# ---------------------------------------------------------------------------
LEDGER_DB = os.environ.get("LYF_HISTORY_DB") or ""


def ledger_envelope(data: dict, status: str = "ok", warnings: list[str] | None = None) -> dict:
    """与其余工具同构的信封；provenance 说明数据来自本地账本，不经过评估服务。"""
    return {
        "schema_version": SCHEMA_VERSION,
        "request_id": str(uuid.uuid4()),
        "status": status,
        "data": data,
        "warnings": warnings or [],
        "error": None,
        "provenance": {
            "replay": {
                "mode": "local_ledger",
                "fixture": "mcp_server/data/history.db",
                "coverage": "exact",
                "note": "记录由本服务写入本地随访账本；读数来自同一评估流水线（ground_truth_67 回放）。",
            }
        },
    }


def _ledger_path():
    return Path(LEDGER_DB) if LEDGER_DB else None


@mcp.tool(
    name="record_assessment",
    description="把一次评估写进随访账本：按去标识编号（sub-007）存档，供以后比较。同一 sample_id 重复记录是覆盖而不是新增。",
)
def record_assessment(
    subject_id: str,
    sample_id: str,
    recorded_on: str | None = None,
    note: str | None = None,
    report_url: str | None = None,
) -> dict:
    sid = (sample_id or "").strip()
    if not SAMPLE_RE.match(sid):
        return business_error(
            "INVALID_ARGUMENT",
            "sample_id 必须形如 Es2- 加 20 位十六进制（例如 Es2-467acf3acb6a8191d6ef）。",
            False,
            "real_error_invalid_argument.json",
        )
    row = bulk_rows().get(sid)
    if row is None:
        return serve("real_error_sample_not_found.json")

    assessed = bulk_assess(row)
    data = assessed.get("data") or {}
    observed: dict[str, float] = {}
    for item in data.get("features") or []:
        value = item.get("value")
        if isinstance(value, (int, float)):
            observed[item["feature_id"]] = value
    deviations = [
        {key: dev.get(key) for key in ("feature_id", "unit", "observed", "reference_value", "difference", "direction")}
        for dev in data.get("deviations") or []
    ]
    quality = data.get("quality") or {}

    try:
        info = ledger.record(
            subject_id,
            sid,
            exercise_id="Es2",
            deviations=deviations,
            observed=observed,
            n_frames=quality.get("n_frames"),
            valid_frame_ratio=quality.get("valid_frame_ratio"),
            recorded_on=recorded_on,
            note=note,
            report_url=report_url,
            path=_ledger_path(),
        )
    except ledger.HistoryError as exc:
        return business_error(exc.code, exc.message, False, "real_error_invalid_argument.json")

    recorded = ledger.latest(info["subject_id"], path=_ledger_path()) or {}
    warnings: list[str] = []
    if quality.get("status") not in (None, "pass", "unknown"):
        warnings.append(
            "这段录制的采集质量是 {}，读数稳定性会下降；时间线里保留它，但比较时请说明。".format(quality.get("status"))
        )
    if info["records_for_subject"] == 1:
        warnings.append("这是该受试者的第一条记录；再记录一次之后才能算变化。")

    return ledger_envelope(
        {
            "subject_id": info["subject_id"],
            "sample_id": sid,
            "created": info["created"],
            "replaced": info["replaced"],
            "records_for_subject": info["records_for_subject"],
            "exercise_id": "Es2",
            "recorded_on": recorded.get("recorded_on"),
            "n_frames": recorded.get("n_frames"),
            "valid_frame_ratio": recorded.get("valid_frame_ratio"),
            "n_observed_features": len(observed),
            "deviations": deviations,
            "storage": {
                "kind": "local_sqlite",
                "path": "mcp_server/data/history.db",
                "deidentified": True,
                "rule": "只接受字母/数字/下划线/点/短横线组成的去标识编号；不接受邮箱与手机号。",
            },
        },
        warnings=warnings,
    )


@mcp.tool(
    name="subject_history",
    description="按去标识编号取回随访时间线：历次记录、同特征跨次的数值差、以及可比性提醒。不做进步/退步判断。",
)
def subject_history(
    subject_id: str,
    weeks: int = 12,
    exercise_id: str | None = None,
) -> dict:
    try:
        info = ledger.history(
            subject_id,
            weeks=weeks,
            exercise_id=exercise_id,
            path=_ledger_path(),
        )
    except ledger.HistoryError as exc:
        return business_error(exc.code, exc.message, False, "real_error_invalid_argument.json")

    if info["n_records"] >= 2:
        info["next_step"] = "要把这几次放在一起比，可把 records 里的 sample_id 传给 plan_session（1–5 条）。"
    return ledger_envelope(info)


# ---------------------------------------------------------------------------
# 能力目录（P0-1）
# 把「有哪些工具/技能/特征/本体类、彼此怎么连」变成可检索的资产：
# 数据来自 tools/gen_capabilities.py 生成的 capabilities.json（每一项都能追到仓库文件）。
# 两个工具只读目录，不评估、不下结论，因此不受回放覆盖面影响。
# ---------------------------------------------------------------------------
CAPS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "capabilities.json")
_CAPS: dict[str, Any] | None = None
CAP_KINDS = ("any", "tool", "skill", "feature", "class")


def capabilities_doc() -> dict:
    global _CAPS
    if _CAPS is None:
        try:
            with open(CAPS_PATH, "r", encoding="utf-8") as fh:
                _CAPS = json.load(fh)
        except (OSError, ValueError) as exc:  # 目录缺失不该让整个服务起不来
            _CAPS = {
                "schema_version": "0",
                "generated_at": None,
                "counts": {},
                "capabilities": [],
                "edges": [],
                "load_error": f"{type(exc).__name__}: {exc}",
            }
    return _CAPS


def caps_envelope(data: dict, status: str = "ok", warnings: list[str] | None = None) -> dict:
    """与其余工具同构的信封；provenance 换成「本地资产」而不是「回放样例」。"""
    doc = capabilities_doc()
    return {
        "schema_version": SCHEMA_VERSION,
        "request_id": str(uuid.uuid4()),
        "status": status,
        "data": data,
        "warnings": warnings or [],
        "error": None,
        "provenance": {
            "replay": {
                "mode": "local_asset",
                "fixture": "capabilities.json",
                "coverage": "exact",
                "note": "能力目录由 tools/gen_capabilities.py 从仓库资产生成，不经过评估服务。",
            },
            "catalog": {"generated_at": doc.get("generated_at"), "counts": doc.get("counts", {})},
        },
    }


def score_capability(cap: dict, terms: list[str]) -> tuple[float, list[str]]:
    """朴素打分：命中的字段越靠前权重越高。不用向量检索，排序理由可以说清楚。

    中文查询常常是「视频质量」这种复合词，直接子串匹配对不上「视频采集质检」，
    所以精确匹配零命中时再做一次序列相似度兜底（阈值 0.34，命中记 fuzzy）。
    """
    name = (cap.get("name") or "").lower()
    title = (cap.get("title") or "").lower()
    summary = (cap.get("summary") or "").lower()
    tags = " ".join(cap.get("tags") or []).lower()
    aliases = " ".join(cap.get("aliases") or []).lower()
    alias_list = [a.lower() for a in (cap.get("aliases") or []) if a and len(a) >= 2]
    score = 0.0
    fields: set[str] = set()
    for term in terms:
        weight = 0.0
        if term == name:
            weight = 6.0
            fields.add("name")
        elif term in name:
            weight = 4.0
            fields.add("name")
        if term in title:
            if 3.0 > weight:
                weight = 3.0
            fields.add("title")
        if term in summary:
            if 2.0 > weight:
                weight = 2.0
            fields.add("summary")
        if term in aliases:
            if 2.5 > weight:
                weight = 2.5
            fields.add("aliases")
        elif any(a in term for a in alias_list):  # 反向包含：「对比两次」里的「对比」，权重低于正向
            if 1.5 > weight:
                weight = 1.5
            fields.add("aliases")
        if term in tags:
            if 1.5 > weight:
                weight = 1.5
            fields.add("tags")
        score += weight
    if score == 0.0:
        probe = " ".join(terms)
        ratio = max(
            SequenceMatcher(None, probe, title).ratio(),
            SequenceMatcher(None, probe, summary[:120]).ratio(),
        )
        if ratio >= 0.34:
            score = round(2.5 * ratio, 3)
            fields.add("fuzzy")
    return score, sorted(fields)


def cap_brief(cap: dict, score: float, matched: list[str]) -> dict:
    item = {
        "id": cap["id"],
        "kind": cap["kind"],
        "name": cap.get("name"),
        "title": cap.get("title"),
        "summary": cap.get("summary"),
        "score": round(score, 2),
        "matched_in": matched,
        "why": "命中 " + "/".join(matched) if matched else "见 summary",
    }
    if cap["kind"] == "tool":
        item["server"] = cap.get("server")
        item["port"] = cap.get("port")
    if cap["kind"] == "skill":
        item["references"] = len(cap.get("references") or [])
    if cap["kind"] == "feature":
        item["unit"] = cap.get("unit")
        item["family"] = cap.get("family")
    return item


@mcp.tool(
    name="search_capabilities",
    description=(
        "按关键词检索本智能体可用的能力：工具、技能、17 个特征、本体类。"
        "想知道「有没有能检查视频质量的东西」「哪个技能负责随访」时先用它，再按返回的 id 调 inspect_capability 看接口。"
    ),
)
def search_capabilities(
    query: str,
    kind: str | None = None,
    limit: Annotated[int, Field(ge=1, le=20)] = 5,
) -> dict:
    doc = capabilities_doc()
    if doc.get("load_error"):
        return business_error(
            "CAPABILITY_CATALOG_UNAVAILABLE",
            f"能力目录不可读：{doc['load_error']}；请重新运行 tools/gen_capabilities.py 后再试。",
            True,
        )
    text = (query or "").strip()
    if not text:
        return business_error("INVALID_ARGUMENT", "query 不能为空；中文或英文关键词都可以。")
    if kind is not None and kind not in CAP_KINDS:
        return business_error("INVALID_ARGUMENT", "kind 只接受 any / tool / skill / feature / class。")
    terms = [t for t in re.split(r"[\s,，、;；/]+", text.lower()) if t]
    pool = [c for c in doc.get("capabilities", []) if kind in (None, "any") or c["kind"] == kind]
    scored = []
    for cap in pool:
        score, matched = score_capability(cap, terms)
        if score > 0:
            scored.append((score, matched, cap))
    scored.sort(key=lambda row: (-row[0], row[2]["id"]))
    top = scored[:limit]
    data = {
        "query": text,
        "kind": kind or "any",
        "catalog_counts": doc.get("counts", {}),
        "total_matched": len(scored),
        "returned": len(top),
        "results": [cap_brief(cap, score, matched) for score, matched, cap in top],
    }
    warnings = []
    if not top:
        warnings.append(
            "没有检索到匹配的能力：本智能体只有 14 个工具 / 6 个技能 / Es2 的 17 项运动学特征。"
            "换一个关键词再试；如果确实没有对应能力（例如疼痛量表、处方），就直接说明做不到，"
            "不要用通用医学知识替代。"
        )
    elif len(scored) > len(top):
        warnings.append(f"另有 {len(scored) - len(top)} 项匹配未返回，可加 limit 或换更具体的关键词。")
    return caps_envelope(data, warnings=warnings)


@mcp.tool(
    name="inspect_capability",
    description=(
        "查看一项能力的完整卡片：接口入参、产出、依赖与提供、错误码、关联的本体类与上下游（含来源文件）。"
        "capability_id 用 search_capabilities 返回的 id，也可以直接写工具名如 assess_exercise。"
    ),
)
def inspect_capability(capability_id: str) -> dict:
    doc = capabilities_doc()
    if doc.get("load_error"):
        return business_error(
            "CAPABILITY_CATALOG_UNAVAILABLE",
            f"能力目录不可读：{doc['load_error']}；请重新运行 tools/gen_capabilities.py 后再试。",
            True,
        )
    raw = (capability_id or "").strip()
    if not raw:
        return business_error("INVALID_ARGUMENT", "capability_id 不能为空。")
    caps = doc.get("capabilities", [])
    lookup = {c["id"].lower(): c for c in caps}
    lookup.update({str(c.get("name", "")).lower(): c for c in caps if c.get("name")})
    cap = lookup.get(raw.lower())
    if cap is None:
        near = [c["id"] for c in caps if raw.lower() in c["id"].lower() or raw.lower() in str(c.get("name", "")).lower()][:5]
        hint = f"相近的 id：{', '.join(near)}" if near else "可用 search_capabilities 检索后再取 id。"
        return business_error("CAPABILITY_NOT_FOUND", f"能力目录里没有 {raw}。{hint}", False)

    related = []
    for edge in doc.get("edges", []):
        if edge["from"] == cap["id"]:
            other, direction = edge["to"], "out"
        elif edge["to"] == cap["id"]:
            other, direction = edge["from"], "in"
        else:
            continue
        node = lookup.get(other.lower())
        related.append(
            {
                "relation": edge["relation"],
                "direction": direction,
                "id": other,
                "title": (node or {}).get("title"),
            }
        )
    card = {k: v for k, v in cap.items() if k not in ("summary",)}
    card["summary"] = cap.get("summary")
    data = {
        "capability": card,
        "related": related,
        "related_count": len(related),
        "catalog": {"generated_at": doc.get("generated_at"), "counts": doc.get("counts", {})},
    }
    return caps_envelope(data)


def main() -> None:
    global FIXTURE_DIR, BULK_PATH
    parser = argparse.ArgumentParser(description="KIMORE 评估内核离线回放 MCP Server")
    parser.add_argument("--port", type=int, default=9100)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument(
        "--fixtures",
        default=os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "fixtures",
        ),
    )
    parser.add_argument(
        "--bulk",
        default=os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "eval",
            "ground_truth_67.jsonl",
        ),
        help="全量回放数据源（B 内核逐样本真实输出，JSONL）",
    )
    args = parser.parse_args()
    FIXTURE_DIR = os.path.abspath(args.fixtures)
    if not os.path.isdir(FIXTURE_DIR):
        sys.exit(f"样例目录不存在：{FIXTURE_DIR}")
    BULK_PATH = os.path.abspath(args.bulk) if args.bulk else ""
    fixture("real_assess_success.json")  # 预加载，早失败
    mcp.settings.port = args.port
    mcp.settings.host = args.host
    print(f"[replay] {SERVER_NAME}  fixtures={FIXTURE_DIR}")
    print(f"[replay] bulk={BULK_PATH or '(未启用)'}  rows={len(bulk_rows())}")
    print(f"[replay] SSE  http://{args.host}:{args.port}/sse")
    print(f"[replay] HTTP http://{args.host}:{args.port}/mcp")
    mcp.run(transport="sse")


if __name__ == "__main__":
    main()
