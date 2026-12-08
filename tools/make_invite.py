# -*- coding: utf-8 -*-
"""生成一个邀请码，并把它（的哈希）写进 app/data/accounts.json。

用法：
  python repo/tools/make_invite.py --name "康复师-王" --subjects sub-C03 sub-T09
  python repo/tools/make_invite.py --name "研究者-廖" --role admin --write
  python repo/tools/make_invite.py --list          # 看现有账号（只显示姓名/编号/角色）

不发 --write 时只打印一段可以直接粘进 accounts.json 的 JSON；发了就把码写进去。
码只打印这一次：文件里存的是 sha256(code.upper())，丢了只能重发一个新码。
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
APP = REPO / "app"
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

import auth  # noqa: E402

ALPHABET = "ACDEFGHJKLMNPQRTUVWXY34679"  # 去掉 I/O/B/S/Z/0/1/2/5/8，读错、抄错概率低一档


def new_code(groups: int = 2, size: int = 4) -> str:
    parts = ["".join(secrets.choice(ALPHABET) for _ in range(size)) for _ in range(groups)]
    return "LYF-" + "-".join(parts)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="生成邀请码")
    ap.add_argument("--name", help="账号名，如 康复师-王")
    ap.add_argument("--subjects", nargs="*", default=[], help="能看的受试者编号")
    ap.add_argument("--role", default="clinician", choices=("clinician", "admin"))
    ap.add_argument("--write", action="store_true", help="写进 accounts.json（否则只打印）")
    ap.add_argument("--list", action="store_true", help="列出已有账号")
    ap.add_argument("--code", help="指定码（默认随机生成）")
    args = ap.parse_args(argv)

    if args.list:
        rows = auth.load_accounts()
        if not rows:
            print("还没有账号：%s" % auth.ACCOUNTS_FILE)
            return 0
        for row in rows:
            print("%-14s %-10s %s" % (row["name"], row["role"], "、".join(row["subjects"]) or "（无编号）"))
        return 0

    if not args.name:
        ap.error("要么 --list，要么给 --name")

    code = (args.code or new_code()).strip().upper()
    row = {"name": args.name, "subjects": list(args.subjects), "role": args.role}
    entry = dict(row)
    entry["code_sha256"] = auth.code_hash(code)

    if not args.write:
        print("邀请码（只显示这一次）：", code)
        print("粘进 %s 的 accounts 数组：" % auth.ACCOUNTS_FILE)
        print(json.dumps(entry, ensure_ascii=False, indent=2))
        return 0

    auth.ACCOUNTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    if auth.ACCOUNTS_FILE.exists():
        try:
            data = json.loads(auth.ACCOUNTS_FILE.read_text(encoding="utf-8") or "{}")
        except json.JSONDecodeError:
            raise SystemExit("%s 不是合法 JSON，先手工修" % auth.ACCOUNTS_FILE)
    else:
        data = {}
    data.setdefault("accounts", []).append(entry)
    auth.ACCOUNTS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(auth.ACCOUNTS_FILE, 0o600)
    except OSError:
        pass
    print("已写入 %s" % auth.ACCOUNTS_FILE)
    print("邀请码（只显示这一次，请现在抄走）：", code)
    print("能看：%s · 角色：%s" % ("、".join(args.subjects) or "（无编号）", args.role))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())