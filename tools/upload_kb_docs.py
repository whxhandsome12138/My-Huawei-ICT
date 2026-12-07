"""把仓库里的文档传进 Nexent 的知识库（index），并等索引完成。

Nexent v2.5 的知识库 = 一个 ES 索引（名字形如 ``1-c2ddf4...``），文档流程是：
    POST /api/file/upload       （multipart，destination=minio，folder=knowledge_base）
    POST /api/indices/{index}/documents   （或 /api/file/process）
    GET  /api/indices/{index}/files       （轮询 status=COMPLETED 与 chunk_count）

用法::

    python repo/tools/upload_kb_docs.py --list
    python repo/tools/upload_kb_docs.py --index 1-c2ddf4f4... docs/FEATURES.md ontology/README.md
    python repo/tools/upload_kb_docs.py --index ... --search "躯干侧倾阈值"

默认读环境变量 ``NEXENT_BASE``（默认 http://127.0.0.1:3300）与
``NEXENT_EMAIL`` / ``NEXENT_PASSWORD``（默认 evalbot 的开发者账号）。
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import mimetypes
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = os.environ.get("NEXENT_BASE", "http://127.0.0.1:3300").rstrip("/")
EMAIL = os.environ.get("NEXENT_EMAIL", "evalbot.liaoyu@gmail.com")
PASSWORD = os.environ.get("NEXENT_PASSWORD", "EvalBot2026!")


class Client:
    def __init__(self) -> None:
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(self.jar),
        )
        self.token = ""
        self.signin()

    # -- 基础 -------------------------------------------------------
    def call(self, method: str, path: str, body=None, raw: bytes | None = None,
             content_type: str = "application/json"):
        data = raw if raw is not None else (
            json.dumps(body).encode("utf-8") if body is not None else None)
        req = urllib.request.Request(BASE + path, data=data, method=method)
        if content_type:
            req.add_header("Content-Type", content_type)
        if self.token:
            req.add_header("Authorization", "Bearer " + self.token)
        try:
            with self.opener.open(req, timeout=120) as resp:
                text = resp.read().decode("utf-8", "replace")
                return resp.status, (json.loads(text) if text.strip().startswith(("{", "[")) else text)
        except urllib.error.HTTPError as exc:
            text = exc.read().decode("utf-8", "replace")
            return exc.code, text[:800]

    def signin(self) -> None:
        status, payload = self.call("POST", "/api/user/signin",
                                    {"email": EMAIL, "password": PASSWORD})
        if status != 200:
            raise SystemExit(f"登录失败 {status}: {payload}")
        for cookie in self.jar:
            if cookie.name == "nexent_access_token":
                self.token = cookie.value
        if not self.token:
            raise SystemExit("登录成功但没拿到 nexent_access_token cookie")

    # -- 知识库 -----------------------------------------------------
    def indices(self) -> list[str]:
        status, payload = self.call("GET", "/api/indices")
        if status != 200:
            raise SystemExit(f"列索引失败 {status}: {payload}")
        return list(payload.get("indices") or [])

    def files(self, index: str) -> list[dict]:
        status, payload = self.call("GET", f"/api/indices/{index}/files")
        if status != 200:
            raise SystemExit(f"列文件失败 {status}: {payload}")
        return list(payload.get("files") or [])

    def upload(self, index: str, path: Path) -> str:
        boundary = "----lyf" + uuid.uuid4().hex
        body = bytearray()

        def field(name: str, value: str) -> None:
            body.extend(f"--{boundary}\r\n".encode())
            body.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
            body.extend(value.encode("utf-8"))
            body.extend(b"\r\n")

        field("destination", "minio")
        field("folder", "knowledge_base")
        field("index_name", index)
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(
            f'Content-Disposition: form-data; name="file"; filename="{path.name}"\r\n'.encode("utf-8"))
        body.extend(f"Content-Type: {ctype}\r\n\r\n".encode())
        body.extend(path.read_bytes())
        body.extend(b"\r\n")
        body.extend(f"--{boundary}--\r\n".encode())

        status, payload = self.call(
            "POST", "/api/file/upload", raw=bytes(body),
            content_type=f"multipart/form-data; boundary={boundary}")
        if status != 200:
            raise SystemExit(f"上传 {path.name} 失败 {status}: {payload}")
        if isinstance(payload, dict):
            paths = payload.get("uploaded_file_paths") or payload.get("path_or_url")
            if isinstance(paths, list) and paths:
                return str(paths[0])
            if isinstance(paths, str) and paths:
                return paths
            files = payload.get("files")
            if isinstance(files, list) and files:
                item = files[0]
                return str(item.get("path_or_url") or item.get("url") or "")
        raise SystemExit(f"上传 {path.name} 的返回里没有 path_or_url: {str(payload)[:300]}")

    def process(self, index: str, docs: list[dict]) -> dict:
        """触发分块 + 向量化。

        注意：``POST /api/indices/{index}/documents`` 只登记文件，返回
        ``Successfully indexed`` 但文件会一直停在 WAIT_FOR_PROCESSING；
        真正触发处理的是 ``POST /api/file/process``（201 + task_ids）。
        """
        status, payload = self.call(
            "POST", "/api/file/process",
            {"files": [{"path_or_url": d["path_or_url"], "filename": d["filename"],
                        "file": d["filename"]} for d in docs],
             "index_name": index, "destination": "minio",
             "chunking_strategy": "basic"})
        if status not in (200, 201):
            raise SystemExit(f"提交处理失败 {status}: {payload}")
        return payload if isinstance(payload, dict) else {"raw": payload}

    def delete(self, index: str, file_id: str) -> dict:
        status, payload = self.call(
            "DELETE", f"/api/indices/{index}/documents?file_id={file_id}")
        if status not in (200, 204):
            raise SystemExit(f"删除失败 {status}: {payload}")
        return payload if isinstance(payload, dict) else {"raw": payload}

    def wait(self, index: str, names: set[str], timeout_s: int = 600) -> list[dict]:
        deadline = time.time() + timeout_s
        last = {}
        while time.time() < deadline:
            current = {f.get("file"): f for f in self.files(index)}
            last = current
            pending = [n for n in names
                       if (current.get(n) or {}).get("status") not in ("COMPLETED", "FAILED")]
            if not pending:
                return [current[n] for n in names if n in current]
            time.sleep(5)
        return [last[n] for n in names if n in last]

    def search(self, index: str, query: str, top_k: int = 5) -> list[dict]:
        status, payload = self.call("POST", "/api/indices/search/hybrid",
                                    {"query": query, "index_names": [index], "top_k": top_k})
        if status != 200:
            raise SystemExit(f"检索失败 {status}: {payload}")
        return list(payload.get("results") or [])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="上传文档到 Nexent 知识库")
    ap.add_argument("--index", default=os.environ.get("NEXENT_INDEX", ""))
    ap.add_argument("--list", action="store_true", help="列出索引与文件")
    ap.add_argument("--search", default="", help="只做一次混合检索自检")
    ap.add_argument("--top-k", type=int, default=5)
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--rm", default="", help="按文件名删除（会一并删分块）")
    ap.add_argument("paths", nargs="*", help="相对 repo/ 的文件路径")
    args = ap.parse_args(argv)

    client = Client()
    indices = client.indices()
    if args.list or not (args.paths or args.search or args.rm):
        print(f"[kb] base={BASE} 索引 {len(indices)} 个")
        for idx in indices:
            files = client.files(idx)
            print(f"  - {idx}  文件 {len(files)}  片段 {sum(f.get('chunk_count') or 0 for f in files)}")
            for f in files:
                print(f"      {f.get('file'):<44} {f.get('status'):<10} chunks={f.get('chunk_count')}")
        return 0

    index = args.index or (indices[0] if len(indices) == 1 else "")
    if not index:
        raise SystemExit("有多个索引，请用 --index 指定")
    if index not in indices:
        raise SystemExit(f"索引 {index} 不存在；现有 {indices}")

    if args.rm:
        victim = next((f for f in client.files(index) if f.get("file") == args.rm), None)
        if not victim:
            raise SystemExit(f"索引里没有 {args.rm}")
        client.delete(index, victim["file_id"])
        print(f"[kb] 已删除 {args.rm}（file_id={victim['file_id']}）")
        return 0

    if args.search:
        results = client.search(index, args.search, args.top_k)
        print(f"[kb] 检索 {args.search!r} -> {len(results)} 条")
        for r in results:
            snippet = " ".join((r.get("content") or "").split())[:110]
            print(f"  - {r.get('filename')} :: {snippet}")
        return 0

    docs: list[dict] = []
    for p in args.paths:
        path = Path(p)
        if not path.is_absolute():
            path = ROOT / path
        if not path.is_file():
            raise SystemExit(f"文件不存在: {path}")
        name = path.name
        if name.lower() in ("readme.md", "index.md", "skill.md"):
            name = f"{path.parent.name.upper()}_{name}"
        docs.append({"file": path, "filename": name})
    if args.dry_run:
        for d in docs:
            print(f"[kb] dry-run {d['filename']} ({d['file'].stat().st_size} B)")
        return 0

    print(f"[kb] 上传到 {index}")
    for d in docs:
        url = client.upload(index, d["file"])
        d["path_or_url"] = url
        print(f"  - {d['filename']} -> {url}")
    payload = client.process(index, docs)
    print(f"[kb] 提交索引: {json.dumps(payload, ensure_ascii=False)[:300]}")
    done = client.wait(index, {d["filename"] for d in docs}, args.timeout)
    ok = True
    for f in done:
        good = f.get("status") == "COMPLETED"
        ok = ok and good
        print(f"  - {f.get('file'):<44} {f.get('status'):<10} chunks={f.get('chunk_count')} "
              f"{'' if good else f.get('error_reason') or ''}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
