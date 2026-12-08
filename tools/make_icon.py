"""画 App 图标（聊愈有方）。输出到 app/android/res/drawable/ic_launcher.png。

图标只做一次，改配色/形状改这里再跑：
    python tools/make_icon.py
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
APP = HERE.parent / "app"
OUT = APP / "android" / "res" / "drawable" / "ic_launcher.png"

GREEN = (22, 128, 92, 255)
GREEN_DARK = (16, 105, 74, 255)
WHITE = (255, 255, 255, 255)


def rounded(size: int) -> Image.Image:
    scale = 4  # 超采样，边缘不锯齿
    w = size * scale
    img = Image.new("RGBA", (w, w), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, w - 1, w - 1), radius=int(w * 0.22), fill=GREEN)

    # 一条斜向的浅色渐变（用半透明覆盖近似）
    grad = Image.new("RGBA", (w, w), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    for i in range(w):
        alpha = int(38 * (1 - i / w))
        gd.line([(i, 0), (i, w)], fill=(255, 255, 255, alpha))
    img = Image.alpha_composite(img, grad)

    # 对话气泡：圆角矩形 + 小尾巴
    bw, bh = int(w * 0.60), int(w * 0.44)
    bx, by = (w - bw) // 2, int(w * 0.24)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((bx, by, bx + bw, by + bh), radius=int(w * 0.10), fill=WHITE)
    d.polygon(
        [
            (bx + int(bw * 0.28), by + bh - int(w * 0.012)),
            (bx + int(bw * 0.46), by + bh - int(w * 0.012)),
            (bx + int(bw * 0.30), by + bh + int(w * 0.10)),
        ],
        fill=WHITE,
    )

    # 气泡里的声波三竖：高-中-低
    bars = (0.34, 0.52, 0.28)
    cx = bx + int(bw * 0.18)
    for i, h in enumerate(bars):
        bar_w = int(w * 0.055)
        bar_h = int(bh * h)
        x0 = cx + i * int(bw * 0.22)
        y0 = by + (bh - bar_h) // 2
        d.rounded_rectangle((x0, y0, x0 + bar_w, y0 + bar_h), radius=bar_w // 2, fill=GREEN_DARK)

    return img.resize((size, size), Image.LANCZOS)


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    icon = rounded(192)
    icon.save(OUT)
    big = APP / "static" / "icons" / "icon-192.png"
    # 顺手刷新网页版图标，保持同一张
    icon.save(big)
    big512 = APP / "static" / "icons" / "icon-512.png"
    rounded(512).save(big512)
    for p in (OUT, big, big512):
        print("%-70s %7d B" % (p, p.stat().st_size))
    return 0


if __name__ == "__main__":
    sys.exit(main())