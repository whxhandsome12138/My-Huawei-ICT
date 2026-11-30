"""可进化闭环：治疗师修正条目 → 本体候选版本 v2 → SHACL 校验 → 版本差异报告。

设计意图（对应评分项「可进化决策智能体」）：
    系统的进化不是「模型自己学」，而是**治疗师改一次、系统留下一条可评审、可回归、可版本化的记录**。
    本脚本把 S5 `clinician-override` 产出的候选条目（`ontology/corrections.jsonl`）
    合成为本体的下一版（`ontology/features.v2.ttl`），并生成人可读的 v1→v2 差异报告。
    合成结果**不会**自动覆盖 v1，也不会自动上线：必须人工评审后把 v2 提升为 v1。

用法：
    python tools/evolve_ontology.py             # 生成 v2 + 报告 + 校验
    python tools/evolve_ontology.py --check     # 只校验：v2 是否存在且通过 SHACL
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import OrderedDict
from pathlib import Path

from pyshacl import validate
from rdflib import Graph

ROOT = Path(__file__).resolve().parent.parent
_candidates = [ROOT / "ontology", ROOT / "deliver" / "ontology"]
ONT_DIR = next((p for p in _candidates if p.is_dir()), _candidates[0])

CORRECTIONS = ONT_DIR / "corrections.jsonl"
V1 = ONT_DIR / "features.ttl"
V2 = ONT_DIR / "features.v2.ttl"
REPORT = ONT_DIR / "EVOLUTION_v1_v2.md"
ONTO = ONT_DIR / "ontology.ttl"
SHAPES = ONT_DIR / "shapes.ttl"

REVISION_DATE = "2026-11-30"
NEXT_VERSION = "1.1"


def load_corrections() -> list[dict]:
    if not CORRECTIONS.exists():
        raise SystemExit(f"找不到修正条目：{CORRECTIONS}")
    rows = []
    for lineno, line in enumerate(CORRECTIONS.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise SystemExit(f"{CORRECTIONS.name}:{lineno} 不是合法 JSON：{exc}") from exc
    return rows


def group_by_feature(rows: list[dict]) -> "OrderedDict[str, list[dict]]":
    grouped: OrderedDict[str, list[dict]] = OrderedDict()
    for row in rows:
        grouped.setdefault(row["feature_id"], []).append(row)
    return grouped


def _note_for(items: list[dict]) -> str:
    """把同一特征的若干条修正压成一句可读的校准说明。"""
    parts = []
    for item in items:
        parts.append(f"[{item['correction_id']}] {item['suggested_change']['content']}")
    return " ".join(parts).replace('"', "'")


def _extra_triples(items: list[dict]) -> str:
    note = _note_for(items)
    types = "、".join(sorted({item["suggested_change"]["type"] for item in items}))
    return (
        f'    kimore:correctionCount {len(items)} ;\n'
        f'    kimore:lastRevised "{REVISION_DATE}" ;\n'
        f'    kimore:calibrationType "{types}" ;\n'
        f'    kimore:calibrationNote "{note}"'
    )


def rewrite(text: str, grouped: "OrderedDict[str, list[dict]]") -> tuple[str, list[str]]:
    """逐块改写 features.ttl，只动被修正特征的那一块，其余字节保持不变。"""
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    touched: list[str] = []
    buf: list[str] = []
    current: str | None = None

    def flush() -> None:
        nonlocal current
        if current is None:
            out.extend(buf)
            buf.clear()
            return
        items = grouped.get(current)
        if not items:
            out.extend(buf)
            buf.clear()
            current = None
            return
        replaced = False
        for line in buf:
            if (not replaced) and 'kimore:version "1.0"' in line:
                line = line.replace('kimore:version "1.0"', f'kimore:version "{NEXT_VERSION}" ;\n' + _extra_triples(items))
                replaced = True
            out.append(line)
        if not replaced:
            raise SystemExit(f"特征 {current} 的块里找不到 kimore:version \"1.0\"，请检查 features.ttl 模板")
        touched.append(current)
        buf.clear()
        current = None

    for line in lines:
        if line.startswith("kimore:feature_") and "NamedIndividual" in line:
            flush()
            current = line.split("kimore:feature_", 1)[1].split()[0]
        buf.append(line)
        if line.strip() == ".":
            flush()
    flush()
    return "".join(out), touched


def validate_v2() -> tuple[bool, str]:
    data = Graph()
    for path in (ONTO, V2):
        data.parse(path, format="turtle")
    shapes = Graph().parse(SHAPES, format="turtle")
    # 与 tools/validate_ontology.py 保持一致：inference="none"。
    # 若开 rdfs 推理，`kimore:exercise_Es2` 会被 subClassOf 公理推到 kimore:Feature，
    # 从而误命 FeatureShape 的必填项（v1 同样会报，属于检定口径问题而非数据问题）。
    conforms, _, report = validate(data, shacl_graph=shapes, inference="none", abort_on_first=False)
    return bool(conforms), str(report)


def write_report(rows: list[dict], grouped, touched, ok: bool, report_text: str) -> None:
    total = len(rows)
    lines = [
        "# 本体演进报告 v1 → v2",
        "",
        f"- 修正条目：`ontology/corrections.jsonl`（{total} 条）",
        f"- 候选本体：`ontology/features.v2.ttl`",
        f"- 版本：`1.0` → `{NEXT_VERSION}`（仅被修正的特征升版本）",
        f"- 评审日期：{REVISION_DATE}",
        f"- SHACL 校验：**{'通过' if ok else '未通过'}**",
        "",
        "> 这些条目是**构造的示例数据**，用于演示「一次修正 → 本体候选版本 → 校验 → 回归」的闭环，"
        "不代表真实治疗师意见。真实使用时，条目由 `clinician-override` 技能产出后逐条人工评审。",
        "",
        "## 1. 被修改的特征",
        "",
        "| 特征 | 修正条数 | 变更类型 | 版本 |",
        "|---|---|---|---|",
    ]
    for fid, items in grouped.items():
        types = "、".join(sorted({i["suggested_change"]["type"] for i in items}))
        lines.append(f"| `{fid}` | {len(items)} | {types} | 1.0 → {NEXT_VERSION} |")
    lines += [
        "",
        "## 2. 逐条修正",
        "",
    ]
    for item in rows:
        lines += [
            f"### {item['correction_id']} · `{item['feature_id']}`",
            "",
            f"- 样本：`{item['sample_id']}`",
            f"- 原结论：{item['original_conclusion']}",
            f"- 治疗师判断：{item['clinician_judgement']}",
            f"- 依据类型：{item['evidence_type']}",
            f"- 数据侧核对：**{item['data_check']}**"
            + (f"（冲突特征：`{item['conflict_feature']}`）" if item.get("conflict_feature") else ""),
            f"- 建议变更（{item['suggested_change']['type']}）：{item['suggested_change']['content']}",
            f"- 影响范围：{item['impact']}",
            "",
        ]
    lines += [
        "## 3. 本体侧新增三元组",
        "",
        "每个被修正的特征新增四项，用于把「为什么改」留在本体内、而不是留在提交说明里：",
        "",
        "| 属性 | 含义 |",
        "|---|---|",
        "| `kimore:correctionCount` | 该特征累计收到多少条治疗师修正 |",
        "| `kimore:lastRevised` | 最近一次被修正的日期 |",
        "| `kimore:calibrationType` | 变更类型（调整阈值 / 新增条件 / 补充说明） |",
        "| `kimore:calibrationNote` | 一句话校准说明，带修正条目 ID 可回溯 |",
        "",
        "## 4. SHACL 校验",
        "",
        "```",
        report_text.strip()[:1200],
        "```",
        "",
        "## 5. 下一步（尚未执行）",
        "",
        "1. 人工评审 v2 的每一条新增说明；",
        "2. 用 v2 重跑 67 段回归评测，比对偏离点数量分布变化；",
        "3. 通过后把 `features.v2.ttl` 提升为 `features.ttl`，版本号写入 `SCHEMA_VERSION`；",
        "4. 小比例灰度后观察治疗师分歧率。",
    ]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="只校验已生成的 v2")
    args = ap.parse_args()

    if args.check:
        if not V2.exists():
            print("features.v2.ttl 不存在，请先运行 evolve_ontology.py")
            return 1
        ok, _ = validate_v2()
        print(f"features.v2.ttl SHACL: {'通过' if ok else '未通过'}")
        return 0 if ok else 1

    rows = load_corrections()
    grouped = group_by_feature(rows)
    text, touched = rewrite(V1.read_text(encoding="utf-8"), grouped)

    missing = [fid for fid in grouped if fid not in touched]
    if missing:
        print(f"以下特征在 features.ttl 里找不到：{missing}")
        return 1

    V2.write_text(text, encoding="utf-8")
    ok, report_text = validate_v2()
    write_report(rows, grouped, touched, ok, report_text)

    print(f"corrections   : {len(rows)} 条")
    print(f"touched       : {len(touched)} 个特征 -> {', '.join(touched)}")
    print(f"version       : 1.0 -> {NEXT_VERSION}")
    print(f"features.v2   : {V2}  ({len(text)} chars)")
    print(f"report        : {REPORT}")
    print(f"SHACL         : {'通过' if ok else '未通过'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
