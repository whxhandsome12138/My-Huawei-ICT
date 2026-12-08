# -*- coding: utf-8 -*-
"""邀请码登录 + 按编号授权的端到端检查（不需要 Nexent，不需要真账本）。

跑法：python repo/tools/auth_smoke.py        # 全绿则打印 PASS，退出码 0
它会在临时目录造一份 accounts.json / reports / owner 表，起一个独立端口的实例，
然后逐条打接口；退出时杀掉子进程、删临时目录。
"""
from __future__ import annotations

import hashlib
import http.cookiejar
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PORT = int(os.environ.get("LYF_SMOKE_PORT") or 9799)
BASE = "http://127.0.0.1:%d" % PORT
CODES = {"卖": "LYF-TEST-CLNC", "管": "LYF-TEST-ADMN"}


def sha(code: str) -> str:
    return hashlib.sha256(code.strip().upper().encode()).hexdigest()


class Client:
    def __init__(self) -> None:
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.opener.addheaders = [("User-Agent", "auth-smoke")]

    def call(self, path: str, data: dict | None = None) -> tuple[int, bytes]:
        raw = None
        headers = {}
        if data is not None:
            raw = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(BASE + path, data=raw, headers=headers)
        try:
            with self.opener.open(req, timeout=15) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def json(self, path: str, data: dict | None = None):
        code, body = self.call(path, data)
        try:
            return code, json.loads(body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return code, {}

    def code_cookie(self) -> str:
        return "; ".join("%s=%s" % (c.name, c.value) for c in self.jar)


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="lyf_auth_"))
    reports = tmp / "reports"
    reports.mkdir()
    (reports / "report_clinician_mine.md").write_text("# 我的\n", encoding="utf-8")
    (reports / "report_clinician_other.md").write_text("# 别人的\n", encoding="utf-8")
    data_dir = tmp / "appdata"
    data_dir.mkdir()
    accounts = {
        "accounts": [
            {"name": "康复师-测试", "code_sha256": sha(CODES["卖"]), "subjects": ["sub-C03"], "role": "clinician"},
            {"name": "管理员-测试", "code_sha256": sha(CODES["管"]), "subjects": [], "role": "admin"},
        ]
    }
    (data_dir / "accounts.json").write_text(json.dumps(accounts, ensure_ascii=False), encoding="utf-8")
    (data_dir / "report_owner.jsonl").write_text(
        json.dumps({"name": "report_clinician_mine.md", "subject_id": "sub-C03", "at": 1}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    env = dict(os.environ)
    env.update(
        {
            "LYF_APP_DATA": str(data_dir),
            "LYF_ACCOUNTS": str(data_dir / "accounts.json"),
            "LYF_REPORTS": str(reports),
            "LYF_UPLOADS": str(tmp / "uploads"),
            "LYF_HISTORY_DB": str(tmp / "none.db"),
            "NO_PROXY": "*",
        }
    )
    proc = subprocess.Popen(
        [sys.executable, str(REPO / "app" / "server.py"), "--host", "127.0.0.1", "--port", str(PORT)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    checks: list[tuple[str, bool, str]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append((name, bool(ok), detail))

    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(BASE + "/api/health", timeout=1)
                break
            except Exception:
                time.sleep(0.25)
        else:
            raise SystemExit("服务没起来")

        c = Client()
        code, body = c.json("/api/reports")
        check("未登录读报告 → 401", code == 401, str(code))

        code, body = c.json("/api/login", {"code": "LYF-NOPE"})
        check("错码 → 401", code == 401, body.get("message", ""))

        code, body = c.json("/api/login", {"code": CODES["卖"].lower()})  # 小写也要认
        check("对码（小写）→ 200 + Cookie", code == 200 and "app_session=" in c.code_cookie(), str(code))

        code, me = c.json("/api/me")
        check("会话里是这个人", code == 200 and me.get("name") == "康复师-测试", json.dumps(me, ensure_ascii=False)[:80])

        code, rows = c.json("/api/reports")
        names = [r["name"] for r in rows.get("items", [])]
        check("列表只给名下报告", code == 200 and names == ["report_clinician_mine.md"], str(names))

        code, _ = c.call("/api/report?name=report_clinician_mine.md")
        check("名下报告可下", code == 200, str(code))

        code, body = c.json("/api/report?name=report_clinician_other.md")
        check("别人报告 → 403", code == 403, body.get("message", "")[:40])

        code, body = c.json("/api/report?name=../../server.py")
        check("目录穿越 → 404", code == 404, str(code))

        code, body = c.json("/api/history?subject_id=sub-OTHER")
        check("越权查时间线 → 403", code == 403, body.get("message", "")[:30])

        code, body = c.json("/api/history?subject_id=sub-C03")
        check("名下编号可查时间线", code == 200, str(code))

        code, due = c.json("/api/due")
        check("到期清单按编号过滤", code == 200 and "items" in due, str(due.get("counts")))

        code, body = c.json("/api/chat", {"query": "hi", "subject_id": "sub-OTHER"})
        check("越权评估 → 403", code == 403, body.get("message", "")[:30])

        code, _ = c.json("/api/upload", None)  # 空体，只要不是 401 就说明过了登录关
        check("登录后上传接口可达", code != 401, str(code))

        c.call("/api/logout", {})
        code, _ = c.json("/api/reports")
        check("登出后 → 401", code == 401, str(code))

        # 篡改 cookie
        c2 = Client()
        c2.jar.set_cookie(
            http.cookiejar.Cookie(
                0, "app_session", "eyJuIjoieCJ9.forged", None, False, "127.0.0.1", False, False,
                "/", True, False, None, True, None, None, {},
            )
        )
        code, _ = c2.json("/api/reports")
        check("伪造签名 → 401", code == 401, str(code))

        # 管理员
        a = Client()
        code, body = a.json("/api/login", {"code": CODES["管"]})
        check("管理员登录", code == 200, str(code))
        code, rows = a.json("/api/reports")
        check("管理员看到全部", code == 200 and len(rows.get("items", [])) == 2, str(len(rows.get("items", []))))
        code, _ = a.call("/api/report?name=report_clinician_other.md")
        check("管理员可取无归属报告", code == 200, str(code))

        # 限速：连错 6 次
        f = Client()
        for _ in range(6):
            code, body = f.json("/api/login", {"code": "LYF-WRONG"})
        check("连错 5 次后 → 429", code == 429, body.get("message", "")[:30])
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(tmp, ignore_errors=True)

    bad = [c for c in checks if not c[1]]
    for name, ok, detail in checks:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, ("  ← " + detail) if detail and not ok else ""))
    print("\n%d/%d" % (len(checks) - len(bad), len(checks)))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())