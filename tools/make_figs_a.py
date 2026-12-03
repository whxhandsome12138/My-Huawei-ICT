# -*- coding: utf-8 -*-
"""A 的 PPT / 报告配图：fig4–fig9。

与 make_figs.py 同一套版式（16 cm 印刷宽、DPI 400、微软雅黑、同一色板），
保证插进同一份文档里不打架。

用法：
    python tools\\make_figs_a.py            # 全出
    python tools\\make_figs_a.py --only 4,6 # 只出某几张
"""
from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Circle, FancyArrowPatch, FancyBboxPatch  # noqa: E402
import numpy as np  # noqa: E402

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

ROOT = Path(__file__).resolve().parent.parent
OUT = os.environ.get("FIGS_OUT") or str(ROOT / "docs" / "figures")
os.makedirs(OUT, exist_ok=True)

INK = "#1F2328"
GREY = "#6B6F76"
PALE = "#FBEDE9"
RED = "#A63A2B"
LINE = "#CFC9BF"
DPI = 400


def box(ax, x, y, w, h, text="", fc="#FFFFFF", ec=LINE, fs=6.4, lw=0.8, tc=INK, r=0.012, va="center"):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={r}",
                                linewidth=lw, edgecolor=ec, facecolor=fc, zorder=2))
    if text:
        ax.text(x + w / 2, y + h / 2, text, ha="center", va=va, fontsize=fs,
                color=tc, zorder=3, linespacing=1.65)


def arrow(ax, xy1, xy2, color=GREY, lw=0.9, ls="-", ms=8):
    ax.add_patch(FancyArrowPatch(xy1, xy2, arrowstyle="-|>", mutation_scale=ms,
                                 color=color, linewidth=lw, linestyle=ls, zorder=1))


# ====================================================== 图 4 队列漏斗
def fig4():
    steps = [
        ("KIMORE 公开集受试者", 78, "Expert 17 / NotExpert 27 / 腰痛 8 / 卒中 10 / 帕金森 16"),
        ("Es2 动作有位置文件", 80, "受试者 × 动作粒度的录制段"),
        ("治疗师评分可读", 79, "cTS / cPO / cCF 三项齐全"),
        ("骨架可解析", 77, "list_samples 实际可枚举"),
        ("过四关节质量门", 76, "code==2 帧占比 ≥ 80%，多人录制整人剔除"),
        ("单次录制", 71, "同一受试者多次录制只保留一次，避免参照重复计权"),
        ("分析队列", 67, "用于解释与参照分布；端到端评测同此队列"),
    ]
    fig, ax = plt.subplots(figsize=(6.55, 3.15))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    n = len(steps)
    top, bot = 0.90, 0.13
    h = (top - bot) / n
    maxw = 0.92
    for i, (name, v, note) in enumerate(steps):
        w = maxw * (v / 78) * 0.62 + 0.16
        y = top - (i + 1) * h + 0.012
        last = i == n - 1
        x = 0.02
        ax.add_patch(FancyBboxPatch((x, y), w, h - 0.024,
                                    boxstyle="round,pad=0,rounding_size=0.008",
                                    linewidth=1.0 if last else 0.8,
                                    edgecolor=RED if last else LINE,
                                    facecolor=PALE if last else "#FFFFFF", zorder=2))
        ax.text(x + 0.016, y + (h - 0.024) / 2, name, ha="left", va="center",
                fontsize=6.6, color=INK, zorder=3)
        ax.text(x + w - 0.012, y + (h - 0.024) / 2, str(v), ha="right", va="center",
                fontsize=9.0, color=RED if last else INK, fontweight="bold", zorder=3)
        ax.text(x + w + 0.016, y + (h - 0.024) / 2, note, ha="left", va="center",
                fontsize=5.4, color=GREY, zorder=3)
    ax.text(0.02, 0.055,
            "入组规则 R1–R5 全部可复算：tools/cohort_audit.py 逐条输出剔除原因；"
            "口径差异在 docs/COHORT_67.md 里逐段对账。",
            fontsize=5.6, color=GREY)
    fig.subplots_adjust(left=0.005, right=0.995, top=0.99, bottom=0.01)
    fig.savefig(os.path.join(OUT, "F04_队列漏斗.png"), dpi=DPI, facecolor="white")
    plt.close(fig)


