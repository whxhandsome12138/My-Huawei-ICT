# -*- coding: utf-8 -*-
"""知识库「文档主题」标签：建立定义 → 给文档打标 → 用 tag_predicates 验证检索。

背景
----
交付物 `docs/RETRIEVAL.md` 记录了一个已知问题：Q4（重复次数怎么判断）与
Q5（partial 能不能出结论）两个问题，首位命中的都是 `ERROR_CODES.md`，而
正确文档是 `LABELS_AND_REFERENCE.md`。原因是这两个话题在
`ERROR_CODES.md` 里也有相近表述，语义检索把它们拉到前面。

处理方式是「给文档打标签 + 检索时用 tag_predicates 过滤」：
混合检索接口 `POST /indices/search/hybrid` 支持 `tag_predicates`
（`[{definition_id, value_ids}]`，同一 definition 内 OR、definition 之间 AND），
命中范围会被限制在带这些标签的文档上。

权限
----
`POST /tag-libraries/{bucket}/definitions` 需要**标签库管理权限**
（DEV 账号返回 403 `Tag library management permission is required`），
因此本脚本需要用管理员/归属账号的 token 运行：

    python tools/kb_tag_topic.py setup  --token <管理员 token>
    python tools/kb_tag_topic.py verify --token <token> [--definition 7]

子命令
------
setup   建定义（幂等）+ 按文件名给 5 个文档打标 + 轮询投影状态
verify  对 Q1–Q6 各跑「无过滤 / 按主题过滤」两遍，打印排位变化
list    列出标签定义与每个文档的标签
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:3300/api"
INDEX = "1-c2ddf4f406984294b2dcaf41137919d2"
TENANT = "0fabd690-5574-411e-a12f-8ab5c9c4374e"
BUCKET_KNOWLEDGE = 6          # bucket_key = knowledge_content
DEF_NAME = "文档主题"

# 文件名 → 主题（同一条标签定义下的不同取值）
TOPIC_BY_FILE = {
    "DEVIATION.md": "偏差口径",
    "LABELS_AND_REFERENCE.md": "标签参照",
    "COHORT_67_1.md": "队列统计",
    "ERROR_CODES.md": "错误话术",
    "draftKIMORE.pdf": "论文依据",
}
TOPICS = ["偏差口径", "标签参照", "队列统计", "错误话术", "论文依据"]

# 验收问题：问句 → 期望文档 → 期望主题
QUERIES = [
    ("37.489 是怎么算出来的？", "DEVIATION.md", "偏差口径"),
    ("374 个有效组合是怎么变成 371 的？", "COHORT_67_1.md", "队列统计"),
    ("样本编号不存在时应该怎么回答？", "ERROR_CODES.md", "错误话术"),
    ("重复次数怎么判断？", "LABELS_AND_REFERENCE.md", "标签参照"),
    ("partial 能不能出结论？", "LABELS_AND_REFERENCE.md", "标签参照"),
    ("参照中位数是几个人的？", "LABELS_AND_REFERENCE.md", "标签参照"),
]


class Api:
    def __init__(self, token: str):
        self.token = token.strip()

    def call(self, path: str, method: str = "GET", body: dict | None = None) -> tuple[int, dict]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(BASE + path, data=data, method=method)
        req.add_header("Authorization", "Bearer " + self.token)
        req.add_header("Cookie", "nexent_access_token=" + self.token)
        if data:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw else {})
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, json.loads(exc.read().decode())
            except Exception:  # noqa: BLE001
                return exc.code, {"message": str(exc)}
        except Exception as exc:  # noqa: BLE001
            return 0, {"message": str(exc)}


def documents(api: Api) -> list[dict]:
    code, data = api.call(f"/indices/{INDEX}/files?tenant_id={TENANT}")
    if code != 200:
        raise SystemExit(f"取文档列表失败 {code}: {data.get('message')}")
    return data.get("files", [])


def ensure_definition(api: Api) -> tuple[int, dict[str, int]]:
    """幂等：返回 (definition_id, {主题: value_id})。"""
    code, defs = api.call(f"/tag-libraries/{BUCKET_KNOWLEDGE}/definitions")
    if code != 200:
        raise SystemExit(f"读标签定义失败 {code}: {defs.get('message')}")
    target = next((d for d in defs if d.get("definition_name") == DEF_NAME), None)
    if target is None:
        code, target = api.call(
            f"/tag-libraries/{BUCKET_KNOWLEDGE}/definitions", "POST",
            {"definition_name": DEF_NAME, "selection_mode": "single_select",
             "initial_values": TOPICS})
        if code not in (200, 201):
            raise SystemExit(
                f"建标签定义失败 {code}: {target.get('message')}\n"
                "  该接口需要标签库管理权限（管理员账号），DEV 账号会得到 403。")
        print(f"[ok] 新建标签定义 {DEF_NAME} id={target['definition_id']}")
    else:
        print(f"[skip] 标签定义已存在 id={target['definition_id']}")

    did = target["definition_id"]
    code, values = api.call(f"/tag-libraries/{BUCKET_KNOWLEDGE}/definitions/{did}/values")
    have = {v["value_name"]: v["value_id"] for v in (values if isinstance(values, list) else [])}
    for name in TOPICS:
        if name not in have:
            code, v = api.call(
                f"/tag-libraries/{BUCKET_KNOWLEDGE}/definitions/{did}/values", "POST",
                {"value_name": name})
            if code in (200, 201):
                have[name] = v["value_id"]
                print(f"  + 取值 {name} id={v['value_id']}")
    return did, have


def assign(api: Api, did: int, values: dict[str, int]) -> int:
    docs = documents(api)
    ok = 0
    for doc in docs:
        topic = TOPIC_BY_FILE.get(doc["file"])
        if not topic:
            print(f"  ? 未定义主题，跳过 {doc['file']}")
            continue
        vid = values.get(topic)
        if vid is None:
            print(f"  ! 取值缺失 {topic}")
            continue
        # 文档级资源 id 的约定在各版本不一致，逐个惯例尝试
        for rid, qs in (
            (doc["file_id"], f"?provider=elasticsearch&knowledge_base_id={INDEX}"),
            (doc["file_id"], f"?knowledge_base_id=1"),
            (doc["path_or_url"], f"?provider=elasticsearch&knowledge_base_id={INDEX}"),
        ):
            code, res = api.call(
                f"/tag-libraries/assignments/knowledge_document/{urllib.parse.quote(rid, safe='')}{qs}",
                "PUT", {"value_ids": [vid]})
            if code in (200, 201):
                print(f"  [ok] {doc['file']:26s} <- {topic}  (resource_id={rid[:24]}…)")
                ok += 1
                break
        else:
            print(f"  [失败] {doc['file']:26s} {code} {res.get('message')}")
    return ok


def list_tags(api: Api) -> None:
    code, defs = api.call(f"/tag-libraries/{BUCKET_KNOWLEDGE}/definitions")
    print(f"定义（bucket {BUCKET_KNOWLEDGE}）：{code}")
    for d in defs if isinstance(defs, list) else []:
        print(f"  id={d['definition_id']} {d['definition_name']} mode={d['selection_mode']}")
    print("\n文档：")
    for doc in documents(api):
        print(f"  {doc['file']:26s} chunks={doc['chunk_count']:<3d} tags={doc.get('tags')}")


def search(api: Api, query: str, predicates: list[dict] | None) -> list[dict]:
    body = {"query": query, "index_names": [INDEX], "top_k": 3}
    if predicates:
        body["tag_predicates"] = predicates
    code, data = api.call("/indices/search/hybrid", "POST", body)
    if code != 200:
        print(f"    检索失败 {code}: {data.get('message')}")
        return []
    return data.get("results", [])


def verify(api: Api, did: int, values: dict[str, int]) -> int:
    rows = []
    for query, expect, topic in QUERIES:
        base = search(api, query, None)
        vid = values.get(topic)
        filt = search(api, query, [{"definition_id": did, "value_ids": [vid]}]) if vid else []

        def rank(hits: list[dict]) -> str:
            for i, h in enumerate(hits, 1):
                if h.get("filename") == expect:
                    return str(i)
            return "—"

        rows.append((query, expect, rank(base), rank(filt), len(filt), (base[0].get("filename") if base else "—")))

    print(f"\n{'问题':<22}{'期望文档':<24}{'无过滤':<7}{'过滤后':<7}{'过滤命中数'}")
    print("-" * 78)
    for query, expect, r0, r1, n, top0 in rows:
        print(f"{query:<22}{expect:<24}{r0:<7}{r1:<7}{n}")
    better = sum(1 for r in rows if r[3] != "—" and (r[2] == "—" or int(r[3]) < int(r[2] or 99)))
    worse = sum(1 for r in rows if r[3] == "—")
    print(f"\n改善 {better} 条 / 未命中 {worse} 条（共 {len(rows)} 条）")
    return 0 if worse == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["setup", "verify", "list"])
    ap.add_argument("--token", help="管理员/归属账号 token（不填则读 %TEMP%\\nexent_tok.txt）")
    ap.add_argument("--definition", type=int, help="verify 时指定 definition_id")
    args = ap.parse_args()

    token = args.token
    if not token:
        p = Path.home() / "AppData" / "Local" / "Temp" / "nexent_tok.txt"
        if not p.exists():
            raise SystemExit("未给 --token，且没有 nexent_tok.txt")
        token = p.read_text(encoding="ascii").strip()
    api = Api(token)

    if args.command == "list":
        list_tags(api)
        return 0

    did, values = ensure_definition(api) if args.command == "setup" else (args.definition, {})
    if args.command == "setup":
        n = assign(api, did, values)
        print(f"\n已打标 {n} 个文档")
        list_tags(api)
        return 0 if n else 1

    if not did:
        raise SystemExit("verify 需要 --definition")
    code, vals = api.call(f"/tag-libraries/{BUCKET_KNOWLEDGE}/definitions/{did}/values")
    values = {v["value_name"]: v["value_id"] for v in (vals if isinstance(vals, list) else [])}
    return verify(api, did, values)


if __name__ == "__main__":
    sys.exit(main())
