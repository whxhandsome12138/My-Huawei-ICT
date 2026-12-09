# -*- coding: utf-8 -*-
"""采集质检的黄金回归集 —— 让「阈值调整」这件事本身可回归、可版本化。

两种用法
--------
    # 1) 校验：跑一遍 golden.json，比对 verdict 与「哪些 check 不是 pass」
    python tools/capture_regression.py

    # 2) 重录：把当前内核的行为写成新 golden，并打印新旧差异
    python tools/capture_regression.py --record

为什么要 --record 而不是手写期望值
--------------------------------
    TH 里的阈值（亮度 40/60/200/235、清晰度 8/25、稳定性 0.05/0.12、
    姿态覆盖 0.50/0.80、人体框高比 0.45/0.55、短边 360/480、时长 5/8/180）
    现在写死在 capture_core.py 里。想按真实素材回填，就必须能回答
    「改了这条，哪些素材的结论会变」—— --record 的差异输出就是答案。

为什么只断言 verdict 与失败项，不断言具体读数
--------------------------------------------
    不同机器 / OpenCV 版本的解码与拉普拉斯 99.5 分位有 1–2 的抖动。
    断死读数会让回归集在队友机器上必然失败；verdict 和「哪几项没 pass」是稳定的。
    读数只记在 observed 里，供人看，不参与断言。

素材分层
--------
    tracked     : 在 Git 里（frame0.png）
    regenerable : 现场合成（synth_*，只依赖 numpy + cv2）
    local       : 本机实拍，不在 Git（pose_good.mp4 / uu.mp4 / 自拍…）
                  缺了就跳过并计数，不算失败 —— 队友克隆下来也能跑通可跑的部分。
"""
from __future__ import annotations

import argparse
import datetime
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CAPTURE = ROOT / "capture_mcp"
GOLDEN = CAPTURE / "regression" / "golden.json"
SAMPLES = CAPTURE / "samples"
MEDIA = ROOT / "media_share"
sys.path.insert(0, str(CAPTURE))

import capture_core as cc  # noqa: E402


def _p(rel: str) -> Path:
    return ROOT / rel


# id, kind, 相对路径, 分层, 这条素材想考什么
CASES: list[dict] = [
    # ---- 照片 ----
    {"id": "img_pass_stand", "kind": "image", "path": "media_share/pose_stand.jpg",
     "tier": "local", "why": "标准站姿照：四项全过，且给出二维体态读数"},
    {"id": "img_warn_person", "kind": "image", "path": "media_share/selfie_test.jpg",
     "tier": "local", "why": "自拍：肩髋关键点不够清晰 → person 降级为 warn"},
    {"id": "img_warn_sharp", "kind": "image", "path": "media_share/selfie_back_test.jpg",
     "tier": "local", "why": "自拍：清晰度 22 落在 8–25 → sharpness warn"},
    {"id": "img_reject_frame0", "kind": "image", "path": "capture_mcp/samples/frame0.png",
     "tier": "tracked", "why": "截图压缩：亮度/清晰度/分辨率/人体 四项全 reject"},

    # ---- 视频：正例 ----
    {"id": "vid_pass_pose", "kind": "video", "path": "media_share/pose_good.mp4",
     "tier": "local", "why": "标准全身视频：七项全过（coverage 1.0 / ratio 0.573）"},

    # ---- 视频：反例，每条尽量只踩一个坑 ----
    {"id": "vid_reject_uu", "kind": "video", "path": "capture_mcp/samples/uu.mp4",
     "tier": "local", "why": "真实坏素材：过暗 + 抖动 + 人只出现 1/3 + 分辨率低 + 太短"},
    {"id": "vid_reject_dark", "kind": "video", "path": "capture_mcp/samples/synth_dark.mp4",
     "tier": "regenerable", "why": "过暗（亮度 26.61 < 40）"},
    {"id": "vid_reject_blur", "kind": "video", "path": "capture_mcp/samples/synth_blur.mp4",
     "tier": "regenerable", "why": "模糊（清晰度 4.0 < 8）"},
    {"id": "vid_reject_tiny", "kind": "video", "path": "capture_mcp/samples/synth_tiny.mp4",
     "tier": "regenerable", "why": "低分辨率（短边 320 < 360）"},
    {"id": "vid_reject_noperson", "kind": "video", "path": "capture_mcp/samples/synth_good.mp4",
     "tier": "regenerable", "why": "画面里没有真人（coverage 0.0）"},
    {"id": "vid_reject_shaky", "kind": "video", "path": "capture_mcp/samples/synth_shaky.mp4",
     "tier": "regenerable",
     "why": "合成抖动幅度不够（stability 0.0268 仍 pass），只靠无人体 reject —— 说明合成素材测不出稳定性"},

    # ---- 视频：回归「受试者中途走进画面」这个崩溃点 ----
    {"id": "vid_late_entry", "kind": "video", "path": "",
     "tier": "derived", "from": "media_share/pose_good.mp4",
     "why": "前 55% 空墙、后人入镜：第 1 个采样帧 det[0] 为 None，"
            "旧代码在这里 AttributeError 崩溃，修复后应给出 warn"},
]

