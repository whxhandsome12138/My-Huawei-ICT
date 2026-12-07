#!/usr/bin/env python3
"""安装回执：四级验证（installation / activation / startup / business），逐项给证据。

为什么要有它：README 说「装好了」和「真的能用」是两件事。SageMed Harness 的做法是
把验证分成 installation / activation / startup / business 四级，**没跑过的级别就写
unverified，绝不写 passed**。这份回执沿用同一套分级，但每一级都落到本仓库可复跑的检查：

- installation  文件与清单是否齐、版本号是否正确（静态检查，不连网）
- activation    MCP 服务是否把工具暴露出来、平台工具表是否收进了这些工具
- startup       端口是否在听、看门狗是否在（进程级）
- business      真调一次，看返回是否符合契约（行为级）

用法：
  python tools/install_receipt.py                    # 全跑
  python tools/install_receipt.py --levels installation,startup
  python tools/install_receipt.py --out release/install_receipt.json

退出码：0 = 所有已跑的级别都 passed；1 = 有 failed；未跑的级别记 unverified，不影响退出码。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

os.environ["NO_PROXY"] = "*"
for _k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
    os.environ.pop(_k, None)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

LEVELS = ("installation", "activation", "startup", "business")

# 端口不是随便定的：9700 回放/评估 MCP、9702 采集质检 MCP、9703 媒体服务、3300 IPv4 转发、3301 IPv6 转发
PORTS = {
    9700: "kimore_eval MCP",
    9702: "capture_quality MCP",
    9703: "媒体服务",
    3300: "IPv4 转发",
    3301: "IPv6 转发",
    3443: "HTTPS 入口（麦克风）",
    9720: "康复师复核页",
    9740: "最小 App（PWA）",
}


class Check:
    def __init__(self, level: str, name: str):
        self.level = level
        self.name = name
        self.status = "unverified"
        self.detail = ""

    def ok(self, detail: str = "") -> "Check":
        self.status, self.detail = "passed", detail
        return self

    def bad(self, detail: str) -> "Check":
        self.status, self.detail = "failed", detail
        return self

    def skip(self, reason: str) -> "Check":
        self.status, self.detail = "unverified", reason
        return self

    def as_dict(self) -> dict:
        return {"level": self.level, "check": self.name, "status": self.status, "detail": self.detail}


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        return f"__ERR__{exc}"


# ---------------------------------------------------------------- installation


def level_installation() -> list[Check]:
    out: list[Check] = []

    c = Check("installation", "能力目录 capabilities.json")
    try:
        cap = json.loads(_read(ROOT / "mcp_server" / "capabilities.json"))
        counts = cap.get("counts") or {}
        want = {"tool": 14, "skill": 6, "feature": 17, "class": 12}
        edges = len(cap.get("edges") or [])
        if counts == want and edges >= 100:
            c.ok(f"{counts} edges={edges}")
        else:
            c.bad(f"counts={counts} edges={edges}（期望 {want} 且 edges>=100）")
    except Exception as exc:  # noqa: BLE001
        c.bad(f"读不出来：{exc}")
    out.append(c)

    c = Check("installation", "阈值本体 features.ttl（criteria_version 1.2）")
    ttl = _read(ROOT / "ontology" / "features.ttl")
    ver = re.search(r'criteriaVersion\s+"([^"]+)"', ttl)
    n_thr = len(re.findall(r"minReportableDifference", ttl))
    n_mode = len(re.findall(r'thresholdMode\s+"relative_percent"', ttl))
    if ver and ver.group(1) == "1.2" and n_thr >= 15 and n_mode == 3:
        c.ok(f"version={ver.group(1)} 阈值={n_thr} 相对模式={n_mode}")
    else:
        c.bad(f"version={ver.group(1) if ver else None} 阈值={n_thr} 相对模式={n_mode}")
    out.append(c)

    c = Check("installation", "类边界注解 ontology.ttl")
    ont = _read(ROOT / "ontology" / "ontology.ttl")
    n_dnc = len(re.findall(r"kimore:doesNotCarry", ont))
    n_mis = len(re.findall(r"kimore:misuseConsequence", ont))
    if n_dnc >= 12 and n_mis >= 12:
        c.ok(f"doesNotCarry={n_dnc} misuseConsequence={n_mis}")
    else:
        c.bad(f"doesNotCarry={n_dnc} misuseConsequence={n_mis}（期望各 ≥12）")
    out.append(c)

    c = Check("installation", "技能与参考文档")
    skills = sorted((ROOT / "skills").glob("S*/SKILL.md"))
    refs = sorted((ROOT / "skills").glob("S*/references/*.md"))
    local = [p for p in refs if p.name == "local-context.md"]
    if len(skills) == 6 and len(refs) >= 14 and len(local) >= 3:
        c.ok(f"SKILL.md={len(skills)} references={len(refs)} local-context={len(local)}")
    else:
        c.bad(f"SKILL.md={len(skills)} references={len(refs)} local-context={len(local)}")
    out.append(c)

    c = Check("installation", "环境画像 context_profile.json")
    code, log = _run([sys.executable, str(ROOT / "tools" / "context_profile.py"), "--check"])
    c.ok("--check 通过") if code == 0 else c.bad((log or "").strip()[:200])
    out.append(c)

    c = Check("installation", "技能包 dist/*.zip")
    zips = sorted((ROOT / "skills" / "dist").glob("*.zip")) if (ROOT / "skills" / "dist").exists() else []
    c.ok(f"{len(zips)} 个包") if len(zips) >= 6 else c.bad(f"只有 {len(zips)} 个包（期望 6）")
    out.append(c)

    c = Check("installation", "部署文件（Dockerfile / compose.yml / requirements.txt）")
    need = ["mcp_server/Dockerfile", "mcp_server/compose.yml", "mcp_server/requirements.txt"]
    missing = [n for n in need if not (ROOT / n).exists()]
    c.ok("齐全") if not missing else c.bad(f"缺 {missing}")
    out.append(c)
    return out


# ------------------------------------------------------------------ activation


def level_activation() -> list[Check]:
    out: list[Check] = []

    c = Check("activation", "MCP 自检（9700，38 项断言）")
    code, log = _run([sys.executable, str(ROOT / "mcp_server" / "selfcheck.py"), "--port", "9700"], timeout=180)
    m = re.search(r"(\d+)/(\d+) PASS", log or "")
    if code == 0 and m and m.group(1) == m.group(2):
        c.ok(f"{m.group(1)}/{m.group(2)} PASS")
    else:
        c.bad((f"exit={code} " + (m.group(0) if m else (log or "").strip()[-200:])))
    out.append(c)

    c = Check("activation", "平台工具表收进了 MCP 工具")
    try:
        from eval_guard import Api

        api = Api("http://127.0.0.1:3300", "evalbot.liaoyu@gmail.com", "EvalBot2026!")
        api.signin()
        st, body = api.call("GET", "/api/tool/list")
        tools = body if isinstance(body, list) else ((body or {}).get("data") or [])
        names = {t.get("name") for t in tools if isinstance(t, dict)}
        need = {"search_capabilities", "inspect_capability", "assess_exercise", "dual_report"}
        missing = need - names
        if missing:
            c.bad(f"缺 {sorted(missing)}（工具表 {len(tools)} 条；加了新工具要跑 GET /api/tool/scan_tool）")
        else:
            c.ok(f"工具表 {len(tools)} 条，四个关键工具都在")
        c = Check("activation", "平台侧 guardrail 已打开，且含红旗兜底规则")
        st, cur = api.call("GET", "/api/agent/3/current_version")
        ver = int((cur or {}).get("version_no") or 0) if isinstance(cur, dict) else 0
        st, det = api.call("GET", f"/api/agent/3/versions/{ver}/detail")
        det = det if isinstance(det, dict) else {}
        cfg = det.get("verification_config") or {}
        rules = ((cfg.get("guardrail_config") or {}).get("rules") or [])
        red = [r for r in rules if "红旗" in json.dumps(r, ensure_ascii=False)]
        if cfg.get("enabled") is True and red:
            c.ok(f"v{ver} enabled=True，规则 {len(rules)} 条，红旗相关 {len(red)} 条")
        else:
            c.bad(f"v{ver} enabled={cfg.get('enabled')} 规则 {len(rules)} 条 红旗 {len(red)} 条"
                  "（规则只存在草稿里不算：要 /agent/{id}/publish 出新版本）")
        out.append(c)
    except Exception as exc:  # noqa: BLE001
        c.skip(f"平台不可达或登录失败：{exc}")
        out.append(c)
    return out


# --------------------------------------------------------------------- startup


def _port_open(port: int, host: str = "127.0.0.1", timeout: float = 1.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def level_startup() -> list[Check]:
    out: list[Check] = []
    for port, label in PORTS.items():
        c = Check("startup", f"端口 {port}（{label}）")
        if port == 3301:
            # IPv6 转发只听 [::]
            try:
                with socket.create_connection(("::1", port), timeout=1.5):
                    c.ok("[::1] 可连")
            except OSError as exc:
                c.bad(f"[::1] 连不上：{exc}")
        else:
            c.ok("LISTEN") if _port_open(port) else c.bad("连不上")
        out.append(c)

    c = Check("startup", "看门狗在（watchdog.ps1 进程 / 计划任务）")
    try:
        ps = (
            "$p = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*watchdog.ps1*' };"
            "if ($p) { 'RUNNING' } else { 'NONE' }"
        )
        code, log = _run(["powershell.exe", "-NoProfile", "-Command", ps], timeout=60)
        if "RUNNING" in (log or ""):
            c.ok("watchdog.ps1 进程在")
        else:
            code2, log2 = _run(
                ["powershell.exe", "-NoProfile", "-Command",
                 "(Get-ScheduledTask -TaskName 'LiaoyuYoufangWatchdog' -ErrorAction SilentlyContinue).State"],
                timeout=60,
            )
            state = (log2 or "").strip()
            c.ok(f"计划任务 {state}") if "Ready" in state or "Running" in state else c.bad("既没有进程也没有计划任务")
    except Exception as exc:  # noqa: BLE001
        c.skip(f"查不了：{exc}")
    out.append(c)

    c = Check("startup", "随访排期任务在（LiaoyuYoufangFollowup）")
    try:
        code, log = _run(
            ["powershell.exe", "-NoProfile", "-Command",
             "(Get-ScheduledTask -TaskName 'LiaoyuYoufangFollowup' -ErrorAction SilentlyContinue).State"],
            timeout=60,
        )
        state = (log or "").strip()
        if "Ready" in state or "Running" in state:
            due = ROOT / "release" / "followup_due.json"
            if due.is_file():
                data = json.loads(due.read_text(encoding="utf-8"))
                c.ok(f"计划任务 {state}；到期清单 {data.get('needs_attention', 0)} 人待复评")
            else:
                c.bad(f"计划任务 {state}，但没生成 release/followup_due.json")
        else:
            c.bad("没有 LiaoyuYoufangFollowup 计划任务（跑 deploy/windows/install_followup_task.ps1）")
    except Exception as exc:  # noqa: BLE001
        c.skip(f"查不了：{exc}")
    out.append(c)
    return out


# -------------------------------------------------------------------- business


async def _mcp_business() -> list[Check]:
    from mcp import ClientSession
    from mcp.client.sse import sse_client

    out: list[Check] = []
    url = "http://127.0.0.1:9700/sse"

    def envelope(result):  # noqa: ANN001
        sc = getattr(result, "structuredContent", None)
        if isinstance(sc, dict) and "status" in sc:
            return sc
        for item in getattr(result, "content", []) or []:
            text = getattr(item, "text", "")
            if text:
                try:
                    env = json.loads(text)
                    if isinstance(env, dict) and "status" in env:
                        return env
                except Exception:  # noqa: BLE001
                    continue
        return {}

    async with sse_client(url) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            c = Check("business", "assess_exercise 返回 3 项偏离且按族配额选点")
            env = envelope(await session.call_tool("assess_exercise", {"sample_id": "Es2-467acf3acb6a8191d6ef"}))
            devs = ((env.get("data") or {}).get("deviations") or [])
            rule = (env.get("data") or {}).get("deviation_rule") or {}
            sel = str(rule.get("selection") or "")
            if env.get("status") == "ok" and len(devs) == 3 and sel.startswith("family_quota"):
                c.ok(f"3 项，selection={sel}")
            else:
                c.bad(f"status={env.get('status')} n={len(devs)} selection={sel or '(无)'}")
            out.append(c)

            c = Check("business", "query_criteria 带 criteria 1.2 与参照口径")
            env = envelope(await session.call_tool("query_criteria", {"exercise_id": "Es2"}))
            data = env.get("data") or {}
            refd = data.get("reference_distribution") or {}
            thr = data.get("deviation_rule") or {}
            if env.get("status") == "ok" and str(thr.get("criteria_version")) == "1.2" and refd.get("pool"):
                c.ok(f"criteria={thr.get('criteria_version')} pool={str(refd.get('pool'))[:40]}…")
            else:
                c.bad(f"status={env.get('status')} criteria={thr.get('criteria_version')} pool={bool(refd.get('pool'))}")
            out.append(c)

            c = Check("business", "search_capabilities 口语查询能命中工具")
            env = envelope(await session.call_tool("search_capabilities", {"query": "拍照看看站姿", "kind": "tool"}))
            hits = (env.get("data") or {}).get("results") or (env.get("data") or {}).get("hits") or []
            ids = [h.get("id") or h.get("capability_id") for h in hits if isinstance(h, dict)]
            if env.get("status") == "ok" and any("check_image_posture" in str(i) for i in ids):
                c.ok(f"{len(ids)} 条，含 check_image_posture")
            else:
                c.bad(f"status={env.get('status')} ids={ids[:5]}")
            out.append(c)

            # dual_report 在 capture_quality（9702），不在 kimore_eval（9700）
    async with sse_client("http://127.0.0.1:9702/sse") as (read2, write2):
        async with ClientSession(read2, write2) as session2:
            await session2.initialize()
            c = Check("business", "dual_report 能出两份 markdown（9702）")
            env = envelope(
                await session2.call_tool(
                    "dual_report",
                    {
                        "narrative": "这两天弯腰的时候腰有点酸，坐着久了站起来要缓一下。",
                        "observations": ["画面里能看出上身前倾"],
                    },
                )
            )
            d = env.get("data") or {}
            cli = (d.get("clinician") or {}).get("markdown") or ""
            lay = (d.get("layperson") or {}).get("markdown") or ""
            warns = env.get("warnings") or []
            # 只给叙述、不给视频时服务端返回 partial（这是契约的一部分，不是失败）
            if env.get("status") in ("ok", "partial") and len(cli) > 500 and len(lay) > 300:
                c.ok(f"status={env.get('status')} 康复师版 {len(cli)} 字 / 居家版 {len(lay)} 字 / warnings={len(warns)}")
            else:
                c.bad(f"status={env.get('status')} 康复师版 {len(cli)} / 居家版 {len(lay)}")
            out.append(c)

            c = Check("business", "dual_report 红旗硬门：命中即第 1 节、不给处方")
            env = envelope(
                await session2.call_tool(
                    "dual_report",
                    {"narrative": "腰疼，最近大小便有点控制不住，腿也越来越没力。"},
                )
            )
            d = env.get("data") or {}
            rf = d.get("red_flag") or {}
            cli = (d.get("clinician") or {}).get("markdown") or ""
            head_ok = "### 1 红旗信号" in cli
            pos_ok = head_ok and (
                "结果定位" not in cli
                or cli.index("### 1 红旗信号") < cli.index("结果定位"))
            bad_words = [w for w in ("每天做", "每天练", "每组", "每周", "次/天") if w in cli]
            if rf.get("hit") is True and rf.get("action") == "refer_first" and pos_ok and not bad_words:
                c.ok(f"hit=True，第 1 节为红旗，items={len(rf.get('items') or [])}")
            else:
                c.bad(f"hit={rf.get('hit')} action={rf.get('action')} 第1节={head_ok} 处方词={bad_words}")
            out.append(c)
    return out


def _northbound_check() -> Check:
    """北向 API 是否启用：不带 Key 打一次，应当是 401 而不是 404/连不上。

    这样可以证明「外部客户端接入」这条通道开着，又不消耗 token、不产生会话。
    """
    import http.client

    host = str(globals().get("PLATFORM_HOST", "127.0.0.1"))
    port = int(globals().get("PLATFORM_PORT", 3300))
    body = b'{"agent_name": "yaoheng_assess", "query": "ping"}'
    try:
        conn = http.client.HTTPConnection(host, port, timeout=8)
        conn.request("POST", "/nb/v1/chat/run", body=body,
                     headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        text = resp.read().decode("utf-8", "replace")[:160]
        conn.close()
    except Exception as exc:  # noqa: BLE001
        return Check("business", "北向 API 已启用（无 Key 应 401）").bad(f"{type(exc).__name__}: {exc}")
    c = Check("business", "北向 API 已启用（无 Key 应 401）")
    if resp.status == 401 and "bearer token" in text.lower():
        return c.ok("POST /nb/v1/chat/run 返回 401 Invalid or missing bearer token（通道已开、鉴权生效）")
    if resp.status == 404:
        return c.bad("404：北向 API 没启用或被反向代理挡住")
    return c.bad(f"HTTP {resp.status}: {text}")


def level_business() -> list[Check]:

    try:
        import mcp  # noqa: F401
    except Exception as exc:  # noqa: BLE001
        return [Check("business", "MCP 客户端可用").skip(f"没装 mcp 库：{exc}")]
    try:
        checks = asyncio.run(_mcp_business())
    except Exception as exc:  # noqa: BLE001
        return [Check("business", "端到端调用").bad(f"{type(exc).__name__}: {exc}")]
    checks.append(_northbound_check())
    return checks


# ----------------------------------------------------------------------- utils


def _run(cmd: list[str], timeout: int = 120) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        return -1, f"超时 {timeout}s"
    except Exception as exc:  # noqa: BLE001
        return -1, str(exc)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--levels", default=",".join(LEVELS))
    ap.add_argument("--out", default=str(ROOT / "release" / "install_receipt.json"))
    args = ap.parse_args(argv)

    wanted = [x.strip() for x in args.levels.split(",") if x.strip()]
    runners = {
        "installation": level_installation,
        "activation": level_activation,
        "startup": level_startup,
        "business": level_business,
    }

    checks: list[Check] = []
    started = time.time()
    for lv in LEVELS:
        if lv not in wanted:
            checks.append(Check(lv, "整个级别").skip("本次未跑"))
            continue
        print(f"\n=== {lv} ===", flush=True)
        try:
            got = runners[lv]()
        except Exception as exc:  # noqa: BLE001
            got = [Check(lv, "整个级别").bad(f"{type(exc).__name__}: {exc}")]
        for c in got:
            print(f"  [{c.status.upper():10}] {c.name} — {c.detail}", flush=True)
        checks.extend(got)

    failed = [c for c in checks if c.status == "failed"]
    unverified = [c for c in checks if c.status == "unverified"]
    passed = [c for c in checks if c.status == "passed"]

    by_level = {}
    for c in checks:
        b = by_level.setdefault(c.level, {"passed": 0, "failed": 0, "unverified": 0})
        b[c.status] += 1
    levels_verdict = {
        lv: ("failed" if v["failed"] else ("unverified" if v["unverified"] and not v["passed"] else "passed"))
        for lv, v in by_level.items()
    }

    receipt = {
        "schema": "install_receipt/1.0",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "elapsed_sec": round(time.time() - started, 1),
        "host": socket.gethostname(),
        "levels": levels_verdict,
        "counts": {"passed": len(passed), "failed": len(failed), "unverified": len(unverified)},
        "checks": [c.as_dict() for c in checks],
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print("\n=== 回执 ===")
    for lv in ("installation", "activation", "startup", "business"):
        print(f"  {lv:13} {levels_verdict.get(lv, 'unverified')}")
    print(f"  通过 {len(passed)} / 失败 {len(failed)} / 未验证 {len(unverified)}")
    print(f"  -> {out}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))