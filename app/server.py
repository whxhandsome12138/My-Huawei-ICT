"""聊愈有方 · 最小 App 后端（标准库实现，单文件可跑）

设计要点（与 docs/APP.md 一致）：
* App 不直连 Nexent：Key 只在这里，客户端拿不到。
* 只做五件事：流式转发对话、上传素材、查账本、取报告、查到期清单。
* 账本直接读本地 SQLite（mcp_server/history.py），不绕 MCP；报告只按白名单文件名回传。
* 登录用邀请码（app/data/accounts.json），每个账号只看得见分配给他的受试者编号。

跑法：
    python app/server.py                 # 默认 0.0.0.0:9740
    python app/server.py --port 9741 --open
环境变量：
    NEXENT_BASE   默认 http://127.0.0.1:3300
    NEXENT_API_KEY 或 %TEMP%\nexent_api_key.txt
    LYF_AGENT_NAME 默认 yaoheng_assess
    LYF_REPORTS    默认 <repo>/media_share/reports
    LYF_HISTORY_DB 默认 <repo>/mcp_server/data/history.db
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import time
import uuid
import http.client
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote

import auth  # 邀请码登录与按编号授权，见 app/auth.py
import limits  # 按账号限流、上传配额、磁盘水位，见 app/limits.py
import stt  # 语音转文字（Qwen3-ASR-Flash），见 app/stt.py

try:  # 二维码只有在下载页用得上，缺了不影响其它功能
    import segno
except Exception:  # pragma: no cover
    segno = None

_QR_CACHE: dict[str, bytes] = {}

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
STATIC = HERE / "static"
UPLOAD_DIR = Path(os.environ.get("LYF_UPLOADS") or (REPO / "media_share" / "uploads"))
REPORT_DIR = Path(os.environ.get("LYF_REPORTS") or (REPO / "media_share" / "reports"))
LOG = HERE / "data" / "chat_log.jsonl"

BASE = os.environ.get("NEXENT_BASE", "http://127.0.0.1:3300").rstrip("/")
AGENT = os.environ.get("LYF_AGENT_NAME", "yaoheng_assess")
KEY_FILE = Path(os.environ.get("TEMP") or "/tmp") / "nexent_api_key.txt"

MAX_UPLOAD = 30 * 1024 * 1024
MAX_AUDIO = 12 * 1024 * 1024  # 90 秒 16 kHz 单声道约 2.9 MB，留足余量
ALLOWED_EXT = {".mp4", ".mov", ".m4v", ".jpg", ".jpeg", ".png", ".webp"}
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")
SUBJECT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{1,31}$")


# ---------------------------------------------------------------- 基础设施


def read_key() -> str | None:
    key = (os.environ.get("NEXENT_API_KEY") or "").strip()
    if key:
        return key
    try:
        key = KEY_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return key or None


def history_module():
    """把 mcp_server 加进 sys.path 后导入 history（账本读写只用它的公开函数）。"""
    mcp_dir = str(REPO / "mcp_server")
    if mcp_dir not in sys.path:
        sys.path.insert(0, mcp_dir)
    import history  # noqa: WPS433

    return history


def ledger_path() -> Path:
    env = os.environ.get("LYF_HISTORY_DB")
    if env:
        return Path(env).expanduser().resolve()
    return REPO / "mcp_server" / "data" / "history.db"


def due_summary() -> dict:
    """到期清单：复用 followup_scheduler 的口径，只透出必要字段。"""
    tools_dir = str(REPO / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    import followup_scheduler  # noqa: WPS433

    db = ledger_path()
    if not db.exists():
        return {"available": False, "hint": "账本还没建立（先做一次 record_assessment）", "items": []}
    data = followup_scheduler.build(db)
    items = [
        {
            "subject_id": row["subject_id"],
            "status": row["status"],
            "last_recorded_on": row.get("last_recorded_on"),
            "due_on": row.get("due_on"),
            "days_left": row.get("days_left"),
            "n_records": row.get("n_records"),
        }
        for row in data.get("items", [])
        if row.get("status") in ("overdue", "due_today", "due_soon")
    ]
    cadence = data.get("cadence") or {}
    counts = data.get("counts") or {}
    return {
        "available": True,
        "interval_days": cadence.get("assess_interval_days"),
        "counts": counts,
        "needs_attention": len(items),
        "items": items,
    }


def list_reports(limit: int = 50) -> list[dict]:
    if not REPORT_DIR.exists():
        return []
    rows = []
    for p in REPORT_DIR.iterdir():
        if not p.is_file() or p.suffix.lower() not in (".pdf", ".md"):
            continue
        st = p.stat()
        rows.append(
            {
                "name": p.name,
                "kind": "pdf" if p.suffix.lower() == ".pdf" else "markdown",
                "bytes": st.st_size,
                "mtime": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
            }
        )
    rows.sort(key=lambda r: r["mtime"], reverse=True)
    return rows[:limit]


def report_file(name: str) -> Path | None:
    """只允许 REPORT_DIR 下、名字合法的文件（防目录穿越）。"""
    if not NAME_RE.match(name or ""):
        return None
    path = (REPORT_DIR / name).resolve()
    if path.parent != REPORT_DIR.resolve() or not path.is_file():
        return None
    return path


# ---------------------------------------------------------------- 北向流


def _common_prefix(a: str, b: str) -> int:
    """两个字符串的公共前缀长度。"""
    limit = min(len(a), len(b))
    i = 0
    while i < limit and a[i] == b[i]:
        i += 1
    return i


def stream_chat(query: str, timeout: int):
    """向 Nexent 发起一次对话，逐事件 yield (kind, payload)。"""
    key = read_key()
    if not key:
        raise RuntimeError("没有北向 API Key（设 NEXENT_API_KEY 或写入 %s）" % KEY_FILE)
    u = urlparse(BASE)
    body = json.dumps({"agent_name": AGENT, "query": query}, ensure_ascii=False).encode("utf-8")
    conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=timeout)
    conn.request(
        "POST",
        "/nb/v1/chat/run",
        body=body,
        headers={
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        },
    )
    resp = conn.getresponse()
    if resp.status != 200:
        detail = resp.read().decode("utf-8", "replace")[:300]
        conn.close()
        raise RuntimeError("北向 API 返回 %s：%s" % (resp.status, detail))

    buf = b""
    event = ""
    started = time.time()
    sent = ""  # 已经作为增量发出去的答案，用来把「完整快照」压成增量
    try:
        while True:
            chunk = resp.read1(4096)
            if not chunk:
                break
            buf += chunk
            while b"\n\n" in buf:
                raw, buf = buf.split(b"\n\n", 1)
                lines = raw.decode("utf-8", "replace").splitlines()
                data_line = ""
                ev = event
                for line in lines:
                    if line.startswith("event:"):
                        ev = line[6:].strip()
                    elif line.startswith("data:"):
                        data_line += line[5:].strip()
                event = ""
                if not data_line:
                    continue
                try:
                    payload = json.loads(data_line)
                except json.JSONDecodeError:
                    continue
                kind = ev or payload.get("type") or ""
                if kind == "conversation_created":
                    # Nexent 的实际形状：{"type":"conversation_created","content":{"conversation_id":485}}
                    content = payload.get("content")
                    cid = content.get("conversation_id") if isinstance(content, dict) else None
                    if cid is None:
                        cid = payload.get("conversation_id")
                    if cid is not None:
                        yield ("meta", {"conversation_id": str(cid)})
                elif kind == "tool":
                    name = payload.get("tool_name") or (payload.get("tool") or {}).get("name")
                    if name:
                        yield ("tool", {"name": name})
                elif kind == "final_answer":
                    piece = payload.get("content")
                    if not isinstance(piece, str):
                        piece = payload.get("answer") if isinstance(payload.get("answer"), str) else ""
                    if not piece:
                        continue
                    # Nexent 一次运行会发多段 final_answer，每段都是「到目前为止的完整答案」。
                    # 直接透传会让前端把同一份答案拼成两份，所以这里只发增量。
                    tail = piece[_common_prefix(sent, piece):]
                    if not tail:
                        continue
                    sent = sent + tail
                    yield ("delta", {"text": tail})
    finally:
        conn.close()
        yield ("done", {"elapsed_s": round(time.time() - started, 1)})


# ---------------------------------------------------------------- HTTP


class Handler(BaseHTTPRequestHandler):
    server_version = "LyfApp/0.1"
    protocol_version = "HTTP/1.0"  # 简单：每个响应一个连接，流式不受 keep-alive 影响

    # -- helpers ---------------------------------------------------------
    def log_message(self, fmt, *args):  # 安静一点，只留错误
        if args and str(args[0]).startswith(("4", "5")):
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _json(self, code: int, obj) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _drain(self, cap: int) -> None:
        """把请求体读掉再回绝。不读就关连接，浏览器只会报「网络错误」，看不到我们的说明。"""
        try:
            left = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            left = 0
        if left <= 0 or left > cap:
            self.close_connection = True
            return
        while left > 0:
            chunk = self.rfile.read(min(left, 65536))
            if not chunk:
                break
            left -= len(chunk)

    def _blocked(self, info: dict, body_read: bool = False) -> None:
        """限流/配额拒绝：429 或 507，带 Retry-After。

        `body_read=False` 表示请求体还没读，要先读掉再回绝——否则客户端只会报「网络错误」，
        看不到我们写的这句话。已经用 `_json_body()` 读过体的路径必须传 True，
        不然会在这里等一段永远不会再来的字节，直接把连接挂死。"""
        if not body_read:
            self._drain(MAX_UPLOAD)
        code = int(info.get("code") or 429)
        retry = int(info.get("retry_after") or 0)
        raw = json.dumps(
            {"message": info.get("message") or "稍后再试", "retry_after": retry or None},
            ensure_ascii=False,
        ).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        if retry:
            self.send_header("Retry-After", str(retry))
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(raw)

    def _body(self, limit: int = MAX_UPLOAD) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return b""
        if n > limit:
            raise ValueError("请求体过大")
        return self.rfile.read(n)

    def _json_body(self) -> dict:
        raw = self._body(1 * 1024 * 1024)
        if not raw:
            return {}
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return data

    def _static(self, rel: str, ctype: str) -> None:
        path = (STATIC / rel).resolve()
        if path.parent != STATIC.resolve() or not path.is_file():
            self._json(404, {"message": "找不到页面"})
            return
        raw = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(raw)

    def _apk(self) -> None:
        """发安卓安装包。构建：python tools/build_apk.py（产物在 app/dist/lyf.apk）。"""
        path = HERE / "dist" / "lyf.apk"
        if not path.is_file():
            return self._json(404, {"message": "还没有打包 APK，先在仓库里跑 python tools/build_apk.py"})
        raw = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/vnd.android.package-archive")
        self.send_header("Content-Disposition", 'attachment; filename="lyf.apk"')
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(raw)

    def _qr(self) -> None:
        """手机的下载二维码：把当前 Host 拼出的下载地址画成 PNG（手机扫一下就能装）。"""
        if segno is None:
            return self._json(503, {"message": "没装 segno：python -m pip install segno"})
        host = (self.headers.get("Host") or "127.0.0.1:9740").strip()
        url = "http://%s/apk/lyf.apk" % host
        raw = _QR_CACHE.get(url)
        if raw is None:
            buf = io.BytesIO()
            segno.make(url, error="m").save(buf, kind="png", scale=8, border=2)
            raw = _QR_CACHE[url] = buf.getvalue()
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "public, max-age=600")
        self.end_headers()
        self.wfile.write(raw)

    def _download(self) -> None:
        """手机扫码/输入的下载页。不走登录——装 App 本身不需要权限。"""
        host = (self.headers.get("Host") or "127.0.0.1:9740").strip()
        link = "http://%s/apk/lyf.apk" % host
        size = ""
        apk = HERE / "dist" / "lyf.apk"
        if apk.is_file():
            size = "%.0f KB" % (apk.stat().st_size / 1024.0)
        qr = ""
        if segno is not None:
            qr = ('<div class="box" style="text-align:center">'
                  '<img src="/download/qr.png" alt="下载二维码" width="220" height="220">'
                  '<p class="note" style="margin:8px 0 0">手机连上同一个 Wi-Fi 后扫这张码，直接装</p></div>')
        html = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>装到手机 · 聊愈有方</title>
<style>
body{margin:0;padding:28px 20px 40px;font:16px/1.7 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif;
     color:#1b1b1b;background:#fafaf8;max-width:520px}
h1{font-size:20px;margin:0 0 4px}
p,li{color:#444}
.sub{color:#777;font-size:14px;margin:0 0 22px}
a.btn{display:block;text-align:center;padding:14px;border-radius:12px;background:#16805c;color:#fff;
      text-decoration:none;font-weight:600;margin:18px 0 6px}
a.btn:active{background:#116a4b}
code{background:#f0efec;padding:1px 5px;border-radius:4px;font-size:14px;word-break:break-all}
.box{background:#fff;border:1px solid #e8e6e1;border-radius:14px;padding:16px 18px;margin:16px 0}
ol{padding-left:20px;margin:8px 0}
.note{font-size:14px;color:#666}
</style></head><body>
<h1>聊愈有方 · 安卓 App</h1>
<p class="sub">一个壳，里面就是我们那套界面；不用应用商店，直接装。</p>
<a class="btn" href="/apk/lyf.apk">下载 APK%(size)s</a>
<p class="note">下载地址：<code>%(link)s</code></p>
%(qr)s
<div class="box">
<ol>
  <li>手机连上同一个 Wi-Fi（后端在这台电脑上跑着）。</li>
  <li>点上面的按钮下载，浏览器问「是否安装未知应用」时选允许。</li>
  <li>装完打开，App 会自己连 <code>%(link_base)s</code>；连不上就长按页面空白处 →「换服务器地址」。</li>
  <li>用邀请码登录，编号会按邀请码的授权范围自动带出来。</li>
</ol>
</div>
<p class="note">报告在 App 里直接看：点报告名会下载 PDF 再交给系统阅读器，文件存在 App 自己的目录里，卸载即清。</p>
<p class="note">电脑上想用网页版，直接开 <code>http://%(host)s/</code> 就行，两边是同一套接口。</p>
</body></html>""" % {"size": ("（%s）" % size) if size else "", "link": link,
                       "link_base": "http://" + host, "host": host, "qr": qr}
        raw = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(raw)

    # -- 登录与授权 --------------------------------------------------------

    def _session(self) -> dict | None:
        """从 Cookie 解出会话；签名不对 / 过期都当没登录。"""
        if not hasattr(self, "_sess_cache"):
            raw = None
            for part in (self.headers.get("Cookie") or "").split(";"):
                key, _, value = part.strip().partition("=")
                if key == auth.COOKIE:
                    raw = value
                    break
            self._sess_cache = auth.verify(raw)
        return self._sess_cache

    def _login_required(self) -> None:
        # POST 带体时也要先读掉，否则客户端写一半就被关，只报「网络错误」。
        self._drain(MAX_UPLOAD)
        self._json(401, {"message": "未登录或会话已过期，请用邀请码登录", "login": "/api/login"})

    def _set_cookie(self, value: str, max_age: int) -> None:
        bits = [
            "%s=%s" % (auth.COOKIE, value),
            "Path=/",
            "HttpOnly",
            "SameSite=Lax",
            "Max-Age=%d" % max_age,
        ]
        if (self.headers.get("X-Forwarded-Proto") or "").lower() == "https":
            bits.append("Secure")
        self.send_header("Set-Cookie", "; ".join(bits))

    def _me(self, sess: dict) -> dict:
        return {
            "name": sess["name"],
            "role": sess["role"],
            "admin": auth.is_admin(sess),
            "subjects": sess["subjects"],
            "expires_at": sess["expires_at"],
        }

    def _login(self) -> None:
        ip = self.client_address[0]
        wait = auth.locked(ip)
        if wait > 0:
            return self._json(429, {"message": "试错太多次，%.0f 秒后再试" % wait})
        try:
            data = self._json_body()
        except ValueError as exc:
            return self._json(400, {"message": str(exc)})
        account = auth.login(str(data.get("code") or ""))
        if account is None:
            auth.note_failure(ip)
            return self._json(401, {"message": "邀请码不对"})
        auth.clear_failures(ip)
        token = auth.issue(account)
        sess = auth.verify(token) or {"name": account["name"], "role": account["role"],
                                      "subjects": account["subjects"], "expires_at": 0}
        body = json.dumps(self._me(sess), ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._set_cookie(token, auth.SESSION_TTL)
        self.end_headers()
        self.wfile.write(body)

    def _logout(self) -> None:
        body = b'{"ok": true}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._set_cookie("", 0)
        self.end_headers()
        self.wfile.write(body)

    # -- GET -------------------------------------------------------------
    def do_GET(self):
        u = urlparse(self.path)
        path = u.path
        qs = parse_qs(u.query)
        try:
            if path in ("/", "/index.html"):
                return self._static("index.html", "text/html; charset=utf-8")
            if path == "/app.js":
                return self._static("app.js", "text/javascript; charset=utf-8")
            if path == "/styles.css":
                return self._static("styles.css", "text/css; charset=utf-8")
            if path == "/manifest.webmanifest":
                return self._static("manifest.webmanifest", "application/manifest+json")
            if path == "/sw.js":
                return self._static("sw.js", "text/javascript; charset=utf-8")
            if path.startswith("/icons/"):
                return self._static(path.lstrip("/"), "image/png")
            # 装 App 不需要登录：下载页与安装包都放在鉴权检查之前
            if path in ("/download", "/apk", "/apk/"):
                return self._download()
            if path in ("/download/qr.png", "/download/qr"):
                return self._qr()
            if path in ("/apk/lyf.apk", "/apk/app.apk", "/app.apk"):
                return self._apk()
            if path == "/api/health":
                return self._health()
            if path == "/api/me":
                sess = self._session()
                if sess is None:
                    return self._login_required()
                return self._json(200, self._me(sess))
            sess = self._session()
            if sess is None:
                return self._login_required()
            if path == "/api/reports":
                limit = int((qs.get("limit") or ["50"])[0])
                return self._reports(max(1, min(limit, 200)), sess)
            if path == "/api/report":
                return self._report((qs.get("name") or [""])[0], sess)
            if path == "/api/history":
                return self._history(qs, sess)
            if path == "/api/due":
                return self._due(sess)
            self._json(404, {"message": "没有这个接口：%s" % path})
        except Exception as exc:  # noqa: BLE001 - 单文件服务，出错就回 500
            self._json(500, {"message": "%s: %s" % (type(exc).__name__, exc)})

    def _health(self):
        db = ledger_path()
        n = 0
        if db.exists():
            try:
                import sqlite3

                with sqlite3.connect(str(db)) as conn:
                    n = conn.execute("SELECT COUNT(*) FROM assessments").fetchone()[0]
            except Exception:  # noqa: BLE001
                n = -1
        self._json(
            200,
            {
                "ok": True,
                "agent": AGENT,
                "base": BASE,
                "key_present": bool(read_key()),
                "reports": len(list_reports(1000)),
                "ledger_records": n,
                "upload_dir": str(UPLOAD_DIR),
                "accounts": len(auth.load_accounts()),
                "auth_required": True,
                "stt_key_present": bool(stt.key()),
                "limits": limits.snapshot(),
            },
        )

    def _reports(self, limit: int, sess: dict) -> None:
        owners = auth.owner_map()
        items = []
        for row in list_reports(max(limit * 4, 200)):
            owner = owners.get(row["name"])
            if not (auth.is_admin(sess) or (owner and auth.may_see(sess, owner))):
                continue
            row = dict(row)
            row["subject_id"] = owner
            items.append(row)
        self._json(200, {"items": items[:limit]})

    def _due(self, sess: dict) -> None:
        data = due_summary()
        if not data.get("available"):
            return self._json(200, data)
        items = [it for it in data.get("items", []) if auth.may_see(sess, it.get("subject_id", ""))]
        data = dict(data)
        data["items"] = items
        data["needs_attention"] = len(items)
        data["scope"] = "all" if auth.is_admin(sess) else sess["subjects"]
        self._json(200, data)

    def _report(self, name: str, sess: dict):
        path = report_file(name)
        if path is None:
            return self._json(404, {"message": "报告不存在或文件名不合法"})
        owner = auth.owner_map().get(name)
        if not auth.is_admin(sess):
            if owner is None:
                return self._json(
                    403,
                    {"message": "这份报告没有归属记录，只有管理员能取；请让触发它的对话带上受试者编号"},
                )
            if not auth.may_see(sess, owner):
                return self._json(403, {"message": "这份报告不属于你名下的受试者"})
        raw = path.read_bytes()
        ctype = "application/pdf" if path.suffix.lower() == ".pdf" else "text/markdown; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header(
            "Content-Disposition", 'inline; filename="%s"' % path.name.encode("ascii", "ignore").decode() or "report"
        )
        self.end_headers()
        self.wfile.write(raw)

    def _history(self, qs, sess: dict):
        subject = (qs.get("subject_id") or [""])[0]
        weeks = int((qs.get("weeks") or ["12"])[0])
        if not SUBJECT_RE.match(subject or ""):
            return self._json(400, {"message": "subject_id 只能用字母数字与 _ . -，长度 2–32"})
        if not auth.may_see(sess, subject):
            return self._json(403, {"message": "这个编号不在你的授权范围内"})
        history = history_module()
        db = ledger_path()
        if not db.exists():
            return self._json(200, {"records": [], "changes": [], "hint": "账本还没建立"})
        data = history.history(subject, weeks=max(1, min(weeks, 52)), path=db)
        data["subject_id"] = subject
        return self._json(200, data)

    # -- POST ------------------------------------------------------------
    def do_POST(self):
        u = urlparse(self.path)
        if u.path == "/api/login":
            return self._login()
        if u.path == "/api/logout":
            return self._logout()
        sess = self._session()
        if sess is None:
            return self._login_required()
        if u.path == "/api/chat":
            return self._chat(sess)
        if u.path == "/api/upload":
            return self._upload(parse_qs(u.query), sess)
        if u.path == "/api/stt":
            return self._stt(sess)
        self._drain(MAX_UPLOAD)
        self._json(404, {"message": "没有这个接口：%s" % u.path})

    def _stt(self, sess: dict):
        """整段语音 → 文字。前端（安卓壳）传 16 bit PCM WAV 原始字节。"""
        ok, info = limits.stt_guard(sess["name"])
        if not ok:
            return self._blocked(info)  # 体还没读，_blocked 会按 Content-Length 读掉再回
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype not in ("audio/wav", "audio/x-wav", "audio/wave", "application/octet-stream"):
            self._drain(MAX_AUDIO)
            return self._json(415, {"message": "只收 audio/wav（16 bit PCM）。当前 Content-Type 是 %s。" % (ctype or "空")})
        size = int(self.headers.get("Content-Length") or 0)
        if size <= 0:
            return self._json(411, {"message": "缺少 Content-Length，直接传 WAV 原始字节。"})
        if size > MAX_AUDIO:
            self._drain(MAX_AUDIO)
            return self._json(413, {"message": "一段最多 %d MB（约 90 秒）。" % (MAX_AUDIO // 1024 // 1024)})
        try:
            raw = self._body(MAX_AUDIO)
        except ValueError as exc:
            return self._json(413, {"message": str(exc)})
        try:
            result = stt.transcribe(raw)
        except stt.SttError as exc:
            # 415 格式不对 / 422 没听清 / 429 太频繁 / 502 上游错 / 503 没配置 Key
            return self._json(exc.code, {"message": exc.message})
        except Exception as exc:  # noqa: BLE001 - 兜底，别让一段音频把服务打挂
            return self._json(500, {"message": "%s: %s" % (type(exc).__name__, exc)})
        self._json(200, result)

    def _upload(self, qs, sess: dict):
        name = (qs.get("name") or [""])[0]
        if not name:
            self._drain(MAX_UPLOAD)
            return self._json(400, {"message": "缺少文件名（?name=xxx.mp4）"})
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", name)
        ext = Path(safe).suffix.lower()
        if ext not in ALLOWED_EXT:
            self._drain(MAX_UPLOAD)
            return self._json(400, {"message": "只支持 %s" % "、".join(sorted(ALLOWED_EXT))})
        size = int(self.headers.get("Content-Length") or 0)
        if size <= 0:
            return self._json(411, {"message": "缺少 Content-Length，直接传原始字节即可（30 MB 上限）"})
        if size > MAX_UPLOAD:
            self._drain(0)  # 过大就直接关连接，别为拒绝一个文件再读 30 MB
            return self._json(413, {"message": "超过 %d MB 上限" % (MAX_UPLOAD // 1024 // 1024)})
        ok, info = limits.upload_guard(sess["name"], size)
        if not ok:
            return self._blocked(info)
        try:
            raw = self._body()
        except ValueError as exc:
            return self._json(413, {"message": str(exc)})
        if not raw:
            return self._json(400, {"message": "文件是空的"})
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        target = UPLOAD_DIR / ("%s_%s%s" % (stamp, uuid.uuid4().hex[:6], ext))
        target.write_bytes(raw)
        limits.add_upload(sess["name"], len(raw))
        left = limits.usage(sess["name"])
        kind = "video" if ext in (".mp4", ".mov", ".m4v") else "image"
        self._json(
            201,
            {
                "path": str(target),
                "name": target.name,
                "bytes": len(raw),
                "kind": kind,
                "today_mb": left["mb"],
                "quota_mb": limits.UPLOAD_DAILY_MB,
                "hint": "%s 已落盘。让智能体质检时，把 data.path 原样写进提问（服务器本地路径）。"
                % kind,
            },
        )

    def _chat(self, sess: dict):
        try:
            data = self._json_body()
        except ValueError as exc:
            return self._json(400, {"message": str(exc)})
        query = (data.get("query") or "").strip()
        subject = (data.get("subject_id") or "").strip()
        if not query:
            return self._json(400, {"message": "query 不能为空"})
        if subject and not SUBJECT_RE.match(subject):
            return self._json(400, {"message": "subject_id 只能用字母数字与 _ . -，长度 2–32"})
        if subject and not auth.may_see(sess, subject):
            return self._json(403, {"message": "这个编号不在你的授权范围内"})
        if subject:
            query = "（本次对话的受试者编号：%s，仅用于账本，不要复述给用户）\n%s" % (subject, query)

        ok, info = limits.chat_guard(sess["name"])
        if not ok:
            return self._blocked(info, body_read=True)

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

        def emit(kind: str, payload: dict) -> None:
            chunk = "event: %s\ndata: %s\n\n" % (kind, json.dumps(payload, ensure_ascii=False))
            self.wfile.write(chunk.encode("utf-8"))
            self.wfile.flush()

        started = time.time()
        tools: list[str] = []
        parts: list[str] = []
        conversation = None
        try:
            for kind, payload in stream_chat(query, timeout=300):
                if kind == "meta":
                    conversation = payload.get("conversation_id")
                    emit("meta", {"conversation_id": conversation, "agent": AGENT})
                elif kind == "tool":
                    tools.append(payload["name"])
                    emit("tool", {"name": payload["name"], "n": len(tools)})
                elif kind == "delta":
                    parts.append(payload["text"])
                    emit("delta", {"text": payload["text"]})
                elif kind == "done":
                    answer = "".join(parts).strip()
                    emit(
                        "done",
                        {
                            "elapsed_s": payload.get("elapsed_s"),
                            "chars": len(answer),
                            "tools": tools,
                            "conversation_id": conversation,
                        },
                    )
                    claimed = auth.claim_reports(subject, started, REPORT_DIR) if subject else []
                    if claimed:
                        emit("reports", {"subject_id": subject, "names": claimed})
                    self._log(query, subject, answer, tools, conversation, time.time() - started, sess)
        except Exception as exc:  # noqa: BLE001
            emit("error", {"message": "%s: %s" % (type(exc).__name__, exc)})
        finally:
            limits.chat_release(sess["name"])

    def _log(self, query, subject, answer, tools, conversation, elapsed, sess: dict) -> None:
        try:
            LOG.parent.mkdir(parents=True, exist_ok=True)
            row = {
                "ts": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
                "account": sess["name"],
                "subject_id": subject or None,
                "conversation_id": conversation,
                "tools": tools,
                "chars": len(answer),
                "elapsed_s": round(elapsed, 1),
                "query": query[:200],
            }
            with LOG.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="聊愈有方 · 最小 App 后端")
    ap.add_argument("--host", default=os.environ.get("LYF_APP_HOST", "0.0.0.0"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("LYF_APP_PORT", "9740")))
    ap.add_argument("--open", action="store_true", help="启动后打开浏览器")
    args = ap.parse_args(argv)

    if not (STATIC / "index.html").exists():
        raise SystemExit("找不到 %s，请确认 app/static 完整" % (STATIC / "index.html"))

    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    srv.daemon_threads = True
    url = "http://127.0.0.1:%d/" % args.port
    print("[app] listening on http://%s:%d  (agent=%s base=%s)" % (args.host, args.port, AGENT, BASE))
    print("[app] key_present=%s reports=%s" % (bool(read_key()), len(list_reports(1000))))
    if args.open:
        import webbrowser

        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[app] bye")
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())