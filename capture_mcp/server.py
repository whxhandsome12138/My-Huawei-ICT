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
- dual_report(narrative, video_path_or_url, image_path_or_url, transcript, observations)
                                              同一份数据 → 康复师版 + 居家版两份报告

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
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field
from mcp.server.fastmcp import FastMCP

import capture_core as cc
import report_core as rc
import locate_core as lc
import pdf_core as pc

SERVER_NAME = "capture-quality-check"
SCHEMA_VERSION = cc.SCHEMA_VERSION
VIDEO_EXT = {".mp4", ".avi", ".mov", ".mkv", ".m4v", ".webm"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
AUDIO_EXT = {".wav", ".mp3", ".m4a", ".aac", ".ogg", ".flac"}

# 报告 PDF 落在 media_share/reports/ 下，由 tools/media_server.py（9703）只读暴露，
# 这样智能体把链接发给用户就能直接点开，不用另起服务、也不用把 PDF 塞进对话。
REPORT_DIR = Path(os.environ.get("REPORT_DIR")
                  or (Path(__file__).resolve().parent.parent / "media_share" / "reports"))
MEDIA_BASE_URL = (os.environ.get("MEDIA_BASE_URL") or "http://192.168.138.1:9703").rstrip("/")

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


def _resolve(path_or_url: str) -> tuple[str | None, dict | None, dict]:
    """接受本机存在的文件路径，或 http(s) 直链（下载到临时文件后返回其路径）。

    返回值是 (path, err, origin)：
        origin = {"name": 展示用文件名, "url": 原始网址或 "", "temp": 是否临时文件}

    为什么现在支持 URL：
        参数名一直叫 path_or_url，但早期版本直接拒绝 URL。模型看到名字就会
        把网址传进来，被拒之后才改道多模态工具，白白多一轮失败。
        让工具自己下载，比在提示词里反复叮嘱"别传网址"更可靠。

    安全边界：
        - 只接受 http/https，其它 scheme 一律拒绝；
        - 只下载到系统临时目录，调用方用完即删；
        - 限制大小与超时，避免一个坏链接拖住整个服务。
    """
    raw = (path_or_url or "").strip()
    if not raw:
        return None, _business_error("INVALID_ARGUMENT", "path_or_url 不能为空。"), {}

    if raw.lower().startswith(("http://", "https://")):
        return _download(raw)

    if "://" in raw:
        return (
            None,
            _business_error(
                "UNSUPPORTED_ARGUMENT",
                "只支持本机绝对路径或 http(s) 直链。",
                hint="把文件放到本机任意目录给绝对路径，或用 http(s) 网址。",
            ),
            {},
        )

    p = Path(raw)
    if not p.is_absolute():
        return (
            None,
            _business_error("INVALID_ARGUMENT", "请传绝对路径，例如 D:\\videos\\demo.mp4。"),
            {},
        )
    if ".." in p.parts:
        return None, _business_error("INVALID_ARGUMENT", "路径不能包含 ..，请直接给绝对路径。"), {}
    if not p.exists():
        return (
            None,
            _business_error("FILE_NOT_FOUND", f"找不到文件：{p}", hint="确认路径拼写与文件是否已被移动。"),
            {},
        )
    if not p.is_file():
        return None, _business_error("INVALID_ARGUMENT", f"这不是一个文件：{p}"), {}
    return str(p), None, {"name": p.name, "url": "", "temp": False}


MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024  # 200 MB，够 3 分钟手机视频
DOWNLOAD_TIMEOUT = 30


def _download(url: str) -> tuple[str | None, dict | None, dict]:
    """把 http(s) 直链下载到临时文件，返回本地路径。"""
    import tempfile
    import urllib.error
    import urllib.parse
    import urllib.request

    parsed = urllib.parse.urlparse(url)
    suffix = Path(parsed.path).suffix.lower()
    if suffix not in VIDEO_EXT | IMAGE_EXT:
        return (
            None,
            _business_error(
                "UNSUPPORTED_FORMAT",
                f"网址指向的文件类型 {suffix or '（无扩展名）'} 不支持。",
                hint="只收 mp4/mov/avi/mkv/webm 与 jpg/png/bmp/webp。",
            ),
            {},
        )

    tmp_dir = Path(tempfile.gettempdir()) / "capture_mcp_dl"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    target = tmp_dir / f"{uuid.uuid4().hex}{suffix}"
    origin = {"name": Path(parsed.path).name or f"remote{suffix}", "url": url, "temp": True}

    try:
        with urllib.request.urlopen(url, timeout=DOWNLOAD_TIMEOUT) as resp:
            length = resp.headers.get("Content-Length")
            if length and int(length) > MAX_DOWNLOAD_BYTES:
                return (
                    None,
                    _business_error(
                        "UNSUPPORTED_ARGUMENT",
                        f"远程文件 {int(length) / 1048576:.1f} MB，超过 200 MB 上限。",
                        hint="截取关键片段，或把文件放到本机后传绝对路径。",
                    ),
                    {},
                )
            written = 0
            with open(target, "wb") as fh:
                while True:
                    chunk = resp.read(1 << 20)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > MAX_DOWNLOAD_BYTES:
                        fh.close()
                        target.unlink(missing_ok=True)
                        return (
                            None,
                            _business_error(
                                "UNSUPPORTED_ARGUMENT",
                                "远程文件超过 200 MB 上限。",
                                hint="截取关键片段，或把文件放到本机后传绝对路径。",
                            ),
                            {},
                        )
                    fh.write(chunk)
    except urllib.error.HTTPError as exc:
        target.unlink(missing_ok=True)
        return (
            None,
            _business_error(
                "FILE_NOT_FOUND",
                f"下载失败：HTTP {exc.code}。",
                hint="确认网址能在浏览器里直接打开，且不需要登录。",
            ),
            {},
        )
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        target.unlink(missing_ok=True)
        return (
            None,
            _business_error(
                "FILE_NOT_FOUND",
                f"下载失败：{exc}。",
                hint="确认网址可访问；内网地址需要虚拟机或本机能连通。",
            ),
            {},
        )
    except Exception as exc:  # noqa: BLE001
        target.unlink(missing_ok=True)
        return None, _business_error("DECODE_FAILED", f"下载出错：{exc}"), {}

    if not target.exists() or target.stat().st_size == 0:
        target.unlink(missing_ok=True)
        return None, _business_error("DECODE_FAILED", "下载到的文件是空的。"), {}
    return str(target), None, origin


def _cleanup_download(path: str, origin: dict) -> None:
    """只删自己下载的临时文件；用户的本机文件绝不碰。"""
    if not origin.get("temp"):
        return
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        pass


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
        "接受本机绝对路径或 http(s) 直链（后者会自动下载后检测）。"
    ),
)
def check_video_capture(
    path_or_url: str,
    sample_n: Annotated[int, Field(ge=4, le=40)] = 12,
) -> dict:
    path, err, origin = _resolve(path_or_url)
    if err:
        return err
    try:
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

        result["file"] = {"name": origin["name"], "size_bytes": os.path.getsize(path),
                          "sha256": _sha256(path)}
        if origin["url"]:
            result["file"]["source_url"] = origin["url"]
        result["summary"] = _summary_line(result)
        status = {"pass": "ok", "warn": "partial", "reject": "rejected"}[result["verdict"]]
        warnings = [f"{c['name']}: {c['message']}" for c in result["checks"] if c["level"] != "pass"]
        return _envelope(status, result, None, warnings)
    finally:
        _cleanup_download(path, origin)


