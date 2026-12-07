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
REPORT_DIR = Path(os.environ.get("REPORT_DIR") or (HERE.parent / "media_share" / "reports"))

PASS: list[str] = []
FAIL: list[str] = []
SKIP: list[str] = []


def skip(name: str, why: str) -> None:
    """环境缺料（比如测试视频不存在）不是代码回归，单独计数，不算失败。"""
    SKIP.append(name)
    print(f"SKIP  {name}  {why}")


def check(name: str, cond: bool, detail: str = "", fail_only: bool = False) -> None:
    """fail_only=True 的 detail 是「失败时才该看到的文案」，通过时不要打。

    以前 detail 无条件拼在行尾，于是「落盘校验失败」「error」这类失败文案会
    跟着 PASS 一起打出来，看日志的人会以为挂了。
    """
    (PASS if cond else FAIL).append(name)
    show = detail and (not fail_only or not cond)
    print(f"{'PASS' if cond else 'FAIL'}  {name}{('  ' + detail) if show else ''}")


async def run_tools(port: int, media_base: str, late_entry: Path | None = None) -> dict:
    from mcp import ClientSession
    from mcp.client.sse import sse_client

    out: dict[str, object] = {"_media_base": media_base}
    if late_entry is not None:
        out["_late_entry"] = late_entry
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
            if out.get("_late_entry"):
                out["late_entry"] = await call("check_video_capture",
                                               {"path_or_url": str(out["_late_entry"])})
            out["missing"] = await call("check_video_capture", {"path_or_url": r"C:\definitely\not\here.mp4"})
            out["relative"] = await call("check_video_capture", {"path_or_url": "demo.mp4"})
            out["traversal"] = await call("check_video_capture", {"path_or_url": r"C:\a\..\b\c.mp4"})
            out["badformat"] = await call("check_video_capture", {"path_or_url": str(HERE / "server.py")})
            out["sample_n_bad"] = await call("check_video_capture", {"path_or_url": str(SAMPLES / "synth_good.mp4"), "sample_n": 1})
            # URL 通路：起一个只读本地 HTTP 服务指向 samples/，让工具自己下载。
            # 这样测的是真实下载路径，不依赖外网。
            out["url_ok"] = await call("check_video_capture", {"path_or_url": f"{out['_media_base']}/synth_good.mp4"})
            out["url_404"] = await call("check_video_capture", {"path_or_url": f"{out['_media_base']}/nope.mp4"})
            out["url_scheme"] = await call("check_video_capture", {"path_or_url": "ftp://example.com/a.mp4"})
            out["url_badext"] = await call("check_video_capture", {"path_or_url": f"{out['_media_base']}/server.py"})
            out["img_url_ok"] = await call("check_image_posture", {"path_or_url": f"{out['_media_base']}/synth_good.mp4"})

            # 双份报告（v1.2 新增）：同一份数据 → 康复师版 + 居家版
            out["rep_video"] = await call("dual_report", {
                "narrative": "我腰疼，往左边弯的时候更明显，每天练两次。",
                "video_path_or_url": f"{out['_media_base']}/synth_good.mp4",
                "observations": ["画面中是一个合成的测试图形。"],
            })
            out["rep_empty"] = await call("dual_report", {})
            out["rep_narrative_only"] = await call("dual_report", {"narrative": "我最近腰不舒服。"})
            out["rep_badmedia"] = await call("dual_report", {"video_path_or_url": r"C:\definitely\not\here.mp4"})
            # 定位 + PDF（v1.3 新增）：给编号时康复师版要能反解到数据集路径
            out["rep_located"] = await call("dual_report", {
                "narrative": "我腰疼，往左边弯的时候更明显。",
                "sample_id": "Es2-467acf3acb6a8191d6ef",
            })
            out["rep_bad_id"] = await call("dual_report", {
                "narrative": "我腰疼。",
                "sample_id": "Es2-00000000000000000000",
            })
            # 红旗信号：命中就不该只谈素材
            out["rep_redflag"] = await call("dual_report", {
                "narrative": "腰疼，最近大小便有点控制不住，腿也越来越没力。",
            })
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