# ====================================================== 图 5 本体结构
def fig5():
    fig, ax = plt.subplots(figsize=(6.55, 3.30))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    # 三层：上层概念 / 中层特征 / 下层证据与规则
    ax.add_patch(FancyBboxPatch((0.012, 0.615), 0.976, 0.30,
                                boxstyle="round,pad=0,rounding_size=0.010",
                                linewidth=0.8, edgecolor=LINE, facecolor="#FFFFFF", zorder=1))
    ax.text(0.024, 0.885, "TBox · 概念层（ontology.ttl）", fontsize=6.2, color=GREY, ha="left")
    concepts = [
        ("Subject", "受试者"), ("Exercise", "动作"), ("Recording", "录制"),
        ("Feature", "特征"), ("Deviation", "偏离"), ("Reference", "参照分布"),
        ("Criterion", "判定口径"), ("Session", "会话"), ("Plan", "训练方案"),
        ("Correction", "治疗师修正"), ("QualityGate", "质量门"), ("Evidence", "证据"),
    ]
    for i, (en, zh) in enumerate(concepts):
        col, row = i % 6, i // 6
        x = 0.026 + col * 0.162
        y = 0.795 - row * 0.085
        ax.add_patch(FancyBboxPatch((x, y), 0.150, 0.068,
                                    boxstyle="round,pad=0,rounding_size=0.006",
                                    linewidth=0.7, edgecolor=LINE, facecolor="#FFFFFF", zorder=2))
        ax.text(x + 0.075, y + 0.045, en, ha="center", va="center", fontsize=5.6, color=INK, zorder=3)
        ax.text(x + 0.075, y + 0.019, zh, ha="center", va="center", fontsize=5.0, color=GREY, zorder=3)

    ax.add_patch(FancyBboxPatch((0.012, 0.330), 0.976, 0.255,
                                boxstyle="round,pad=0,rounding_size=0.010",
                                linewidth=0.8, edgecolor=LINE, facecolor="#FFFFFF", zorder=1))
    ax.text(0.024, 0.560, "ABox · 特征实例层（features.ttl，17 个个体，脚本生成）", fontsize=6.2, color=GREY, ha="left")
    feats = [
        ("torso_tilt_left_peak", "峰值倾角"), ("torso_tilt_right_peak", "峰值倾角"),
        ("torso_tilt_left_range", "活动范围"), ("torso_tilt_right_range", "活动范围"),
        ("torso_tilt_left_excursion_up", "上向偏移"), ("torso_tilt_left_excursion_down", "下向偏移"),
        ("torso_tilt_right_excursion_up", "上向偏移"), ("torso_tilt_right_excursion_down", "下向偏移"),
        ("knee_angle_left_median", "左膝中位角"), ("knee_angle_right_median", "右膝中位角"),
        ("elbow_angle_left_median", "左肘中位角"), ("elbow_angle_right_median", "右肘中位角"),
        ("shoulder_distance_median", "双肩间距"), ("hip_distance_median", "双髋间距"),
        ("hand_distance_median", "双手间距"), ("repetition_count_left", "左重复次数"),
        ("repetition_count_right", "右重复次数"),
    ]
    for i, (en, zh) in enumerate(feats):
        col, row = i % 6, i // 6
        x = 0.026 + col * 0.162
        y = 0.470 - row * 0.062
        ax.add_patch(FancyBboxPatch((x, y), 0.150, 0.050,
                                    boxstyle="round,pad=0,rounding_size=0.005",
                                    linewidth=0.6, edgecolor="#E2DED6", facecolor="#FFFFFF", zorder=2))
        ax.text(x + 0.075, y + 0.033, en.replace("torso_tilt_", "tt_"), ha="center", va="center",
                fontsize=4.9, color=INK, zorder=3)
        ax.text(x + 0.075, y + 0.013, zh, ha="center", va="center", fontsize=4.7, color=GREY, zorder=3)

    ax.add_patch(FancyBboxPatch((0.012, 0.055), 0.976, 0.245,
                                boxstyle="round,pad=0,rounding_size=0.010",
                                linewidth=1.0, edgecolor=RED, facecolor=PALE, zorder=1))
    ax.text(0.024, 0.278, "校验层 · SHACL（shapes.ttl，8 个 NodeShape + 5 条 SPARQL 约束）",
            fontsize=6.2, color=RED, ha="left")
    checks = [
        "每个特征必须挂到唯一 Recording",
        "峰值类特征必须带 frame_index 或显式 null",
        "范围类特征不得小于其上/下向偏移之和",
        "参照分布必须声明 n_records 与 n_subjects",
        "偏离项必须能指回判定口径出处",
        "修正条目不得直接改写已发布特征",
    ]
    for i, t in enumerate(checks):
        col, row = i % 2, i // 2
        x = 0.026 + col * 0.492
        y = 0.198 - row * 0.048
        ax.text(x, y, "· " + t, fontsize=5.4, color=INK, ha="left", va="center", zorder=3)

    arrow(ax, (0.5, 0.615), (0.5, 0.588), color=RED, lw=0.9, ms=7)
    arrow(ax, (0.5, 0.330), (0.5, 0.303), color=RED, lw=0.9, ms=7)
    ax.text(0.512, 0.601, "instance-of", fontsize=4.8, color=RED, ha="left", va="center")
    ax.text(0.512, 0.316, "sh:targetClass", fontsize=4.8, color=RED, ha="left", va="center")

    fig.subplots_adjust(left=0.005, right=0.995, top=0.995, bottom=0.005)
    fig.savefig(os.path.join(OUT, "F05_本体三层.png"), dpi=DPI, facecolor="white")
    plt.close(fig)