@mcp.tool(
    name="check_image_posture",
    description=(
        "检查一张正面站姿照片：采集质量（亮度/清晰度/分辨率/人体）与二维体态读数"
        "（肩线倾斜、髋线倾斜、头侧偏、躯干倾斜）。二维读数不能与 Kinect 三维角度比较。"
        "接受本机绝对路径或 http(s) 直链（后者会自动下载后检测）。"
    ),
)
def check_image_posture(path_or_url: str) -> dict:
    path, err, origin = _resolve(path_or_url)
    if err:
        return err
    try:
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

        result["file"] = {"name": origin["name"], "size_bytes": os.path.getsize(path),
                          "sha256": _sha256(path)}
        if origin["url"]:
            result["file"]["source_url"] = origin["url"]
        result["summary"] = _summary_line(result)
        status = {"pass": "ok", "warn": "partial", "reject": "rejected"}[result["verdict"]]
        warnings = [f"{c['name']}: {c['message']}" for c in result["checks"] if c["level"] != "pass"]
        return _envelope(status, result, None, warnings)
    finally:
        _cleanup_download(path, origin)


def _human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f}{unit}" if unit != "B" else f"{n}B"
        n /= 1024.0
    return f"{n:.1f}GB"


def _media_item(path: str, origin: dict, kind: str, sample_n: int) -> dict:
    """把一次质检结果整理成 report_core 需要的素材条目。"""
    if kind == "video":
        result = cc.assess_video(path, sample_n=sample_n)
        v = result["video"]
        resolution = f"{v['width']}x{v['height']}"
        duration = f"{v['duration_s']}s" if v.get("duration_s") is not None else None
    else:
        result = cc.assess_image(path)
        v = result["image"]
        resolution = f"{v['width']}x{v['height']}"
        duration = None
    result.update({
        "label": origin.get("name") or Path(path).name,
        "kind": result.get("kind") or kind,
        "resolution": resolution,
        "duration": duration,
        "size_h": _human_size(os.path.getsize(path)),
        "sha256": _sha256(path),
    })
    if origin.get("url"):
        result["source_url"] = origin["url"]
    return result


