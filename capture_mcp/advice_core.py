# -*- coding: utf-8 -*-
"""居家版「详细康复建议」的生成内核。

设计边界（重要）
----------------
这份模块**不开处方**：不写动作名、组数、次数、时长、频次。原因是
    1. 没有面诊、没有影像、没有疼痛诱因与禁忌筛查，开剂量是拿人试错；
    2. 项目对外的口径是「有方是方法，不是疗效」，一旦开剂量就变成疗效承诺。
但它必须**足够详细、能照着做**，所以详细体现在四个地方：
    A. 素材怎么改：把每个 warn/reject 拆成一步一步的操作；
    B. 自述怎么读：把用户原话里的关键信息摘出来，说明为什么值得带给康复师；
    C. 面诊前做什么：只给「不会加重病情」的安全事项（不是训练方案）；
    D. 面诊怎么问：给出可以直接照着念的问题清单。

红旗信号单独一节，且优先级最高：命中就不谈素材、不谈建议，先让他就医。
"""
from __future__ import annotations

import re
from typing import Any

# ---------------------------------------------------------------- 素材整改步骤
# 每项：name → (标题, [步骤...])
FIX_STEPS: dict[str, tuple[str, list[str]]] = {
    "brightness": ("光线", [
        "把主要光源放在你和镜头之间，别放在你背后（背光会让人变成剪影）。",
        "白天优先用窗边的自然光，但别正对窗户，让光从侧面 45 度照过来。",
        "晚上只开顶灯不够，加一盏台灯从正面补光；灯不要直射镜头，会起雾。",
        "如果衣服是深色、背景也是深色，换一面浅色墙，人就不会糊成一团。",
    ]),
    "sharpness": ("清晰度", [
        "手机别手持，用支架、靠墙、或者摞几本书垫着，让画面完全静止。",
        "拍之前用手指点一下屏幕上的自己，让手机对焦锁定在你身上。",
        "镜头离你 2–3 米，别贴太近；太近会因为景深不够导致躯干边缘发虚。",
        "擦一下镜头。手机镜头上的指纹是「看着清楚其实糊」最常见的原因。",
        "拍视频时用定时或让家人按开始，避免按下瞬间的手抖。",
    ]),
    "stability": ("稳定性", [
        "手机必须固定：三脚架、靠墙、或者夹在椅背上，不要让人帮你举着。",
        "你自己也要站稳，双脚与肩同宽，动作之间不要挪动脚步。",
        "地面别太滑；地毯或瑜伽垫能减少身体的细微晃动。",
    ]),
    "pose_coverage": ("人体完整度", [
        "退后到画面能装下「头顶到脚踝」，四周各留一拳的余量。",
        "别穿太宽松的衣服，宽大的下摆会把髋部关键点吃掉。",
        "深色衣服配深色背景最难识别，换浅色衣服或浅色背景。",
        "拍摄时不要有别人走进画面，多人会让检测只锁定其中一个人。",
    ]),
    "framing": ("取景距离", [
        "让身体高度占画面高度的 60% 左右：头顶留一点空，脚底留一点空。",
        "镜头高度放在你的胸口或腰部，与身体垂直，不要俯拍或仰拍。",
        "俯拍会让肩线看起来一边高一边低，仰拍会让腿显长、髋线失真。",
    ]),
    "resolution": ("分辨率", [
        "用手机自带的相机 App 拍，别用微信、QQ 的「拍摄」按钮（会压缩）。",
        "设置里选 1080p 或更高；发给我时用「原图/文件」发送，不要用图片消息。",
        "截图不能代替照片，截图会丢掉原始分辨率。",
    ]),
    "duration": ("时长", [
        "录一个完整动作周期就够：站好 → 做 5 次 → 站稳，通常 10–20 秒。",
        "太短（不到 5 秒）看不出重复次数；太长（超过 3 分钟）大部分时间在发呆。",
        "开始录之后先静止 2 秒再动，结束时也静止 2 秒，方便切分。",
    ]),
    "person": ("有没有拍到人", [
        "确认画面里真的有你：很多失败是手机对着天花板或空椅子。",
        "至少让肩和髋同时出现在画面里，这是判断体态的最低要求。",
        "如果只拍到胸以上，往后退；如果只拍到腿，把镜头抬高。",
    ]),
}

