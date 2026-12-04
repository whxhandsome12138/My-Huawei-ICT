# -*- coding: utf-8 -*-
"""复算 #9「选点缺口」的全部数字。

用途：给 B 侧（评估内核）一个可一键运行的证据脚本，验证「按 criteria 清单顺序取前 3」
到底漏掉了什么，以及「1 主偏离 + 2 跨族辅证」方案能补回多少。

用法：
    python tools/probe_selection_gap.py

输出四段：
    1. 现状缺口（§1.1 的四个数字）
    2. 样本内最大偏离落在哪一层
    3. 六种选点方案的对比表
    4. 推荐方案的展示特征分布

注意：仿真里的 IQR 用「67 段上该特征 |diff| 分布的 IQR」作代理，
因为内核 1.0.0 目前不输出参照值分位（见 #9 的 A4）。A4 落地后需换成参照池特征值的 IQR 重跑。
"""
from __future__ import annotations

import json
import statistics as st
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GT = ROOT / "eval" / "ground_truth_67.jsonl"
CRITERIA = ROOT / "mcp_server" / "fixtures" / "real_query_criteria.json"

# 最小可报告差异（绝对门），按单位分治；source_length_unit 不设绝对门（见 #9 的 A2）
MRD_ABS = {"degree": 1.0, "count": 1, "source_length_unit": 0.0}

SUFFIXES = (
    "_left_peak", "_right_peak", "_left_range", "_right_range",
    "_left_median", "_right_median",
    "_left_excursion_up", "_right_excursion_up",
    "_left_excursion_down", "_right_excursion_down",
    "_left", "_right",
)


def family(feature_id: str) -> str:
    """特征族：去掉左右与统计量后缀。torso_tilt_left_peak -> torso_tilt"""
    for suf in SUFFIXES:
        if feature_id.endswith(suf):
            return feature_id[: -len(suf)]
    return feature_id


def load():
    rows = [json.loads(line) for line in GT.open(encoding="utf-8") if line.strip()]
    meta = json.loads(CRITERIA.read_text(encoding="utf-8"))["data"]["features"]
    kind = {f["feature_id"]: f["kind"] for f in meta}
    unit = {f["feature_id"]: f["unit"] for f in meta}
    order = {f["feature_id"]: i for i, f in enumerate(meta)}
    return rows, kind, unit, order


def tier(feature_id: str, kind: dict) -> int:
    """L1 主结局 / L2 控制因素 / L3 派生工程"""
    k = kind.get(feature_id)
    if k in ("primary_outcome", "primary_outcome_derived"):
        return 0
    if k == "control_factor":
        return 1
    return 2


def build_iqr(rows, meta) -> dict:
    """代理 IQR：该特征在 67 段上 |diff| 分布的 IQR（A4 落地后应换成参照池特征值的 IQR）"""
    out = {}
    for f in meta:
        fid = f["feature_id"]
        vals = sorted(abs(d["difference"]) for r in rows
                      for d in (r.get("deviations") or []) if d["feature_id"] == fid)
        out[fid] = (max(st.quantiles(vals, n=4)[2] - st.quantiles(vals, n=4)[0], 1e-9)
                    if len(vals) >= 4 else None)
    return out


def candidates(row, kind, unit, order, iqr):
    out = []
    for d in row.get("deviations") or []:
        fid = d["feature_id"]
        a = abs(d["difference"])
        i = iqr.get(fid)
        out.append({
            "d": d, "fid": fid, "fam": family(fid), "t": tier(fid, kind),
            "abs": a,
            "z": a / (i / 1.349) if i else a,
            "ok_abs": a >= MRD_ABS.get(unit.get(fid), 0.0),
            "ord": order.get(fid, 999),
        })
    return out


# ---------------- 六种选点方案 ----------------

def sel_baseline(cs, limit=3):
    """现状：按 criteria 清单顺序取前 limit 条"""
    return sorted(cs, key=lambda c: c["ord"])[:limit]


def sel_abs_only(cs, limit=3):
    """全局 |diff| 排序"""
    return sorted(cs, key=lambda c: (-c["abs"], c["ord"]))[:limit]