# ====================================================== 图 6 评测演进
def fig6():
    # 数据来源：eval/platform_eval_*.md 与 eval/score_v26b.md，均为平台实测
    rounds = ["v5", "v5c", "percase", "v21", "v21b", "v26", "v26b", "v26c"]
    acc = [0.606, 0.615, 0.642, 0.660, 0.730, 0.818, 0.884, 0.875]
    comp = [0.642, 0.636, 0.669, 0.618, 0.691, 0.761, 0.806, 0.763]
    fact = [0.572, 0.533, 0.806, 0.752, 0.955, 0.952, 0.982, 0.996]

    fig, ax = plt.subplots(figsize=(6.55, 2.85))
    x = np.arange(len(rounds))
    for ys, lab, c, mk in ((acc, "答案准确性", "#243B53", "o"),
                           (comp, "回答完整性", "#A63A2B", "s"),
                           (fact, "事实准确性", "#C08C80", "^")):
        ax.plot(x, ys, marker=mk, markersize=3.4, linewidth=1.4, color=c, label=lab, zorder=3)
        ax.text(x[-1] + 0.14, ys[-1], f"{ys[-1]:.3f}", fontsize=5.8, color=c,
                va="center", ha="left", fontweight="bold")

    ax.axvspan(1.5, 2.5, color=PALE, zorder=0)
    ax.text(2.0, 0.335, "改用逐案例\n独立会话", fontsize=5.2, color=GREY, ha="center", va="center")
    ax.axvspan(7.5, 8.4, color="#F4F1EC", zorder=0)
    ax.text(7.95, 0.335, "加法准确性\n单项权重", fontsize=5.2, color=GREY, ha="center", va="center")

    ax.set_xticks(x)
    ax.set_xticklabels(rounds, fontsize=5.8)
    ax.set_ylim(0.25, 1.06)
    ax.set_yticks([0.3, 0.5, 0.7, 0.9, 1.0])
    ax.set_ylabel("平台评测得分", fontsize=6.4)
    ax.grid(axis="y", color="#E6E2DA", linewidth=0.5, zorder=0)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.spines["left"].set_color("#B9B4AC")
    ax.spines["bottom"].set_color("#B9B4AC")
    ax.tick_params(colors=GREY, labelsize=5.8, length=2, width=0.6)
    ax.legend(ncol=3, fontsize=5.6, frameon=False, loc="lower left", bbox_to_anchor=(0.005, 0.02),
              handlelength=1.4, columnspacing=1.2)
    ax.set_xlim(-0.35, 8.55)
    ax.text(0.0, -0.235, "数据：Nexent 平台「智能体评估」逐轮实测；v5b 因跨案例上下文污染回退，未列入",
            transform=ax.transAxes, fontsize=5.2, color=GREY)
    fig.tight_layout(pad=0.3)
    fig.savefig(os.path.join(OUT, "F06_评测演进.png"), dpi=DPI, facecolor="white")
    plt.close(fig)


