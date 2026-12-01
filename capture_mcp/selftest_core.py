# -*- coding: utf-8 -*-
"""采集质检内核的自检：真实负样本 + 合成样本 + 规则引擎单元断言。

用法：python selftest_core.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import capture_core as cc  # noqa: E402

OUT = HERE / "selftest_out"
OUT.mkdir(exist_ok=True)
PASS, FAIL = [], []


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    print(f"{'PASS' if cond else 'FAIL'}  {name}{('  ' + detail) if detail else ''}")


# ---------------------------------------------------------------- 合成素材

def _write(path: Path, frames, fps=25, size=(720, 1280)) -> Path:
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    vw = cv2.VideoWriter(str(path), fourcc, fps, size)
    for f in frames:
        vw.write(f)
    vw.release()
    return path


def make_synthetic() -> dict[str, Path]:
    w, h = 720, 1280
    rng = np.random.default_rng(20261201)
    base = np.full((h, w, 3), 170, dtype=np.uint8)
    # 一个粗糙的人形色块（只为让画面像有主体，不作为可检测的人体）
    cv2.ellipse(base, (360, 360), (90, 110), 0, 0, 360, (90, 90, 95), -1)
    cv2.rectangle(base, (300, 470), (420, 900), (90, 90, 95), -1)
    cv2.rectangle(base, (330, 900), (355, 1180), (90, 90, 95), -1)
    cv2.rectangle(base, (365, 900), (390, 1180), (90, 90, 95), -1)
    n = 300  # 12 秒 @25fps，避免"时长过短"干扰判定

    good = [base.copy() for _ in range(n)]

    dark = [np.clip(base.astype(np.float32) * 0.18, 0, 255).astype(np.uint8) for _ in range(n)]

    blur = [cv2.GaussianBlur(base, (31, 31), 0) for _ in range(n)]

    shaky = []
    for i in range(n):
        dx, dy = int(18 * np.sin(i / 2.0)), int(12 * np.cos(i / 3.0))
        m = np.float32([[1, 0, dx], [0, 1, dy]])
        shaky.append(cv2.warpAffine(base, m, (w, h)))

    noisy = [np.clip(base.astype(np.int16) + rng.normal(0, 26, base.shape), 0, 255).astype(np.uint8)
             for _ in range(n)]

    tiny = [cv2.resize(base, (320, 568)) for _ in range(n)]
    tiny_path = HERE / "samples" / "synth_tiny.mp4"
    _write(tiny_path, tiny, size=(320, 568))

    return {
        "synth_good": _write(HERE / "samples" / "synth_good.mp4", good),
        "synth_dark": _write(HERE / "samples" / "synth_dark.mp4", dark),
        "synth_blur": _write(HERE / "samples" / "synth_blur.mp4", blur),
        "synth_shaky": _write(HERE / "samples" / "synth_shaky.mp4", shaky),
        "synth_noise": _write(HERE / "samples" / "synth_noise.mp4", noisy),
        "synth_tiny": tiny_path,
    }


# ---------------------------------------------------------------- 规则引擎单测

def judge(video=None, brightness=120.0, sharpness=300.0, stability=0.01,
          coverage=0.95, ratio=0.8) -> dict:
    info = video or {"width": 1280, "height": 720, "fps": 25.0, "n_frames": 250, "duration_s": 10.0}
    checks = cc._judge_video(info, brightness, sharpness, stability, coverage, ratio)
    return {"checks": checks, "verdict": cc._verdict(checks)}


def level_of(res: dict, name: str) -> str:
    for c in res["checks"]:
        if c["name"] == name:
            return c["level"]
    return "missing"


def test_rule_engine() -> None:
    ok = judge()
    check("规则：全部合适 → pass", ok["verdict"] == "pass", f"verdict={ok['verdict']}")

    dark = judge(brightness=20.0)
    check("规则：亮度 20 → reject/brightness", dark["verdict"] == "reject" and level_of(dark, "brightness") == "reject")

    dim = judge(brightness=50.0)
    check("规则：亮度 50 → warn/brightness", dim["verdict"] == "warn" and level_of(dim, "brightness") == "warn")

    blow = judge(brightness=245.0)
    check("规则：亮度 245 → reject/brightness", level_of(blow, "brightness") == "reject")

    blur = judge(sharpness=3.0)
    check("规则：清晰度 3 → reject", level_of(blur, "sharpness") == "reject")

    blur_warn = judge(sharpness=12.0)
    check("规则：清晰度 12 → warn", level_of(blur_warn, "sharpness") == "warn")

    dark_soft = judge(brightness=20.0, sharpness=3.0)
    check("规则：过暗时清晰度不判 reject（交给亮度项）",
          level_of(dark_soft, "sharpness") == "warn")

    shake = judge(stability=0.30)
    check("规则：稳定性 0.30 → reject", level_of(shake, "stability") == "reject")

    noperson = judge(coverage=0.10, ratio=None)
    check("规则：无人体 → reject/pose_coverage",
          level_of(noperson, "pose_coverage") == "reject" and noperson["verdict"] == "reject")

    far = judge(coverage=1.0, ratio=0.30)
    check("规则：人太小 → reject/framing", level_of(far, "framing") == "reject")

    low = judge(video={"width": 320, "height": 240, "fps": 25.0, "n_frames": 250, "duration_s": 10.0})
    check("规则：320×240 → reject/resolution", level_of(low, "resolution") == "reject")

    short = judge(video={"width": 1280, "height": 720, "fps": 25.0, "n_frames": 50, "duration_s": 2.0})
    check("规则：2 秒 → reject/duration", level_of(short, "duration") == "reject")

    long_ = judge(video={"width": 1280, "height": 720, "fps": 25.0, "n_frames": 6000, "duration_s": 240.0})
    check("规则：240 秒 → warn/duration", level_of(long_, "duration") == "warn")

    # 图片角度换算
    import math
    a = cc._tilt((0.0, 0.0), (100.0, 0.0))
    b = cc._tilt((0.0, 0.0), (100.0, 100.0))   # y 向下，所以屏幕上「右下」= -45°
    check("角度：水平线 = 0°", abs(a) < 1e-6, f"{a}")
    check("角度：右下 = -45°", abs(b + 45.0) < 1e-6, f"{b}")
    lean = cc._trunk_lean((0, 0), (100, 0), (0, -100), (100, -100))
    check("角度：竖直躯干 = 0°", abs(lean) < 1e-6, f"{lean}")
    # dy=100、dx=100*tan(30°) → 正好 30°
    import math as _m
    _dx = 100.0 * _m.tan(_m.radians(30.0))
    lean2 = cc._trunk_lean((0, 0), (100, 0), (_dx, -100), (100 + _dx, -100))
    check("角度：右倾 = +30°", abs(lean2 - 30.0) < 1e-6, f"{lean2}")


# ---------------------------------------------------------------- 真实素材

def run_real(paths: dict[str, Path]) -> None:
    rows = []
    for name, p in paths.items():
        try:
            r = cc.assess_video(p)
        except Exception as e:  # noqa: BLE001
            print(f"ERROR {name}: {type(e).__name__}: {e}")
            FAIL.append(name)
            continue
        (OUT / f"{name}.json").write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
        m = r["metrics"]
        rows.append((name, r["verdict"], m["brightness"], m["sharpness"],
                     m["stability"], m["pose_coverage"], m["frame_height_ratio"]))
    print("\n素材                  verdict   亮度    清晰度   稳定性  姿态覆盖  人体框高比")
    for row in rows:
        name, verdict, br, sh, st, cov, ratio = row
        print(f"{name:<20} {verdict:<8} {br:<7} {sh:<8} {str(st):<7} {cov:<8} {ratio}")
    return {r[0]: r for r in rows}


def main() -> int:
    print("=== 规则引擎单元断言 ===")
    test_rule_engine()

    print("\n=== 生成合成素材 ===")
    syn = make_synthetic()
    for k, v in syn.items():
        print(f"  {k}: {v.name}  {v.stat().st_size/1024:.0f} KB")

    print("\n=== 真实素材（KIMORE 附带 mp4 + 合成）===")
    paths = {}
    uu = HERE / "samples" / "uu.mp4"
    if uu.exists():
        paths["uu_dark_face"] = uu
    paths.update(syn)
    run_real(paths)

    print(f"\n结果：PASS {len(PASS)} / FAIL {len(FAIL)}")
    if FAIL:
        print("失败项：" + ", ".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
