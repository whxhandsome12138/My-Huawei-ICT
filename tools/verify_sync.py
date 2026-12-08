# -*- coding: utf-8 -*-
"""本地与云端一致性核查（GitHub API 直连 + 本地 git 对象）。

对比四层：提交 SHA → tree SHA → 递归文件列表 → 逐文件 blob SHA。
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.request import Request, urlopen

REPO = "whxhandsome12138/My-Huawei-ICT"
DEPLOY_DIR = r"E:\study\3u\ICT\test\My-Huawei-ICT"

# 与 repo/tools/mirror_to_deploy.py 的白名单保持一致：部署副本不镜像这些路径，
# 所以比对部署副本时要跳过，否则会永远报差异。
_SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "node_modules",
              "media_share", "release", "secrets", ".github"}
_SKIP_SUFFIX = {".pyc", ".log", ".db", ".db-journal", ".zip"}


def wanted(rel: Path) -> bool:
    if any(part in _SKIP_DIRS for part in rel.parts):
        return False
    if rel.suffix.lower() in _SKIP_SUFFIX:
        return False
    return rel.parts[0] != "data"


def is_deploy(local: str) -> bool:
    return Path(local).resolve() == Path(DEPLOY_DIR).resolve()


def _token_path() -> Path:
    override = os.environ.get("LYF_GH_TOKEN_FILE", "").strip()
    candidates = [Path(override)] if override else []
    candidates += [Path(os.environ.get("TEMP", "")) / "gh_tok.txt",
                   Path(__file__).resolve().parents[1] / "_gh_tok.txt",
                   *([Path(__file__).resolve().parents[2] / "_gh_tok.txt"] if len(Path(__file__).resolve().parents) > 2 else [])]
    for cand in candidates:
        if str(cand) and cand.is_file():
            return cand
    raise SystemExit("找不到 GitHub token：设 LYF_GH_TOKEN_FILE，或放到 %TEMP%\\gh_tok.txt")


TOKEN = _token_path()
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


def blob_sha(data: bytes) -> str:
    """git blob 的 sha1。文本文件按 LF 归一（Windows 检出的 CRLF 不影响比对），二进制原样。"""
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        normalized = data
    else:
        normalized = data.replace(b"\r\n", b"\n")
    header = f"blob {len(normalized)}\0".encode()
    return hashlib.sha1(header + normalized).hexdigest()


def tracked_paths(local: str) -> set[str]:
    raw = subprocess.run(["git", "-C", local, "-c", "core.quotepath=false", "ls-files", "-z"],
                         capture_output=True).stdout
    return {p.decode("utf-8") for p in raw.split(b"\0") if p}


def worktree_shas(local: str, paths: set[str]) -> tuple[dict[str, str], list[str]]:
    """按给定路径读工作区文件算 blob sha；返回 (path -> sha, 磁盘上不存在的路径)。"""
    root = Path(local)
    shas: dict[str, str] = {}
    missing: list[str] = []
    for rel in sorted(paths):
        f = root / rel
        if not f.exists():
            missing.append(rel)
            continue
        shas[rel] = blob_sha(f.read_bytes())
    return shas, missing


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
        status = git(local, "status", "--porcelain")
        tracked = tracked_paths(local)
        paths = set(remote_files) | tracked
        if is_deploy(local):
            # 部署副本按 mirror_to_deploy 的白名单比对：release/.github/data 等本来就不镜像
            paths = {p for p in paths if wanted(Path(p))}
        remote_cmp = {p: s for p, s in remote_files.items() if p in paths}
        local_shas, missing = worktree_shas(local, paths)

        print(f"  HEAD        = {head[:7]}{'' if head == remote_sha else '  （与云端提交号不同属正常：API 推送会重造提交，内容相同即可）'}")
        print(f"  工作区      = {'clean' if not status else f'索引与工作区不同（{len(status.splitlines())} 项；部署副本由 mirror 覆盖，属正常）'}")
        print(f"  磁盘文件数  = {len(local_shas)}（跟踪 {len(tracked)}）")

        only_remote = sorted(set(remote_cmp) - set(local_shas))
        only_local = sorted(set(local_shas) - set(remote_cmp))
        diff = sorted(p for p in set(remote_cmp) & set(local_shas)
                      if remote_cmp[p] != local_shas[p])
        print(f"  仅云端有    = {len(only_remote)}" + (f"  {only_remote[:5]}" if only_remote else ""))
        print(f"  仅本地有    = {len(only_local)}" + (f"  {only_local[:5]}" if only_local else ""))
        print(f"  内容不同    = {len(diff)}" + (f"  {diff[:5]}" if diff else ""))
        if missing:
            print(f"  路径文件缺失 = {len(missing)}  {missing[:5]}")

        same = not only_remote and not only_local and not diff and not missing
        print(f"  结论        = {'一致（按文件内容比对）' if same else '不一致'}")
        ok = ok and same

    print()
    print("=" * 78)
    print("总判定：" + ("两处本地均与云端完全一致" if ok else "存在差异，见上"))
    print("=" * 78)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
