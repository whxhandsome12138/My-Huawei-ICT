#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""生成能力目录（capability manifest）与关系图。

输入（全部是仓库里的真实资产，不手写猜测）
----------------------------------------
* mcp_server/fixtures/real_query_criteria.json   -> 17 个特征的定义（单位、种类、证据、关节、论文出处）
* ontology/features.ttl                          -> 特征的中文标签、聚合方式、最小报告差、所属族
* ontology/ontology.ttl                          -> 本体类清单（12 类）
* skills/*/SKILL.md + skills/*/references/*.md    -> 6 个技能的能力边界与随附参考文件
* 本文件 TOOLS 常量表                             -> 14 个工具的接口事实（名字、服务、端口、入参、错误码）

输出
----
* mcp_server/capabilities.json   -> MCP 的 search_capabilities / inspect_capability 直接读它
* docs/capability-graph.md       -> Mermaid 关系图（工具 -> 技能 -> 特征 -> 本体类）

原则：只写能从资产里核对到的东西。质量卡（quality）先只填可核对的四项，
六维完整质量卡由 tools/asset_quality_card.py 单独生成（P0-2）。
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MCP = os.path.join(ROOT, "mcp_server")
ONT = os.path.join(ROOT, "ontology")
SKILLS = os.path.join(ROOT, "skills")
DOCS = os.path.join(ROOT, "docs")

SCHEMA_VERSION = "1.0"

# ---------------------------------------------------------------------------
# 工具接口事实（与 server.py / capture_mcp/server.py / Nexent 工具表一致）
# 端口：9700 回放评估内核、9702 采集质检、其余为平台内置 local 工具
# ---------------------------------------------------------------------------
TOOLS = [
    {
        "id": "tool.list_samples",
        "name": "list_samples",
        "title": "样本目录",
        "server": "kimore_eval",
        "endpoint": "http://127.0.0.1:9700/sse",
        "port": 9700,
        "summary": "列出可评估的样本；回放模式最多 5 条明细，total_available 为真实可用总数。",
        "inputs": [
            {"name": "exercise_id", "type": "string", "required": False, "note": "形如 Es2；其它动作返回 UNSUPPORTED_EXERCISE"},
            {"name": "limit", "type": "integer", "required": False, "note": "1..20，默认 5"},
        ],
        "outputs": ["samples[].sample_id", "samples[].subject_id", "samples[].exercise_id", "total_available"],
        "error_codes": ["INVALID_ARGUMENT", "UNSUPPORTED_EXERCISE"],
        "tags": ["discovery", "sample"],
    },
    {
        "id": "tool.assess_exercise",
        "name": "assess_exercise",
        "title": "运动学评估",
        "server": "kimore_eval",
        "endpoint": "http://127.0.0.1:9700/sse",
        "port": 9700,
        "summary": "对一条录制做运动学评估：质量位、17 个特征读数、历史临床评分、参照分布与偏离项。predicted_score 恒为 null。",
        "inputs": [
            {"name": "sample_id", "type": "string", "required": True, "note": "形如 Es2-<20 位十六进制>"},
            {"name": "mode", "type": "string", "required": False, "note": "kinematics | observed_label | baseline_prediction，默认 kinematics"},
            {"name": "include_candidates", "type": "boolean", "required": False, "note": "true 时额外返回 candidates[]（全部候选偏离项 + 是否过阈值 + 未选中原因）；给审计与选点用，不要整段复述"},
        ],
        "outputs": [
            "quality{status,n_frames,valid_frames,valid_frame_ratio,reasons}",
            "features{feature_id -> {value,unit,evidence_level}}",
            "observed_label{cTS,cPO,cCF}",
            "deviations[]{feature_id,direction,difference,reference{median,p25,p75,n_subjects}}",
            "candidates[]（仅 include_candidates=true）{feature_id,family,threshold,passed,selected,suppressed_reason}",
        ],
        "error_codes": ["INVALID_ARGUMENT", "SAMPLE_NOT_FOUND", "NOT_ASSESSED"],
        "tags": ["assessment", "kinematics", "core"],
    },
    {
        "id": "tool.explain_deviation",
        "name": "explain_deviation",
        "title": "偏离解释与帧证据",
        "server": "kimore_eval",
        "endpoint": "http://127.0.0.1:9700/sse",
        "port": 9700,
        "summary": "解释某项特征相对同类参照的差异、方向与对应帧证据；可用 feature_id 过滤。只解释，不下诊断。",
        "inputs": [
            {"name": "sample_id", "type": "string", "required": True},
            {"name": "feature_id", "type": "string", "required": False, "note": "留空返回全部偏离项"},
        ],
        "outputs": ["explanations[]{feature_id,difference,direction,evidence_frame,reference}"],
        "error_codes": ["INVALID_ARGUMENT", "SAMPLE_NOT_FOUND", "FEATURE_NOT_FOUND"],
        "tags": ["explanation", "evidence"],
    },
    {
        "id": "tool.query_criteria",
        "name": "query_criteria",
        "title": "判定口径查询",
        "server": "kimore_eval",
        "endpoint": "http://127.0.0.1:9700/sse",
        "port": 9700,
        "summary": "查询某个动作的判定口径：17 个特征清单（单位/证据等级/论文出处）、可用阈值、不可得项。解释「偏高偏低」之前必须先调它。",
        "inputs": [{"name": "exercise_id", "type": "string", "required": True, "note": "目前只有 Es2 有判定口径"}],
        "outputs": [
            "features[]",
            "sign_convention",
            "expected_repetitions",
            "unavailable[]",
            "deviation_rule{applied,criteria_version,source}",
            "deviation_rule.thresholds{feature_id -> {unit,threshold_status,min_reportable_difference,threshold_basis}}",
        ],
        "error_codes": ["INVALID_ARGUMENT", "UNSUPPORTED_EXERCISE"],
        "tags": ["criteria", "threshold", "ontology"],
    },
    {
        "id": "tool.plan_session",
        "name": "plan_session",
        "title": "多段对比与会话建议",
        "server": "kimore_eval",
        "endpoint": "http://127.0.0.1:9700/sse",
        "port": 9700,
        "summary": "把 1–5 条录制放在一起比较，返回可比性提醒与不可提供的结论类型。不输出诊断或处方。",
        "inputs": [{"name": "sample_ids", "type": "array[string]", "required": True, "note": "1–5 条"}],
        "outputs": ["comparison[]", "comparability{warnings[]}", "not_provided[]"],
        "error_codes": ["INVALID_ARGUMENT", "SAMPLE_NOT_FOUND"],
        "tags": ["comparison", "followup"],
    },
    {
        "id": "tool.check_video_capture",
        "name": "check_video_capture",
        "title": "视频采集质检",
        "server": "capture_mcp",
        "endpoint": "http://127.0.0.1:9702/sse",
        "port": 9702,
        "summary": "检查一段视频能否用于动作评估：亮度、清晰度、稳定性、人体是否完整入镜、构图与时长。只评价素材，不评价动作。",
        "inputs": [
            {"name": "path_or_url", "type": "string", "required": True, "note": "本机绝对路径或 http(s) 直链"},
            {"name": "sample_n", "type": "integer", "required": False, "note": "抽样帧数，默认 60"},
        ],
        "outputs": ["verdict", "metrics{亮度,清晰度,稳定性,pose_coverage,frame_height_ratio}", "issues[]{code,severity,hint}"],
        "error_codes": ["FILE_NOT_FOUND", "INVALID_ARGUMENT", "UNSUPPORTED_FORMAT", "DECODE_FAILED", "ENGINE_UNAVAILABLE"],
        "tags": ["capture", "quality_gate"],
    },
    {
        "id": "tool.check_image_posture",
        "name": "check_image_posture",
        "title": "照片体态质检",
        "server": "capture_mcp",
        "endpoint": "http://127.0.0.1:9702/sse",
        "port": 9702,
        "summary": "检查一张正面站姿照片的采集质量，并给二维体态读数（肩线/髋线倾斜、头侧偏、躯干倾斜）。二维读数不能与 Kinect 三维角度比较。",
        "inputs": [{"name": "path_or_url", "type": "string", "required": True}],
        "outputs": ["verdict", "metrics{quality,posture}"],
        "error_codes": ["FILE_NOT_FOUND", "INVALID_ARGUMENT", "UNSUPPORTED_FORMAT", "DECODE_FAILED", "ENGINE_UNAVAILABLE"],
        "tags": ["capture", "posture", "2d_only"],
    },
    {
        "id": "tool.dual_report",
        "name": "dual_report",
        "title": "双份报告生成",
        "server": "capture_mcp",
        "endpoint": "http://127.0.0.1:9702/sse",
        "port": 9702,
        "summary": "按素材与自述生成两份报告：康复师版（实测读数、判定阈值、缺失项，可核查）与居家版（同一批数字换成人话），可附 PDF。",
        "inputs": [
            {"name": "video_path_or_url", "type": "string", "required": False},
            {"name": "image_path_or_url", "type": "string", "required": False},
            {"name": "audio_path_or_url", "type": "string", "required": False},
            {"name": "narrative", "type": "string", "required": False, "note": "用户自述"},
            {"name": "sample_id", "type": "string", "required": False, "note": "已知 Es2 记录编号时用于定位原始数据"},
        ],
        "outputs": ["clinician.markdown", "layperson.markdown", "locate", "advice", "consistency{ok,numbers}", "pdf{available,files[]}"],
        "error_codes": ["INVALID_ARGUMENT", "FILE_NOT_FOUND", "REPORT_RENDER_FAILED"],
        "tags": ["report", "deliverable"],
    },
    {
        "id": "tool.analyze_image",
        "name": "analyze_image",
        "title": "图像理解（多模态）",
        "server": "nexent_local",
        "endpoint": "",
        "port": 0,
        "summary": "平台内置：调用图像理解模型（槽位 vlm）描述图片内容。用于照片里的可见现象，不产出角度。",
        "inputs": [{"name": "image_path_or_url", "type": "string", "required": True}, {"name": "prompt", "type": "string", "required": False}],
        "outputs": ["description"],
        "error_codes": ["MODEL_UNAVAILABLE"],
        "tags": ["multimodal", "observation"],
    },
    {
        "id": "tool.analyze_video",
        "name": "analyze_video",
        "title": "视频理解（多模态）",
        "server": "nexent_local",
        "endpoint": "",
        "port": 0,
        "summary": "平台内置：调用视频理解模型（槽位 vlm3）描述动作过程。用于「做了几次、动作像不像」的定性观察。",
        "inputs": [{"name": "video_path_or_url", "type": "string", "required": True}, {"name": "prompt", "type": "string", "required": False}],
        "outputs": ["description"],
        "error_codes": ["MODEL_UNAVAILABLE"],
        "tags": ["multimodal", "observation"],
    },
    {
        "id": "tool.analyze_audio",
        "name": "analyze_audio",
        "title": "音频理解（多模态）",
        "server": "nexent_local",
        "endpoint": "",
        "port": 0,
        "summary": "平台内置：调用音频理解模型（槽位 vlm4）转写并概述语音自述，用于采集病史式主诉。",
        "inputs": [{"name": "audio_path_or_url", "type": "string", "required": True}, {"name": "prompt", "type": "string", "required": False}],
        "outputs": ["transcript", "summary"],
        "error_codes": ["MODEL_UNAVAILABLE"],
        "tags": ["multimodal", "intake"],
    },
    {
        "id": "tool.knowledge_base_search",
        "name": "knowledge_base_search",
        "title": "知识库检索",
        "server": "nexent_local",
        "endpoint": "",
        "port": 0,
        "summary": "平台内置：在挂载的知识库里检索（当前为空，未挂载任何知识库）。查不到就说查不到，不要用通用知识补。",
        "inputs": [{"name": "query", "type": "string", "required": True}, {"name": "top_k", "type": "integer", "required": False}],
        "outputs": ["results[]{text,score,source}"],
        "error_codes": ["NO_KNOWLEDGE_BASE"],
        "tags": ["retrieval", "unused"],
    },
    {
        "id": "tool.record_assessment",
        "name": "record_assessment",
        "title": "随访记账（写入时间线）",
        "server": "kimore_eval",
        "endpoint": "http://127.0.0.1:9700/sse",
        "port": 9700,
        "summary": "把一次评估按去标识编号（sub-007）写进本地随访账本，可带上本次报告链接，供以后比较。同一 sample_id 重复记录是覆盖。不存临床量表分。",
        "inputs": [
            {"name": "subject_id", "type": "string", "required": True},
            {"name": "sample_id", "type": "string", "required": True},
            {"name": "recorded_on", "type": "string", "required": False},
            {"name": "note", "type": "string", "required": False},
            {"name": "report_url", "type": "string", "required": False},
        ],
        "outputs": ["created", "replaced", "records_for_subject", "deviations[]", "storage"],
        "error_codes": ["INVALID_ARGUMENT", "SAMPLE_NOT_FOUND"],
        "tags": ["followup", "ledger", "write"],
    },
    {
        "id": "tool.subject_history",
        "name": "subject_history",
        "title": "随访时间线（取回历次记录）",
        "server": "kimore_eval",
        "endpoint": "http://127.0.0.1:9700/sse",
        "port": 9700,
        "summary": "按去标识编号取回历次记录、同特征跨次数值差与间隔天数。只给数值变化，不做「好转 / 恶化」判断。",
        "inputs": [
            {"name": "subject_id", "type": "string", "required": True},
            {"name": "weeks", "type": "integer", "required": False},
            {"name": "exercise_id", "type": "string", "required": False},
        ],
        "outputs": ["records[]", "changes[]", "interval_days", "comparability", "warnings[]"],
        "error_codes": ["INVALID_ARGUMENT"],
        "tags": ["followup", "ledger", "read"],
    },
]

# 技能 -> 使用哪些工具（从 SKILL.md 的 allowed-tools 解析，这里只补语义标签）
# 能力边界注解：不承载什么、被误用会出什么错。与本体类的 kimore:doesNotCarry /
# kimore:misuseConsequence 同构，供 search_capabilities / inspect_capability 与质量卡读取。
LICENSE_TEXT = {
    "kimore_eval": "MIT（本仓库实现）；数值取自 KIMORE 数据集，再分发已获作者授权（见 NOTICE）。",
    "capture_mcp": "MIT（本仓库实现）；姿态检测用 MediaPipe Pose Landmarker（Apache-2.0）。",
    "platform": "MIT（本仓库实现）；模型权重与调用条款见平台模型清单。",
}

BOUNDARIES = {
    "tool.analyze_image": {
        "does_not_carry": "不承载角度、距离、对称度等任何运动学读数，也不承载诊断与因果判断；只输出画面里可见现象的自然语言描述。",
        "misuse_consequence": "把描述里的定性形容（有点歪、肩膀不平）当成测量结论写进报告，或据此推算偏离，等于用没有标定与参照的观察替代评估。",
    },
    "tool.analyze_video": {
        "does_not_carry": "不承载次数与节奏的计数结论（计数以 repetition_count 族特征为准），也不承载动作质量评分与帧级证据。",
        "misuse_consequence": "用「大概做了五六次」替代工具给出的重复次数，或把视频描述当帧证据引用，造成报告与读数表互相矛盾。",
    },
    "tool.analyze_audio": {
        "does_not_carry": "不承载病史诊断、疼痛量表评分与主诉的医学解释；转写可能有错字与漏词，引用前需与用户确认。",
        "misuse_consequence": "把转写文本当成已确认病史直接写入报告，或从主诉推断病因与预后，越过评估边界。",
    },
    "tool.record_assessment": {
        "does_not_carry": "不承载受试者身份信息，也不承载临床量表分（cTS / cPO / cCF）；只存去标识编号、本次运动学读数与偏离项。",
        "misuse_consequence": "把姓名、手机号或量表分写进账本，或把它当成病历系统使用，越过数据边界与隐私要求。",
    },
    "tool.subject_history": {
        "does_not_carry": "不承载疗效判断：数值差只说明测量值变了，不说明好转、恶化或治疗有效。",
        "misuse_consequence": "把「夹角变大 2°」说成「康复有进步」，或据此调整训练计划，把描述性差异当临床结论。",
    },
}

TOOL_TAGS_EXTRA = {
    "tool.assess_exercise": {"provides": ["kinematics_17", "quality_gate", "reference_distribution"], "requires": ["feature_set.Es2"]},
    "tool.query_criteria": {"provides": ["criteria_1_1", "threshold_table"], "requires": ["ontology.feature_set.Es2"]},
    "tool.explain_deviation": {"provides": ["deviation_direction", "frame_evidence"], "requires": ["kinematics_17"]},
    "tool.plan_session": {"provides": ["longitudinal_comparison"], "requires": ["kinematics_17"]},
    "tool.dual_report": {"provides": ["clinician_report", "layperson_report"], "requires": ["capture_quality"]},
    "tool.check_video_capture": {"provides": ["capture_quality"], "requires": []},
    "tool.check_image_posture": {"provides": ["capture_quality", "posture_2d"], "requires": []},
    "tool.list_samples": {"provides": ["sample_ids"], "requires": []},
    "tool.analyze_image": {"provides": ["visual_observation", "class.Evidence"], "requires": []},
    "tool.analyze_video": {"provides": ["motion_observation", "class.Evidence"], "requires": []},
    "tool.analyze_audio": {"provides": ["voice_narrative", "class.Evidence"], "requires": []},
    "tool.knowledge_base_search": {"provides": ["kb_evidence"], "requires": []},
    "tool.record_assessment": {"provides": ["followup_ledger"], "requires": ["kinematics_17"]},
    "tool.subject_history": {"provides": ["longitudinal_comparison"], "requires": ["followup_ledger"]},
}

FEATURE_FAMILY = [
    ("torso_tilt_", "trunk"),
    ("elbow_angle_", "upper_limb"),
    ("knee_angle_", "lower_limb"),
    ("hand_distance", "upper_limb"),
    ("shoulder_distance", "trunk"),
    ("hip_distance", "pelvis"),
    ("repetition_count", "repetition"),
]

# 口语别名：用户不会说「check_image_posture」，会说「拍照」。
# 别名只影响检索命中，不改变能力边界——边界仍以 summary / inputs / error_codes 为准。
ALIASES = {
    "tool.check_video_capture": ["视频", "录像", "拍摄", "画质", "清晰度", "晃", "素材能不能用"],
    "tool.check_image_posture": ["拍照", "照片", "站姿", "自拍", "图片", "相片"],
    "tool.dual_report": ["报告", "出报告", "打印", "总结", "结论", "给康复师", "给家里人看"],
    "tool.assess_exercise": ["评估", "打分", "评分", "分析动作", "测一下", "量化"],
    "tool.explain_deviation": ["偏离", "为什么", "原因", "解释", "差在哪", "证据"],
    "tool.query_criteria": ["阈值", "标准", "口径", "多少算偏", "参照", "跟谁比"],
    "tool.plan_session": ["对比", "比较", "两次", "前后", "变化", "进步", "退步"],
    "tool.list_samples": ["样本", "记录", "哪条", "找一段"],
    "tool.analyze_image": ["照片", "看图", "画面"],
    "tool.analyze_video": ["视频", "动作过程", "做了几次"],
    "tool.analyze_audio": ["语音", "说话", "自述", "录音", "主诉"],
    "tool.knowledge_base_search": ["知识库", "文献", "查资料", "依据"],
    "tool.record_assessment": ["存档", "存一下", "记账", "建档", "随访记录", "记下来"],
    "tool.subject_history": ["随访", "时间线", "历史", "上次", "之前几次", "变化趋势", "档案"],
    "skill.S1_intake": ["接待", "开场", "主诉", "想评估什么", "选哪段"],
    "skill.S2_assess_explain": ["评估", "解释", "偏离", "怎么算"],
    "skill.S3_plan_compare": ["对比", "比较", "多次", "并排"],
    "skill.S4_followup": ["随访", "趋势", "长期", "复诊", "一段时间"],
    "skill.S5_override": ["治疗师", "康复师", "修正", "不同意", "异议", "人工复核"],
    "skill.S6_capture_check": ["采集", "质检", "拍摄", "视频", "照片", "拍得行不行"],
}

FAMILY_ALIASES = {
    "trunk": ["躯干", "侧倾", "身体歪"],
    "upper_limb": ["手臂", "上肢", "肘", "抬臂"],
    "lower_limb": ["膝", "下肢", "腿"],
    "pelvis": ["骨盆", "髋"],
    "repetition": ["次数", "重复", "做了几次"],
}

# 特征别名要按前缀更具体：双肩间距不该被「侧倾」搜出来
FEATURE_ALIASES = [
    ("torso_tilt_", ["躯干", "侧倾", "身体歪"]),
    ("elbow_angle_", ["肘", "手臂", "抬臂"]),
    ("knee_angle_", ["膝", "腿", "下肢"]),
    ("hand_distance", ["手", "间距", "手离多远"]),
    ("shoulder_distance", ["肩", "双肩", "间距"]),
    ("hip_distance", ["髋", "骨盆", "间距"]),
    ("repetition_count", ["次数", "重复", "做了几次"]),
]


def read(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def feature_family(feature_id: str) -> str:
    for prefix, family in FEATURE_FAMILY:
        if feature_id.startswith(prefix):
            return family
    return "other"


def load_skills() -> list[dict]:
    out = []
    if not os.path.isdir(SKILLS):
        return out
    for name in sorted(os.listdir(SKILLS)):
        md = os.path.join(SKILLS, name, "SKILL.md")
        if not os.path.isfile(md):
            continue
        text = read(md)
        m = re.search(r"^---\n(.*?)\n---", text, re.S | re.M)
        meta: dict[str, str] = {}
        if m:
            for line in m.group(1).splitlines():
                if ":" in line:
                    key, value = line.split(":", 1)
                    meta[key.strip()] = value.strip()
        allowed = meta.get("allowed-tools", "")
        tools = [t.strip() for t in allowed.strip("[]").split(",") if t.strip()]
        refs = []
        ref_dir = os.path.join(SKILLS, name, "references")
        if os.path.isdir(ref_dir):
            refs = sorted(f for f in os.listdir(ref_dir) if f.endswith(".md"))
        out.append(
            {
                "id": f"skill.{name}",
                "kind": "skill",
                "name": name,
                "title": meta.get("name", name),
                "summary": meta.get("description", "").strip().strip('"').strip("'"),
                "uses_tools": tools,
                "tags": [t.strip().strip("[]") for t in meta.get("tags", "").strip("[]").split(",") if t.strip()],
                "references": [f"skills/{name}/references/{r}" for r in refs],
                "provenance": {"file": f"skills/{name}/SKILL.md", "references": len(refs)},
            }
        )
    return out


def load_features() -> list[dict]:
    """特征清单以 MCP 真实响应为唯一来源；ontology/features.ttl 只补标签与阈值。"""
    criteria = json.loads(read(os.path.join(MCP, "fixtures", "real_query_criteria.json")))
    labels: dict[str, str] = {}
    thresholds: dict[str, dict] = {}
    ttl = read(os.path.join(ONT, "features.ttl"))
    for block in re.split(r"\n(?=kimore:feature_)", ttl):
        fid_m = re.search(r'kimore:featureId "([^"]+)"', block)
        if not fid_m:
            continue
        fid = fid_m.group(1)
        lab = re.search(r'rdfs:label "([^"]+)"@zh', block)
        if lab:
            labels[fid] = lab.group(1)
        thr = re.search(r"kimore:minReportableDifference ([0-9.]+)", block)
        mode = re.search(r'kimore:thresholdMode "([a-z_]+)"', block)
        if thr:
            thresholds[fid] = {
                "min_reportable_difference": float(thr.group(1)),
                "threshold_mode": mode.group(1) if mode else "absolute",
            }
        elif "minReportableDifference" not in block:
            thresholds.setdefault(fid, {"min_reportable_difference": None})
    out = []
    for f in criteria["data"]["features"]:
        fid = f["feature_id"]
        thr = thresholds.get(fid, {})
        out.append(
            {
                "id": f"feature.{fid}",
                "kind": "feature",
                "name": fid,
                "title": labels.get(fid) or f["display_name"],
                "summary": (
                    f"Es2 {f['kind']}：{f['unit']}，证据等级 {f['evidence_level']}，"
                    f"论文 {f['paper_citation']}，关节 {'/'.join(f.get('joints') or [])}"
                    + (
                        f"；呈现阈值按相对幅度 {thr.get('min_reportable_difference')}% 判定"
                        if (thr.get("threshold_mode") == "relative_percent")
                        else ""
                    )
                ),
                "unit": f["unit"],
                "kind_of_measure": f["kind"],
                "evidence_level": f["evidence_level"],
                "paper_citation": f["paper_citation"],
                "joints": f.get("joints") or [],
                "family": feature_family(fid),
                "min_reportable_difference": thr.get("min_reportable_difference"),
                "threshold_mode": thr.get("threshold_mode") or "absolute",
                "tags": [feature_family(fid), f["kind"], f["unit"]],
                "provenance": {"file": "mcp_server/fixtures/real_query_criteria.json", "ontology": "ontology/features.ttl",
                           "license": "MIT（本体与特征定义为本项目实现）；指标定义引自 Capecci et al. 2019，引用不改变许可。"},
            }
        )
    return out


def load_classes() -> list[dict]:
    ttl = read(os.path.join(ONT, "ontology.ttl"))
    shapes = read(os.path.join(ONT, "shapes.ttl"))
    out = []
    for m in re.finditer(r"kimore:(\w+) a owl:Class", ttl):
        name = m.group(1)
        # 类块现在含 doesNotCarry / misuseConsequence 两条注解，取宽一点再按下一个类截断
        rest = ttl[m.start():]
        nxt = re.search(r"\nkimore:\w+ a owl:(Class|NamedIndividual)", rest[1:])
        block = rest[: nxt.start() + 1] if nxt else rest
        lab = re.search(r'rdfs:label "([^"]+)"@zh', block)
        cmt = re.search(r'rdfs:comment "([^"]+)"@zh', block)
        does_not = re.search(r'kimore:doesNotCarry "([^"]+)"@zh', block)
        misuse = re.search(r'kimore:misuseConsequence "([^"]+)"@zh', block)
        out.append(
            {
                "id": f"class.{name}",
                "kind": "class",
                "name": name,
                "title": lab.group(1) if lab else name,
                "summary": (cmt.group(1) if cmt else "")[:200] or f"本体类 kimore:{name}",
                "tags": ["ontology"],
                "provenance": {
                    "file": "ontology/ontology.ttl",
                    "does_not_carry": does_not.group(1) if does_not else "",
                    "misuse_consequence": misuse.group(1) if misuse else "",
                    "shacl_targets": shapes.count(f"sh:targetClass kimore:{name}"),
                    # 被属性定义 / 约束 / 实例引用的次数（减掉类声明本身），衡量该类在本体里是否真的承重
                    "structural_references": max(
                        0, len(re.findall(r"kimore:" + name + r"\b", ttl + "\n" + shapes)) - 1
                    ),
                },
            }
        )
    return out


def build() -> dict:
    features = load_features()
    skills = load_skills()
    classes = load_classes()

    tools = []
    for t in TOOLS:
        extra = TOOL_TAGS_EXTRA.get(t["id"], {})
        entry = {
            "id": t["id"],
            "kind": "tool",
            "name": t["name"],
            "title": t["title"],
            "summary": t["summary"],
            "server": t["server"],
            "endpoint": t["endpoint"],
            "port": t["port"],
            "inputs": t["inputs"],
            "outputs": t["outputs"],
            "error_codes": t["error_codes"],
            "requires": extra.get("requires", []),
            "provides": extra.get("provides", []),
            "tags": t["tags"],
            "provenance": {
                "file": "mcp_server/capabilities.json",
                "contract": "deliver/handoff/.../contracts/tool_schemas_frozen.json" if t["server"] == "kimore_eval" else "mcp_server/server.py",
                "license": LICENSE_TEXT.get(t["server"], LICENSE_TEXT["platform"]),
                **BOUNDARIES.get(t["id"], {}),
            },
        }
        tools.append(entry)

    # 技能补上「依赖哪些特征」「产出什么」
    for s in skills:
        s["kind"] = "skill"
        s["requires"] = ["tool.assess_exercise"] if s["uses_tools"] else []
        s["provides"] = [s["id"].split(".", 1)[1]]

    for f in features:
        f["requires"] = ["class.Feature"]
        f["provides"] = [f["unit"], f["family"]]

    for c in classes:
        c["requires"] = []
        c["provides"] = [c["name"]]

    caps = tools + skills + features + classes

    # 别名注入：工具与技能用显式表，特征用所属族的口语说法
    for cap in caps:
        if cap["kind"] == "feature":
            alias: list[str] = []
            for prefix, words in FEATURE_ALIASES:
                if str(cap.get("name", "")).startswith(prefix):
                    alias = list(words)
                    break
            if cap.get("unit") == "degree":
                alias.append("倾角")
            cap["aliases"] = alias
        else:
            cap["aliases"] = ALIASES.get(cap["id"], [])

    edges = []
    for s in skills:
        for tname in s["uses_tools"]:
            hit = next((t for t in tools if t["name"] == tname), None)
            if hit:
                edges.append({"from": s["id"], "to": hit["id"], "relation": "uses_tool"})
    for f in features:
        edges.append({"from": f["id"], "to": "class.Feature", "relation": "instance_of"})
        for t in ("tool.assess_exercise", "tool.query_criteria", "tool.explain_deviation"):
            edges.append({"from": t, "to": f["id"], "relation": "exposes"})
    edges.append({"from": "skill.S2_assess_explain", "to": "skill.S1_intake", "relation": "depends_on"})
    edges.append({"from": "skill.S3_plan_compare", "to": "skill.S2_assess_explain", "relation": "depends_on"})
    edges.append({"from": "skill.S4_followup", "to": "skill.S2_assess_explain", "relation": "depends_on"})
    edges.append({"from": "skill.S5_override", "to": "skill.S2_assess_explain", "relation": "refines"})
    edges.append({"from": "skill.S6_capture_check", "to": "tool.check_video_capture", "relation": "uses_tool"})
    edges.append({"from": "tool.dual_report", "to": "tool.check_video_capture", "relation": "depends_on"})
    edges.append({"from": "tool.record_assessment", "to": "tool.assess_exercise", "relation": "depends_on"})
    edges.append({"from": "tool.subject_history", "to": "tool.record_assessment", "relation": "depends_on"})
    edges.append({"from": "skill.S4_followup", "to": "tool.subject_history", "relation": "uses_tool"})
    # 多模态工具的观察结果是报告里的证据条目，故锚定到 Evidence 类
    for tid in ("tool.analyze_image", "tool.analyze_video", "tool.analyze_audio"):
        edges.append({"from": tid, "to": "class.Evidence", "relation": "produces_evidence"})

    counts = {}
    for c in caps:
        counts[c["kind"]] = counts.get(c["kind"], 0) + 1

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": "tools/gen_capabilities.py",
        "sources": [
            "mcp_server/fixtures/real_query_criteria.json",
            "ontology/features.ttl",
            "ontology/ontology.ttl",
            "skills/*/SKILL.md",
            "skills/*/references/*.md",
        ],
        "counts": counts,
        "capabilities": caps,
        "edges": edges,
    }


