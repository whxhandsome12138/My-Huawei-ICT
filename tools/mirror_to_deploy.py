# -*- coding: utf-8 -*-
"""把仓库里的程序文件镜像到本机部署副本（E:\\study\\3u\\ICT\\test\\My-Huawei-ICT）。

只做「覆盖 + 新增」，从不删除部署侧文件——部署侧的账本、报告、上传素材、日志
都只存在于部署副本里，删掉就没了。

用法：
    python tools\\mirror_to_deploy.py            # 同步
    python tools\\mirror_to_deploy.py --check    # 只报告差异，不写
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEPLOY = Path(r"E:\study\3u\ICT\test\My-Huawei-ICT")

SKIP_DIRS = {
    ".git", "__pycache__", ".pytest_cache", "node_modules",
    "media_share", "release", "secrets", ".github",
}
SKIP_SUFFIX = {".pyc", ".log", ".db", ".db-journal", ".zip"}


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def wanted(rel: Path) -> bool:
    if any(part in SKIP_DIRS for part in rel.parts):
        return False
    if rel.suffix.lower() in SKIP_SUFFIX:
        return False
    if rel.parts[0] in ("data",):
        return False
    # app/data 是运行期账本（邀请码、会话、用量、语音 key），只属于部署副本，
    # 从仓库推过去会把线上记录覆盖掉。
    if rel.parts[:2] == ("app", "data"):
        return False
    return True


def main() -> int:
    check = "--check" in sys.argv
    if not DEPLOY.exists():
        print("部署目录不存在：%s" % DEPLOY)
        return 2
    copied = added = same = 0
    rows = []
    for src in sorted(REPO.rglob("*")):
        if not src.is_file():
            continue
        rel = src.relative_to(REPO)
        if not wanted(rel):
            continue
        dst = DEPLOY / rel
        if dst.exists() and sha(src) == sha(dst):
            same += 1
            continue
        if not check:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src.read_bytes())
        if dst.exists():
            copied += 1
            rows.append("updated  %s" % rel)
        else:
            added += 1
            rows.append("added    %s" % rel)
    verb = "would update" if check else "updated"
    print("%s: %d, added: %d, already same: %d, total files: %d"
          % (verb, copied, added, same, copied + added + same))
    for row in rows[:40]:
        print("  " + row)
    if len(rows) > 40:
        print("  ... %d more" % (len(rows) - 40))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())