#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""capture-quality-check 的端到端自检（起服务 → 直连 SSE → 断言 → 关服务）。

用法：python selfcheck.py [--port 9702]
不依赖任何外部网络；只用本目录 samples/ 下的素材。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SAMPLES = HERE / "samples"

PASS: list[str] = []
FAIL: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    print(f"{'PASS' if cond else 'FAIL'}  {name}{('  ' + detail) if detail else ''}")


async def run_tools(port: int) -> dict:
    from mcp import ClientSession
    from mcp.client.sse import sse_client

    out: dict[str, object] = {}
    url = f"http://127.0.0.1:{port}/sse"
    async with sse_client(url) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            out["tools"] = sorted(t.name for t in tools.tools)

            async def call(name: str, args: dict) -> dict:
                res = await session.call_tool(name, args)
                text = res.content[0].text if res.content else "{}"
                try:
                    return json.loads(text)
                except json.JSONDecodeError:
                    # 参数校验失败时 SDK 回的是纯文本错误，不是我们的信封
                    return {"_raw": text, "_is_error": bool(getattr(res, "isError", False))}

            out["good_ok"] = await call("check_video_capture", {"path_or_url": str(SAMPLES / "synth_good.mp4")})
            out["dark"] = await call("check_video_capture", {"path_or_url": str(SAMPLES / "synth_dark.mp4")})
            out["blur"] = await call("check_video_capture", {"path_or_url": str(SAMPLES / "synth_blur.mp4")})
            out["tiny"] = await call("check_video_capture", {"path_or_url": str(SAMPLES / "synth_tiny.mp4")})
            out["missing"] = await call("check_video_capture", {"path_or_url": r"C:\definitely\not\here.mp4"})
            out["relative"] = await call("check_video_capture", {"path_or_url": "demo.mp4"})
            out["traversal"] = await call("check_video_capture", {"path_or_url": r"C:\a\..\b\c.mp4"})
            out["url"] = await call("check_video_capture", {"path_or_url": "https://example.com/a.mp4"})
            out["badformat"] = await call("check_video_capture", {"path_or_url": str(HERE / "server.py")})
            out["sample_n_bad"] = await call("check_video_capture", {"path_or_url": str(SAMPLES / "synth_good.mp4"), "sample_n": 1})
    return out


def level_of(env: dict, name: str) -> str:
    for c in (env.get("data") or {}).get("checks", []):
        if c["name"] == name:
            return c["level"]
    return "missing"


def ensure_samples() -> None:
    """样本 mp4 不进 Git（体积大）。缺失时用 selftest_core 现场合成。

    selftest_core.make_synthetic() 只用 numpy + cv2 画图写字，不下载任何东西，
    干净克隆跑一次 selfcheck 也能自给自足。
    """
    need = ("synth_good.mp4", "synth_dark.mp4", "synth_blur.mp4", "synth_tiny.mp4")
    missing = [n for n in need if not (SAMPLES / n).exists()]
    if not missing:
        return
    print(f"样本缺失 {len(missing)} 个（{', '.join(missing)}），现场合成…")
    sys.path.insert(0, str(HERE))
    from selftest_core import make_synthetic  # noqa: PLC0415

    make_synthetic()
    still = [n for n in need if not (SAMPLES / n).exists()]
    if still:
        raise SystemExit(f"合成后仍缺：{', '.join(still)}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9702)
    ap.add_argument("--keep", action="store_true", help="不自动关闭服务（调试用）")
    args = ap.parse_args()

    ensure_samples()

    py = sys.executable
    proc = subprocess.Popen(
        [py, str(HERE / "server.py"), "--port", str(args.port)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=str(HERE),
    )
    try:
        deadline = time.time() + 40
        while time.time() < deadline:
            import socket
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", args.port)) == 0:
                    break
            time.sleep(0.4)
        else:
            print("服务未能启动")
            return 2
        time.sleep(1.0)

        res = asyncio.run(run_tools(args.port))
        print("工具：" + ", ".join(res["tools"]))
        check("工具清单 = 两个",
              res["tools"] == ["check_image_posture", "check_video_capture"], str(res["tools"]))

        good = res["good_ok"]
        check("正常素材：信封完整",
              all(k in good for k in ("schema_version", "request_id", "status", "data", "warnings", "error", "provenance")),
              str(good.get("status")))
        check("正常素材：亮度判 pass", level_of(good, "brightness") == "pass")
        check("正常素材：清晰度判 pass", level_of(good, "sharpness") == "pass")
        check("正常素材：稳定性判 pass", level_of(good, "stability") == "pass")
        check("正常素材：分辨率判 pass", level_of(good, "resolution") == "pass")
        check("正常素材：时长判 pass", level_of(good, "duration") == "pass")
        check("正常素材：无真人 → 姿态覆盖 reject",
              level_of(good, "pose_coverage") == "reject" and good["status"] == "rejected")
        check("正常素材：summary 非空", bool((good.get("data") or {}).get("summary")))
        check("正常素材：带 sha256",
              len(((good.get("data") or {}).get("file") or {}).get("sha256", "")) == 64)

        dark = res["dark"]
        check("过暗素材：亮度 reject", level_of(dark, "brightness") == "reject")
        check("过暗素材：清晰度降级为 warn 而非 reject",
              level_of(dark, "sharpness") == "warn")

        blur = res["blur"]
        check("模糊素材：清晰度 reject", level_of(blur, "sharpness") == "reject")

        tiny = res["tiny"]
        check("低分辨率素材：分辨率 reject", level_of(tiny, "resolution") == "reject")

        check("文件不存在 → FILE_NOT_FOUND",
              res["missing"]["error"]["code"] == "FILE_NOT_FOUND")
        check("相对路径 → INVALID_ARGUMENT",
              res["relative"]["error"]["code"] == "INVALID_ARGUMENT")
        check("路径穿越 → INVALID_ARGUMENT",
              res["traversal"]["error"]["code"] == "INVALID_ARGUMENT")
        check("http URL → UNSUPPORTED_ARGUMENT",
              res["url"]["error"]["code"] == "UNSUPPORTED_ARGUMENT")
        check("非视频扩展名 → UNSUPPORTED_FORMAT",
              res["badformat"]["error"]["code"] == "UNSUPPORTED_FORMAT")
        check("sample_n 越界 → 协议层拒绝",
              bool(res["sample_n_bad"].get("_is_error")) or bool(res["sample_n_bad"].get("error")),
              str(res["sample_n_bad"])[:80])
        check("业务错误不抛协议异常（都有 error.code）",
              all(res[k].get("error", {}).get("code") for k in
                  ("missing", "relative", "traversal", "url", "badformat")))

        print(f"\n结果：PASS {len(PASS)} / FAIL {len(FAIL)}")
        if FAIL:
            print("失败项：" + ", ".join(FAIL))
            return 1
        return 0
    finally:
        if not args.keep:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
