# -*- coding: utf-8 -*-
"""把本机的素材目录镜像到部署副本的 media_share（只覆盖 + 新增，从不删除）。

代码走 tools\\mirror_to_deploy.py（它故意跳过 media_share，因为部署侧的
reports/、uploads/ 是运行期数据，删掉就没了）。素材反过来：仓库里那份是
权威源，部署侧只是给人下载/演示用，所以单独一个脚本、单向复制。

用法：
    python tools\\mirror_media.py            # 同步 media\\capture_test 等子目录
    python tools\\mirror_media.py --check    # 只报差异
    python tools\\mirror_media.py --only capture_test
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SRC = Path(os.environ.get("LYF_MEDIA_SRC") or (REPO.parent / "media_share"))
DST = Path(os.environ.get("LYF_DEPLOY") or r"E:\study\3u\ICT\test\My-Huawei-ICT") / "media_share"

# 只同步这些子目录（app_shots 之类是聊天截图，按需再开）
DEFAULT_ONLY = ("capture_test",)
SKIP_SUFFIX = {".tmp", ".log", ".pyc"}


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--only", default="", help="逗号分隔的子目录名，默认 capture_test")
    args = ap.parse_args()

    only = [p.strip() for p in (args.only or ",".join(DEFAULT_ONLY)).split(",") if p.strip()]
    if not SRC.is_dir():
        print("源目录不存在：%s" % SRC)
        return 2
    print("源：%s\n目标：%s\n子目录：%s\n" % (SRC, DST, "、".join(only)))

    added = updated = same = 0
    rows = []
    for sub in only:
        root = SRC / sub
        if not root.is_dir():
            print("跳过（源里没有）：%s" % sub)
            continue
        for src in sorted(root.rglob("*")):
            if not src.is_file() or src.suffix.lower() in SKIP_SUFFIX:
                continue
            rel = src.relative_to(SRC)
            dst = DST / rel
            if dst.exists() and dst.stat().st_size == src.stat().st_size and sha(dst) == sha(src):
                same += 1
                continue
            state = "update" if dst.exists() else "add"
            rows.append((state, rel))
            if not args.check:
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(src.read_bytes())
            if state == "add":
                added += 1
            else:
                updated += 1

    for state, rel in rows:
        print(("  更新 " if state == "update" else "  新增 ") + str(rel))
    verb = "待同步" if args.check else "已同步"
    print("\n%s：新增 %d，更新 %d，一致 %d" % (verb, added, updated, same))
    return 0


if __name__ == "__main__":
    sys.exit(main())