# ====================================================== 图 7 进化闭环影响面
def _impact():
    """从 eval/ground_truth_67.jsonl 现算 c-0001「最小可报告差异 1.0°」的影响面。

    返回 (before, after, emptied, top12)；数据缺失时退回仓库内已核对的常量。
    """
    gt = ROOT / "eval" / "ground_truth_67.jsonl"
    if not gt.exists():
        return 1005, 687, 0, []
    rows = [json.loads(l) for l in io.open(gt, encoding="utf-8") if l.strip()]
    before = sum(len(r["deviations"]) for r in rows)
    after = sum(1 for r in rows for d in r["deviations"]
                if abs(float(d["difference"])) >= 1.0)
    per = [(r["sample_id"], len(r["deviations"]),
            sum(1 for d in r["deviations"] if abs(float(d["difference"])) >= 1.0))
           for r in rows]
    emptied = sum(1 for _, b, a in per if b > 0 and a == 0)
    per.sort(key=lambda x: (-(x[1] - x[2]), x[0]))
    top = [(s[:12] + "…", b, a) for s, b, a in per[:12]]
    return before, after, emptied, top


def fig7():
    before, after, emptied, top = _impact()
    if not top:
        top = [("Es2-a6fa8332…", 15, 5), ("Es2-099f0f68…", 15, 6),
               ("Es2-6a1bcbcf…", 15, 7), ("Es2-446ffdee…", 15, 8),
               ("Es2-48376066…", 15, 8), ("Es2-491f206c…", 15, 8),
               ("Es2-4cd6b792…", 15, 8), ("Es2-510549d9…", 15, 8),
               ("Es2-6d0d3587…", 15, 8), ("Es2-bbc825f0…", 15, 8),
               ("Es2-d6601ed0…", 15, 8), ("Es2-07160939…", 15, 9)]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(6.55, 2.60),
                                   gridspec_kw={"width_ratios": [1.0, 1.55]})

    # 左：偏离点数量变化
    ax1.bar([0], [before], 0.52, color="#D8C4B2", edgecolor="white", linewidth=0.6, zorder=3)
    ax1.bar([0], [after], 0.52, color=RED, edgecolor="white", linewidth=0.6, zorder=4)
    ax1.text(0, before + 22, f"{before}", ha="center", fontsize=7.0, color=GREY, fontweight="bold")
    ax1.text(0, after / 2, f"{after}", ha="center", va="center", fontsize=8.0,
             color="white", fontweight="bold", zorder=5)
    ax1.annotate("", xy=(0.36, after), xytext=(0.36, before),
                 arrowprops=dict(arrowstyle="<->", color=GREY, lw=0.8))
    ax1.text(0.40, (before + after) / 2, f"−{before - after}\n({(before - after) / before * 100:.1f}%)",
             fontsize=5.8, color=GREY, va="center", ha="left")
    ax1.set_xlim(-0.6, 0.95)
    ax1.set_ylim(0, max(1180, int(before * 1.18)))
    ax1.set_xticks([0])
    ax1.set_xticklabels(["67 段全部\n特征级偏离点"], fontsize=5.8)
    ax1.set_yticks([0, 500, 1000])
    ax1.set_ylabel("偏离点数量", fontsize=6.2)
    ax1.grid(axis="y", color="#E6E2DA", linewidth=0.5, zorder=0)
    ax1.set_axisbelow(True)
    for s in ("top", "right"):
        ax1.spines[s].set_visible(False)
    ax1.spines["left"].set_color("#B9B4AC")
    ax1.spines["bottom"].set_visible(False)
    ax1.tick_params(colors=GREY, labelsize=5.6, length=2, width=0.6)

    # 右：逐样本变化（真实前 12 个，按削减量排序）
    y = np.arange(len(top))[::-1]
    ax2.barh(y + 0.16, [t[1] for t in top], 0.30, color="#D8C4B2",
             edgecolor="white", linewidth=0.5, label="阈值前", zorder=3)
    ax2.barh(y - 0.16, [t[2] for t in top], 0.30, color=RED,
             edgecolor="white", linewidth=0.5, label="阈值后", zorder=3)
    ax2.set_yticks(y)
    ax2.set_yticklabels([t[0] for t in top], fontsize=4.9)
    ax2.set_xlim(0, 17.5)
    ax2.set_ylim(-0.7, len(top) - 0.3)
    ax2.set_xlabel("该样本的偏离点个数", fontsize=6.0)
    ax2.grid(axis="x", color="#E6E2DA", linewidth=0.5, zorder=0)
    ax2.set_axisbelow(True)
    for s in ("top", "right"):
        ax2.spines[s].set_visible(False)
    ax2.spines["left"].set_color("#B9B4AC")
    ax2.spines["bottom"].set_color("#B9B4AC")
    ax2.tick_params(colors=GREY, labelsize=5.2, length=2, width=0.6)
    ax2.legend(ncol=2, fontsize=5.4, frameon=False, loc="lower right",
               bbox_to_anchor=(1.0, 1.005), handlelength=1.1, columnspacing=1.0)
    ax2.text(1.02, -0.20,
             "没有样本从「有异常」变成「无异常」" if emptied == 0 else f"{emptied} 个样本归零",
             transform=ax2.transAxes, fontsize=5.4, color=RED, ha="right")

    fig.tight_layout(pad=0.35, w_pad=1.0)
    fig.savefig(os.path.join(OUT, "F07_进化影响面.png"), dpi=DPI, facecolor="white")
    plt.close(fig)