def mermaid(doc: dict) -> str:
    caps = {c["id"]: c for c in doc["capabilities"]}
    lines = ["# 能力关系图（自动生成，勿手改）", "", "生成脚本：`tools/gen_capabilities.py`；数据：`mcp_server/capabilities.json`。", "", "```mermaid", "graph LR"]
    for kind, shape in (("tool", '["{t}"]'), ("skill", "([\"{t}\"])")):
        ids = [c for c in doc["capabilities"] if c["kind"] == kind]
        if not ids:
            continue
        lines.append(f"  subgraph {kind}s")
        for c in ids:
            node = c["id"].replace(".", "_")
            lines.append("    " + node + shape.format(t=c["name"]))
        lines.append("  end")
    lines.append('  class Feature["Feature ×17"]')
    for e in doc["edges"]:
        if e["relation"] not in ("uses_tool", "depends_on", "refines"):
            continue
        a = e["from"].replace(".", "_")
        b = e["to"].replace(".", "_")
        if e["from"] not in caps or e["to"] not in caps:
            continue
        lines.append(f"  {a} --> {b}")
    lines.append("```")
    lines.append("")
    lines.append("特征（feature.*）由 `tool.assess_exercise` / `tool.query_criteria` / `tool.explain_deviation` 暴露，"
                 "全部 `instance_of class.Feature`；逐条清单见 `mcp_server/capabilities.json`。")
    return "\n".join(lines) + "\n"


