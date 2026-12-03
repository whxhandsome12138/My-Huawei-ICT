# -*- coding: utf-8 -*-
"""按 Word 最终印刷尺寸（宽 16 cm ≈ 6.3 in）出图，保证图内字号在 6–8 pt 之间可读。

用法（在仓库根目录执行）：
    python tools\\make_figs.py          # 出 fig1–fig3 到 docs/figures/

依赖 tools/kimore_stats.json（由 tools/kimore_stats.py 从 KIMORE 原始包生成）。
"""
import json
import os
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Circle
import numpy as np

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

ROOT = Path(__file__).resolve().parent.parent
OUT = os.environ.get("FIGS_OUT") or str(ROOT / "docs" / "figures")
os.makedirs(OUT, exist_ok=True)

INK = "#1F2328"
GREY = "#6B6F76"
PALE = "#FBEDE9"
RED = "#A63A2B"
DPI = 400


def box(ax, x, y, w, h, text="", fc="#FFFFFF", ec="#CFC9BF", fs=6.4, lw=0.8, tc=INK, r=0.012):
    p = FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={r}",
                       linewidth=lw, edgecolor=ec, facecolor=fc, zorder=2)
    ax.add_patch(p)
    if text:
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs,
                color=tc, zorder=3, linespacing=1.65)


def arrow(ax, xy1, xy2, color=GREY, lw=0.9, ls="-", ms=8):
    ax.add_patch(FancyArrowPatch(xy1, xy2, arrowstyle="-|>", mutation_scale=ms,
                                 color=color, linewidth=lw, linestyle=ls, zorder=1))


# ============================================================ 图 1
fig, ax = plt.subplots(figsize=(6.55, 2.75))
ax.set_xlim(0, 1)
ax.set_ylim(0, 1)
ax.axis("off")

steps = [
    ("01", "数据接入", "Kinect 骨架\n手机视频\n主诉与病史"),
    ("02", "标准化", "滤波与归一\n动作分段\n质量标记"),
    ("03", "评估内核", "PO / CF 特征\n规则 + 模板\n溯源与置信度"),
    ("04", "决策编排", "画像与选动作\n解释与调方案\n质控与转诊"),
    ("05", "进化闭环", "修正归因\n版本化\n回归与灰度"),
]
w, gap, x0 = 0.158, 0.038, 0.014
for i, (num, title, body) in enumerate(steps):
    x = x0 + i * (w + gap)
    ax.add_patch(Circle((x + 0.014, 0.80), 0.013, color=RED, zorder=3))
    ax.text(x + 0.014, 0.80, num, ha="center", va="center", fontsize=4.6,
            color="white", zorder=4, fontweight="bold")
    ax.text(x + 0.030, 0.80, title, ha="left", va="center", fontsize=7.2,
            color=INK, fontweight="bold")
    box(ax, x, 0.40, w, 0.30, body, fs=5.9)
    if i < 4:
        arrow(ax, (x + w + 0.004, 0.55), (x + w + gap - 0.004, 0.55), color=RED, lw=1.0, ms=8)

xr, xc = x0 + 4 * (w + gap) + w / 2, x0 + 2 * (w + gap) + w / 2
ax.plot([xr, xr], [0.40, 0.335], color=RED, lw=0.8, ls=(0, (2.5, 1.6)))
ax.plot([xr, xc], [0.335, 0.335], color=RED, lw=0.8, ls=(0, (2.5, 1.6)))
arrow(ax, (xc, 0.335), (xc, 0.394), color=RED, lw=0.8, ls=(0, (2.5, 1.6)), ms=7)
ax.text((xr + xc) / 2, 0.378, "新版本经回归评测后生效，未过线回滚", ha="center", va="center",
        fontsize=5.8, color=RED)

ax.text(0.5, 0.245, "底座：华为 ModelEngine Nexent（Agent 编排 · MCP 注册 · Skill 管理 · 知识库）",
        ha="center", fontsize=5.8, color=GREY)
ax.text(0.5, 0.155, "数据：KIMORE 公开集（78 名受试者 / 398 段动作 / 治疗师 EAAQ 评分）",
        ha="center", fontsize=5.8, color=GREY)

fig.subplots_adjust(left=0.01, right=0.99, top=0.99, bottom=0.01)
fig.savefig(os.path.join(OUT, "F01_总体架构.png"), dpi=DPI, facecolor="white")
plt.close(fig)

# ============================================================ 图 2
d = json.load(open(ROOT / "tools" / "kimore_stats.json", encoding="utf-8"))
groups = ["Expert", "NotExpert", "BackPain", "Stroke", "Parkinson"]
labels = ["康复专家\n(n=17)", "普通健康\n(n=27)", "腰痛\n(n=8)", "脑卒中\n(n=10)", "帕金森\n(n=16)"]
M = np.array([[d["by_group"][g]["exercises"][f"Ex{i}"]["TS"]["mean"] for i in range(1, 6)] for g in groups])