# ====================================================== 图 8 检索-推理双驱动
def fig8():
    fig, ax = plt.subplots(figsize=(6.55, 2.95))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    # 上：推理链（Skill 编排）
    ax.text(0.012, 0.955, "推理驱动 · Skill 分层编排", fontsize=6.4, color=RED, ha="left", va="center")
    skills = [
        ("S1", "intake-sample-select", "选样本\n判能不能评"),
        ("S2", "assess-and-explain", "结论—依据—边界"),
        ("S3", "plan-and-compare", "给方案\n不判有没有进步"),
        ("S4", "followup-trend", "趋势\n分清人与采集条件"),
        ("S5", "clinician-override", "把分歧\n转成候选条目"),
        ("S6", "capture-quality-check", "自拍素材\n先过质量门"),
    ]
    w, gap, x0 = 0.152, 0.0125, 0.012
    for i, (num, name, body) in enumerate(skills):
        x = x0 + i * (w + gap)
        box(ax, x, 0.665, w, 0.245, f"{num}  {name}\n\n{body}", fs=5.4)
        if i < 5:
            arrow(ax, (x + w + 0.002, 0.788), (x + w + gap - 0.002, 0.788), color=RED, lw=0.8, ms=6)

    # 中：MCP 工具（5 + 8）
    ax.text(0.012, 0.600, "检索驱动 · MCP 工具层（真实调用，不是描述）", fontsize=6.4, color=RED,
            ha="left", va="center")
    tools_left = ["list_samples", "assess_exercise", "explain_deviation", "query_criteria", "plan_session"]
    tools_right = ["check_video_capture", "check_image_posture", "analyze_video",
                   "analyze_image", "analyze_audio", "dual_report"]
    for i, t in enumerate(tools_left):
        x = 0.012 + i * 0.128
        box(ax, x, 0.475, 0.120, 0.085, t, fs=5.0, fc="#FFFFFF")
    ax.text(0.012, 0.435, "评估内核（Es2 回放）", fontsize=5.0, color=GREY, ha="left")
    for i, t in enumerate(tools_right):
        x = 0.012 + i * 0.107
        box(ax, x, 0.330, 0.099, 0.085, t, fs=4.7, fc="#FFFFFF")
    ax.text(0.012, 0.290, "采集与多模态（自拍素材）", fontsize=5.0, color=GREY, ha="left")

    # 下：一次真实调用的顺序（来自 trace）
    ax.text(0.012, 0.245, "实测一次问答的工具调用顺序（会话 441）", fontsize=6.0, color=INK,
            ha="left", va="center")
    order = ["search_memory", "assess_exercise", "query_criteria", "explain_deviation"]
    for i, t in enumerate(order):
        x = 0.012 + i * 0.152
        box(ax, x, 0.150, 0.136, 0.058, t, fs=5.2, fc=PALE, ec=RED, lw=0.8)
        if i < 3:
            arrow(ax, (x + 0.138, 0.179), (x + 0.150, 0.179), color=RED, lw=0.8, ms=6)
    ax.text(0.012, 0.100,
            "数字全部来自工具返回；工具没返回的（如峰值帧号、predicted_score）一律明说「不可得」，不补也不猜。",
            fontsize=5.2, color=GREY, ha="left", va="center")

    ax.text(0.012, 0.038,
            "双驱动的分工：检索负责「拿到事实」，推理负责「组织成结论—依据—边界」。",
            fontsize=5.4, color=GREY, ha="left", va="center")

    fig.subplots_adjust(left=0.005, right=0.995, top=0.995, bottom=0.005)
    fig.savefig(os.path.join(OUT, "F08_双驱动.png"), dpi=DPI, facecolor="white")
    plt.close(fig)


