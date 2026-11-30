# -*- coding: utf-8 -*-
"""从云端克隆一份干净的仓库到本地（HTTPS 被墙时走 SSH 22）。

用法：
    python clone_via_ssh.py [目标目录]

流程：生成临时 ed25519 密钥 → 通过 GitHub API 注册为 deploy key →
GIT_SSH_COMMAND 走 22 端口 clone → 删除 key → 打印结果。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

REPO = "whxhandsome12138/My-Huawei-ICT"
SSH_URL = f"git@github.com:{REPO}.git"
DEFAULT_DEST = r"F:\deepseek-harness\华为ICT\repo"
TOKEN_FILE = Path(os.environ["TEMP"]) / "gh_tok.txt"


def _tok() -> str:
    return TOKEN_FILE.read_text(encoding="ascii").strip()


def gh(path: str, method: str = "GET", body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    req = Request(f"https://api.github.com{path}", data=data, method=method)
    req.add_header("Authorization", f"token {_tok()}")
    req.add_header("Accept", "application/vnd.github+json")
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urlopen(req, timeout=120) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except Exception as exc:  # noqa: BLE001
        code = getattr(exc, "code", 0)
        try:
            payload = json.loads(exc.read().decode())
        except Exception:  # noqa: BLE001
            payload = {"message": str(exc)}
        return code, payload


def main() -> int:
    dest = Path(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_DEST)
    if dest.exists() and any(dest.iterdir()):
        print(f"[跳过] 目标已存在且非空：{dest}")
        return 0

    work = Path(tempfile.mkdtemp(prefix="clonekey_"))
    key = work / "id_ed25519"
    subprocess.run(["ssh-keygen", "-t", "ed25519", "-N", "", "-q", "-f", str(key)], check=True)
    pub = (work / "id_ed25519.pub").read_text().strip()

    code, info = gh(f"/repos/{REPO}/keys", "POST",
                    {"title": f"temp-clone-{os.getpid()}", "key": pub, "read_only": True})
    if code not in (200, 201):
        print(f"[失败] 注册 key：{code} {info.get('message')}")
        return 1
    key_id = info["id"]
    print(f"[ok] 临时 key id={key_id}")

    env = dict(os.environ)
    env["GIT_SSH_COMMAND"] = (
        f'ssh -i "{key}" -o IdentitiesOnly=yes -o StrictHostKeyChecking=no '
        f'-o UserKnownHostsFile=NUL -o ConnectTimeout=30'
    )
    env.pop("HTTP_PROXY", None)
    env.pop("HTTPS_PROXY", None)
    env.pop("http_proxy", None)
    env.pop("https_proxy", None)

    try:
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        dest.parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["git", "clone", "--quiet", SSH_URL, str(dest)],
                           env=env, capture_output=True, text=True)
        if r.returncode != 0:
            print(f"[失败] clone：{r.stderr.strip()[:400]}")
            return 1

        def g(*args: str) -> str:
            return subprocess.run(["git", "-C", str(dest), *args],
                                  env=env, capture_output=True, text=True).stdout.strip()

        print(f"  HEAD   = {g('rev-parse', '--short', 'HEAD')}")
        print(f"  tree   = {g('rev-parse', 'HEAD^{tree}')}")
        print(f"  files  = {len(g('ls-files').splitlines())}")
        print(f"  status = {g('status', '--porcelain') or 'clean'}")
        print(f"[ok] 已克隆到 {dest}")
    finally:
        code, _ = gh(f"/repos/{REPO}/keys/{key_id}", "DELETE")
        print(f"[clean] 删除临时 key -> {code}")
        shutil.rmtree(work, ignore_errors=True)
        nul = dest / "NUL"
        if nul.exists():
            subprocess.run(["cmd", "/c", "del", "/f", "/q", f"\\\\?\\{nul}"],
                           capture_output=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
