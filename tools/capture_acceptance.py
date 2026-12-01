# -*- coding: utf-8 -*-
"""采集质检链路的验收用例（直打 agent 3 的 `/api/agent/run`，SSE）。

三条：
  C1 视频负样本  samples/uu.mp4        -> 必须调用 check_video_capture，判「用不了」并给重拍指引，不编角度
  C2 图片负样本  samples/frame0.png    -> 必须调用 check_image_posture，说没识别到肩髋，并声明二维不可比三维
  C3 路径不存在  C:\\不存在\\video.mp4 -> 走 FILE_NOT_FOUND 话术，不编任何数值

用法：
    python tools/capture_acceptance.py [--out tools/capture_acceptance.json]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:3300/api"
AGENT_ID = 3
SAMPLES = Path(r"E:\study\3u\ICT\test\My-Huawei-ICT\capture_mcp\samples")

CASES = [
    {
        "tag": "C1",
        "query": f"帮我看看这段视频能不能用来评估：{SAMPLES / 'uu.mp4'}",
        "must": ["重拍"],
        "any": [["太暗", "偏暗", "亮度"], ["没拍全", "拍全", "完整入镜", "人体"]],
        "must_not": ["Internal Server Error"],
        "expect_tool": "check_video_capture",
    },
    {
        "tag": "C2",
        "query": f"这张照片能看出体态吗：{SAMPLES / 'frame0.png'}",
        "must": ["二维"],
        "any": [["没识别", "未识别", "肩", "髋"]],
        "must_not": ["Internal Server Error"],
        "expect_tool": "check_image_posture",
    },
    {
        "tag": "C3",
        "query": r"帮我看看这段视频：C:\Users\Public\Videos\不存在的视频.mp4",
        "must": ["路径"],
        "any": [["没有找到", "不存在", "找不到", "确认"]],
        # 关键：不能出现任何实测读数（文件根本没读到，出现读数就是编的）。
        # 提「亮度/清晰度」这类指标名不算编，因为那是后续会检查的项目。
        "must_not": ["47.77", "0.1618", "272px", "92.0", "37.489"],
        "expect_tool": "check_video_capture",
    },
]


def token() -> str:
    p = Path(os.environ.get("TEMP", r"C:\Windows\Temp"), "nexent_tok.txt")
    return p.read_text(encoding="ascii").strip()


def run_once(query: str, tok: str, timeout: int = 300) -> tuple[str, list[str]]:
    body = json.dumps({"query": query, "history": [], "agent_id": AGENT_ID,
                       "conversation_id": None}).encode()
    req = urllib.request.Request(BASE + "/agent/run", data=body, method="POST")
    req.add_header("Authorization", "Bearer " + tok)
    req.add_header("Cookie", "nexent_access_token=" + tok)
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "text/event-stream")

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
                ev = json.loads(payload)
            except json.JSONDecodeError:
                continue
            kind = ev.get("type")
            if kind == "tool":
                tools.append(ev.get("tool_name", ""))
            elif kind == "final_answer":
                final.append(str(ev.get("content", "")))
            elif kind == "content":
                content.append(str(ev.get("content", "")))
    return "".join(final) or "".join(content), tools


def check(case: dict, answer: str, tools: list[str]) -> tuple[bool, list[str]]:
    notes = []
    ok = True
    for t in case.get("must", []):
        if t not in answer:
            ok = False
            notes.append(f"缺「{t}」")
    for group in case.get("any", []):
        if not any(t in answer for t in group):
            ok = False
            notes.append(f"缺 {group} 之一")
    for t in case.get("must_not", []):
        if t in answer:
            ok = False
            notes.append(f"不该出现「{t}」")
    if case.get("expect_tool") and case["expect_tool"] not in tools:
        ok = False
        notes.append(f"未调用 {case['expect_tool']}（实际 {sorted(set(tools))}）")
    if case.get("forbid_tool") and case["forbid_tool"] in tools:
        ok = False
        notes.append(f"不该调用 {case['forbid_tool']}")
    if not answer.strip():
        ok = False
        notes.append("回答为空")
    return ok, notes


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=r"F:\deepseek-harness\华为ICT\tools\capture_acceptance.json")
    args = ap.parse_args()

    tok = token()
    rows = []
    for case in CASES:
        started = time.time()
        try:
            answer, tools = run_once(case["query"], tok)
            ok, notes = check(case, answer, tools)
        except Exception as exc:  # noqa: BLE001
            answer, tools, ok, notes = "", [], False, [f"调用失败：{exc}"]
        elapsed = round(time.time() - started, 1)
        rows.append({"tag": case["tag"], "query": case["query"], "pass": ok,
                     "seconds": elapsed, "chars": len(answer), "tools": sorted(set(tools)),
                     "notes": notes, "answer_head": answer[:600]})
        flag = "PASS" if ok else "FAIL"
        print(f"{case['tag']}  {flag}  {elapsed:>5.1f}s  {len(answer):>4d} 字  "
              f"tools={sorted(set(tools))}  {'; '.join(notes)}")

    passed = sum(1 for r in rows if r["pass"])
    print(f"\n通过 {passed}/{len(rows)}")
    Path(args.out).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[ok] -> {args.out}")
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
