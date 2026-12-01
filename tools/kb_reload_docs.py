# -*- coding: utf-8 -*-
"""把本地 docs/*.md 重新灌进知识库（删除同名旧文档 → 上传 → 入库 → 等完成）。

用于「内容层去重」之后刷新知识库：文档内容改了，必须重灌，否则检索到的还是旧块。

用法
----
    python tools/kb_reload_docs.py ERROR_CODES.md LABELS_AND_REFERENCE.md
    python tools/kb_reload_docs.py --all-docs      # 重灌 docs 下已入库的 5 个文件

依赖 `%TEMP%\\nexent_tok.txt`（evalbot 的 access_token）。
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

BASE = "http://127.0.0.1:3300/api"
INDEX = "1-c2ddf4f406984294b2dcaf41137919d2"
TENANT = "0fabd690-5574-411e-a12f-8ab5c9c4374e"
DOCS = Path(r"E:\study\3u\ICT\test\My-Huawei-ICT\docs")

IN_LIBRARY = ["COHORT_67.md", "COHORT_67_1.md", "DEVIATION.md",
              "ERROR_CODES.md", "LABELS_AND_REFERENCE.md", "draftKIMORE.pdf"]


def token() -> str:
    p = Path(os.environ.get("TEMP", r"C:\Windows\Temp"), "nexent_tok.txt")
    return p.read_text(encoding="ascii").strip()


class Api:
    def __init__(self) -> None:
        self.tok = token()

    def _open(self, req: urllib.request.Request, timeout: int = 180):
        req.add_header("Authorization", "Bearer " + self.tok)
        req.add_header("Cookie", "nexent_access_token=" + self.tok)
        return urllib.request.urlopen(req, timeout=timeout)

    def json(self, path: str, method: str = "GET", body: dict | None = None) -> tuple[int, dict]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(BASE + path, data=data, method=method)
        if data:
            req.add_header("Content-Type", "application/json")
        try:
            with self._open(req) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw else {})
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, json.loads(exc.read().decode())
            except Exception:  # noqa: BLE001
                return exc.code, {"message": str(exc)}

    def upload(self, path: Path) -> tuple[int, dict]:
        boundary = "----kbupload" + uuid.uuid4().hex
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        parts = []
        for key, val in (("destination", "minio"), ("folder", "knowledge_base"), ("index_name", INDEX)):
            parts.append(
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n{val}\r\n".encode())
        parts.append(
            (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{path.name}\"\r\n"
             f"Content-Type: {mime}\r\n\r\n").encode() + path.read_bytes() + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        body = b"".join(parts)
        req = urllib.request.Request(BASE + "/file/upload", data=body, method="POST")
        req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
        try:
            with self._open(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as exc:
            return exc.code, {"message": exc.read().decode()[:300]}


def files(api: Api) -> list[dict]:
    code, data = api.json(f"/indices/{INDEX}/files?tenant_id={TENANT}")
    if code != 200:
        raise SystemExit(f"取文档列表失败 {code}: {data.get('message')}")
    return data.get("files", [])


def delete(api: Api, doc: dict) -> bool:
    q = (f"file_id={doc['file_id']}&scope=full&db_type=elasticsearch&tenant_id={TENANT}")
    code, res = api.json(f"/indices/{INDEX}/documents?{q}", "DELETE")
    print(f"  删除 {doc['file']:26s} -> {code} {res.get('message') or res.get('path_or_url', '')}")
    return code == 200


def reload_one(api: Api, name: str) -> bool:
    path = DOCS / name
    if not path.exists():
        print(f"! 本地不存在 {path}")
        return False
    old = [d for d in files(api) if d["file"] == name]
    for doc in old:
        delete(api, doc)

    code, res = api.upload(path)
    if code != 200:
        print(f"! 上传失败 {name} {code}: {res.get('message')}")
        return False
    rec = (res.get("file_records") or [{}])[0]
    uploaded = res.get("uploaded_file_paths") or []
    if not uploaded:
        print(f"! 上传未返回路径 {json.dumps(res, ensure_ascii=False)[:200]}")
        return False
    body = {"files": [{"path_or_url": uploaded[0], "original_filename": name,
                       "filename": name, "file_id": rec.get("file_id")}],
            "index_name": INDEX, "destination": "minio", "chunking_strategy": "basic"}
    code, res2 = api.json("/file/process", "POST", body)
    print(f"  上传+入库 {name:26s} -> {code} {res2.get('message') or 'ok'}")
    return code == 200


def wait_done(api: Api, names: list[str], timeout_s: int = 180) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        docs = {d["file"]: d for d in files(api)}
        states = {n: (docs.get(n, {}).get("status"), docs.get(n, {}).get("chunk_count")) for n in names}
        if all(s == "COMPLETED" for s, _ in states.values()):
            break
        time.sleep(4)
    for d in files(api):
        print(f"  {d['file']:26s} {d['status']:<20s} chunks={d['chunk_count']}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*", help="要重灌的文件名（docs/ 下）")
    ap.add_argument("--all-docs", action="store_true")
    args = ap.parse_args()

    names = [n for n in (IN_LIBRARY if args.all_docs else args.names) if n.endswith(".md")]
    if not names:
        raise SystemExit("没有要重灌的文件")

    api = Api()
    ok = 0
    for name in names:
        print(f"[{name}]")
        if reload_one(api, name):
            ok += 1
    print("\n等待入库完成 …")
    wait_done(api, names)
    print(f"\n完成 {ok}/{len(names)}")
    return 0 if ok == len(names) else 1


if __name__ == "__main__":
    sys.exit(main())
