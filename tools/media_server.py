# -*- coding: utf-8 -*-
"""只读媒体服务：把 media_share/ 下的图片/视频用 HTTP 暴露给 Nexent 虚拟机。

为什么需要它：
    Nexent 的 analyze_image / analyze_video 只接受 URL（s3:// / http(s)://），
    不接受本机路径。虚拟机（192.168.138.128）看不到宿主机的 F: 盘，
    所以在宿主机起一个只读 HTTP 服务，让虚拟机按 URL 下载。

安全边界：
    - 只读，只服务 media_share/ 目录，不允许 .. 穿越。
    - 只允许白名单扩展名（图片/视频）。
    - 默认只监听 0.0.0.0:9703，局域网可见；不含任何写操作。

用法：
    python tools/media_server.py                 # 0.0.0.0:9703
    python tools/media_server.py --port 9704
"""
from __future__ import annotations

import argparse
import os
import posixpath
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(os.environ.get("MEDIA_ROOT") or (Path(__file__).resolve().parent.parent / "media_share"))

ALLOWED = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".gif": "image/gif",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".avi": "video/x-msvideo",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".ogg": "audio/ogg",
    ".flac": "audio/flac",
    ".pdf": "application/pdf",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "LiaoyuMedia/1.0"

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        print(f"[media] {self.address_string()} {fmt % args}", flush=True)

    def _resolve(self) -> Path | None:
        raw = urllib.parse.urlparse(self.path).path
        rel = posixpath.normpath(urllib.parse.unquote(raw)).lstrip("/")
        if rel.startswith("..") or rel in ("", "."):
            return None
        target = (ROOT / rel).resolve()
        try:
            target.relative_to(ROOT.resolve())
        except ValueError:
            return None
        if not target.is_file():
            return None
        if target.suffix.lower() not in ALLOWED:
            return None
        return target

    def _send_file(self, target: Path, with_body: bool) -> None:
        data = target.read_bytes()
        ctype = ALLOWED[target.suffix.lower()]
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Accept-Ranges", "none")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if with_body:
            self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        if urllib.parse.urlparse(self.path).path == "/health":
            body = b'{"ok":true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        target = self._resolve()
        if target is None:
            self.send_error(404, "not found")
            return
        self._send_file(target, with_body=True)

    def do_HEAD(self) -> None:  # noqa: N802
        target = self._resolve()
        if target is None:
            self.send_error(404, "not found")
            return
        self._send_file(target, with_body=False)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=9703)
    args = ap.parse_args()

    ROOT.mkdir(parents=True, exist_ok=True)
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"[media] root = {ROOT}", flush=True)
    print(f"[media] listen = http://{args.host}:{args.port}/", flush=True)
    print(f"[media] 虚拟机访问 = http://192.168.138.1:{args.port}/<文件名>", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
