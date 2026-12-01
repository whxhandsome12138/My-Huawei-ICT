# -*- coding: utf-8 -*-
"""生成智能体图标（512×512 PNG）。

上架时图标是必填项，但仓库里没有品牌素材，所以用 Pillow 画一个简洁的几何图标：
深蓝底 + 白色躯干线（对应「躯干侧倾」这个评估动作）+ 一条侧倾的辅助线。

用法：
    python tools/make_agent_icon.py
    python tools/make_agent_icon.py --out somewhere/icon.png
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageDraw

BG = (23, 43, 77)        # 深蓝
FG = (255, 255, 255)     # 白
ACCENT = (90, 170, 255)  # 浅蓝，画参照竖线
SIZE = 512


def draw_icon(size: int = SIZE) -> Image.Image:
    """画一个「上举持杆 + 躯干侧倾」的火柴人。

    卡片上的图标会缩到 40px 左右，所以只用大块形状：头、躯干、横杆、双臂、双腿，
    加一条浅蓝虚线表示「理想直立位」作为侧倾的参照。不放角度弧——小尺寸下会糊成一团。
    """
    img = Image.new("RGB", (size, size), BG)
    d = ImageDraw.Draw(img)
    s = size / 512.0

    def P(x: float, y: float) -> tuple[float, float]:
        return (x * s, y * s)

    def W(n: int) -> int:
        return max(2, int(n * s))

    # 参照竖线：只画躯干高度，虚线，浅蓝
    x0 = 256
    for y in range(156, 320, 34):
        d.line([P(x0, y), P(x0, y + 18)], fill=ACCENT, width=W(6))

    # 头
    d.ellipse([P(256 - 40, 64), P(256 + 40, 64 + 80)], fill=FG)
    # 躯干：颈 → 髋，向右倾斜
    neck = (256, 152)
    hip = (256 + 34, 322)
    d.line([P(*neck), P(*hip)], fill=FG, width=W(26))
    # 横杆
    d.line([P(256 - 104, 172), P(256 + 104, 172)], fill=FG, width=W(15))
    # 双臂上举
    d.line([P(256 - 104, 172), P(256 - 146, 88)], fill=FG, width=W(15))
    d.line([P(256 + 104, 172), P(256 + 146, 88)], fill=FG, width=W(15))
    # 腿
    d.line([P(*hip), P(256 + 84, 448)], fill=FG, width=W(21))
    d.line([P(*hip), P(256 - 14, 448)], fill=FG, width=W(21))
    return img


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    ap.add_argument("--size", type=int, default=SIZE)
    args = ap.parse_args()

    out = Path(args.out) if args.out else (
        Path(__file__).resolve().parents[1] / "agent" / "dist" / "agent-icon.png")
    out.parent.mkdir(parents=True, exist_ok=True)
    img = draw_icon(args.size)
    img.save(out, "PNG", optimize=True)
    print(f"[ok] {out}  {out.stat().st_size:,} B  {img.size[0]}x{img.size[1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