def _emit_pdfs(report: dict, sample_id: str) -> tuple[dict, list[str]]:
    """把两份 markdown 各渲染成 PDF，返回 (pdf 字段, warnings)。

    PDF 只是 markdown 的排版结果，内容一字不改。浏览器不可用时降级：
    仍然返回 markdown，并明确告诉调用方「这次没有 PDF」。
    """
    warnings: list[str] = []
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    tag = re.sub(r"[^A-Za-z0-9_-]", "", sample_id or "")[:24] or "report"
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    out: dict[str, Any] = {"available": False, "files": []}
    for key, suffix, title, sub in (
        ("clinician", "clinician", "康复师版报告", "采集质量、结果定位与可核查数据"),
        ("layperson", "layperson", "居家训练者版报告", "同一批数据的通俗说明与就诊前建议"),
    ):
        block = report[key]
        name = f"{tag}_{suffix}_{stamp}.pdf"
        dest = REPORT_DIR / name
        # 同时落一份 markdown：康复师复核页、后续抽查与「报告里到底写了什么」
        # 都需要不依赖 PDF 渲染的原文（PDF 只是排版结果）。
        md_name = name[:-4] + ".md"
        try:
            (REPORT_DIR / md_name).write_text(block["markdown"], encoding="utf-8")
        except Exception:  # noqa: BLE001 — 落盘失败不该让整份报告失败
            md_name = None
        try:
            info = pc.md_to_pdf(
                block["markdown"], dest, title=title, subtitle=sub,
                footer="聊愈有方 · 本报告不构成诊断，不替代面诊",
            )
            out["available"] = True
            out["files"].append({
                "kind": key,
                "name": name,
                "md_name": md_name,
                "bytes": info["bytes"],
                "url": f"{MEDIA_BASE_URL}/reports/{name}",
                "elapsed_ms": info["elapsed_ms"],
            })
            block["pdf"] = out["files"][-1]
        except pc.PdfUnavailable as exc:
            warnings.append(f"{title} PDF 未生成：{exc}")
            block["pdf"] = None
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"{title} PDF 渲染失败：{type(exc).__name__}: {exc}")
            block["pdf"] = None
    return out, warnings


