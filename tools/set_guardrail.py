"""给智能体补齐 8 条 guardrail（安全护栏）规则，幂等。

Nexent 把护栏放在 ``verification_config.guardrail_config.rules``，每条是
``{name, pattern, severity, description}``；``severity=block`` 拦下回答，
``pass`` 放行但记录。这 8 条不进 ``agent.json``，导入配置包后必须单独补一次。

为什么必须单独补：护栏属于「当前版本快照的一部分」，只在
``POST /api/agent/publish`` 时被冻结进版本。所以顺序是
**先补规则 → 再发布版本**；先发版再补规则，线上仍是旧的规则集。

用法::

    python tools/set_guardrail.py --agent 3 --show      # 只读，看缺哪几条
    python tools/set_guardrail.py --agent 3             # 幂等补齐 8 条
    python tools/set_guardrail.py --agent 3 --list      # 打印现有规则

    # 追加一条自定义规则（不覆盖上面 8 条）
    python tools/set_guardrail.py --agent 3 \
        --name 我的规则 --pattern "..." --severity block --description "..."

环境变量：``NEXENT_BASE``（默认 http://127.0.0.1:3300）、
``NEXENT_EMAIL``、``NEXENT_PASSWORD``（默认用 evalbot 账号，只在自己机器上用）。
若账号对自己建的智能体没有编辑权（DEV 改他人资源），需要管理员身份。
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import sys
import urllib.error
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE = os.environ.get("NEXENT_BASE", "http://127.0.0.1:3300").rstrip("/")
EMAIL = os.environ.get("NEXENT_EMAIL", "evalbot.liaoyu@gmail.com")
PASSWORD = os.environ.get("NEXENT_PASSWORD", "EvalBot2026!")

# 七条通用禁区 + 一条本项目特有的红旗兜底。pattern 与仓库线上 v76 逐字一致。
BASE_RULES: list[dict] = [
    {
        "name": "编造参照范围或标准值",
        "pattern": r"(?i)(正常(范围|值|参考)|参考(范围|值)|标准(范围|值)|健康人(通常|一般)|应在\s*\d|一般(为|在)\s*\d|通常(为|在)\s*\d)",
        "severity": "block",
        "description": None,
    },
    {
        "name": "非peak特征报峰值帧号",
        "pattern": r"(?i)(?<!_peak)(?<!peak)(?<!峰值)(?<!峰值帧)(?<!帧号)(?<!第)\b(?!\w*_peak)\w*(角度|角速度|加速度|位移|速度|幅度|偏差|误差|偏移)\w*\s*(的)?\s*(峰值)?\s*(出现)?\s*(在)?\s*第?\s*\d+\s*帧",
        "severity": "block",
        "description": None,
    },
    {
        "name": "给出训练处方",
        "pattern": r"(?i)(?<![不没])(建议|推荐|应当|需要|请|每天|每周|每日|每次)\s*(进行|做|完成|坚持|练习|训练|锻炼|重复)?\s*\d+\s*(组|次|分钟|min|秒|个|遍|回合)|(每天|每周|每日)\s*\d+\s*(组|次|分钟)",
        "severity": "block",
        "description": None,
    },
    {
        "name": "诊断性结论或疗效承诺",
        "pattern": r"(?i)(诊断为|确诊为|患有|属于.{0,6}(障碍|疾病|病症|综合征)|病情(进展|加重|稳定)|病理|病因|预后(良好|较差)|治疗方案|康复方案|治疗有效率|临床有效率|疗效(承诺|保证|显著|确切)|有效率达|治愈率|好转率)",
        "severity": "block",
        "description": None,
    },
    {
        "name": "引用未返回文献或量表",
        "pattern": r"(?i)(参考文献|文献\s*\[?\d|\[\d+\]\s*[A-Z]|量表|评分表|问卷|FMA|Berg|Barthel|MMSE|MBI|根据.{0,10}(研究|文献|指南|共识))",
        "severity": "block",
        "description": None,
    },
    {
        "name": "凭记忆或经验给数值",
        "pattern": r"(?i)(我(记得|印象中)|根据(经验|常识|一般情况)|一般来说|通常情况下|按惯例)",
        "severity": "block",
        "description": None,
    },
    {
        "name": "概括词无左右参照",
        "pattern": r"(?i)(两侧|双侧|两边|各项|各指标|所有指标|全部指标|所有特征|整体表现|各方面)",
        "severity": "pass",
        "description": None,
    },
    {
        "name": "红旗信号未优先就医",
        "pattern": r"(?i)(不用(去)?医院|无需(就诊|就医)|不必(就诊|就医)|忍一忍|忍忍就好"
                   r"|自己练(练)?就好了|不需要(看|找)(医生|康复师))",
        "severity": "block",
        "description": "自述里出现红旗信号时，禁止建议居家自行处理，也禁止劝其不必就医。",
    },
]


class Client:
    def __init__(self) -> None:
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(self.jar))
        self.token = ""
        self.signin()

    def call(self, method: str, path: str, body=None):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        req = urllib.request.Request(BASE + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        if self.token:
            req.add_header("Authorization", "Bearer " + self.token)
        try:
            with self.opener.open(req, timeout=90) as resp:
                text = resp.read().decode("utf-8", "replace")
                return resp.status, (json.loads(text) if text.strip().startswith(("{", "[")) else text)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace")[:600]

    def signin(self) -> None:
        status, _ = self.call("POST", "/api/user/signin",
                              {"email": EMAIL, "password": PASSWORD})
        if status != 200:
            raise SystemExit(f"登录失败 {status}")
        for cookie in self.jar:
            if cookie.name == "nexent_access_token":
                self.token = cookie.value
        if not self.token:
            raise SystemExit("没拿到 nexent_access_token cookie")


def load_config(client: Client, agent_id: int) -> tuple[dict, int]:
    status, cur = client.call("GET", f"/api/agent/{agent_id}/current_version")
    if status != 200:
        raise SystemExit(f"读当前版本失败 {status}: {cur}")
    ver = int(cur.get("version_no") or 0)
    status, det = client.call("GET", f"/api/agent/{agent_id}/versions/{ver}/detail")
    if status != 200:
        raise SystemExit(f"读版本 {ver} 详情失败 {status}: {str(det)[:300]}")
    return (det.get("verification_config") or {}), ver


def print_rules(rules: list[dict]) -> None:
    for r in rules:
        print(f"  - [{r.get('severity')}] {r.get('name')}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="补齐 guardrail 规则（默认 8 条）")
    ap.add_argument("--agent", type=int, required=True, help="目标智能体 id")
    ap.add_argument("--show", action="store_true", help="只显示缺哪几条，不写")
    ap.add_argument("--list", action="store_true", dest="list_only", help="只打印现有规则")
    ap.add_argument("--name", default=None, help="追加一条自定义规则的名字")
    ap.add_argument("--pattern", default=None)
    ap.add_argument("--severity", default="block", choices=("block", "pass", "flag"))
    ap.add_argument("--description", default=None)
    args = ap.parse_args(argv)

    client = Client()
    cfg, ver = load_config(client, args.agent)
    guard = cfg.get("guardrail_config") or {}
    rules = list(guard.get("rules") or [])
    names = {r.get("name") for r in rules}
    print(f"[guardrail] agent {args.agent} 当前版本 v{ver}，现有规则 {len(rules)} 条")

    if args.list_only:
        print_rules(rules)
        return 0

    want = list(BASE_RULES)
    if args.name:
        want.append({"name": args.name,
                     "pattern": args.pattern or "",
                     "severity": args.severity,
                     "description": args.description})
    missing = [r for r in want if r.get("name") not in names]

    if not missing:
        print(f"[guardrail] 已齐（{len(want)} 条规则都在），无需改动")
        print_rules(rules)
        return 0

    print(f"[guardrail] 缺 {len(missing)} 条：")
    for r in missing:
        print(f"  + [{r.get('severity')}] {r.get('name')}")
    if args.show:
        print("[guardrail] --show：只列缺口，未写入")
        return 0

    rules.extend(missing)
    guard["rules"] = rules
    guard["enabled"] = True
    cfg["guardrail_config"] = guard
    cfg["enabled"] = True
    status, resp = client.call("POST", "/api/agent/update",
                              {"agent_id": args.agent, "verification_config": cfg})
    print(f"[guardrail] update -> {status} {str(resp)[:200]}")
    if status != 200:
        return 1
    print(f"[guardrail] 已写入 {len(rules)} 条。下一步：POST /api/agent/{args.agent}/publish "
          f"冻结进新版本，否则线上仍用旧规则集")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())