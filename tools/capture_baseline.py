# -*- coding: utf-8 -*-
"""跑一遍现有素材，打印每条的质检读数与判定，用于确定「成功/失败用例」的实测基线。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "capture_mcp"))
import capture_core as cc  # noqa: E402

FILES = [
    ROOT / "media_share" / "pose_stand.jpg",
    ROOT / "media_share" / "selfie_test.jpg",
    ROOT / "media_share" / "selfie_back_test.jpg",
    ROOT / "media_share" / "frame0.png",
    ROOT / "media_share" / "pose_good.mp4",
    ROOT / "capture_mcp" / "samples" / "uu.mp4",
    ROOT / "capture_mcp" / "samples" / "synth_good.mp4",
    ROOT / "capture_mcp" / "samples" / "synth_dark.mp4",
    ROOT / "capture_mcp" / "samples" / "synth_blur.mp4",
    ROOT / "capture_mcp" / "samples" / "synth_shaky.mp4",
    ROOT / "capture_mcp" / "samples" / "synth_tiny.mp4",
]

HEAD = "%-22s %-8s %7s %7s %7s %6s %6s %6s" % (
    "file", "verdict", "bright", "sharp", "stab", "cov", "ratio", "short")


def main() -> int:
    print(HEAD)
    print("-" * len(HEAD))
    for p in FILES:
        if not p.exists():
            print("%-22s MISSING" % p.name)
            continue
        try:
            r = cc.assess_image(p) if p.suffix.lower() in (".jpg", ".jpeg", ".png") else cc.assess_video(p)
        except Exception as exc:  # noqa: BLE001
            print("%-22s ERROR %s: %s" % (p.name, type(exc).__name__, exc))
            continue
        m = r["metrics"]
        if r["kind"] == "image":
            w, h = r["image"]["width"], r["image"]["height"]
        else:
            w, h = r["video"]["width"], r["video"]["height"]
        short = min(w, h)
        bad = ",".join(c["name"] for c in r["checks"] if c["level"] != "pass") or "-"
        print("%-22s %-8s %7s %7s %7s %6s %6s %6d  %s" % (
            p.name, r["verdict"], m["brightness"], m["sharpness"],
            m.get("stability", "-"), m.get("pose_coverage", "-"),
            m.get("frame_height_ratio", "-"), short, bad))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
