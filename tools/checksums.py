#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""为发行资产生成 / 校验 SHA256 清单（B5 的校验件，只依赖标准库）。

    python tools/checksums.py make   --root dist/data-v1.0 --out dist/data-v1.0/SHA256SUMS.txt
    python tools/checksums.py verify --root dist/data-v1.0 --sums dist/data-v1.0/SHA256SUMS.txt

清单格式与 GNU coreutils 的 sha256sum 一致（两个空格分隔，POSIX 路径），
所以拿 sha256sum -c SHA256SUMS.txt 也能直接校验：

    <sha256>  <relative/path>

规则：
  * 路径按字典序排列，统一用 / 分隔，保证不同机器生成的文件逐字节一致；
  * 默认跳过隐藏文件、__pycache__ 与清单自身；
  * verify 逐条比对，任一不符即以非 0 退出，并列出缺失 / 不符 / 多余三类。
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

BLOCK_SIZE = 1 << 20
SKIP_PARTS = {"__pycache__", ".git", ".pytest_cache"}


def digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(BLOCK_SIZE), b""):
            hasher.update(block)
    return hasher.hexdigest()


def collect(root: Path, sums: Path) -> list[Path]:
    files = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path == sums:
            continue
        relative = path.relative_to(root)
        if any(part in SKIP_PARTS or part.startswith(".") for part in relative.parts):
            continue
        files.append(relative)
    return files


def make(root: Path, sums: Path) -> int:
    files = collect(root, sums)
    if not files:
        print("空目录，没有可校验的文件：" + str(root), file=sys.stderr)
        return 1
    lines = ["%s  %s" % (digest(root / relative), relative.as_posix()) for relative in files]
    sums.parent.mkdir(parents=True, exist_ok=True)
    sums.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("已写出 %s，共 %d 个文件。" % (sums, len(files)))
    return 0


def verify(root: Path, sums: Path) -> int:
    if not sums.is_file():
        print("找不到清单：" + str(sums), file=sys.stderr)
        return 1
    expected = {}
    for number, line in enumerate(sums.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("  ", 1)
        if len(parts) != 2:
            print("第 %d 行格式不对：%s" % (number, line), file=sys.stderr)
            return 1
        expected[parts[1]] = parts[0]

    bad = []
    for relative, want in expected.items():
        path = root / relative
        if not path.is_file():
            bad.append(("缺失", relative, want, "-"))
            continue
        got = digest(path)
        if got != want:
            bad.append(("不符", relative, want, got))
    present = {path.as_posix() for path in collect(root, sums)}
    extra = sorted(present - set(expected))

    for kind, relative, want, got in bad:
        print("%s  %s\n  期望 %s\n  实得 %s" % (kind, relative, want, got))
    for relative in extra:
        print("多余  %s（清单里没有）" % relative)

    if bad or extra:
        print("\n失败：%d 条不通过，%d 个文件不在清单里。" % (len(bad), len(extra)), file=sys.stderr)
        return 1
    print("通过：%d 个文件全部与清单一致。" % len(expected))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 / 校验发行资产的 SHA256 清单")
    parser.add_argument("action", choices=("make", "verify"))
    parser.add_argument("--root", required=True, type=Path, help="资产所在目录")
    parser.add_argument("--sums", type=Path, help="清单路径，默认 <root>/SHA256SUMS.txt")
    arguments = parser.parse_args()
    root = arguments.root.resolve()
    if not root.is_dir():
        parser.error("--root 不是目录：" + str(root))
    sums = (arguments.sums or (root / "SHA256SUMS.txt")).resolve()
    return make(root, sums) if arguments.action == "make" else verify(root, sums)


if __name__ == "__main__":
    sys.exit(main())