# ---------------------------------------------------------------- 自述关键词
# (正则, 标签, 为什么值得跟康复师说)
NARRATIVE_CUES: list[tuple[str, str, str]] = [
    (r"疼|痛|酸痛|刺痛|胀痛", "疼痛",
     "疼痛的位置、出现时机（做动作时/久坐后/晨起）、持续多久，是康复师分型的第一手信息。"),
    (r"麻|木|发麻|刺痛|过电", "麻木或放射感",
     "麻木和放射感提示可能涉及神经，这类信息比「疼」更需要当面查体。"),
    (r"无力|使不上|发软|打软腿", "无力或打软",
     "无力要区分是「不敢用力」还是「真的没力」，这决定训练方向完全相反。"),
    (r"头晕|恶心|眼花|心慌", "头晕或心慌",
     "这类症状在动作中出现时需要先排除心血管与前庭问题，不适合自行训练。"),
    (r"腰|腰椎|下背", "腰部",
     "腰部症状要说明是正中还是偏一侧、弯腰还是后仰时加重。"),
    (r"颈|脖子|肩颈", "颈肩",
     "颈肩症状常与坐姿和呼吸模式相关，康复师会想看你的日常姿势。"),
    (r"膝|膝盖", "膝",
     "膝关节要说明上下楼、蹲起、久坐后起身时哪个更明显。"),
    (r"每天|天天|每周|一日|一日两次", "训练频次",
     "你现在的频次是你自己定的，还是别人给的？这会影响康复师怎么调整。"),
    (r"半年|一年|几个月|多年|很久", "病程长度",
     "病程长短决定是急性期还是慢性期，处理原则不同。"),
    (r"做过手术|手术|开刀", "手术史",
     "手术史属于必须当面确认的禁忌信息。"),
    (r"怀孕|孕", "妊娠",
     "妊娠期的评估与训练有专门禁忌，必须由康复师当面判断。"),
]

# ---------------------------------------------------------------- 红旗信号
RED_FLAGS: list[tuple[str, str]] = [
    (r"大小便|失禁|尿不出|排便", "出现大小便功能改变"),
    (r"会阴|鞍区|裆部.*麻", "鞍区（会阴）麻木"),
    # 口语里很少说「双下肢」，多是「腿越来越没力」「两条腿发软」，
    # 所以这里同时覆盖书面说法和口语说法。
    (r"(两|双).{0,3}腿.{0,6}(无力|没力|发软|不听使唤)|腿.{0,6}(越来越|都|完全).{0,4}(没力|无力)"
     r"|走不了|站不起来|瘫", "下肢无力或无法站立"),
    (r"发烧|发热|高烧", "伴发热"),
    (r"外伤|摔倒|摔了|车祸|撞击|扭伤.*肿", "近期外伤"),
    (r"体重.*下降|瘦了.*斤|消瘦", "不明原因体重下降"),
    (r"夜里.*疼|夜间.*痛|疼.*睡不着", "夜间痛或静息痛"),
    (r"越来越重|加重|恶化|一天比一天差", "症状进行性加重"),
]

SAFE_BEFORE_VISIT = [
    "**别硬扛着练**：疼痛明显的那几天，把动作幅度减小或先停掉，"
    "「疼着练完」不会好得更快，只会让康复师分不清是病情还是训练过量。",
    "**别长时间保持一个姿势**：久坐 40–50 分钟就起来走动 2–3 分钟，"
    "这比任何拉伸都更能减少腰部的持续负荷。",
    "**记录三天**：每天记下「什么时候疼、疼几分（0–10）、做了什么动作、"
    "多久缓解」，面诊时把这张纸给康复师，比口头回忆准得多。",
    "**别自行正骨、别让人踩背、别做大重量硬拉和深蹲**："
    "在没搞清是哪个结构出问题之前，这些动作风险大于收益。",
    "**睡姿和坐姿先别大改**：突然换硬板床或换椅子，很多人反而更疼；"
    "保持能睡着的姿势，等康复师给方案。",
]

ASK_THERAPIST = [
    "我这个症状最可能涉及哪些结构？需要做影像检查吗？",
    "我现在这个阶段是急性期还是慢性期？这决定我该多动还是多休息。",
    "有哪些动作是我**现在绝对不能做**的？（我想知道禁忌，不只是该做什么）",
    "我每天自己练的频次和强度，应该按什么信号来加减？",
    "如果两周后没有好转，或者出现什么情况，我要立刻回来复诊？",
    "我需要改变工作姿势或睡眠姿势吗？具体怎么改？",
]

