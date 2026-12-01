#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""采集质量检测 MCP Server（视频 / 图片）。

定位
----
这是「数据入口」能力，与 kimore_eval（运动学数值）**完全分离**：
kimore_eval 回答「这个人的动作偏离了多少」，本服务只回答
「这段素材本身拍得够不够好、能不能拿去评估」。

因此本服务**不产出任何运动学角度、评分或诊断**。所有数值都是关于素材的判断
（亮度、清晰度、稳定性、人体覆盖、构图），并且明确标注不能用于诊断/疗效/处方。

工具
----
- check_video_capture(path_or_url, sample_n)  视频采集质检
- check_image_posture(path_or_url)            图片体态自查（二维投影读数）

启动
----
python server.py --port 9702
端点 http://<host>:9702/sse （SSE 主用）；同时暴露 /mcp （Streamable HTTP 兜底）。
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
import uuid
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field
from mcp.server.fastmcp import FastMCP

import capture_core as cc

SERVER_NAME = "capture-quality-check"
SCHEMA_VERSION = cc.SCHEMA_VERSION
VIDEO_EXT = {".mp4", ".avi", ".mov", ".mkv", ".m4v", ".webm"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}

mcp = FastMCP(
    SERVER_NAME,
    instructions=(
        "采集质量检测：只判断素材能否用于动作评估（亮度/清晰度/稳定性/人体覆盖/构图），"
        "不评估动作质量，不产出运动学数值，不能用于诊断或疗效判断。"
    ),
    host="0.0.0.0",
    port=9702,
)


def _request_id() -> str:
    return f"cap-{uuid.uuid4().hex[:16]}"


def _envelope(status: str, data: Any = None, error: dict | None = None,
              warnings: list[str] | None = None, provenance: dict | None = None) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "request_id": _request_id(),
        "status": status,
        "data": data,
        "warnings": warnings or [],
        "error": error,
        "provenance": provenance or {
            "service": SERVER_NAME,
            "engine": "mediapipe-1.2.3 pose_landmarker",
            "source_type": "user_uploaded_media",
        },
    }


def _business_error(code: str, message: str, retryable: bool = False,
                    hint: str | None = None) -> dict:
    err = {"code": code, "message": message, "retryable": retryable}
    if hint:
        err["hint"] = hint
    return _envelope("rejected" if not retryable else "error", None, err)


def _resolve(path_or_url: str) -> tuple[str | None, dict | None]:
    """只接受本机存在的文件路径或 http(s) 直链；不接受相对穿越。"""
    raw = (path_or_url or "").strip()
    if not raw:
        return None, _business_error("INVALID_ARGUMENT", "path_or_url 不能为空。")
    if raw.startswith(("http://", "https://")):
        return None, _business_error(
            "UNSUPPORTED_ARGUMENT",
            "当前版本只支持本机文件路径；远程 URL 需要先下载到本机（v1.1 计划支持）。",
            hint="把视频/图片放到本机任意目录，再把绝对路径传进来。",
        )
    p = Path(raw)
    if not p.is_absolute():
        return None, _business_error(
            "INVALID_ARGUMENT",
            "请传绝对路径，例如 D:\\videos\\demo.mp4。",
        )
    if ".." in p.parts:
        return None, _business_error("INVALID_ARGUMENT", "路径不能包含 ..，请直接给绝对路径。")
    if not p.exists():
        return None, _business_error(
            "FILE_NOT_FOUND", f"找不到文件：{p}", hint="确认路径拼写与文件是否已被移动。"
        )
    if not p.is_file():
        return None, _business_error("INVALID_ARGUMENT", f"这不是一个文件：{p}")
    return str(p), None


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _summary_line(result: dict) -> str:
    bad = [c for c in result["checks"] if c["level"] != "pass"]
    if not bad:
        return "素材质量合格，可以直接用于评估。"
    parts = [f"{c['name']}={c['level']}" for c in bad]
    return f"需要处理 {len(bad)} 项：{', '.join(parts)}"


@mcp.tool(
    name="check_video_capture",
    description=(
        "检查一段视频能否用于动作评估：亮度、清晰度、稳定性、人体是否完整入镜、构图与时长。"
        "只评价素材质量，不评价动作，不产出角度或评分。"
    ),
)
def check_video_capture(
    path_or_url: str,
    sample_n: Annotated[int, Field(ge=4, le=40)] = 12,
) -> dict:
    path, err = _resolve(path_or_url)
    if err:
        return err
    ext = Path(path).suffix.lower()
    if ext not in VIDEO_EXT:
        return _business_error(
            "UNSUPPORTED_FORMAT",
            f"不支持的视频格式 {ext or '(无扩展名)'}；支持 {', '.join(sorted(VIDEO_EXT))}。",
        )
    try:
        result = cc.assess_video(path, sample_n=sample_n)
    except Exception as exc:  # noqa: BLE001
        return _business_error("DECODE_FAILED", f"视频解码失败：{type(exc).__name__}: {exc}", retryable=True)

    result["file"] = {"name": Path(path).name, "size_bytes": os.path.getsize(path),
                      "sha256": _sha256(path)}
    result["summary"] = _summary_line(result)
    status = {"pass": "ok", "warn": "partial", "reject": "rejected"}[result["verdict"]]
    warnings = [f"{c['name']}: {c['message']}" for c in result["checks"] if c["level"] != "pass"]
    return _envelope(status, result, None, warnings)


@mcp.tool(
    name="check_image_posture",
    description=(
        "检查一张正面站姿照片：采集质量（亮度/清晰度/分辨率/人体）与二维体态读数"
        "（肩线倾斜、髋线倾斜、头侧偏、躯干倾斜）。二维读数不能与 Kinect 三维角度比较。"
    ),
)
def check_image_posture(path_or_url: str) -> dict:
    path, err = _resolve(path_or_url)
    if err:
        return err
    ext = Path(path).suffix.lower()
    if ext not in IMAGE_EXT:
        return _business_error(
            "UNSUPPORTED_FORMAT",
            f"不支持的图片格式 {ext or '(无扩展名)'}；支持 {', '.join(sorted(IMAGE_EXT))}。",
        )
    try:
        result = cc.assess_image(path)
    except Exception as exc:  # noqa: BLE001
        return _business_error("DECODE_FAILED", f"图片解码失败：{type(exc).__name__}: {exc}", retryable=True)

    result["file"] = {"name": Path(path).name, "size_bytes": os.path.getsize(path),
                      "sha256": _sha256(path)}
    result["summary"] = _summary_line(result)
    status = {"pass": "ok", "warn": "partial", "reject": "rejected"}[result["verdict"]]
    warnings = [f"{c['name']}: {c['message']}" for c in result["checks"] if c["level"] != "pass"]
    return _envelope(status, result, None, warnings)


def main() -> None:
    parser = argparse.ArgumentParser(description="采集质量检测 MCP Server")
    parser.add_argument("--port", type=int, default=9702)
    parser.add_argument("--host", default="0.0.0.0")
    args = parser.parse_args()
    mcp.settings.port = args.port
    mcp.settings.host = args.host
    print(f"[capture] {SERVER_NAME}  {SCHEMA_VERSION}")
    print(f"[capture] SSE  http://{args.host}:{args.port}/sse")
    print(f"[capture] HTTP http://{args.host}:{args.port}/mcp")
    mcp.run(transport="sse")


if __name__ == "__main__":
    main()