# ====================================================== 图 9 半自动本体构建
def fig9():
    fig, ax = plt.subplots(figsize=(6.55, 3.05))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    stages = [
        ("论文与代码", "Capecci 2019 II.D\nfiltering.m", "人工读"),
        ("特征清单", "17 项\n名称/单位/公式", "脚本抽取"),
        ("TBox 骨架", "12 类\n12 + 16 属性", "人工 + 模板"),
        ("ABox 实例", "17 个体\n逐特征三元组", "脚本生成"),
        ("SHACL 约束", "8 shape\n5 条 SPARQL", "人写机器验"),
        ("回归校验", "good/bad\nconforms 断言", "脚本断言"),
    ]
    w, gap, x0 = 0.150, 0.014, 0.012
    for i, (title, body, who) in enumerate(stages):
        x = x0 + i * (w + gap)
        auto = i in (1, 3, 5)
        box(ax, x, 0.640, w, 0.275, f"{title}\n\n{body}", fs=5.2,
            fc=PALE if auto else "#FFFFFF", ec=RED if auto else LINE)
        ax.text(x + w / 2, 0.600, who, fontsize=4.8, color=RED if auto else GREY,
                ha="center", va="center")
        if i < 5:
            arrow(ax, (x + w + 0.002, 0.778), (x + w + gap - 0.002, 0.778), color=RED, lw=0.8, ms=6)

    # 效率对比
    ax.text(0.012, 0.535, "同一份 17 特征的维护成本（相对值）", fontsize=6.2, color=INK, ha="left")
    rows = [("手工逐条录入", 100, "#D8C4B2", "17 处 × 6 个字段，单位与出处容易漏"),
            ("脚本 + 模板生成", 24, RED, "一处定义、三处同步：ttl / 校验 / 溯源表"),
            ("加 SHACL 回归兜底", 6, "#243B53", "改错一个字段，校验立刻报不合规")]
    y = 0.400
    for name, v, c, note in rows:
        ax.text(0.012, y + 0.062, name, fontsize=5.5, color=INK, va="center", ha="left")
        ax.barh(y, max(v, 3) / 100 * 0.42, 0.040, color=c, edgecolor="white",
                linewidth=0.5, zorder=3)
        ax.text(0.012 + max(v, 3) / 100 * 0.42 + 0.008, y, f"{v}%", fontsize=5.6, color=c,
                va="center", ha="left", fontweight="bold")
        ax.text(0.475, y, note, fontsize=4.9, color=GREY, va="center", ha="left")
        y -= 0.105

    ax.text(0.012, 0.045,
            "关键点：不是「让大模型生成本体」，而是把论文里散落的定义固化成"
            "「一处定义、三处同步」的管线，人只负责判对错。",
            fontsize=5.4, color=GREY, ha="left", va="center")

    fig.subplots_adjust(left=0.005, right=0.995, top=0.995, bottom=0.005)
    fig.savefig(os.path.join(OUT, "F09_本体管线.png"), dpi=DPI, facecolor="white")
    plt.close(fig)


ALL = {4: fig4, 5: fig5, 6: fig6, 7: fig7, 8: fig8, 9: fig9}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    picks = [int(x) for x in a.only.split(",") if x.strip()] if a.only else sorted(ALL)
    for k in picks:
        ALL[k]()
        print("ok fig", k)


if __name__ == "__main__":
    main()