POSTURE_NOTES = {
    "shoulder_tilt_deg": ("肩线倾斜", 2.0,
                          "肩线左右不等高，可能来自习惯性单侧背包、单侧用力，"
                          "也可能只是拍照时一侧手抬高了。"),
    "hip_tilt_deg": ("髋线倾斜", 2.0,
                     "髋线不等高，常见于单腿站立习惯或长短腿，需要当面量。"),
    "head_lateral_offset_ratio": ("头部横向偏移", 0.06,
                                  "头没有落在两肩正中，可能和颈肩习惯姿势有关。"),
    "trunk_lean_deg": ("躯干侧倾", 2.5,
                       "躯干整体向一侧偏，可能和一侧肌群紧张度不同有关。"),
}


def _hit(patterns: list[tuple[str, str, str]], text: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for pat, label, why in patterns:
        if re.search(pat, text or ""):
            out.append((label, why))
    return out


def red_flags(narrative: str, transcript: str = "") -> list[str]:
    """命中红旗信号时返回描述列表；空列表表示没命中。"""
    text = f"{narrative or ''}\n{transcript or ''}"
    return [label for pat, label in RED_FLAGS if re.search(pat, text)]


def _fix_block(entries: list[dict]) -> list[str]:
    """把 warn/reject 的条目翻成分步操作。"""
    L: list[str] = []
    seen: set[str] = set()
    for e in entries:
        name = e.get("name")
        if e.get("level") == "pass" or name in seen:
            continue
        if name not in FIX_STEPS:
            continue
        seen.add(name)
        title, steps = FIX_STEPS[name]
        L.append(f"**{title}**（当前判定：{e.get('message') or e.get('level')}）")
        L.append("")
        for i, s in enumerate(steps, 1):
            L.append(f"{i}. {s}")
        L.append("")
    return L


def _posture_block(media: list[dict]) -> list[str]:
    """把二维读数翻成「值得让康复师看一眼」的说法，不下诊断。"""
    L: list[str] = []
    for m in media:
        pos = m.get("posture") or {}
        if not pos:
            continue
        hits = []
        for key, (label, th, why) in POSTURE_NOTES.items():
            v = pos.get(key)
            if v is None:
                continue
            if key == "head_lateral_offset_ratio":
                if abs(float(v)) >= th:
                    hits.append((label, v, why))
            elif abs(float(v)) >= th:
                hits.append((label, v, why))
        if not hits:
            L.append("照片里的肩线、髋线、头部位置都在正常范围内，"
                     "没有看到明显的不对称。**这不等于你的动作没问题**，"
                     "只说明从这一张正面照片看不出侧倾。")
            L.append("")
            continue
        L.append("照片里量到这几处不对称，值得让康复师看一眼：")
        L.append("")
        for label, v, why in hits:
            unit = "（占肩宽比例）" if isinstance(v, float) and abs(v) < 1 else "°"
            L.append(f"- **{label}**：{v}{unit}。{why}")
        L.append("")
        L.append("> 这些数字来自**一张照片的二维投影**，只有在「正面、水平、"
                 "与身体等高的机位」下才可比。它和医院里三维动作捕捉量的不是同一个东西，"
                 "**不能拿来当诊断**，只能作为面诊时的一个线索。")
        L.append("")
    return L


def build_advice(entries: list[dict], media: list[dict], narrative: str = "",
                 transcript: str = "", overall: str = "") -> dict[str, Any]:
    """生成居家版的详细建议块。

    返回 {red_flags, fix, posture, cues, safe, ask, priority}
        priority: "urgent"（命中红旗）/ "capture"（素材问题为主）/ "record"（只给了自述）
    """
    flags = red_flags(narrative, transcript)
    cues = _hit(NARRATIVE_CUES, f"{narrative or ''}\n{transcript or ''}")

    if flags:
        priority = "urgent"
    elif any(e.get("level") in ("warn", "reject") for e in entries):
        priority = "capture"
    elif not media:
        priority = "record"
    else:
        priority = "capture"

    return {
        "red_flags": flags,
        "priority": priority,
        "fix": _fix_block(entries),
        "posture": _posture_block(media),
        "cues": [{"label": lb, "why": why} for lb, why in cues],
        "safe": list(SAFE_BEFORE_VISIT),
        "ask": list(ASK_THERAPIST),
    }