@mcp.tool(
    name="dual_report",
    description=(
        "根据用户给的素材（视频/照片，本机绝对路径或 http(s) 直链）和自述，"
        "生成两份报告并各输出一份 PDF：一份给康复师（结果在数据库中的定位、"
        "实测读数、判定阈值、缺失项，可核查），一份给居家训练者（同一批数字换成人话，"
        "含素材整改步骤、就诊前安全事项、面诊提问清单，结尾建议去正规康复师面诊）。"
        "两份报告的数字由同一份数据派生，不会出现居家版有、康复师版没有的数字。"
        "只做采集质量与现象描述，不产出运动学角度、评分或诊断，也不开训练处方。"
    ),
)
def dual_report(
    narrative: str = "",
    video_path_or_url: str = "",
    image_path_or_url: str = "",
    transcript: str = "",
    sample_id: Annotated[str, Field(
        description="可选，Es2- 开头的 KIMORE 记录编号；给了就会在康复师版里"
                    "加入数据库定位与同批分位")] = "",
    observations: Annotated[list[str] | None, Field(
        description="视觉语言模型对画面的描述，原样引用，不参与判定")] = None,
    sample_n: Annotated[int, Field(ge=4, le=40)] = 12,
) -> dict:
    media: list[dict] = []
    warnings: list[str] = []
    temps: list[tuple[str, dict]] = []

    for raw, kind in ((video_path_or_url, "video"), (image_path_or_url, "image")):
        if not raw or not raw.strip():
            continue
        path, err, origin = _resolve(raw)
        if err:
            return err
        if origin.get("temp"):
            temps.append((path, origin))
        try:
            ext = Path(path).suffix.lower()
            allowed = VIDEO_EXT if kind == "video" else IMAGE_EXT
            if ext not in allowed:
                return _business_error(
                    "UNSUPPORTED_FORMAT",
                    f"{'视频' if kind == 'video' else '图片'}不支持格式 {ext or '(无扩展名)'}；"
                    f"支持 {', '.join(sorted(allowed))}。",
                )
            try:
                media.append(_media_item(path, origin, kind, sample_n))
            except Exception as exc:  # noqa: BLE001
                return _business_error(
                    "DECODE_FAILED",
                    f"{kind} 解码失败：{type(exc).__name__}: {exc}",
                    retryable=True,
                )
        finally:
            _cleanup_download(path, origin)

    if not media and not (narrative or "").strip() and not (transcript or "").strip():
        return _business_error(
            "INVALID_ARGUMENT",
            "至少要给一段自述或一个素材，否则没有任何可写进报告的内容。",
            hint="传 narrative（自述原文）、transcript（语音转写），"
                 "或 video_path_or_url / image_path_or_url。",
        )

    report = rc.build(
        media=media,
        observations=list(observations or []),
        narrative=narrative or "",
        thresholds=cc.TH,
        transcript=transcript or "",
        locate=lc.locate(sample_id) if (sample_id or "").strip() else None,
        sample_id=(sample_id or "").strip(),
    )
    rf = report.get("red_flag") or {}
    if rf.get("hit"):
        warnings.append(
            "自述/转写里出现红旗信号（" + "、".join(rf.get("items") or [])
            + "）：报告第 1 节已置顶「需当面查体」，且本次不给任何动作、组数、时长或频次建议。"
        )
    if not media:
        warnings.append("本轮没有素材，报告里没有任何实测数据，只有自述。")
    if (sample_id or "").strip() and not report["locate"].get("found"):
        warnings.append(f"编号 {sample_id.strip()} 没能定位到数据库，报告里没有结果定位一节。")
    if not report["consistency"]["ok"]:
        warnings.append(
            "居家版出现了康复师版没有的数字："
            + ", ".join(report["consistency"]["layperson_only_numbers"])
        )

    pdf, pdf_warnings = _emit_pdfs(report, (sample_id or "").strip())
    warnings.extend(pdf_warnings)
    report["pdf"] = pdf
    if not pdf["available"]:
        warnings.append("本次未生成 PDF，两份报告的 markdown 正文仍可直接使用。")

    status = {"pass": "ok", "warn": "partial", "reject": "rejected"}.get(report["overall"], "partial")
    return _envelope(status, report, None, warnings)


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
