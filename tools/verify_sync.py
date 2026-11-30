# -*- coding: utf-8 -*-
"""本地与云端一致性核查（GitHub API 直连 + 本地 git 对象）。

对比四层：提交 SHA → tree SHA → 递归文件列表 → 逐文件 blob SHA。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.request import Request, urlopen

REPO = "whxhandsome12138/My-Huawei-ICT"
TOKEN = Path(os.environ["TEMP"]) / "gh_tok.txt"
LOCALS = [
    r"E:\study\3u\ICT\test\My-Huawei-ICT",
    r"F:\deepseek-harness\华为ICT\repo",
]


def gh(path: str) -> dict:
    req = Request(f"https://api.github.com{path}")
    req.add_header("Authorization", f"token {TOKEN.read_text(encoding='ascii').strip()}")
    req.add_header("Accept", "application/vnd.github+json")
    with urlopen(req, timeout=120) as r:
        return json.loads(r.read())


def git(cwd: str, *args: str) -> str:
    env = dict(os.environ)
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        env.pop(k, None)
    env["GIT_PAGER"] = "cat"
    r = subprocess.run(["git", "-C", cwd, "-c", "core.quotepath=false", *args],
                       env=env, capture_output=True)
    return r.stdout.decode("utf-8", errors="replace").strip()


def main() -> int:
    print("=" * 78)
    print("云端（GitHub API 直连）")
    print("=" * 78)
    c = gh(f"/repos/{REPO}/commits/main")
    remote_sha = c["sha"]
    remote_tree = c["commit"]["tree"]["sha"]
    print(f"  main        = {remote_sha}")
    print(f"  tree        = {remote_tree}")
    print(f"  提交信息    = {c['commit']['message'].splitlines()[0]}")
    print(f"  提交时间    = {c['commit']['committer']['date']}")

    tree = gh(f"/repos/{REPO}/git/trees/{remote_tree}?recursive=1")
    if tree.get("truncated"):
        print("  [警告] 文件树被截断")
    remote_files = {t["path"]: t["sha"] for t in tree["tree"] if t["type"] == "blob"}
    print(f"  文件数      = {len(remote_files)}")

    ok = True
    for local in LOCALS:
        print()
        print("=" * 78)
        print(f"本地：{local}")
        print("=" * 78)
        if not (Path(local) / ".git").exists():
            print("  [跳过] 不是 git 仓库")
            ok = False
            continue

        head = git(local, "rev-parse", "HEAD")
        ltree = git(local, "rev-parse", "HEAD^{tree}")
        status = git(local, "status", "--porcelain")
        raw = git(local, "ls-tree", "-r", "HEAD")
        local_files = {}
        for line in raw.splitlines():
            meta, path = line.split("\t", 1)
            local_files[path] = meta.split()[2]

        print(f"  HEAD        = {head[:7]}{'' if head == remote_sha else '  <-- 与云端不同'}")
        print(f"  tree        = {ltree[:12]}{'' if ltree == remote_tree else '  <-- 与云端不同'}")
        print(f"  工作区      = {'clean' if not status else status.replace(chr(10), ' | ')}")
        print(f"  文件数      = {len(local_files)}")

        only_remote = sorted(set(remote_files) - set(local_files))
        only_local = sorted(set(local_files) - set(remote_files))
        diff = sorted(p for p in set(remote_files) & set(local_files)
                      if remote_files[p] != local_files[p])
        print(f"  仅云端有    = {len(only_remote)}" + (f"  {only_remote[:5]}" if only_remote else ""))
        print(f"  仅本地有    = {len(only_local)}" + (f"  {only_local[:5]}" if only_local else ""))
        print(f"  内容不同    = {len(diff)}" + (f"  {diff[:5]}" if diff else ""))

        same = (head == remote_sha and ltree == remote_tree
                and not only_remote and not only_local and not diff and not status)
        print(f"  结论        = {'一致' if same else '不一致'}")
        ok = ok and same

    print()
    print("=" * 78)
    print("总判定：" + ("两处本地均与云端完全一致" if ok else "存在差异，见上"))
    print("=" * 78)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