fig, ax = plt.subplots(figsize=(6.55, 2.95))
x = np.arange(len(groups))
ww = 0.16
colors = ["#243B53", "#4A6B8A", "#A63A2B", "#C08C80", "#D8C4B2"]
for j in range(5):
    ax.bar(x + (j - 2) * ww, M[:, j], ww * 0.88, label=f"动作 {j+1}", color=colors[j],
           edgecolor="white", linewidth=0.4, zorder=3)
ax.set_xticks(x)
ax.set_xticklabels(labels, fontsize=6.4)
ax.set_ylabel("治疗师 cTS 均分（10–50）", fontsize=6.6)
ax.set_ylim(0, 57)
ax.set_yticks([0, 10, 20, 30, 40, 50])
ax.grid(axis="y", color="#E6E2DA", linewidth=0.5, zorder=0)
ax.set_axisbelow(True)
for s in ["top", "right"]:
    ax.spines[s].set_visible(False)
ax.spines["left"].set_color("#B9B4AC")
ax.spines["bottom"].set_color("#B9B4AC")
ax.tick_params(colors=GREY, labelsize=6.2, length=2, width=0.6)
ax.legend(ncol=5, fontsize=5.6, frameon=False, loc="upper center", bbox_to_anchor=(0.5, 1.15),
          handlelength=1.1, handletextpad=0.4, columnspacing=1.2)
for i, v in enumerate(["44.1", "42.0", "35.8", "29.3", "29.0"]):
    ax.text(i, 51.6, v, ha="center", fontsize=6.0, color=RED, fontweight="bold")
ax.text(-0.50, 51.6, "组均值", fontsize=5.6, color=RED, ha="left")
ax.text(1.0, -0.26, "数据：KIMORE 公开集，78 名受试者、398 段动作；cTS 为治疗师 EAAQ 总分",
        transform=ax.transAxes, ha="right", fontsize=5.4, color=GREY)
fig.tight_layout(pad=0.3)
fig.savefig(os.path.join(OUT, "F02_组间梯度.png"), dpi=DPI, facecolor="white")
plt.close(fig)

# ============================================================ 图 3
fig, ax = plt.subplots(figsize=(6.55, 2.95))
ax.set_xlim(0, 1)
ax.set_ylim(0, 1)
ax.axis("off")

bw, bh = 0.278, 0.185
left, mid, right = 0.022, 0.3605, 0.699
top_y, bot_y = 0.615, 0.215

box(ax, left, top_y, bw, bh, "① 评估会话\n骨架 → 分项评分 → 依据链\n置信度不足时明说“不确定”", fs=6.2)
box(ax, mid, top_y, bw, bh, "② 结果解释\n对齐画像与历史曲线\n区分“没做到”与“做代偿了”", fs=6.2)
box(ax, right, top_y, bw, bh, "③ 方案调整\n难度 / 动作组合 / 频次\n给理由，不只给结论", fs=6.2)
box(ax, right, bot_y, bw, bh, "④ 治疗师修正\n改选动作 / 改解释 / 改建议", fs=6.2, fc=PALE, ec=RED, lw=0.9)
box(ax, left, bot_y, bw, bh, "⑤ Skill 与本体沉淀\n条件 · 步骤 · 反例 · 版本号", fs=6.2, fc=PALE, ec=RED, lw=0.9)

arrow(ax, (left + bw + 0.005, top_y + bh / 2), (mid - 0.005, top_y + bh / 2), color=RED, lw=0.9, ms=8)
arrow(ax, (mid + bw + 0.005, top_y + bh / 2), (right - 0.005, top_y + bh / 2), color=RED, lw=0.9, ms=8)
arrow(ax, (right + bw / 2, top_y - 0.005), (right + bw / 2, bot_y + bh + 0.005), color=RED, lw=0.9, ms=8)
arrow(ax, (right - 0.005, bot_y + bh / 2), (left + bw + 0.005, bot_y + bh / 2), color=RED, lw=0.9, ms=8)
arrow(ax, (left + bw / 2, bot_y + bh + 0.005), (left + bw / 2, top_y - 0.005), color=RED, lw=0.9, ms=8)

ax.text(0.5, 0.075, "每一轮只允许“有据可依”的改动：过回归集才发布，不过线就回滚",
        ha="center", fontsize=6.4, color=GREY)

fig.subplots_adjust(left=0.01, right=0.99, top=0.98, bottom=0.02)
fig.savefig(os.path.join(OUT, "F03_进化闭环.png"), dpi=DPI, facecolor="white")
plt.close(fig)
print("ok")