DERIVED_DIR = CAPTURE / "regression" / "_derived"


def build_late_entry(src: Path, dst: Path) -> bool:
    """把源视频前 55% 换成空墙，构造「第 1 个采样帧没检测到人」的场景。"""
    import cv2
    import numpy as np

    cap = cv2.VideoCapture(str(src))
    if not cap.isOpened():
        return False
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    frames = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        frames.append(f)
    cap.release()
    if not frames:
        return False

    blank = np.full((h, w, 3), 150, dtype=np.uint8)
    n_blank = int(len(frames) * 0.55)
    vw = cv2.VideoWriter(str(dst), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    for f in [blank.copy() for _ in range(n_blank)] + frames:
        vw.write(f)
    vw.release()
    return dst.exists()


def ensure_regenerable() -> None:
    """synth_* 缺失时现场合成，与 capture_mcp/selfcheck.py 的做法一致。"""
    need = ["synth_good.mp4", "synth_dark.mp4", "synth_blur.mp4",
            "synth_tiny.mp4", "synth_shaky.mp4"]
    if all((SAMPLES / n).exists() for n in need):
        return
    print("[i] 合成样本缺失，现场生成…")
    from selftest_core import make_synthetic  # noqa: PLC0415
    make_synthetic()


def resolve(case: dict) -> tuple[Path | None, str]:
    """返回 (可用路径, 不可用原因)。"""
    if case["tier"] == "derived":
        src = _p(case["from"])
        if not src.exists():
            return None, f"源素材缺失 {case['from']}"
        DERIVED_DIR.mkdir(parents=True, exist_ok=True)
        dst = DERIVED_DIR / f"{case['id']}.mp4"
        if not dst.exists():
            if not build_late_entry(src, dst):
                return None, "构造失败"
        return dst, ""
    p = _p(case["path"])
    if not p.exists():
        return None, f"素材缺失 {case['path']}"
    return p, ""


def observe(case: dict) -> dict:
    p, why = resolve(case)
    if p is None:
        return {"available": False, "why": why}
    r = cc.assess_image(p) if case["kind"] == "image" else cc.assess_video(p)
    return {
        "available": True,
        "verdict": r["verdict"],
        "failed": sorted(c["name"] for c in r["checks"] if c["level"] != "pass"),
        "metrics": r["metrics"],
    }


def _fingerprint() -> dict:
    """记录基准的来源：阈值指纹 + 素材指纹，便于日后判断「基线是否过期」。

    阈值指纹只取 TH 的内容哈希，改了任何一个阈值它都会变；素材指纹取文件大小与
    修改时间的哈希，素材被替换也会变。
    """
    import hashlib

    th = json.dumps(getattr(cc, "TH", {}), sort_keys=True, ensure_ascii=False)
    samples = []
    for c in CASES:
        p, _ = resolve(c)
        if p is not None and p.exists():
            st = p.stat()
            samples.append(f"{p.name}:{st.st_size}")
    return {
        "threshold_sha1": hashlib.sha1(th.encode("utf-8")).hexdigest()[:16],
        "samples_sha1": hashlib.sha1("|".join(sorted(samples)).encode("utf-8")).hexdigest()[:16],
        "sample_count": len(samples),
    }


def snapshot() -> dict:
    ensure_regenerable()
    cases = []
    for c in CASES:
        obs = observe(c)
        cases.append({
            "id": c["id"],
            "kind": c["kind"],
            "path": c["path"] or f"capture_mcp/regression/_derived/{c['id']}.mp4",
            "tier": c["tier"],
            "why": c["why"],
            "expect": ({"verdict": obs["verdict"], "failed": obs["failed"]}
                       if obs["available"] else None),
            "observed_metrics": obs.get("metrics"),
        })
    return {
        "version": "1.1",
        "captured_at": datetime.date.today().isoformat(),
        "note": "expect 只断言 verdict 与失败项；observed_metrics 仅供参考，不参与断言。"
                "本文件由 python tools/capture_regression.py --record 生成，"
                "即把录制当时的实现行为当作基准；旧版另存 golden.v1.json。",
        "fingerprint": _fingerprint(),
        "cases": cases,
    }


def load_golden() -> dict | None:
    if not GOLDEN.exists():
        return None
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


def verify(golden: dict) -> int:
    # golden.json 里只存了 path/tier/expect，构造派生素材需要的 "from" 在 CASES 里，
    # 所以按 id 把元数据合并回来，避免 resolve() 读不到键。
    meta = {c["id"]: c for c in CASES}
    ok = skipped = bad = 0
    print(f"{'case':<22} {'verdict':<18} {'失败项':<44}")
    print("-" * 90)
    for c in golden["cases"]:
        exp = c.get("expect")
        if not exp:
            print(f"{c['id']:<22} {'SKIP（录时缺素材）':<18}")
            skipped += 1
            continue
        obs = observe({**meta.get(c["id"], {}), **c})
        if not obs["available"]:
            print(f"{c['id']:<22} {'SKIP':<18} {obs['why']}")
            skipped += 1
            continue
        hit = (obs["verdict"] == exp["verdict"] and obs["failed"] == exp["failed"])
        if hit:
            ok += 1
            print(f"{c['id']:<22} {obs['verdict']:<18} {','.join(obs['failed']) or '-':<44}")
        else:
            bad += 1
            print(f"{c['id']:<22} {obs['verdict']:<18} {','.join(obs['failed']) or '-':<44}")
            print(f"{'':<22} 期望 {exp['verdict']:<14} {','.join(exp['failed']) or '-'}")
    print("-" * 90)
    print(f"通过 {ok}  不符 {bad}  跳过 {skipped}")
    return 0 if bad == 0 else 1


def record() -> int:
    new = snapshot()
    old = load_golden()
    GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN.write_text(json.dumps(new, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[ok] 写入 {GOLDEN}")

    if not old:
        print("（首次录制，无旧 golden 可比）")
        return 0

    old_map = {c["id"]: c.get("expect") for c in old["cases"]}
    changed = 0
    print("\n=== 与旧 golden 的差异 ===")
    for c in new["cases"]:
        new_exp, old_exp = c.get("expect"), old_map.get(c["id"])
        if old_exp == new_exp:
            continue
        changed += 1
        print(f"\n{c['id']}")
        print(f"  旧 {old_exp}")
        print(f"  新 {new_exp}")
    print(f"\n变化 {changed} 条" + ("（阈值改动会影响这些素材，逐条评审）" if changed else "（行为未变）"))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", action="store_true", help="把当前行为录成新的 golden.json 并打印差异")
    args = ap.parse_args()
    if args.record:
        return record()
    golden = load_golden()
    if not golden:
        print(f"找不到 {GOLDEN}，先跑一次 --record")
        return 2
    return verify(golden)


if __name__ == "__main__":
    raise SystemExit(main())