def sel_z_only(cs, limit=3):
    """全局稳健 z 排序"""
    return sorted(cs, key=lambda c: (-c["z"], c["ord"]))[:limit]


def sel_tier_first(cs, limit=3):
    """层优先（L1 先）再按稳健 z，族去重"""
    picked, used = [], set()
    for c in sorted(cs, key=lambda c: (c["t"], -c["z"], c["ord"])):
        if len(picked) >= limit:
            break
        if c["fam"] not in used:
            picked.append(c)
            used.add(c["fam"])
    for c in sorted(cs, key=lambda c: -c["z"]):
        if len(picked) >= limit:
            break
        if c not in picked:
            picked.append(c)
    return picked


def sel_tier_abs(cs, limit=3):
    """每层各取 |diff| 最大的一条（族去重）"""
    picked, used = [], set()
    for t in (0, 1, 2):
        pool = sorted([c for c in cs if c["t"] == t and c["fam"] not in used],
                      key=lambda c: (-c["abs"], c["ord"]))
        if pool and len(picked) < limit:
            picked.append(pool[0])
            used.add(pool[0]["fam"])
    for c in sorted([c for c in cs if c["fam"] not in used], key=lambda c: (-c["abs"], c["ord"])):
        if len(picked) >= limit:
            break
        picked.append(c)
        used.add(c["fam"])
    for c in sorted(cs, key=lambda c: -c["abs"]):
        if len(picked) >= limit:
            break
        if c not in picked:
            picked.append(c)
    return picked


def sel_one_primary_two_support(cs, limit=3):
    """推荐方案：1 条主偏离（全局 |diff| 最大，不受层约束）+ 2 条跨族辅证（优先跨层、按稳健 z）"""
    if not cs:
        return []
    main = max(cs, key=lambda c: (c["abs"], -c["ord"]))
    picked = [main]
    used = {main["fam"]}
    rest = [c for c in cs if c is not main]
    # 辅证：先取与主偏离不同层的族，按稳健 z
    for c in sorted(rest, key=lambda c: (c["t"] == main["t"], -c["z"], c["ord"])):
        if len(picked) >= limit:
            break
        if c["fam"] not in used:
            picked.append(c)
            used.add(c["fam"])
    # 名额不足：允许同族补齐
    for c in sorted(rest, key=lambda c: (-c["z"], c["ord"])):
        if len(picked) >= limit:
            break
        if c not in picked:
            picked.append(c)
    return picked


def score(rows, fn, kind, unit, order, iqr, use_filter=False):
    top = cross = shown = below = empty = 0
    fams, feats = set(), set()
    n_su = 0
    for r in rows:
        cs = candidates(r, kind, unit, order, iqr)
        if use_filter:
            cs = [c for c in cs if c["ok_abs"]]
        p = fn(cs)
        if not p:
            empty += 1
            continue
        devs = r.get("deviations") or []
        mx = max(devs, key=lambda d: abs(d["difference"])) if devs else None
        if mx is not None and mx in [x["d"] for x in p]:
            top += 1
        if len({x["fam"] for x in p}) >= 2:
            cross += 1
        if "source_length_unit" in {unit.get(x["fid"]) for x in p}:
            n_su += 1
        for x in p:
            shown += 1
            fams.add(x["fam"])
            feats.add(x["fid"])
            if x["abs"] < MRD_ABS.get(unit.get(x["fid"]), 0.0):
                below += 1
    return dict(shown=shown, below=below, top=top, cross=cross,
                fam=len(fams), feat=len(feats), empty=empty, n_su=n_su)


