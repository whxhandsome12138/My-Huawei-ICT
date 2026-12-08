# -*- coding: utf-8 -*-
"""取某次 commit 的 CI 结果与失败 job 日志片段。

用法：
  python tools/_ci_log.py <sha> [关键字1 关键字2 ...]
不给关键字时打印失败的 step 名与末尾 40 行。
GitHub 的 job logs 接口是 302 到签名 URL，必须手动跟随后**去掉** Authorization 头。
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO = "whxhandsome12138/My-Huawei-ICT"
API = "https://api.github.com"
_TOKEN_CANDIDATES: list[Path] = []
_override = os.environ.get("LYF_GH_TOKEN_FILE", "").strip()
if _override:
    _TOKEN_CANDIDATES.append(Path(_override))
_TOKEN_CANDIDATES += [Path(os.environ.get("TEMP", "")) / "gh_tok.txt",
                      Path(__file__).resolve().parents[1] / "_gh_tok.txt",
                   *([Path(__file__).resolve().parents[2] / "_gh_tok.txt"] if len(Path(__file__).resolve().parents) > 2 else [])]
TOKEN = ""
for _cand in _TOKEN_CANDIDATES:
    if str(_cand) and _cand.is_file():
        TOKEN = _cand.read_text(encoding="utf-8").strip()
        break
if not TOKEN:
    raise SystemExit("找不到 GitHub token：设 LYF_GH_TOKEN_FILE，或把 token 写到 %TEMP%\\gh_tok.txt")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: D102
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _request(url: str, auth: bool = True) -> urllib.request.Request:
    headers = {"Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28",
               "User-Agent": "ci-log"}
    if auth:
        headers["Authorization"] = f"Bearer {TOKEN}"
    return urllib.request.Request(url, headers=headers)


def call(path: str):
    with urllib.request.urlopen(_request(API + path), timeout=60) as resp:
        return json.loads(resp.read())


def job_log(job_id: int) -> str:
    try:
        with _OPENER.open(_request(f"{API}/repos/{REPO}/actions/jobs/{job_id}/logs"), timeout=60) as resp:
            return resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        if exc.code not in (301, 302, 303, 307, 308):
            raise
        location = exc.headers.get("Location")
        if not location:
            raise
        with urllib.request.urlopen(location, timeout=180) as resp:  # 签名 URL 不能带 Authorization
            return resp.read().decode("utf-8", "replace")


def main(argv: list[str]) -> int:
    sha = argv[0]
    keys = argv[1:]
    runs = call(f"/repos/{REPO}/actions/runs?head_sha={sha}&per_page=5")["workflow_runs"]
    if not runs:
        print("no run for", sha)
        return 2
    run = runs[0]
    print(f"run {run['id']} status={run['status']} conclusion={run['conclusion']} sha={run['head_sha'][:7]}")
    jobs = call(f"/repos/{REPO}/actions/runs/{run['id']}/jobs")["jobs"]
    for job in jobs:
        print(f"  job {job['name']:<18} {job['conclusion']}")
        for st in job.get("steps", []):
            if st.get("conclusion") == "failure":
                print(f"     - FAIL {st['name']}")
    bad = [j for j in jobs if j.get("conclusion") == "failure"]
    if not bad:
        print("all green")
        return 0
    for job in bad:
        log = job_log(job["id"])
        lines = log.splitlines()
        print(f"==== log of {job['name']} ({len(lines)} lines) ====")
        if keys:
            for i, line in enumerate(lines):
                if any(k in line for k in keys):
                    body = line.split("Z ", 1)[-1] if "Z " in line else line
                    print(f"{i:>5}| {body[:500]}")
        else:
            for line in lines[-40:]:
                print(line)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))