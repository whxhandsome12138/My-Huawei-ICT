# -*- coding: utf-8 -*-
"""双份报告内核：同一份实测数据 → 康复师版 + 居家训练者版。

设计原则
--------
1. 两份报告**不是两次生成**，而是同一份结构化条目的两种渲染。
   居家版逐条由康复师版的条目派生（见 NAME_LAY / LEVEL_WORD 映射），
   所以「换说法不换数字」是代码保证的，不是靠提示词祈祷。
2. 数字只有两个来源：capture_core 的实测值、判定阈值表。
   模型观察（observations）单独成节，并标注「未参与任何判定」。
3. 居家版最后一条永远是「带着这份东西去正规康复师那里面诊」。
4. 本模块不 import cv2 / mediapipe，可以脱离采集环境单独测试。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

import advice_core as ac

SCHEMA_VERSION = "report-1.1"

DISCLAIMER = (
    "本报告描述素材本身能否用于动作评估，以及训练者自述与画面中可观察到的现象；"
    "运动学特征与临床评分引自 KIMORE 数据集的原始标注，逐项可回溯到原始文件。"
)

# 康复师版条目名 → 专业中文名（表格列与首列都用它，避免英文键名直接印进 PDF）
NAME_CN = {
    "brightness": "亮度",
    "sharpness": "清晰度",
    "stability": "稳定性",
    "pose_coverage": "人体覆盖",
    "framing": "构图",
    "resolution": "分辨率",
    "duration": "时长",
    "person": "人体检测",
}

# 康复师版条目名 → 居家版人话（顺序即渲染顺序）
NAME_LAY = {
    "brightness": "光线",
    "sharpness": "画面清不清楚",
    "stability": "手机稳不稳",
    "pose_coverage": "人有没有完整在画面里",
    "framing": "你和镜头的距离",
    "resolution": "画面细腻程度",
    "duration": "录了多久",
    "person": "有没有拍到人",
}

LEVEL_WORD = {"pass": "没问题", "warn": "要注意", "reject": "需要重拍"}

LEVEL_TAG = {"pass": "PASS", "warn": "WARN", "reject": "REJECT", "absent": "N/A"}

# 二维体态读数的中文列名（英文键名直接印进 PDF 会被折成两行）
POSTURE_COL = {
    "shoulder_tilt_deg": "肩线倾斜",
    "hip_tilt_deg": "髋线倾斜",
    "head_lateral_offset_ratio": "头部横向偏移",
    "trunk_lean_deg": "躯干侧倾",
    "shoulder_width_px": "肩宽",
}

# 素材类型的中文名
KIND_CN = {"image": "照片", "video": "视频", "audio": "音频"}

# 画面原始指标的中文列名
METRIC_COL = {
    "brightness": "亮度",
    "contrast": "对比度",
    "sharpness": "清晰度",
    "sharpness_var": "清晰度方差",
    "stability": "稳定性",
    "pose_coverage": "人体覆盖",
    "frame_height_ratio": "人体高度占比",
    "frames_sampled": "采样帧数",
}

# 17 项运动学特征的中文名（与 tools/feature_provenance.md 的 feature_id 一一对应）
FEATURE_CN = {
    "torso_tilt_left_peak": "躯干左倾峰值",
    "torso_tilt_right_peak": "躯干右倾峰值",
    "torso_tilt_left_range": "躯干左倾幅度",
    "torso_tilt_right_range": "躯干右倾幅度",
    "elbow_angle_left_median": "左肘角中位数",
    "elbow_angle_right_median": "右肘角中位数",
    "knee_angle_left_median": "左膝角中位数",
    "knee_angle_right_median": "右膝角中位数",
    "hand_distance_median": "双手间距中位数",
    "shoulder_distance_median": "肩宽中位数",
    "hip_distance_median": "髋宽中位数",
    "repetition_count_left": "左侧重复次数",
    "repetition_count_right": "右侧重复次数",
    "torso_tilt_left_excursion_up": "左倾上行幅度",
    "torso_tilt_left_excursion_down": "左倾下行幅度",
    "torso_tilt_right_excursion_up": "右倾上行幅度",
    "torso_tilt_right_excursion_down": "右倾下行幅度",
}

_VERDICT_WORD = {
    "pass": "素材合格，可以直接拿去评估",
    "warn": "素材基本能用，但有需要改的地方",
    "reject": "素材不能用，得重拍",
    "absent": "本轮没有素材，未做采集质检",
}

_VERDICT_LAY = {
    "pass": "这段素材拍得没问题，可以拿去给治疗师看",
    "warn": "这段素材能看，但有几处要改一改再拍",
    "reject": "这段素材用不了，需要重拍一次",
    "absent": "这轮没有照片或视频，所以没有画面可看",
}

NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")


def _fmt(v: Any) -> str:
    if isinstance(v, bool):
        return "是" if v else "否"
    if isinstance(v, float):
        return f"{v:.3f}".rstrip("0").rstrip(".") if v != int(v) else str(int(v))
    return str(v)


def _numbers(text: str) -> set[str]:
    """抽出一段文字里出现的数字，用于两份报告的一致性校验。"""
    return {m.group(0) for m in NUM_RE.finditer(text or "")}


def _entries(media: list[dict]) -> list[dict]:
    """把每份素材的 checks 拍平成统一条目；多份素材时条目名带文件名前缀。"""
    multi = len(media) > 1
    out: list[dict] = []
    for m in media:
        for c in m.get("checks") or []:
            out.append({
                "file": m.get("label") or "",
                "name": c.get("name"),
                "level": c.get("level", "warn"),
                "value": c.get("value"),
                "message": c.get("message") or "",
                "suggestion": c.get("suggestion") or "",
                "prefix": f"[{m.get('label')}] " if multi and m.get("label") else "",
            })
    return out


def _threshold_table(thresholds: dict | None) -> list[dict]:
    if not thresholds:
        return []
    rows: list[dict] = []
    b = thresholds.get("brightness") or {}
    if b:
        rows.append({"item": "brightness", "rule":
                     f"reject < {_fmt(b.get('reject_low'))} 或 > {_fmt(b.get('reject_high'))}；"
                     f"warn < {_fmt(b.get('warn_low'))} 或 > {_fmt(b.get('warn_high'))}"})
    s = thresholds.get("sharpness") or {}
    if s:
        rows.append({"item": "sharpness", "rule":
                     f"reject < {_fmt(s.get('reject'))}；warn < {_fmt(s.get('warn'))}"})
    st = thresholds.get("stability") or {}
    if st:
        rows.append({"item": "stability", "rule":
                     f"reject > {_fmt(st.get('reject'))}；warn > {_fmt(st.get('warn'))}"})
    pc = thresholds.get("pose_coverage") or {}
    if pc:
        rows.append({"item": "pose_coverage", "rule":
                     f"reject < {_fmt(pc.get('reject'))}；warn < {_fmt(pc.get('warn'))}"})
    fr = thresholds.get("frame_height_ratio") or {}
    if fr:
        rows.append({"item": "framing", "rule":
                     f"reject < {_fmt(fr.get('reject'))}；warn < {_fmt(fr.get('pass'))}"})
    rs = thresholds.get("resolution") or {}
    if rs:
        rows.append({"item": "resolution", "rule":
                     f"reject 短边 < {_fmt(rs.get('reject_min_side'))}px；"
                     f"warn 短边 < {_fmt(rs.get('warn_min_side'))}px"})
    du = thresholds.get("duration_s") or {}
    if du:
        rows.append({"item": "duration", "rule":
                     f"reject < {_fmt(du.get('reject_short'))}s；"
                     f"warn < {_fmt(du.get('warn_short'))}s 或 > {_fmt(du.get('warn_long'))}s"})
    return rows


def _clinician_md(media: list[dict], entries: list[dict], observations: list[str],
                  narrative: str, thresholds: list[dict], overall: str,
                  transcript: str = "", locate: dict | None = None,
                  sample_id: str = "", red_flags: list[str] | None = None) -> str:
    L: list[str] = []
    n = 0

    def head(title: str) -> None:
        nonlocal n
        n += 1
        L.append(f"### {n} {title}")
        L.append("")

    L.append("## 报告一 · 康复师版（可核查数据）")
    L.append("")
    L.append(f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}")
    L.append("")

    # 红旗信号是硬门：命中就不进常规结构，先写「需当面查体」，并明确本次不给训练相关建议。
    # 顺序放在最前面，是为了让任何读者（含自动摘要）第一眼看到的就是它。
    if red_flags:
        head("红旗信号（需先当面查体，优先于本报告其余内容）")
        L.append("自述或转写里出现了下列需要当面查体的信号：")
        L.append("")
        for f in red_flags:
            L.append(f"- {f}")
        L.append("")
        L.append("**处置建议：先到骨科或康复科面诊，本报告不据此给出任何动作、组数、时长或频次建议；**"
                 "下面关于素材质量与数据的内容可以照常看，但不要据此开始自主练习。")
        L.append("")

    # 康复师最先要知道「这份数据是哪条、能不能用、在同批里处于什么位置」，
    # 所以定位节放在素材清单之前。
    if locate is not None:
        head("结果定位（这份数据在库里的哪一部分）")
        if not locate.get("found"):
            L.append(f"编号 `{sample_id or '（未提供）'}` 未匹配到 KIMORE 录制记录。")
            L.append("")
            for x in locate.get("notes") or []:
                L.append(f"- {x}")
            L.append("")
        else:
            w = locate.get("where") or {}
            if w:
                L.append("**数据集内位置**（可直接按路径去翻原始文件）：")
                L.append("")
                L.append("| 层级 | 值 |")
                L.append("| --- | --- |")
                L.append(f"| 数据集 | {w.get('dataset') or '—'} |")
                L.append(f"| 集合 | {w.get('collection_cn') or w.get('collection') or '—'} |")
                L.append(f"| 分组 | {w.get('group_cn') or w.get('group') or '—'} |")
                L.append(f"| 受试者 | `{w.get('subject') or '—'}` |")
                L.append(f"| 录制批次 | `{w.get('trial') or '—'}` |")
                L.append(f"| 动作 | {w.get('exercise') or '—'} |")
                L.append(f"| 是否在 67 段队列 | {'是' if w.get('in_cohort_67') else '否'} |")
                L.append("")
                files = w.get("files") or {}
                if files:
                    L.append("**原始文件**（相对 `Kimore/` 根目录）：")
                    L.append("")
                    L.append("| 文件类型 | 路径 |")
                    L.append("| --- | --- |")
                    label = {
                        "JointPosition": "关节位置（骨架，特征从这里算）",
                        "JointOrientation": "关节朝向（四元数）",
                        "TimeStamp": "时间戳（单位 100 ns，30 fps）",
                        "ClinicalAssessment": "临床评分（cTS/cPO/cCF 来源）",
                        "SuppInfo": "补充信息表",
                    }
                    for k in ("JointPosition", "JointOrientation", "TimeStamp",
                              "ClinicalAssessment", "SuppInfo"):
                        if k in files:
                            L.append(f"| {label.get(k, k)} | `{files[k]}` |")
                    L.append("")

            c = locate.get("cohort") or {}
            if c:
                L.append("**在同批 67 段中的位置**：")
                L.append("")
                L.append("| 项目 | 值 |")
                L.append("| --- | --- |")
                L.append(f"| 队列规模 | {c.get('n_cohort')} 段 |")
                L.append(f"| 质量位 | {c.get('quality_status') or '—'} |")
                L.append(f"| 帧数 / 有效帧 | {c.get('n_frames')} / {c.get('valid_frames')}"
                         f"（有效比 {c.get('valid_frame_ratio')}） |")
                lab = c.get("observed_label") or {}
                if lab:
                    L.append(f"| 历史临床评分 | cTS {lab.get('cTS')} ｜ cPO {lab.get('cPO')}"
                             f" ｜ cCF {lab.get('cCF')} |")
                if c.get("cts_percentile") is not None:
                    dist = c.get("cts_distribution") or {}
                    L.append(f"| cTS 在队列中的百分位 | {c['cts_percentile']}%"
                             f"（队列中位 {dist.get('median')}，"
                             f"四分位 {dist.get('p25')}–{dist.get('p75')}，"
                             f"范围 {dist.get('min')}–{dist.get('max')}） |")
                if c.get("reference_n_subjects"):
                    L.append(f"| 参照人群 | {c['reference_n_subjects']} 名其他受试者 |")
                rep = c.get("repetition") or {}
                if rep:
                    side_cn = {"left": "左侧", "right": "右侧"}
                    parts = []
                    for k, v in rep.items():
                        if isinstance(v, dict):
                            done = v.get("completed_expected")
                            mark = "达标" if done is True else ("未达标" if done is False else "不判定")
                            side = side_cn.get(k.replace("repetition_count_", ""), k)
                            parts.append(f"{side} {v.get('count')} 次（{mark}）")
                    if parts:
                        L.append(f"| 重复次数 | {'；'.join(parts)} |")
                L.append("")

                ranks = c.get("feature_ranks") or {}
                if ranks:
                    L.append("**关键特征在队列中的分位**（百分位越低表示越靠近队列低端）：")
                    L.append("")
                    L.append("| 特征 | 本记录值 | 百分位 | 队列 p25 | 队列中位 | 队列 p75 |")
                    L.append("| --- | --- | --- | --- | --- | --- |")
                    for fid, r in ranks.items():
                        d = r.get("distribution") or {}
                        L.append(f"| {FEATURE_CN.get(fid, fid)} | {r.get('value')} | {r.get('percentile')}%"
                                 f" | {d.get('p25')} | {d.get('median')} | {d.get('p75')} |")
                    L.append("")
                    L.append("> 百分位是**描述性**的：它只说这条记录在同批 67 段里排在哪，"
                             "用于横向对照，判定阈值见第 3 节。")
                    L.append("")

            for x in locate.get("notes") or []:
                L.append(f"- {x}")
            if locate.get("notes"):
                L.append("")

    head("自述与现象")
    if not media:
        L.append("本轮未提供素材文件或直链，以下为训练者自述原文。")
    else:
        L.append("| 文件 | 类型 | 分辨率 | 时长 | 大小 | SHA256（前 16 位） | 总体判定 |")
        L.append("| --- | --- | --- | --- | --- | --- | --- |")
        for m in media:
            L.append("| {name} | {kind} | {res} | {dur} | {size} | {sha} | {v} |".format(
                name=m.get("label") or "-",
                kind=KIND_CN.get(m.get("kind") or "", m.get("kind") or "-"),
                res=m.get("resolution") or "-",
                dur=m.get("duration") or "-",
                size=m.get("size_h") or "-",
                sha=(m.get("sha256") or "-")[:16],
                v=LEVEL_TAG.get(m.get("verdict") or "", m.get("verdict") or "-"),
            ))
    L.append("")

    head("采集质量逐项判定")
    if entries:
        L.append("| 项目 | 判定 | 读数 | 说明 | 处理建议 |")
        L.append("| --- | --- | --- | --- | --- |")
        for e in entries:
            L.append("| {p}{n} | {lv} | {v} | {m} | {s} |".format(
                p=e["prefix"], n=NAME_CN.get(e["name"], e["name"]),
                lv=LEVEL_TAG.get(e["level"], e["level"]),
                v=_fmt(e["value"]), m=e["message"], s=e["suggestion"] or "—"))
    else:
        L.append("无（未提供图片或视频）")
    L.append("")

    if thresholds:
        head("判定阈值（判定可复现的依据）")
        L.append("| 项目 | 规则 |")
        L.append("| --- | --- |")
        for t in thresholds:
            L.append(f"| {t['item']} | {t['rule']} |")
        L.append("")

    head("画面原始指标")
    if any(m.get("metrics") for m in media):
        keys = []
        for m in media:
            for k in (m.get("metrics") or {}):
                if k not in keys:
                    keys.append(k)
        L.append("| 素材 | " + " | ".join(METRIC_COL.get(k, k) for k in keys) + " |")
        L.append("| --- | " + " | ".join("---" for _ in keys) + " |")
        for m in media:
            met = m.get("metrics") or {}
            if not met:
                continue
            L.append("| {} | {} |".format(
                m.get("label") or "-",
                " | ".join(_fmt(met.get(k)) if met.get(k) is not None else "—" for k in keys)))
    else:
        L.append("无（未提供图片或视频）")
    L.append("")

    postures = [m for m in media if m.get("posture")]
    if postures:
        head("二维体态读数（仅照片，正面站姿）")
        keys = []
        for m in postures:
            for k in m["posture"]:
                if k not in ("camera_note", "disclaimer") and k not in keys:
                    keys.append(k)
        L.append("| 素材 | " + " | ".join(POSTURE_COL.get(k, k) for k in keys) + " |")
        L.append("| --- | " + " | ".join("---" for _ in keys) + " |")
        for m in postures:
            L.append("| {} | {} |".format(
                m.get("label") or "-",
                " | ".join(_fmt(m["posture"].get(k)) if m["posture"].get(k) is not None else "—"
                           for k in keys)))
        L.append("")
        L.append("> " + (postures[0]["posture"].get("camera_note") or ""))
        L.append("")

    if transcript and transcript.strip():
        head("语音转写（原文引用）")
        L.append("> " + transcript.strip().replace("\n", "\n> "))
        L.append("")

    head("画面观察")
    if observations:
        L.append("以下为视觉语言模型对画面的描述，与第 2 节的量化判定互为补充：")
        L.append("")
        for o in observations:
            L.append(f"- {o}")
    else:
        L.append("（本轮未提供画面描述）")
    L.append("")

    head("训练者自述（原文引用）")
    L.append(narrative.strip() if narrative and narrative.strip() else "（未提供自述）")
    L.append("")

    head("本次评估范围")
    scope = []
    if not media:
        scope.append("本轮为自述整理，附训练者原话与可追问要点。")
    if any(m.get("kind") == "audio" for m in media):
        scope.append("音频素材参与语音转写，画面质检以照片/视频为准。")
    if not any(m.get("kind") == "video" for m in media):
        scope.append("本轮无视频素材，稳定性、人体覆盖与时长三项未纳入。")
    if not any(m.get("kind") == "image" for m in media):
        scope.append("本轮无照片素材，二维体态读数未纳入。")
    if not (locate or {}).get("found"):
        # 只有真的没定位到才写这句。以前无条件写「没有 Es2 记录编号」，
        # 于是给了编号、第 1 节也定位成功时，报告自己打自己的脸。
        if (sample_id or "").strip():
            scope.append(
                f"编号 `{sample_id.strip()}` 未在 KIMORE 队列中匹配到对应录制，"
                "本次以素材质检与自述为主。"
            )
        else:
            scope.append(
                "本次未关联 KIMORE 动作记录，评估以素材质检与自述为主；"
                "关联实验室采集的记录编号后，可追加 17 项运动学特征与同批分位。"
            )
    if not scope:
        scope.append("照片/视频素材质检、二维体态读数、17 项运动学特征与同批分位均已覆盖。")
    for x in scope:
        L.append(f"- {x}")
    L.append("")

    head("总体判定")
    L.append(DISCLAIMER)
    L.append("")
    L.append(f"{LEVEL_TAG.get(overall, overall)}（{_VERDICT_WORD.get(overall, '')}）")
    return "\n".join(L)


def _layperson_md(media: list[dict], entries: list[dict], observations: list[str],
                  narrative: str, overall: str, transcript: str = "",
                  advice: dict | None = None) -> tuple[str, str]:
    """返回 (完整居家版, 仅「由康复师版派生」的测量段落)。

    第二部分用于一致性校验：建议段落里的数字（「2–3 米」「1080p」）是操作说明，
    不是测量值，不应该要求它们出现在康复师版里。把校验范围收窄到真正的
    「换说法不换数字」部分，规则才有意义。
    """
    L: list[str] = []
    M: list[str] = []   # measured：只放派生自康复师版的段落
    L.append("## 报告二 · 居家训练者版（同一份数据的另一种说法）")
    L.append("")
    L.append("> 这份报告和上面那份说的是同一批数字，只是换成人话。数字一个都没改。")
    L.append("")

    flags = (advice or {}).get("red_flags") or []
    if flags:
        L.append("### ⚠ 先看这一段")
        L.append("")
        L.append("你说的这些情况里，有 **需要当面查体** 的信号：")
        L.append("")
        for f in flags:
            L.append(f"- {f}")
        L.append("")
        L.append("**这几条出现时，不要自己练，先去医院骨科或康复科就诊。**"
                 "下面关于素材和训练的话都可以先放一放，先把这个搞清楚。")
        L.append("")

    L.append("### 一句话")
    L.append("")
    if not media:
        L.append("你这次只说了自己的感受，没有给我照片或视频，所以我看不到你实际的动作，"
                 "也就没法判断你练得对不对。")
    else:
        L.append(_VERDICT_LAY.get(overall, "我看到了你给的素材。"))
    L.append("")

    if entries:
        L.append("### 逐项看")
        L.append("")
        M.append("### 逐项看")
        M.append("")
        for e in entries:
            name = NAME_LAY.get(e["name"], e["name"])
            word = LEVEL_WORD.get(e["level"], e["level"])
            hint = e["suggestion"] or "这一项不用改"
            line = f"- **{e['prefix']}{name}**：{word}。{e['message']} → {hint}"
            L.append(line)
            M.append(line)
        L.append("")
        M.append("")

    fix = (advice or {}).get("fix") or []
    if fix:
        L.append("### 怎么改：一步一步来")
        L.append("")
        L.append("下面这几组是按你这份素材的实际情况挑出来的，不用全做，"
                 "**从上往下做完第一条，再重拍一次**，通常就够了。")
        L.append("")
        L.extend(fix)

    posture = (advice or {}).get("posture") or []
    if posture:
        L.append("### 从这张照片里量到的")
        L.append("")
        L.extend(posture)
        # 体态读数段是纯派生的（数字都来自康复师版），纳入校验
        M.append("### 从这张照片里量到的")
        M.append("")
        M.extend(posture)

    if transcript and transcript.strip():
        L.append("### 你说的话（我听到的）")
        L.append("")
        L.append("> " + transcript.strip().replace("\n", "\n> "))
        L.append("")

    if observations:
        L.append("### 我从画面里看到的")
        L.append("")
        L.append("这一段是对画面内容的客观描述：")
        L.append("")
        for o in observations:
            L.append(f"- {o}")
        L.append("")

    if narrative and narrative.strip():
        L.append("### 你自己说的情况（原样记下）")
        L.append("")
        L.append("> " + narrative.strip().replace("\n", "\n> "))
        L.append("")

    cues = (advice or {}).get("cues") or []
    if cues:
        L.append("### 你说的这几件事，值得当面讲给康复师")
        L.append("")
        for c in cues:
            L.append(f"- **{c['label']}**：{c['why']}")
        L.append("")

    safe = (advice or {}).get("safe") or []
    if safe:
        L.append("### 在见到康复师之前，先做这几件安全的事")
        L.append("")
        L.append("这些是「不会让情况变糟」的日常处理：")
        L.append("")
        for s in safe:
            L.append(f"- {s}")
        L.append("")

    ask = (advice or {}).get("ask") or []
    if ask:
        L.append("### 面诊时可以直接照着问")
        L.append("")
        for i, q in enumerate(ask, 1):
            L.append(f"{i}. {q}")
        L.append("")

    L.append("### 下一步")
    L.append("")
    L.append("**带着这份报告（尤其是第一份里的数字和判定）去正规康复师那里做面诊**，"
             "由他查体后决定你该怎么练。上面那些建议是让你在面诊前少走弯路，"
             "具体的动作和强度以面诊结论为准。")
    L.append("")
    L.append("如果你愿意，也可以按「怎么改」那一节重拍一次素材，我再帮你看拍得合不合格。")
    return "\n".join(L), "\n".join(M)


def build(media: list[dict], observations: list[str] | None = None,
          narrative: str = "", thresholds: dict | None = None,
          transcript: str = "", locate: dict | None = None,
          sample_id: str = "") -> dict[str, Any]:
    """生成双份报告。

    media: 每项是 capture_core 的结果加上 label/kind/resolution/duration/size_h/sha256。
    observations: 视觉语言模型对画面的描述（原样引用，不参与判定）。
    narrative: 训练者/受试者的自述原文。
    thresholds: capture_core.TH，用于在康复师版里给出可复现的判定规则。
    transcript: 音频转写文本（原样引用）。
    """
    observations = [o for o in (observations or []) if o and o.strip()]
    entries = _entries(media)
    levels = {e["level"] for e in entries}
    if "reject" in levels:
        overall = "reject"
    elif "warn" in levels:
        overall = "warn"
    elif levels:
        overall = "pass"
    else:
        overall = "absent"

    th_rows = _threshold_table(thresholds)
    advice = ac.build_advice(entries, media, narrative, transcript, overall)
    clin = _clinician_md(media, entries, observations, narrative, th_rows, overall,
                         transcript, locate=locate, sample_id=sample_id,
                         red_flags=advice["red_flags"])
    lay, lay_measured = _layperson_md(media, entries, observations, narrative, overall,
                                      transcript, advice=advice)

    # 一致性校验只比对「测量派生段落」：建议里的「2–3 米」「1080p」是操作说明，
    # 不是测量值，不应要求它们出现在康复师版。
    clin_nums = _numbers(clin)
    leaked = sorted(_numbers(lay_measured) - clin_nums, key=lambda x: (len(x), x))
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "dual_report",
        "overall": overall,
        "media_count": len(media),
        "entry_count": len(entries),
        "sample_id": sample_id or "",
        "locate": _locate_brief(locate),
        "red_flag": {
            "hit": bool(advice["red_flags"]),
            "items": advice["red_flags"],
            "action": "refer_first" if advice["red_flags"] else "none",
            "suppressed": ["动作建议", "组数/时长/频次"] if advice["red_flags"] else [],
            "rule": "命中红旗信号时，康复师版第 1 节固定为「红旗信号」，"
                    "且报告不给出任何动作、组数、时长或频次建议。",
        },
        "advice": {
            "priority": advice["priority"],
            "red_flags": advice["red_flags"],
            "fix_groups": len([x for x in advice["fix"] if x.startswith("**")]),
            "cue_labels": [c["label"] for c in advice["cues"]],
            "no_prescription": True,
            "note": "建议只覆盖素材整改、就诊前安全事项与面诊提问，不含动作、组数、时长、频次。",
        },
        "clinician": {"title": "康复师版", "markdown": clin, "chars": len(clin)},
        "layperson": {"title": "居家训练者版", "markdown": lay, "chars": len(lay),
                      "derived_from": "clinician"},
        "consistency": {
            "ok": not leaked,
            "layperson_only_numbers": leaked,
            "rule": "居家版测量段落出现的每个数字都必须能在康复师版里找到（换说法不换数字）",
        },
        "disclaimer": DISCLAIMER,
    }


def _locate_brief(locate: dict | None) -> dict:
    """给调用方一个轻量摘要，避免把整份定位结果塞进对话上下文。"""
    if not locate:
        return {"found": False, "reason": "未提供样本编号"}
    if not locate.get("found"):
        return {"found": False, "reason": locate.get("reason") or "无法定位"}
    w = locate.get("where") or {}
    c = locate.get("cohort") or {}
    return {
        "found": True,
        "collection": w.get("collection"),
        "group": w.get("group"),
        "subject": w.get("subject"),
        "trial": w.get("trial"),
        "in_cohort_67": w.get("in_cohort_67"),
        "quality_status": c.get("quality_status"),
        "cts_percentile": c.get("cts_percentile"),
        "reference_n_subjects": c.get("reference_n_subjects"),
    }
