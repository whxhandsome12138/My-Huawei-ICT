# -*- coding: utf-8 -*-
"""HTTPS 版端口转发：TLS 在本机终止，明文继续转发给 Nexent。

为什么需要它：
    浏览器只在「安全上下文」（https 或 localhost）里给麦克风。队友用
    http://26.146.64.1:3300 打开时 navigator.mediaDevices 是 undefined，点话筒只会出红叉。
    这个代理把 https://…:3443 解成明文再转给 192.168.138.128:3000，页面与 WebSocket
    （wss://…/api/voice/stt/ws）都走同一条隧道，不需要改 Nexent 任何配置。

为什么还是 TCP 层而不是 HTTP 反代：
    对话是 SSE、语音是 WebSocket，只搬字节才不会断流。

用法：
    python tls_proxy.py                                   # 0.0.0.0:3443 -> 192.168.138.128:3000
    python tls_proxy.py --listen-port 8443
    python tls_proxy.py --cert ..\\tls\\server.crt --key ..\\tls\\server.key
"""
from __future__ import annotations

import argparse
import socket
import socketserver
import ssl
import sys
import time

BUFSIZE = 65536

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        pass


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def lan_ips() -> list[str]:
    ips: set[str] = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return sorted(i for i in ips if not i.startswith("127."))


class Proxy(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        try:
            src = self.request.getpeername()
            peer = f"{src[0]}:{src[1]}"
        except OSError:
            return
        target = self.server.target  # type: ignore[attr-defined]
        try:
            remote = socket.create_connection(target, timeout=10)
        except OSError as e:
            log(f"{peer} 连不上后端 {target[0]}:{target[1]}：{e}")
            self.request.close()
            return
        log(f"{peer} -> {target[0]}:{target[1]}")
        remote.settimeout(None)
        try:
            self.request.settimeout(None)
        except OSError:
            pass

        def pipe(a: socket.socket, b: socket.socket) -> None:
            try:
                while True:
                    data = a.recv(BUFSIZE)
                    if not data:
                        break
                    b.sendall(data)
            except OSError:
                pass
            finally:
                try:
                    b.shutdown(socket.SHUT_WR)
                except OSError:
                    pass

        import threading

        t = threading.Thread(target=pipe, args=(remote, self.request), daemon=True)
        t.start()
        pipe(self.request, remote)
        t.join(timeout=5)
        try:
            remote.close()
        except OSError:
            pass
        try:
            self.request.close()
        except OSError:
            pass


class TLSServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    ctx: ssl.SSLContext

    def get_request(self):  # type: ignore[override]
        sock, addr = super().get_request()
        try:
            return self.ctx.wrap_socket(sock, server_side=True), addr
        except (ssl.SSLError, OSError) as e:
            # 客户端不信任证书、或者拿 http 来打这个端口 —— 属于常见噪声，不当崩溃处理
            log(f"{addr[0]}:{addr[1]} TLS 握手失败：{type(e).__name__}: {e}")
            try:
                sock.close()
            except OSError:
                pass
            raise


def main() -> None:
    here = __import__("pathlib").Path(__file__).resolve().parent
    ap = argparse.ArgumentParser()
    ap.add_argument("--listen-host", default="0.0.0.0")
    ap.add_argument("--listen-port", type=int, default=3443)
    ap.add_argument("--target", default="192.168.138.128:3000", help="host:port")
    ap.add_argument("--cert", default=str((here.parent / "tls" / "server.crt").resolve()))
    ap.add_argument("--key", default=str((here.parent / "tls" / "server.key").resolve()))
    args = ap.parse_args()

    host, _, port = args.target.rpartition(":")
    target = (host, int(port))

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    try:
        ctx.load_cert_chain(args.cert, args.key)
    except FileNotFoundError:
        log(f"证书不存在：{args.cert} / {args.key}")
        log("先生成：python tools\\make_tls_cert.py")
        sys.exit(1)

    with TLSServer((args.listen_host, args.listen_port), Proxy) as srv:
        srv.ctx = ctx
        srv.target = target  # type: ignore[attr-defined]
        print()
        print("  HTTPS 转发已启动（TLS 在本机终止，后端仍是明文）")
        print("  " + "-" * 56)
        print(f"  后端：  {target[0]}:{target[1]}")
        print(f"  本机：  https://127.0.0.1:{args.listen_port}/")
        for ip in lan_ips():
            print(f"  对外：  https://{ip}:{args.listen_port}/")
        print(f"  证书：  {args.cert}")
        print("  " + "-" * 56)
        print("  首次打开浏览器会提示证书不受信任 —— 点「继续访问」，")
        print("  或者双击 deploy/tls/server.cer 安装到「受信任的根证书颁发机构」。")
        print("  Ctrl+C 停止。")
        print()
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            print("\n  已停止。")


if __name__ == "__main__":
    main()