def main():
    rows, kind, unit, order = load()
    meta = json.loads(CRITERIA.read_text(encoding="utf-8"))["data"]["features"]
    iqr = build_iqr(rows, meta)

    print("=" * 78)
    print("1. 现状缺口（#9 §1.1）")
    print("=" * 78)
    shown = [d for r in rows for d in (r.get("deviations") or [])[:3]]
    miss = sum(1 for r in rows
               if (r.get("deviations") or [])
               and max(r["deviations"], key=lambda d: abs(d["difference"]))
               not in (r["deviations"][:3]))
    n_below = sum(1 for d in shown if abs(d["difference"]) < 1.0)
    shown_feats = Counter(d["feature_id"] for d in shown)
    print("  样本数                      : %d" % len(rows))
    print("  每样本偏离点数              : %s" % sorted({len(r.get('deviations') or []) for r in rows}))
    print("  被展示的特征（应只有 3 个） : %s" % dict(shown_feats))
    print("  样本内 |diff| 最大点未被展示: %d/%d = %.0f%%" % (miss, len(rows), 100.0 * miss / len(rows)))
    print("  展示点 |diff| < 1.0°        : %d/%d = %.1f%%" % (n_below, len(shown), 100.0 * n_below / len(shown)))
    print("  展示点单位分布              : %s" % dict(Counter(unit.get(d["feature_id"]) for d in shown)))
    a = sorted(abs(d["difference"]) for d in shown)
    print("  展示点 |diff| 分位          : " + "  ".join(
        "p%02d=%.2f" % (int(p * 100), a[min(int(p * (len(a) - 1)), len(a) - 1)])
        for p in (0.1, 0.25, 0.5, 0.75, 0.9, 1.0)))

    print()
    print("=" * 78)
    print("2. 样本内 |diff| 最大点落在哪一层")
    print("=" * 78)
    mx_tier, mx_feat = Counter(), Counter()
    for r in rows:
        devs = r.get("deviations") or []
        if not devs:
            continue
        m = max(devs, key=lambda d: abs(d["difference"]))
        mx_tier[tier(m["feature_id"], kind)] += 1
        mx_feat[m["feature_id"]] += 1
    for fid, n in mx_feat.most_common():
        print("  %-32s %3d  (L%d, %s)" % (fid, n, tier(fid, kind) + 1, unit[fid]))
    print("  按层：L1=%d  L2=%d  L3=%d" % (mx_tier[0], mx_tier[1], mx_tier[2]))
    print("  → 最大偏离 %d/%d 落在 L2 控制因素，所以「层优先」会把主线挤掉"
          % (mx_tier[1], sum(mx_tier.values())))

    print()
    print("=" * 78)
    print("3. 六种选点方案对比（67 段真实回放）")
    print("=" * 78)
    print("  %-30s %5s %6s %10s %9s %5s %5s %6s" %
          ("方案", "展示点", "<门限", "最大偏离", "跨族≥2", "覆盖族", "特征", "含相机单位"))
    plans = [
        ("现状：清单顺序取前3", sel_baseline, False),
        ("全局 |diff| 排序", sel_abs_only, False),
        ("全局稳健 z 排序", sel_z_only, False),
        ("层优先 + 稳健 z", sel_tier_first, False),
        ("每层各取 |diff| 最大", sel_tier_abs, False),
        ("1主2辅（推荐）", sel_one_primary_two_support, False),
        ("1主2辅 + 绝对门过滤", sel_one_primary_two_support, True),
    ]
    for label, fn, filt in plans:
        s = score(rows, fn, kind, unit, order, iqr, use_filter=filt)
        print("  %-30s %5d %6d %8d/67 %7d/67 %5d %5d %5d/67" %
              (label, s["shown"], s["below"], s["top"], s["cross"],
               s["fam"], s["feat"], s["n_su"]))

    print()
    print("=" * 78)
    print("4. 推荐方案的展示特征分布")
    print("=" * 78)
    c = Counter(x["fid"] for r in rows
                for x in sel_one_primary_two_support(candidates(r, kind, unit, order, iqr)))
    for fid, n in c.most_common():
        print("  %-32s %3d  L%d  %s" % (fid, n, tier(fid, kind) + 1, unit[fid]))
    print("  合计 %d 点；单位分布 %s；层分布 %s"
          % (sum(c.values()),
             dict(Counter(unit[f] for f in c.elements())),
             dict(Counter(tier(f, kind) + 1 for f in c.elements()))))
    print()
    print("  注：repetition_count_{left,right} 永不出现是正常的 —— 67 段全部")
    print("      repetition.completed_expected=true，diff 恒为 0，本就不是偏离点。")


if __name__ == "__main__":
    main()