def ensure_late_entry() -> Path | None:
    """构造「受试者中途才走进画面」的素材，专门压 det[0] is None 这条崩溃路径。

    为什么必须专测：assess_video 早期用 det[0].keys() 取关节名，若第 1 个采样帧
    没检测到人（镜头先对着空墙、人再入镜，实拍里非常常见），det[0] 是 None，
    整段素材会抛 AttributeError，被 server 包装成 DECODE_FAILED 报「解码失败」，
    用户会以为文件坏了。合成素材（synth_*）全程无人，测不到这条路径。
    """
    src = HERE.parent / "media_share" / "pose_good.mp4"
    dst = SAMPLES / "late_entry.mp4"
    if dst.exists():
        return dst
    if not src.exists():
        return None
    import cv2
    import numpy as np

    cap = cv2.VideoCapture(str(src))
    if not cap.isOpened():
        return None
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    frames = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        frames.append(f)
    cap.release()
    if not frames:
        return None

    blank = np.full((h, w, 3), 150, dtype=np.uint8)
    n_blank = int(len(frames) * 0.55)
    vw = cv2.VideoWriter(str(dst), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    for f in [blank.copy() for _ in range(n_blank)] + frames:
        vw.write(f)
    vw.release()
    return dst if dst.exists() else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9702)
    ap.add_argument("--keep", action="store_true", help="不自动关闭服务（调试用）")
    args = ap.parse_args()

    ensure_samples()
    late_entry = ensure_late_entry()

    py = sys.executable

    # 给 URL 通路准备一个只读 HTTP 服务，指向 samples/。
    # 用标准库起，不依赖外网，也不需要用户手动开。
    import functools
    import threading
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    class _QuietHandler(SimpleHTTPRequestHandler):
        def log_message(self, *args, **kwargs):  # noqa: ARG002
            pass

    handler = functools.partial(_QuietHandler, directory=str(SAMPLES))
    media_port = args.port + 500
    media_srv = ThreadingHTTPServer(("127.0.0.1", media_port), handler)
    threading.Thread(target=media_srv.serve_forever, daemon=True).start()
    media_base = f"http://127.0.0.1:{media_port}"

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

        res = asyncio.run(run_tools(args.port, media_base, late_entry))
        print("工具：" + ", ".join(res["tools"]))
        check("工具清单 = 三个",
              res["tools"] == ["check_image_posture", "check_video_capture", "dual_report"],
              str(res["tools"]))

        good = res["good_ok"]
        check("正常素材：信封完整",
              all(k in good for k in ("schema_version", "request_id", "status", "data", "warnings", "error", "provenance")),
              f"status={good.get('status')} error={good.get('error')}", fail_only=True)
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
        _m = (good.get("data") or {}).get("metrics") or {}
        # 无人素材里 hit 为空，crop_ratio 合法为 None（无法评估裁切），所以只要求键存在。
        check("正常素材：指标带「模糊帧占比」与「裁切占比」",
              isinstance(_m.get("blur_frame_ratio"), (int, float))
              and "crop_ratio" in _m,
              f"blur={_m.get('blur_frame_ratio')} crop={_m.get('crop_ratio')}")
        _person = next((c for c in (good.get("data") or {}).get("checks", [])
                        if c.get("name") == "person"), None)
        check("无人入镜：单独给出 person 项，且信息里点明「画面里没有人」",
              _person is not None and _person.get("level") == "reject"
              and "没有人" in str(_person.get("message", "")),
              str(_person))

        dark = res["dark"]
        check("过暗素材：亮度 reject", level_of(dark, "brightness") == "reject")
        check("过暗素材：清晰度降级为 warn 而非 reject",
              level_of(dark, "sharpness") == "warn")

        blur = res["blur"]
        check("模糊素材：清晰度 reject", level_of(blur, "sharpness") == "reject")

        tiny = res["tiny"]
        check("低分辨率素材：分辨率 reject", level_of(tiny, "resolution") == "reject")

        # 回归：第 1 个采样帧没检测到人（受试者中途入镜）不该整段崩成 DECODE_FAILED。
        # 旧代码在 assess_video 里用 det[0].keys()，det[0] 为 None 时抛 AttributeError，
        # 被 server 包成 DECODE_FAILED「视频解码失败」，用户会以为文件坏了。
        late = res.get("late_entry")
        if late is None:
            skip("中途入镜：素材可构造", "media_share/pose_good.mp4 缺失，跳过错位回归用例")
        else:
            check("中途入镜：不报解码失败",
                  late.get("status") in ("ok", "partial", "rejected")
                  and not (late.get("error") or {}).get("code"),
                  f"status={late.get('status')} error={(late.get('error') or {}).get('code')}",
                  fail_only=True)
            check("中途入镜：姿态覆盖按实际可见比例算，不是 0 或 1",
                  0.0 < float((late.get("data") or {}).get("metrics", {})
                              .get("pose_coverage") or 0.0) < 1.0,
                  str((late.get("data") or {}).get("metrics", {}).get("pose_coverage")))

        check("文件不存在 → FILE_NOT_FOUND",
              res["missing"]["error"]["code"] == "FILE_NOT_FOUND")
        check("相对路径 → INVALID_ARGUMENT",
              res["relative"]["error"]["code"] == "INVALID_ARGUMENT")
        check("路径穿越 → INVALID_ARGUMENT",
              res["traversal"]["error"]["code"] == "INVALID_ARGUMENT")
        check("非视频扩展名 → UNSUPPORTED_FORMAT",
              res["badformat"]["error"]["code"] == "UNSUPPORTED_FORMAT")
        check("sample_n 越界 → 协议层拒绝",
              bool(res["sample_n_bad"].get("_is_error")) or bool(res["sample_n_bad"].get("error")),
              str(res["sample_n_bad"])[:80])
        check("业务错误不抛协议异常（都有 error.code）",
              all(res[k].get("error", {}).get("code") for k in
                  ("missing", "relative", "traversal", "badformat")))

        # URL 通路（v1.1 新增：工具自己下载）
        url_ok = res["url_ok"]
        check("http URL：能下载并完成质检",
              url_ok.get("status") in ("ok", "partial", "rejected")
              and level_of(url_ok, "brightness") != "missing",
              str(url_ok.get("status")))
        check("http URL：file.source_url 回填原始网址",
              (url_ok.get("data") or {}).get("file", {}).get("source_url", "").startswith("http"))
        check("http URL 404 → FILE_NOT_FOUND",
              res["url_404"]["error"]["code"] == "FILE_NOT_FOUND")
        check("ftp:// → UNSUPPORTED_ARGUMENT",
              res["url_scheme"]["error"]["code"] == "UNSUPPORTED_ARGUMENT")
        check("URL 指向非媒体 → UNSUPPORTED_FORMAT",
              res["url_badext"]["error"]["code"] == "UNSUPPORTED_FORMAT")
        check("图片工具也吃 URL（视频当图片会被格式挡下，不崩）",
              res["img_url_ok"]["error"]["code"] == "UNSUPPORTED_FORMAT")

        # 下载的临时文件必须被清掉，不能越攒越多
        import glob
        import tempfile as _tf
        leftover = glob.glob(os.path.join(_tf.gettempdir(), "capture_mcp_dl", "*"))
        check("下载的临时文件已清理", len(leftover) == 0, f"残留 {len(leftover)} 个")

        # 双份报告（v1.2 新增）
        rep = res["rep_video"]
        rdata = rep.get("data") or {}
        check("双报告：信封 status 与 verdict 一致",
              rep.get("status") in ("ok", "partial", "rejected") and rdata.get("kind") == "dual_report",
              str(rep.get("status")))
        check("双报告：两份都在，且都非空",
              len((rdata.get("clinician") or {}).get("markdown", "")) > 200
              and len((rdata.get("layperson") or {}).get("markdown", "")) > 200,
              f"clin={len((rdata.get('clinician') or {}).get('markdown',''))} "
              f"lay={len((rdata.get('layperson') or {}).get('markdown',''))}")
        check("双报告：康复师版含实测读数与阈值表",
              "采集质量逐项判定" in (rdata.get("clinician") or {}).get("markdown", "")
              and "判定阈值" in (rdata.get("clinician") or {}).get("markdown", ""))
        check("双报告：康复师版引用自述原文",
              "我腰疼" in (rdata.get("clinician") or {}).get("markdown", ""))
        check("双报告：画面观察与量化判定互为补充",
              "画面观察" in (rdata.get("clinician") or {}).get("markdown", "")
              and "与第 2 节的量化判定互为补充"
                  in (rdata.get("clinician") or {}).get("markdown", ""))
        lay_md = (rdata.get("layperson") or {}).get("markdown", "")
        check("双报告：居家版结尾指向正规康复师面诊",
              "正规康复师" in lay_md and "面诊" in lay_md)
        check("双报告：居家版不出现专业黑话",
              not any(w in lay_md for w in ("参照中位数", "质量位", "pass", "partial",
                                            "excursion", "额状面", "峰值倾角")),
              lay_md[:0] or "")
        check("双报告：一致性校验通过（居家版无独有数字）",
              rdata.get("consistency", {}).get("ok") is True,
              str(rdata.get("consistency", {}).get("layperson_only_numbers")))
        check("双报告：居家版逐项映射到人话（不含原始条目名）",
              "brightness" not in lay_md and "pose_coverage" not in lay_md)

        check("双报告：无参数 → INVALID_ARGUMENT",
              res["rep_empty"].get("error", {}).get("code") == "INVALID_ARGUMENT")
        rn = res["rep_narrative_only"]
        check("双报告：只有自述也能出（范围如实标注）",
              rn.get("status") in ("ok", "partial")
              and "本轮为自述整理" in ((rn.get("data") or {}).get("clinician") or {}).get("markdown", "")
              and bool(rn.get("warnings")))
        check("双报告：素材不存在 → FILE_NOT_FOUND（不静默降级成纯文本报告）",
              res["rep_badmedia"].get("error", {}).get("code") == "FILE_NOT_FOUND")

        # ---- 定位与 PDF（v1.3 新增）
        rl = res["rep_located"].get("data") or {}
        lclin = (rl.get("clinician") or {}).get("markdown", "")
        check("定位：给了编号 → found=true 且反解到受试者与录制批次",
              (rl.get("locate") or {}).get("found") is True
              and (rl.get("locate") or {}).get("subject") == "E_ID1",
              str(rl.get("locate")))
        check("定位：康复师版第一节就是「结果定位」且给出原始文件路径",
              "结果定位" in lclin
              and "JointPosition011214_103845.csv" in lclin
              and lclin.find("结果定位") < lclin.find("自述与现象"),
              "节次顺序或路径缺失", fail_only=True)
        check("定位：给出同批分位（描述性，对照用）",
              "cTS 在队列中的百分位" in lclin and "用于横向对照" in lclin)
        check("定位：编号对不上 → found=false 但报告仍产出（不拦）",
              (res["rep_bad_id"].get("data") or {}).get("locate", {}).get("found") is False
              and res["rep_bad_id"].get("status") in ("ok", "partial"))

        # 「缺失项」那节不能自相矛盾：第 1 节已按编号定位成功时，
        # 第 9 节还写「没有 Es2 记录编号」就是报告自己打自己的脸。
        lbad = (res["rep_bad_id"].get("data") or {}).get("clinician", {}).get("markdown", "")
        check("定位：定位成功时不写「没有 Es2 记录编号」",
              "结果定位" in lclin and "没有 Es2 记录编号" not in lclin
              and "未提供 Es2 记录编号" not in lclin)
        check("定位：编号查不到时如实说明（且不回退成「没有编号」）",
              "未在 KIMORE 队列中匹配到对应录制" in lbad
              and "未提供 Es2 记录编号" not in lbad)
        # 纯自述报告（无素材、无编号）不能印出 absent（）这种半成品。
        lone = (res["rep_narrative_only"].get("data") or {}).get("clinician", {}).get("markdown", "")
        check("自述-only：总体判定有中文说明，不出现 absent/空括号",
              "本轮没有素材，未做采集质检" in lone
              and "absent" not in lone and "（）" not in lone)
        check("自述-only：不把「没有编号」写成居家用户的欠缺项",
              "居家训练者无需提供" not in lone
              and "未关联 KIMORE 动作记录" in lone)

        # ---- 居家版详细建议（v1.3 新增）
        rv = res["rep_video"].get("data") or {}
        vlay = (rv.get("layperson") or {}).get("markdown", "")
        check("建议：居家版含素材整改分步（编号列表）与面诊提问清单",
              "怎么改：一步一步来" in vlay and "面诊时可以直接照着问" in vlay)
        check("建议：不写组数/次数/时长（no_prescription 标记为真）",
              (rv.get("advice") or {}).get("no_prescription") is True)
        check("建议：报告里不出现自我设限式段落",
              "这份东西不能做什么" not in vlay
              and "不能当诊断" not in vlay
              and "不能当训练方案" not in vlay)
        rf = res["rep_redflag"].get("data") or {}
        check("红旗：命中大小便/下肢无力 → 置顶警示并要求先就医",
              (rf.get("advice") or {}).get("priority") == "urgent"
              and "先去医院骨科或康复科就诊"
                  in (rf.get("layperson") or {}).get("markdown", "")
              and len((rf.get("advice") or {}).get("red_flags") or []) >= 2,
              str((rf.get("advice") or {}).get("red_flags")))
        rf_flag = rf.get("red_flag") or {}
        rf_clin = (rf.get("clinician") or {}).get("markdown", "")
        check("红旗硬门：数据里带 red_flag.hit / action=refer_first",
              rf_flag.get("hit") is True and rf_flag.get("action") == "refer_first"
              and len(rf_flag.get("items") or []) >= 2,
              str(rf_flag)[:160])
        check("红旗硬门：康复师版第 1 节就是「红旗信号」（排在素材与定位之前）",
              "### 1 红旗信号" in rf_clin
              and rf_clin.index("### 1 红旗信号")
                  < min([rf_clin.index(x) for x in ("结果定位", "采集质量逐项判定")
                         if x in rf_clin] or [10 ** 9]),
              "第 1 节不是红旗信号")
        check("红旗硬门：命中时不出现动作/组数/频次处方",
              not any(w in rf_clin for w in ("每天做", "每天练", "每组", "每周", "次/天", "分钟/次")),
              "康复师版出现处方式表述", fail_only=True)
        no_rf = (res["rep_narrative_only"].get("data") or {}).get("red_flag") or {}
        check("红旗硬门：普通自述不误报（red_flag.hit=False）",
              no_rf.get("hit") is False and no_rf.get("action") == "none",
              str(no_rf)[:120])

        # ---- PDF 输出（v1.3 新增）
        pdf = rv.get("pdf") or {}
        files = pdf.get("files") or []
        check("PDF：两份都生成了，且带可访问的 URL",
              pdf.get("available") is True and len(files) == 2
              and all(f.get("url", "").endswith(".pdf") for f in files),
              str([f.get("name") for f in files]))
        check("PDF：文件真实落盘且字节数与返回一致",
              all(os.path.isfile(os.path.join(str(REPORT_DIR), f["name"]))
                  and os.path.getsize(os.path.join(str(REPORT_DIR), f["name"])) == f["bytes"]
                  for f in files),
              "落盘校验失败", fail_only=True)
        check("PDF：渲染耗时在可接受范围（单份 < 30s）",
              all(f.get("elapsed_ms", 1e9) < 30000 for f in files),
              str([f.get("elapsed_ms") for f in files]))

        print(f"\n结果：PASS {len(PASS)} / FAIL {len(FAIL)} / SKIP {len(SKIP)}")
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
