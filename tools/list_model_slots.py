# -*- coding: utf-8 -*-
"""列出 Nexent 租户里所有模型槽位的绑定情况。"""
import json
import os
import urllib.request

TMP = os.environ.get("TEMP", r"C:\Windows\Temp")
TOK = open(os.path.join(TMP, "nexent_tok.txt"), encoding="ascii").read().strip()


def call(path):
    req = urllib.request.Request("http://127.0.0.1:3300/api" + path)
    req.add_header("Authorization", "Bearer " + TOK)
    req.add_header("Cookie", "nexent_access_token=" + TOK)
    return json.loads(urllib.request.urlopen(req, timeout=60).read().decode())


def main():
    m = call("/config/load_config")["config"]["models"]
    for k in ["llm", "vlm", "vlm2", "vlm3", "vlm4", "stt", "tts",
              "embedding", "multiEmbedding", "rerank"]:
        v = m.get(k) or {}
        print(f"{k:15s} id={v.get('id')} name={v.get('name', '')} "
              f"display={v.get('displayName', '')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
