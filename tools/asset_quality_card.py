"""为能力目录里的每个资产生成「六维质量卡」（P0-2）。

六维（对齐 Sage-Med-Harness 的公开口径，但证据源换成我们自己的）：
1. 风险披露   —— 是否说清「不能做什么 / 不适用什么 / 边界在哪」
2. 文档完备   —— 摘要、输入输出、出处、使用条件是否齐
3. 接口一致性 —— 有冻结契约的逐字段比对；无契约的检查参数是否自带类型与说明
4. 可维护性   —— 是否可追溯到源文件 / 生成器 / 参考文档
5. 成本意识   —— 描述与返回体是否暗示大体积输出（上下文成本）
6. 医学相关性 —— 是否锚定到本体类、特征、论文出处、关节定位

全部规则确定性，无 LLM 判分；每项 1–5 分并给证据行。

用法：
    python tools/asset_quality_card.py            # 写 docs/asset_quality_cards.md
    python tools/asset_quality_card.py --check    # 只打印汇总
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
CAPS = ROOT / "mcp_server" / "capabilities.json"
# 冻结契约放在仓库内，避免绝对路径导致 CI（Linux）读不到而静默降级评分：
# 之前这里写死 F:\...\deliver\handoff\...\tool_schemas_frozen.json，CI 上文件不存在 →
# frozen={} → 所有工具走「无冻结契约」分支，分数与证据文本都和本地不同 → --check 恒 STALE。
FROZEN = Path(os.environ.get("LYF_FROZEN_CONTRACT") or (ROOT / "mcp_server" / "contracts" / "tool_schemas_frozen.json"))
OUT_MD = ROOT / "docs" / "asset_quality_cards.md"

RISK_WORDS = ["不能", "不适用", "禁止", "不要", "风险", "边界", "免责", "不代表", "不给", "不做",
              "只能", "仅限", "不判断", "不诊断", "待定"]
CLINICAL_WORDS = ["KIMORE", "动作", "特征", "偏离", "评估", "评分", "关节", "康复", "受试者", "记录"]


def _risk(cap: dict, body: str) -> tuple[int, str]:
    prov = cap.get("provenance") or {}
    dnc = prov.get("does_not_carry") or ""
    misuse = prov.get("misuse_consequence") or ""
    text = " ".join(str(x) for x in (cap.get("summary"), cap.get("title"), dnc, misuse, body) if x)
    hits = [w for w in RISK_WORDS if w in text]
    n = len(hits)
    v = 5 if n >= 4 else 4 if n == 3 else 3 if n == 2 else (2 if n == 1 else 1)
    if dnc and misuse:
        # 显式写了「不承载什么」和「误用会怎样」，至少 4 分——这是结构判断，不靠关键词碰运气
        v = max(v, 4)
    if cap["kind"] == "tool" and len(cap.get("error_codes") or []) >= 2:
        v = min(5, v + 1)
    ev = f"边界/限制表述 {n} 处 {hits[:5]}"
    if dnc:
        ev += f"；不承载声明 {len(dnc)} 字"
    if misuse:
        ev += f"；误用后果 {len(misuse)} 字"
    if cap["kind"] == "tool":
        ev += f"；错误码 {len(cap.get('error_codes') or [])} 个"
    return v, ev


def _docs(cap: dict, body: str) -> tuple[int, str]:
    prov = cap.get("provenance") or {}
    checks: dict[str, bool] = {
        "标题": bool(cap.get("title")),
        "摘要": len(cap.get("summary") or "") >= 20,
        "出处文件": bool(prov.get("file")),
    }
    kind = cap["kind"]
    if kind == "tool":
        checks["输入"] = bool(cap.get("inputs"))
        checks["输出"] = bool(cap.get("outputs"))
        checks["错误码"] = bool(cap.get("error_codes"))
        checks["端点"] = bool(cap.get("endpoint"))
        checks["契约"] = bool(prov.get("contract"))
    elif kind == "skill":
        checks["依赖工具"] = bool(cap.get("uses_tools"))
        checks["参考文档"] = bool(cap.get("references"))
        checks["正文小节"] = body.count("\n#") >= 3
    elif kind == "feature":
        checks["单位"] = bool(cap.get("unit"))
        checks["证据等级"] = bool(cap.get("evidence_level"))
        checks["论文出处"] = bool(cap.get("paper_citation"))
        checks["关节"] = bool(cap.get("joints"))
        checks["阈值"] = cap.get("min_reportable_difference") is not None
        checks["本体"] = bool(prov.get("ontology"))
    else:
        checks["本体文件"] = bool(prov.get("file"))
        checks["摘要含医学语境"] = any(w in (cap.get("summary") or "") for w in CLINICAL_WORDS)
    got = sum(1 for v in checks.values() if v)
    total = len(checks)
    v = max(1, round(5 * got / total))
    miss = [k for k, ok in checks.items() if not ok]
    return v, f"{got}/{total} 项齐；缺 {miss or '无'}"


def _iface(cap: dict, frozen: dict[str, dict]) -> tuple[int, str]:
    if cap["kind"] != "tool":
        return 0, "n/a"
    name = cap["name"]
    raw = cap.get("inputs") or []
    params = raw if isinstance(raw, list) else [{"name": k} for k in raw]
    names = {p.get("name") if isinstance(p, dict) else str(p) for p in params}
    if name in frozen:
        props = set((frozen[name].get("inputSchema") or {}).get("properties", {}))
        extra, missing = names - props, props - names
        v = 5 if not extra and not missing else (3 if not missing else 1)
        return v, f"冻结契约 {len(props)} 字段；多出 {sorted(extra) or '无'}；缺 {sorted(missing) or '无'}"
    typed = sum(1 for p in params if isinstance(p, dict) and p.get("type") and p.get("note"))
    v = 5 if typed == len(params) else (4 if typed >= len(params) - 1 else 3)
    return v, f"无冻结契约；{typed}/{len(params)} 个参数自带类型与说明"


def _maint(cap: dict) -> tuple[int, str]:
    prov = cap.get("provenance") or {}
    ev = []
    if prov.get("file"):
        ev.append(f"源文件 `{prov['file']}`")
    if prov.get("ontology"):
        ev.append(f"本体 `{prov['ontology']}`")
    if prov.get("contract"):
        ev.append("冻结契约")
    if cap.get("references"):
        ev.append(f"参考文档 {len(cap['references'])} 份")
    if prov.get("references"):
        ev.append(f"内联参考 {prov['references']} 份")
    v = min(5, 1 + len(ev))
    if cap["kind"] == "tool" and cap.get("endpoint"):
        v = min(5, v)
    return v, "、".join(ev) or "无可追溯信息"


def _cost(cap: dict) -> tuple[int, str]:
    text = f"{cap.get('title') or ''} {cap.get('summary') or ''}"
    n = len(text)
    heavy = any(k in text for k in ("17 项", "全部", "完整", "两份报告", "PDF", "整表"))
    v = 5 if n <= 200 else 4 if n <= 400 else 3
    if heavy:
        v = max(1, v - 1)
    return v, f"描述 {n} 字符" + ("；返回体偏大" if heavy else "；返回体无大体积提示")


def _medical(cap: dict, class_ids: set[str]) -> tuple[int, str]:
    ev = []
    if cap.get("paper_citation"):
        ev.append("论文出处")
    if cap.get("joints"):
        ev.append("关节定位")
    if cap.get("unit") or cap.get("evidence_level"):
        ev.append("运动学量纲")
    if class_ids & set(cap.get("provides") or []):
        ev.append("锚定本体类")
    if cap.get("requires"):
        ev.append("依赖链可查")
    if cap["kind"] == "class":
        # 本体类自身不承载「论文出处 / 关节定位」，改看它在临床评估链里是否真的承重：
        # ① 被 SHACL 约束（节点形状以它为目标类）② 摘要/注解里有临床语境 ③ 被属性/实例引用 ≥3 处
        prov = cap.get("provenance") or {}
        targets = int(prov.get("shacl_targets") or 0)
        refs = int(prov.get("structural_references") or 0)
        if targets:
            ev.append(f"受 SHACL 约束（{targets} 条）")
        blob = " ".join(str(x) for x in (cap.get("summary"), prov.get("does_not_carry"), prov.get("misuse_consequence")) if x)
        if any(w in blob for w in CLINICAL_WORDS):
            ev.append("临床语境")
        if refs >= 3:
            ev.append(f"被属性/实例引用 {refs} 处")
    if cap["kind"] == "skill" and cap.get("uses_tools"):
        ev.append("串接临床工具")
    v = min(5, 1 + len(ev))
    return v, "、".join(ev) or "与医学本体无显式关联"


def _body(cap: dict) -> str:
    prov = cap.get("provenance") or {}
    f = prov.get("file")
    if not f:
        return ""
    p = ROOT / f
    if p.is_file() and p.suffix == ".md":
        try:
            return p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
    return ""


def main() -> int:
    doc = json.loads(CAPS.read_text(encoding="utf-8"))
    caps = doc["capabilities"]
    frozen = {}
    if FROZEN.is_file():
        fz = json.loads(FROZEN.read_text(encoding="utf-8"))
        frozen = {t["name"]: t for t in fz.get("tools", [])}
    class_ids = {c["id"] for c in caps if c["kind"] == "class"}

    rows = []
    for cap in caps:
        body = _body(cap)
        r, r_ev = _risk(cap, body)
        d, d_ev = _docs(cap, body)
        i, i_ev = _iface(cap, frozen)
        m, m_ev = _maint(cap)
        c, c_ev = _cost(cap)
        md, md_ev = _medical(cap, class_ids)
        dims = [r, d, m, c, md] + ([i] if cap["kind"] == "tool" else [])
        rows.append({
            "id": cap["id"], "kind": cap["kind"], "title": cap.get("title") or cap["name"],
            "scores": {"风险披露": r, "文档完备": d, "接口一致性": i, "可维护性": m,
                       "成本意识": c, "医学相关性": md},
            "ev": {"风险披露": r_ev, "文档完备": d_ev, "接口一致性": i_ev, "可维护性": m_ev,
                   "成本意识": c_ev, "医学相关性": md_ev},
            "mean": round(sum(dims) / len(dims), 2),
        })

    by_kind: dict[str, list[dict]] = {}
    for r in rows:
        by_kind.setdefault(r["kind"], []).append(r)
    avg = round(sum(r["mean"] for r in rows) / len(rows), 2)
    low = [r for r in rows if r["mean"] < 3.0]
    weakest = sorted(rows, key=lambda r: r["mean"])[:5]

    print(f"资产 {len(rows)} 个；均分 {avg}；低于 3.0 的 {len(low)} 个")
    for k, v in sorted(by_kind.items()):
        print(f"  {k:8s} {len(v):3d} 个  均分 {round(sum(x['mean'] for x in v) / len(v), 2)}")
    print("最弱 5 个：")
    for r in weakest:
        print(f"  {r['mean']:.2f}  {r['id']}  " + "；".join(f"{k}{v}" for k, v in r["scores"].items() if 0 < v < 4))

    lines = [
        "# 资产质量卡（自动生成）",
        "",
        "- 生成器：`tools/asset_quality_card.py`（确定性规则，无 LLM 判分；每条结论都给证据行）",
        f"- 资产总数：{len(rows)}（工具 {len(by_kind.get('tool', []))} / 技能 {len(by_kind.get('skill', []))} / "
        f"特征 {len(by_kind.get('feature', []))} / 本体类 {len(by_kind.get('class', []))}）",
        f"- 均分：**{avg}**；低于 3.0 的资产：{len(low)} 个",
        "- `接口一致性` 只对工具有意义：有冻结契约的逐字段比对（`tool_schemas_frozen.json`），",
        "  无契约的检查「每个参数是否自带类型与说明」。其余五维对所有类型通用。",
        "",
        "## 汇总",
        "",
        "| 资产 | 类型 | 风险披露 | 文档完备 | 接口一致性 | 可维护性 | 成本意识 | 医学相关性 | 均分 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in sorted(rows, key=lambda x: (x["kind"], -x["mean"])):
        s = r["scores"]
        cell = lambda v: "—" if v == 0 else str(v)
        lines.append(f"| `{r['id']}` | {r['kind']} | {cell(s['风险披露'])} | {cell(s['文档完备'])} | "
                     f"{cell(s['接口一致性'])} | {cell(s['可维护性'])} | {cell(s['成本意识'])} | "
                     f"{cell(s['医学相关性'])} | **{r['mean']}** |")
    lines += ["", "## 证据（按资产）", ""]
    for r in sorted(rows, key=lambda x: (x["kind"], -x["mean"])):
        lines.append(f"### `{r['id']}` — {r['title']}")
        lines.append("")
        for k, v in r["scores"].items():
            if v == 0:
                continue
            lines.append(f"- **{k} {v}/5**：{r['ev'][k]}")
        lines.append("")
    lines += [
        "## 怎么用这张表",
        "",
        "1. 打分不是为了排名，而是指出「下一处补什么」：单维 < 3 的条目就是该资产的欠账。",
        "2. `接口一致性` 掉分只可能来自契约漂移：改了 MCP 工具参数却没有同步能力目录或冻结契约。",
        "3. `成本意识` 掉分意味着该资产会把大体积内容带进上下文（例如整张 17 行读数表），",
        "   与 `EVALUATION.md` 第 7 节第 12 条「回答长度是独立质量变量」是一件事的两面。",
        "4. 本表随 `capabilities.json` 过期。`capabilities.json` 变了就重跑；CI 可以对 `--check` 的均分变化报警。",
    ]
    rendered = "\n".join(lines) + "\n"
    if "--check" in sys.argv:
        on_disk = OUT_MD.read_text(encoding="utf-8") if OUT_MD.is_file() else ""
        if on_disk != rendered:
            print(f"[card] STALE: {OUT_MD.relative_to(ROOT)}（重跑 python tools/asset_quality_card.py）")
            return 1
        print(f"[card] up to date  {len(rows)} 资产 均分 {avg}")
        return 0
    OUT_MD.write_text(rendered, encoding="utf-8", newline="")
    print(f"[ok] {OUT_MD.relative_to(ROOT)}  {OUT_MD.stat().st_size} B")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())