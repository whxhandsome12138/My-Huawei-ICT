# -*- coding: utf-8 -*-
"""给一个目录（或几个文件）里的照片/视频逐个跑采集质检，打印读数、判定、以及是哪一项挂的。

自己拍完素材后先用这个看一眼，再决定要不要放进回归集。

用法：
    .venv\\Scripts\\python.exe tools\\score_media.py <目录或文件...> [--json out.json]

注意：必须用 capture_mcp 的 venv 跑（需要 opencv + mediapipe），
系统 Python 里没有 cv2。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "capture_mcp"))
import capture_core as cc  # noqa: E402

IMG = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
VID = {".mp4", ".mov", ".avi", ".mkv", ".webm"}

HEAD = "%-26s %-8s %7s %7s %7s %6s %6s %6s %s" % (
    "file", "verdict", "bright", "sharp", "stab", "cov", "ratio", "dur", "非 pass 项")


def score(p: Path) -> dict:
    r = cc.assess_image(p) if p.suffix.lower() in IMG else cc.assess_video(p)
    m = r["metrics"]
    dur = (r.get("video") or {}).get("duration_s")
    return {
        "file": str(p),
        "verdict": r["verdict"],
        "metrics": m,
        "duration_s": dur,
        "failed": [{"name": c["name"], "level": c["level"], "value": c["value"],
                    "message": c["message"], "suggestion": c["suggestion"]}
                   for c in r["checks"] if c["level"] != "pass"],
        "posture": r.get("posture"),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--json", default=None)
    args = ap.parse_args()

    files: list[Path] = []
    for raw in args.paths:
        p = Path(raw)
        if p.is_dir():
            files += sorted(x for x in p.iterdir()
                            if x.suffix.lower() in IMG | VID)
        elif p.exists():
            files.append(p)
        else:
            print(f"[skip] 不存在：{p}", file=sys.stderr)

    if not files:
        print("没有可打分的素材", file=sys.stderr)
        return 1

    print(HEAD)
    print("-" * len(HEAD))
    rows = []
    for p in files:
        try:
            row = score(p)
        except Exception as exc:  # noqa: BLE001
            print("%-26s ERROR %s: %s" % (p.name, type(exc).__name__, exc))
            continue
        rows.append(row)
        m = row["metrics"]
        bad = ",".join(f"{f['name']}({f['level']})" for f in row["failed"]) or "-"
        print("%-26s %-8s %7s %7s %7s %6s %6s %6s  %s" % (
            p.name, row["verdict"],
            m.get("brightness"), m.get("sharpness"),
            m.get("stability", "-"), m.get("pose_coverage", "-"),
            m.get("frame_height_ratio", "-"),
            row["duration_s"] if row["duration_s"] is not None else "-", bad))

    n_pass = sum(1 for r in rows if r["verdict"] == "pass")
    print(f"\n合计 {len(rows)} 条：pass {n_pass} / warn "
          f"{sum(1 for r in rows if r['verdict'] == 'warn')} / reject "
          f"{sum(1 for r in rows if r['verdict'] == 'reject')}")

    # 每一条非 pass 的整改建议，方便照着重拍
    for r in rows:
        if r["verdict"] == "pass":
            continue
        print(f"\n[{r['verdict']}] {Path(r['file']).name}")
        for f in r["failed"]:
            print(f"  - {f['name']}: {f['message']}")
            print(f"    改法：{f['suggestion']}")

    if args.json:
        Path(args.json).write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n读数已写入 {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
