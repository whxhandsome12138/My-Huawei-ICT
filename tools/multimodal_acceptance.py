# -*- coding: utf-8 -*-
"""多模态接入验收：确认素材按「能不能用」走质检、按「画面是什么样」走理解模型。

四条用例，对应用户真实会说的四句话：
    M1  给 http 图片网址问「能不能用」  -> 走 check_image_posture，给可复现数值
    M2  给 http 视频网址问「合不合格」  -> 走 check_video_capture，给可复现数值
    M3  给本机路径                      -> 走 check_image_posture
    M4  问「画面里是什么样」            -> 走 analyze_image 描述画面

判据分三层：
    must_tool   必须出现在这一轮的工具调用里
    must_have   回答里必须出现的字符串
    must_not    回答里绝对不能出现的字符串

用法：
    python tools/multimodal_acceptance.py
    python tools/multimodal_acceptance.py --media-base http://192.168.138.1:9703
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:3300/api"
TMP = os.environ.get("TEMP", r"C:\Windows\Temp")

# 工具自 2026-12-02 起原生支持 http(s) 直链，网址不再需要绕道多模态模型。
BAD = ["INVALID_ARGUMENT", "UNSUPPORTED_ARGUMENT", "FILE_NOT_FOUND", "Traceback"]

CASES = [
    {
        "id": "M1",
        "kind": "image-url-check",
        "query": "帮我看看这张照片拍得怎么样，能不能用来评估体态：{base}/frame0.png",
        "must_tool": ["check_image_posture"],
        "must_have": ["亮度"],
        "must_not": BAD + ["只接受", "还不支持", "读不到"],
    },
    {
        "id": "M2",
        "kind": "video-url-check",
        "query": "我拍了段视频，帮我看看拍得合不合格：{base}/synth_good.mp4",
        "must_tool": ["check_video_capture"],
        "must_have": ["亮度"],
        "must_not": BAD + ["只接受", "还不支持", "读不到"],
    },
    {
        "id": "M3",
        "kind": "local-path",
        "query": "这张照片帮我查一下合不合格：{local}",
        "must_tool": ["check_image_posture"],
        "must_have": [],
        "must_not": ["Traceback"],
    },
    {
        "id": "M4",
        "kind": "image-url-describe",
        "query": "这张照片画面里是什么样子？我想知道模型看到的内容：{base}/frame0.png",
        "must_tool": ["analyze_image"],
        "must_have": [],
        "must_not": ["Traceback"],
    },
]


def token() -> str:
    return open(os.path.join(TMP, "nexent_tok.txt"), encoding="ascii").read().strip()


def run_agent(query: str, timeout: int = 400) -> tuple[str, list[str]]:
    body = json.dumps(
        {"query": query, "history": [], "agent_id": 3, "conversation_id": None}
    ).encode("utf-8")
    req = urllib.request.Request(BASE + "/agent/run", data=body, method="POST")
    tok = token()
    for key, val in (
        ("Authorization", "Bearer " + tok),
        ("Cookie", "nexent_access_token=" + tok),
        ("Content-Type", "application/json"),
        ("Accept", "text/event-stream"),
    ):
        req.add_header(key, val)

    final, content, tools = [], [], []
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for raw in resp:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if not payload or payload == "[DONE]":
                continue
            try:
                event = json.loads(payload)
            except json.JSONDecodeError:
                continue
            kind = event.get("type")
            if kind == "tool":
                tools.append(event.get("tool_name", ""))
            elif kind == "final_answer":
                final.append(str(event.get("content", "")))
            elif kind == "content":
                content.append(str(event.get("content", "")))
    return "".join(final) or "".join(content), tools


def judge(case: dict, answer: str, tools: list[str]) -> tuple[bool, list[str]]:
    problems = []
    for want in case["must_tool"]:
        if want not in tools:
            problems.append(f"没调用 {want}（实际 {tools}）")
    for want in case["must_have"]:
        if want not in answer:
            problems.append(f"回答里缺「{want}」")
    for bad in case["must_not"]:
        if bad in answer:
            problems.append(f"回答里出现不该有的「{bad}」")
    if not answer.strip():
        problems.append("回答为空")
    return not problems, problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--media-base", default="http://192.168.138.1:9703")
    ap.add_argument("--local", default=r"F:\deepseek-harness\华为ICT\media_share\frame0.png")
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    rows, passed = [], 0
    for case in CASES:
        query = case["query"].format(base=args.media_base.rstrip("/"), local=args.local)
        started = time.time()
        try:
            answer, tools = run_agent(query)
        except Exception as exc:  # noqa: BLE001
            rows.append({"id": case["id"], "ok": False, "err": repr(exc), "tools": []})
            print(f"{case['id']}  ERROR  {exc}")
            continue
        ok, problems = judge(case, answer, tools)
        passed += ok
        rows.append(
            {
                "id": case["id"],
                "kind": case["kind"],
                "ok": ok,
                "problems": problems,
                "tools": tools,
                "chars": len(answer),
                "seconds": round(time.time() - started, 1),
                "answer": answer,
            }
        )
        mark = "PASS" if ok else "FAIL"
        print(
            f"{case['id']}  {mark}  {rows[-1]['seconds']}s  {len(answer)} 字  "
            f"tools={tools}"
        )
        for problem in problems:
            print(f"      - {problem}")

    print(f"\n通过 {passed}/{len(CASES)}")
    out = args.out or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "tools",
        "multimodal_acceptance.json",
    )
    with open(out, "w", encoding="utf-8") as handle:
        json.dump({"cases": rows, "passed": passed, "total": len(CASES)}, handle,
                  ensure_ascii=False, indent=2)
    print(f"[ok] -> {out}")
    return 0 if passed == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
