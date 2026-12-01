# -*- coding: utf-8 -*-
"""下载 MediaPipe 姿态模型（两个 .task 文件，合计约 14.5 MB）。

模型是 Google 发布的二进制，不进 Git。首次运行 `capture_core.py` 之前跑一次这个脚本。

用法：
    .venv\\Scripts\\python.exe download_models.py
    .venv\\Scripts\\python.exe download_models.py --force   # 已存在也重下
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

MODELS = {
    "pose_landmarker_full.task": (
        "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
        "pose_landmarker_full/float16/latest/pose_landmarker_full.task",
        9_398_198,
    ),
    "pose_landmarker_lite.task": (
        "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
        "pose_landmarker_lite/float16/latest/pose_landmarker_lite.task",
        5_777_746,
    ),
}

HERE = Path(__file__).resolve().parent
OUT = HERE / "models"


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(name: str, url: str, expect_size: int, force: bool) -> bool:
    dest = OUT / name
    if dest.exists() and not force:
        size = dest.stat().st_size
        if size == expect_size:
            print(f"[skip] {name} 已存在（{size:,} B，sha256 {sha256_of(dest)[:16]}）")
            return True
        print(f"[warn] {name} 大小不符（{size:,} != {expect_size:,}），重新下载")
    print(f"[get ] {name}  <- {url}")
    tmp = dest.with_suffix(dest.suffix + ".part")
    try:
        with urllib.request.urlopen(url, timeout=120) as resp, tmp.open("wb") as fh:
            while True:
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                fh.write(chunk)
    except Exception as exc:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        print(f"[fail] {name}: {exc}", file=sys.stderr)
        return False
    size = tmp.stat().st_size
    if size != expect_size:
        print(f"[fail] {name} 大小不符：{size:,} != {expect_size:,}", file=sys.stderr)
        tmp.unlink(missing_ok=True)
        return False
    tmp.replace(dest)
    print(f"[ok  ] {name}  {size:,} B  sha256 {sha256_of(dest)[:16]}")
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="已存在也重新下载")
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    ok = all(fetch(name, url, size, args.force) for name, (url, size) in MODELS.items())
    if not ok:
        print("\n有模型下载失败。检查网络后重试；也可以手动放到 models\\ 下，"
              "文件名与大小见 models\\README.md。", file=sys.stderr)
        return 1
    print("\n模型齐了。跑一次 selftest_core.py 确认：")
    print("  .venv\\Scripts\\python.exe selftest_core.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