def main() -> int:
    doc = build()
    out_json = os.path.join(MCP, "capabilities.json")
    rendered = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
    if "--check" in sys.argv:
        # generated_at 每次构建都不同，比对时必须沿用磁盘上那个，否则永远 STALE
        if os.path.isfile(out_json):
            try:
                with open(out_json, encoding="utf-8") as fh:
                    keep = json.load(fh).get("generated_at")
            except ValueError:
                keep = None
            if keep:
                doc["generated_at"] = keep
                rendered = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
        stale = []
        for path, text in ((out_json, rendered), (os.path.join(DOCS, "capability-graph.md"), mermaid(doc))):
            on_disk = ""
            if os.path.isfile(path):
                with open(path, encoding="utf-8") as fh:
                    on_disk = fh.read()
            if on_disk != text:
                stale.append(path)
        if stale:
            print("[caps] STALE: " + ", ".join(stale))
            print("[caps] 运行 python tools/gen_capabilities.py 重新生成")
            return 1
        print(f"[caps] up to date  counts={doc['counts']}  edges={len(doc['edges'])}")
        return 0
    with open(out_json, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(rendered)
    os.makedirs(DOCS, exist_ok=True)
    out_md = os.path.join(DOCS, "capability-graph.md")
    with open(out_md, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(mermaid(doc))
    print(f"[caps] {out_json}  {os.path.getsize(out_json):,} B  counts={doc['counts']}  edges={len(doc['edges'])}")
    print(f"[caps] {out_md}  {os.path.getsize(out_md):,} B")
    return 0


if __name__ == "__main__":
    sys.exit(main())