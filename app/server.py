"""聊愈有方 · 最小 App 后端（标准库实现，单文件可跑）

设计要点（与 docs/APP.md 一致）：
* App 不直连 Nexent：Key 只在这里，客户端拿不到。
* 只做五件事：流式转发对话、上传素材、查账本、取报告、查到期清单。
* 账本直接读本地 SQLite（mcp_server/history.py），不绕 MCP；报告只按白名单文件名回传。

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
                    if piece:
                        yield ("delta", {"text": piece})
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
            if path == "/api/health":
                return self._health()
            if path == "/api/reports":
                limit = int((qs.get("limit") or ["50"])[0])
                return self._json(200, {"items": list_reports(max(1, min(limit, 200)))})
            if path == "/api/report":
                return self._report((qs.get("name") or [""])[0])
            if path == "/api/history":
                return self._history(qs)
            if path == "/api/due":
                return self._json(200, due_summary())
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
            },
        )

    def _report(self, name: str):
        path = report_file(name)
        if path is None:
            return self._json(404, {"message": "报告不存在或文件名不合法"})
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

    def _history(self, qs):
        subject = (qs.get("subject_id") or [""])[0]
        weeks = int((qs.get("weeks") or ["12"])[0])
        if not SUBJECT_RE.match(subject or ""):
            return self._json(400, {"message": "subject_id 只能用字母数字与 _ . -，长度 2–32"})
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
        if u.path == "/api/chat":
            return self._chat()
        if u.path == "/api/upload":
            return self._upload(parse_qs(u.query))
        self._json(404, {"message": "没有这个接口：%s" % u.path})

    def _upload(self, qs):
        name = (qs.get("name") or [""])[0]
        if not name:
            return self._json(400, {"message": "缺少文件名（?name=xxx.mp4）"})
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", name)
        ext = Path(safe).suffix.lower()
        if ext not in ALLOWED_EXT:
            return self._json(400, {"message": "只支持 %s" % "、".join(sorted(ALLOWED_EXT))})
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
        kind = "video" if ext in (".mp4", ".mov", ".m4v") else "image"
        self._json(
            201,
            {
                "path": str(target),
                "name": target.name,
                "bytes": len(raw),
                "kind": kind,
                "hint": "%s 已落盘。让智能体质检时，把 data.path 原样写进提问（服务器本地路径）。" % kind,
            },
        )

    def _chat(self):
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
        if subject:
            query = "（本次对话的受试者编号：%s，仅用于账本，不要复述给用户）\n%s" % (subject, query)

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
                    self._log(query, subject, answer, tools, conversation, time.time() - started)
        except Exception as exc:  # noqa: BLE001
            emit("error", {"message": "%s: %s" % (type(exc).__name__, exc)})

    def _log(self, query, subject, answer, tools, conversation, elapsed) -> None:
        try:
            LOG.parent.mkdir(parents=True, exist_ok=True)
            row = {
                "ts": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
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