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

SCHEMA_VERSION = "report-1.0"

DISCLAIMER = (
    "本报告只描述素材本身能否用于动作评估，以及训练者自述与画面中可观察到的现象；"
    "不含任何运动学特征、评分或诊断结论，不能用于诊断、疗效判断或治疗处方。"
)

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

LEVEL_TAG = {"pass": "PASS", "warn": "WARN", "reject": "REJECT"}

_VERDICT_WORD = {
    "pass": "素材合格，可以直接拿去评估",
    "warn": "素材基本能用，但有需要改的地方",
    "reject": "素材不能用，得重拍",
}

_VERDICT_LAY = {
    "pass": "这段素材拍得没问题，可以拿去给治疗师看",
    "warn": "这段素材能看，但有几处要改一改再拍",
    "reject": "这段素材用不了，需要重拍一次",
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
                  transcript: str = "") -> str:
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

    head("素材清单")
    if not media:
        L.append("本轮没有提供素材文件或直链，因此**没有任何可核查的实测数据**。")
        L.append("以下内容只有训练者自述，不能作为评估依据。")
    else:
        L.append("| 文件 | 类型 | 画面 | 时长 | 大小 | SHA256（前 16 位） | 总体判定 |")
        L.append("| --- | --- | --- | --- | --- | --- | --- |")
        for m in media:
            L.append("| {name} | {kind} | {res} | {dur} | {size} | {sha} | {v} |".format(
                name=m.get("label") or "-",
                kind=m.get("kind") or "-",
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
                p=e["prefix"], n=e["name"], lv=LEVEL_TAG.get(e["level"], e["level"]),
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
        L.append("| 素材 | " + " | ".join(keys) + " |")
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
        L.append("| 素材 | " + " | ".join(keys) + " |")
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

    head("模型观察（非判定）")
    if observations:
        L.append("以下内容由视觉语言模型生成，**只描述画面里看到了什么，未参与任何判定，"
                 "也不构成运动学测量**：")
        L.append("")
        for o in observations:
            L.append(f"- {o}")
    else:
        L.append("无（本轮未做画面描述）")
    L.append("")

    head("训练者自述（原文引用）")
    L.append(narrative.strip() if narrative and narrative.strip() else "（未提供自述）")
    L.append("")

    head("缺失与不确定项")
    missing = []
    if not media:
        missing.append("没有素材文件或直链 → 无实测数据。")
    if any(m.get("kind") == "audio" for m in media):
        missing.append("音频素材不参与画面质检，只能转写内容。")
    if not any(m.get("kind") == "video" for m in media):
        missing.append("没有视频 → 无法评估稳定性、人体覆盖与时长。")
    if not any(m.get("kind") == "image" for m in media):
        missing.append("没有照片 → 无二维体态读数。")
    missing.append("没有 Es2 记录编号 → 本报告不含 17 项运动学特征，不能与 Kinect 三维角度比较。")
    for x in missing:
        L.append(f"- {x}")
    L.append("")

    head("结论边界")
    L.append(DISCLAIMER)
    L.append("")
    L.append(f"总体判定：{LEVEL_TAG.get(overall, overall)}（{_VERDICT_WORD.get(overall, '')}）")
    return "\n".join(L)


def _layperson_md(media: list[dict], entries: list[dict], observations: list[str],
                  narrative: str, overall: str, transcript: str = "") -> str:
    L: list[str] = []
    L.append("## 报告二 · 居家训练者版（同一份数据的另一种说法）")
    L.append("")
    L.append("> 这份报告和上面那份说的是同一批数字，只是换成人话。数字一个都没改。")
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
        for e in entries:
            name = NAME_LAY.get(e["name"], e["name"])
            word = LEVEL_WORD.get(e["level"], e["level"])
            hint = e["suggestion"] or "这一项不用改"
            L.append(f"- **{e['prefix']}{name}**：{word}。{e['message']} → {hint}")
        L.append("")

    if transcript and transcript.strip():
        L.append("### 你说的话（我听到的）")
        L.append("")
        L.append("> " + transcript.strip().replace("\n", "\n> "))
        L.append("")

    if observations:
        L.append("### 我从画面里看到的")
        L.append("")
        L.append("这一段只是描述看到了什么，**不是判断你做得对不对**：")
        L.append("")
        for o in observations:
            L.append(f"- {o}")
        L.append("")

    if narrative and narrative.strip():
        L.append("### 你自己说的情况（原样记下）")
        L.append("")
        L.append("> " + narrative.strip().replace("\n", "\n> "))
        L.append("")

    L.append("### 这份东西不能做什么")
    L.append("")
    L.append("- 不能当诊断：我看不到你的骨头、肌肉和疼痛来源。")
    L.append("- 不能当训练方案：这里不开动作、组数、时长和频次。")
    L.append("- 不能判断动作对错：我评价的是素材拍得怎么样，不是你做得怎么样。")
    L.append("")
    L.append("### 下一步")
    L.append("")
    L.append("把这份报告（尤其是第一份里的数字和判定）带给**正规康复师**，由他面诊后决定你该怎么练。"
             "如果你愿意，也可以按上面的建议重拍一次素材，我再帮你看拍得合不合格。")
    return "\n".join(L)


def build(media: list[dict], observations: list[str] | None = None,
          narrative: str = "", thresholds: dict | None = None,
          transcript: str = "") -> dict[str, Any]:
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
    clin = _clinician_md(media, entries, observations, narrative, th_rows, overall, transcript)
    lay = _layperson_md(media, entries, observations, narrative, overall, transcript)

    clin_nums, lay_nums = _numbers(clin), _numbers(lay)
    leaked = sorted(lay_nums - clin_nums, key=lambda x: (len(x), x))
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "dual_report",
        "overall": overall,
        "media_count": len(media),
        "entry_count": len(entries),
        "clinician": {"title": "康复师版", "markdown": clin, "chars": len(clin)},
        "layperson": {"title": "居家训练者版", "markdown": lay, "chars": len(lay),
                      "derived_from": "clinician"},
        "consistency": {
            "ok": not leaked,
            "layperson_only_numbers": leaked,
            "rule": "居家版出现的每个数字都必须能在康复师版里找到（换说法不换数字）",
        },
        "disclaimer": DISCLAIMER,
    }
