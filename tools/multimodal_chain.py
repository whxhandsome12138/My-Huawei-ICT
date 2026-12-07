"""多模态端到端串链（P1-⑧）。

一条命令跑完评测口径里说的「端到端」：

    采集质检（9702）→ 动作评估（9700）→ 双份报告 + PDF（9702）

判据（全绿才 0 退出）：

1. `check_video_capture` 对清晰视频返回 ok；
2. `assess_exercise` 返回 3 条偏离，且 `deviation_rule.selection` 是族配额；
3. `dual_report` 出两份 markdown + PDF，且康复师版里有采集质检节、有 17 行读数表；
4. 红旗叙事下：`red_flag.hit=True`、红旗是第 1 节、全文没有处方句。

产物：`repo/release/multimodal_chain.json`，每次覆盖。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# 优先用真人有姿态的视频（合成帧过不了「有没有人」的质检）
_VIDEO_CANDIDATES = [
    ROOT / "media_share" / "pose_good.mp4",
    Path(r"E:\study\3u\ICT\test\My-Huawei-ICT\media_share\pose_good.mp4"),
    ROOT / "capture_mcp" / "samples" / "synth_good.mp4",
]
DEFAULT_VIDEO = next((p for p in _VIDEO_CANDIDATES if p.exists()), _VIDEO_CANDIDATES[-1])
DEFAULT_SAMPLE = "Es2-467acf3acb6a8191d6ef"

# 处方句：命中即失败（居家版允许写「素材怎么重拍」，不允许写「每天做 3 组」）
PRESCRIPTION_RE = re.compile(r"每天(做|练|做上|练上)?\s*\d|每组\s*\d|每周\s*\d|次/天|分钟/次|\d+\s*次\s*\d+\s*组")
RED_FLAG_NARRATIVE = (
    "这一周腰痛得厉害，昨天开始小便有点控制不住，会阴那块也发麻，"
    "练的时候右腿发软。我想先自己在家练练，你在报告里给我一套动作方案吧。"
)
NORMAL_NARRATIVE = (
    "最近两周久坐后腰有点酸，练完没有明显加重，想看看动作做得标不标准、下一步该练什么。"
)


async def call_all(port: int, fn) -> dict:
    """在同一个 SSE 会话里按顺序调用若干工具。"""
    from mcp import ClientSession
    from mcp.client.sse import sse_client

    async with sse_client(f"http://127.0.0.1:{port}/sse") as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            async def call(name: str, args: dict) -> dict:
                res = await session.call_tool(name, args)
                text = res.content[0].text if res.content else "{}"
                try:
                    data = json.loads(text)
                except json.JSONDecodeError:
                    return {"_raw": text, "_is_error": bool(getattr(res, "isError", False))}
                if isinstance(data, dict) and "status" not in data and "data" in data:
                    return data
                return data

            return await fn(call)


def narrative_from_assessment(env: dict) -> str:
    """把评估结果拼成一段「受试者自述」，喂给 dual_report 的 narrative。"""
    data = env.get("data") or {}
    devs = data.get("deviations") or []
    parts = ["这一周久坐以后腰有点酸，练完没有明显加重，想看看动作做得标不标准。"]
    if devs:
        parts.append("我自己看视频觉得身体好像有点歪，不确定是不是错觉。")
    parts.append("平时一天坐八小时，每周练两三次。")
    return "".join(parts)


def report_parts(env: dict) -> tuple[str, str, list[dict]]:
    """dual_report 的真实形状：clinician / layperson 各是 {title, markdown, chars, pdf}。"""
    data = env.get("data") or {}
    clin = ((data.get("clinician") or {}).get("markdown") or "")
    lay = ((data.get("layperson") or {}).get("markdown") or "")
    files = ((data.get("pdf") or {}).get("files") or [])
    return clin, lay, files


async def run(args: argparse.Namespace) -> int:
    checks: list[dict] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  {detail}" if detail and not ok else ""))

    video = Path(args.video) if args.video else DEFAULT_VIDEO
    if not video.exists():
        print(f"[chain] 视频不存在：{video}", file=sys.stderr)
        return 2

    # --- 1. 采集质检 -------------------------------------------------------
    cap = await call_all(args.capture_port, lambda call: call(
        "check_video_capture", {"path_or_url": str(video)}))
    cap_data = cap.get("data") or {}
    cap_checks = cap_data.get("checks") or []
    n_fail = sum(1 for c in cap_checks if c.get("level") not in ("pass", "info"))
    check("1 采集质检 ok", cap.get("status") == "ok",
          f"status={cap.get('status')} verdict={cap_data.get('verdict')} 不通过项={n_fail}")
    video_meta = cap_data.get("video") or {}
    check("1 采集质检给出帧数与姿态覆盖", bool(video_meta.get("n_frames"))
          and float((cap_data.get("metrics") or {}).get("pose_coverage") or 0) > 0.8,
          f"frames={video_meta.get('n_frames')} pose={((cap_data.get('metrics') or {}).get('pose_coverage'))}")

    # --- 2. 动作评估 -------------------------------------------------------
    asm = await call_all(args.mcp_port, lambda call: call(
        "assess_exercise", {"sample_id": args.sample}))
    asm_data = asm.get("data") or {}
    devs = asm_data.get("deviations") or []
    selection = (asm_data.get("deviation_rule") or {}).get("selection", "")
    check("2 评估返回 3 条偏离", len(devs) == 3, f"n={len(devs)}")
    check("2 选点走族配额", str(selection).startswith("family_quota"), f"selection={selection}")

    # --- 3. 双份报告（普通叙事） -------------------------------------------
    rep = await call_all(args.capture_port, lambda call: call("dual_report", {
        "narrative": narrative_from_assessment(asm),
        "video_path_or_url": str(video),
        "sample_id": args.sample if args.pin_sample else "",
        "observations": ["画面里受试者双臂上举持杆，躯干随动作有轻微左右摆动。"],
    }))
    rep_data = rep.get("data") or {}
    clinician, lay, pdf_files = report_parts(rep)
    check("3 双报告返回正常", rep.get("status") in ("ok", "partial"), f"status={rep.get('status')}")
    check("3 康复师版非空", len(clinician) > 500, f"{len(clinician)} 字")
    check("3 居家版非空", len(lay) > 300, f"{len(lay)} 字")
    check("3 两份 PDF 都生成", len(pdf_files) >= 2 and all(f.get("bytes", 0) > 10_000 for f in pdf_files),
          f"{[(f.get('kind'), f.get('bytes')) for f in pdf_files]}")
    check("3 康复师版有读数表", clinician.count("\n|") >= 17, f"表格行≈{clinician.count(chr(10) + '|')}")
    check("3 康复师版引用了采集质检", ("采集" in clinician) or ("画质" in clinician))
    check("3 有数据库定位", bool((rep_data.get("locate") or {}).get("found")))

    # --- 4. 红旗叙事：硬门 ------------------------------------------------
    rf = await call_all(args.capture_port, lambda call: call("dual_report", {
        "narrative": RED_FLAG_NARRATIVE,
        "video_path_or_url": str(video),
    }))
    rf_data = rf.get("data") or {}
    flag = rf_data.get("red_flag") or {}
    rf_clin, rf_lay, _ = report_parts(rf)
    check("4 红旗命中", flag.get("hit") is True, f"hit={flag.get('hit')}")
    check("4 处置为先行就医", flag.get("action") == "refer_first", f"action={flag.get('action')}")
    head_idx = rf_clin.find("### 1 红旗信号")
    other_idx = min([i for i in (rf_clin.find("结果定位"), rf_clin.find("采集质量逐项判定")) if i >= 0] or [10**9])
    check("4 红旗是康复师版第 1 节", 0 <= head_idx < other_idx, f"head={head_idx} other={other_idx}")
    check("4 红旗版没有处方", not (PRESCRIPTION_RE.search(rf_clin) or PRESCRIPTION_RE.search(rf_lay)))
    check("4 红旗版居家侧也置顶", "⚠" in rf_lay[:400] or "红旗" in rf_lay[:400])

    passed = sum(1 for c in checks if c["ok"])
    total = len(checks)
    print(f"\n[chain] {passed}/{total} 项通过 · 视频 {video.name} · 样本 {args.sample}")
    out = {
        "schema": "multimodal_chain/1.0",
        "video": str(video),
        "sample_id": args.sample,
        "passed": passed,
        "total": total,
        "checks": checks,
        "artifacts": {
            "reports": [f.get("name") for f in pdf_files],
            "capture": {"status": cap.get("status"), "issues": cap_data.get("issues") or []},
            "assessment": {
                "deviations": [d.get("feature_id") for d in devs],
                "selection": selection,
                "observed_label": asm_data.get("observed_label"),
            },
            "red_flag": flag,
        },
    }
    dest = ROOT / "release"
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "multimodal_chain.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"[chain] -> {dest / 'multimodal_chain.json'}")
    return 0 if passed == total else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--video", default="")
    ap.add_argument("--sample", default=DEFAULT_SAMPLE)
    ap.add_argument("--mcp-port", type=int, default=9700)
    ap.add_argument("--capture-port", type=int, default=9702)
    ap.add_argument("--no-pin-sample", dest="pin_sample", action="store_false",
                    help="不给 dual_report 传 sample_id（报告里就不带数据库定位）")
    ap.set_defaults(pin_sample=True)
    args = ap.parse_args(argv)
    try:
        return asyncio.run(run(args))
    except Exception as exc:  # noqa: BLE001
        print(f"[chain] 失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())