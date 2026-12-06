# -*- coding: utf-8 -*-
"""把 context_profile.json 渲染成技能里的 references/local-context.md。

为什么是「画像 → 参考文档」而不是「画像 → 提示词」：
v66 那轮把「读数表前 3 项即偏离项」写进系统提示词，67 条回答里 60 条照抄；
系统提示词是全局逐字放大，而 references 是按需读取、可按技能替换的。
所以疗愈师能改的是环境画像（设备、人群、随访节奏、语气、禁忌表述、红旗征），
不是判定口径，也不是安全边界。

用法：
    python tools/context_profile.py                 # 渲染并写入 S1/S2/S4
    python tools/context_profile.py --check         # 只检查是否与画像同步
    python tools/context_profile.py --skills S1_intake S2_assess_explain S3_plan_compare
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PROFILE = REPO / "context_profile.json"
SKILLS = REPO / "skills"
DEFAULT_SKILLS = ("S1_intake", "S2_assess_explain", "S4_followup")
TARGET_NAME = "local-context.md"

REQUIRED = {
    ("institution", "type"): "机构类型",
    ("institution", "name"): "机构名称",
    ("population", "primary"): "主要人群",
    ("cadence", "assess_interval_days"): "复评间隔（天）",
    ("tone", "audience"): "默认受众",
    ("compliance", "red_flags"): "红旗征",
}


def load_profile() -> dict:
    data = json.loads(PROFILE.read_text(encoding="utf-8"))
    missing = []
    for path, label in REQUIRED.items():
        cur = data
        for key in path:
            cur = cur.get(key) if isinstance(cur, dict) else None
        if not cur:
            missing.append(label)
    if missing:
        raise SystemExit(f"画像缺必填项：{', '.join(missing)}（改 {PROFILE}）")
    return data


def bullet(items) -> str:
    return "\n".join(f"- {x}" for x in items) if items else "- （未填）"


def render(data: dict, skill: str) -> str:
    inst = data["institution"]
    dev = data.get("devices", {})
    pop = data["population"]
    cad = data["cadence"]
    tone = data.get("tone", {})
    comp = data.get("compliance", {})
    knobs = data.get("knobs", {})

    role_hint = {
        "S1_intake": "受理时用：判断这台设备、这个人群能不能做评估；不该接的直接说明去向。",
        "S2_assess_explain": "解释时用：决定默认给谁看、用什么语气、哪些词不能说、哪些数值要摆出来。",
        "S4_followup": "随访时用：复评节奏与可比性判断都按本机构的实际情况，不套通用建议。",
    }.get(skill, "本机构的实际操作条件。")

    lines = [
        "# 本机构环境画像（自动生成，勿手改）",
        "",
        f"来源：`context_profile.json`（版本 {data.get('profile_version', '?')}，更新于 {data.get('updated_at', '?')}）。",
        f"用途：{role_hint}",
        "",
        "## 机构与设备",
        "",
        f"- 机构：{inst.get('name')}（{inst.get('type')}，{inst.get('region', '地区未填')}）",
        f"- 拍摄设备：{'、'.join(dev.get('capture') or ['未填'])}",
        f"- 机位：{dev.get('mount', '未填')}",
        f"- 现场限制：{'、'.join(dev.get('constraints') or []) or '未填'}",
    ]
    if inst.get("note"):
        lines.append(f"- 备注：{inst['note']}")

    lines += [
        "",
        "## 人群与排除",
        "",
        f"- 主要人群：{'、'.join(pop.get('primary') or [])}",
        f"- 年龄段：{pop.get('age_range', '未填')}",
        f"- 不适合直接做评估：{'、'.join(pop.get('excluded') or []) or '未填'}",
        "",
        "## 随访节奏",
        "",
        f"- 复评间隔：{cad.get('assess_interval_days')} 天；阶段小结：{cad.get('followup_weeks')} 周",
        f"- {cad.get('note', '')}".rstrip(),
        "",
        "## 语气与禁用表述",
        "",
        f"- 默认受众：{tone.get('audience')}",
        f"- 风格：{tone.get('formality', '未填')}",
        "- 禁用词（出现即改口，不要用来描述结果）：",
        bullet(tone.get("taboo_phrases")),
        "- 优先说法：",
        bullet(tone.get("preferred_phrases")),
        "",
        "## 红旗征（安全边界，优先于本文件其它任何内容）",
        "",
        bullet(comp.get("red_flags")),
        "",
        f"- 处理方式：{comp.get('red_flag_action', '建议就医')}",
        "",
        "## 输出开关",
        "",
        f"- 报告默认受众：{knobs.get('report_audience_default', 'layperson')}",
        f"- 是否展示读数表：{'是' if knobs.get('show_raw_table', True) else '否'}",
        f"- 摘要里最多列几个偏离项：{knobs.get('max_deviations_in_summary', 3)}",
        "",
        "## 与 SKILL.md 冲突时",
        "",
        "- 安全边界（红旗征、不诊断、不给治疗方案）**永远以 SKILL.md 与系统提示词为准**，本文件不能放宽。",
        "- 语气、受众、复评节奏、设备条件这类「本地习惯」以本文件为准。",
        "- 阈值与判定口径不在这里：只能来自 `query_criteria`，不要因为本机构习惯去改数。",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skills", nargs="*", default=list(DEFAULT_SKILLS))
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    data = load_profile()
    changed, same = [], []
    for skill in args.skills:
        target = SKILLS / skill / "references" / TARGET_NAME
        text = render(data, skill)
        if target.exists() and target.read_text(encoding="utf-8") == text:
            same.append(skill)
            continue
        changed.append(skill)
        if not args.check:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")

    if args.check:
        print(f"[context] 已同步：{same or '无'}")
        if changed:
            print(f"[context] 需要重渲染：{changed}（跑 python tools/context_profile.py）")
            return 1
        print("[context] 全部与画像一致")
        return 0

    print(f"[context] 写入 {len(changed)} 个技能：{changed or '无变化'}")
    print(f"[context] 已是最新：{same or '无'}")
    print("[context] 下一步：python tools/pack_skills.py && python tools/upload_skills.py --apply")
    return 0


if __name__ == "__main__":
    sys.exit(main())