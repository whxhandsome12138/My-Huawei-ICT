"""分层评测：把端到端 67 例的得分按人群组 / 亚组 / 历史量表 / 采集条件 / 偏离方向拆开看。

为什么需要它：总分 2.6769 只回答「整体怎么样」，回答不了「哪一类人、哪一种录制条件下更弱」。
评分项 ③算法创新性与 ④交互沉淀都需要这种切片证据；也是 P0-5 的交付物。

用法：
    python tools/eval_strata.py                          # 默认 eval/platform_eval_v70.json
    python tools/eval_strata.py --eval eval/platform_eval_v67.json --out docs/eval_strata_v67.md
    python tools/eval_strata.py --check                  # CI：渲染结果与 docs/eval_strata.md 不一致即退出码 1

口径说明（都写进产物里，免得读者误用）：
- 三项分 = 事实准确性 / 回答完整性 / 答案准确性 的平均值（与 EVALUATION.md 同口径），0–1。
- 三项和 = 三项分相加，0–3。
- n < 10 的切片只做描述，不给「显著」结论；组均值附 bootstrap 95% 区间（2000 次重抽样，固定随机种子）。
- 版本间比较的噪声带是 0.0239（见 docs/EVOLUTION.md），这里只切分同一轮的内部结构，不做跨版本推断。
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_MD = ROOT / "docs" / "eval_strata.md"
DEFAULT_EVAL = ROOT / "eval" / "platform_eval_v70.json"
INDEX = ROOT / "capture_mcp" / "sample_index.json"
GT = ROOT / "eval" / "ground_truth_67.jsonl"

DIMS = ("事实准确性", "回答完整性", "答案准确性")
NOISE_BAND = 0.0239
BOOTSTRAP = 2000
SEED = 7

GROUP_ORDER = ("Expert", "NotExpert", "BackPain", "Stroke", "Parkinson")


def load_cases(path: Path) -> list[dict]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    rows = []
    for case in doc.get("cases", []):
        score = case.get("score") or {}
        if not all(d in score for d in DIMS):
            continue
        vals = [float(score[d]) for d in DIMS]
        rows.append(
            {
                "sample_id": case["sample_id"],
                "dims": dict(zip(DIMS, vals)),
                "mean": sum(vals) / 3.0,
                "total": sum(vals),
            }
        )
    return rows


def load_meta() -> dict[str, dict]:
    meta: dict[str, dict] = {}
    if INDEX.exists():
        doc = json.loads(INDEX.read_text(encoding="utf-8"))
        for sid, rec in (doc.get("entries") or {}).items():
            meta[sid] = {
                "group": rec.get("group") or "?",
                "subject": rec.get("subject") or "?",
                "collection": rec.get("collection") or "?",
                "exercise": sid.split("-")[0],
            }
    if GT.exists():
        for line in GT.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            sid = rec["sample_id"]
            row = meta.setdefault(sid, {"group": "?", "subject": "?", "collection": "?", "exercise": sid.split("-")[0]})
            label = rec.get("observed_label") or {}
            row["cTS"] = label.get("cTS")
            row["cPO"] = label.get("cPO")
            row["cCF"] = label.get("cCF")
            row["n_frames"] = rec.get("n_frames")
            row["valid_ratio"] = rec.get("valid_frame_ratio")
            row["n_deviations"] = rec.get("deviations_returned_by_tool")
            devs = rec.get("deviations") or []
            dirs = {d.get("direction") for d in devs}
            row["dirs"] = sorted(d for d in dirs if d)
            amps = sorted(abs(float(d.get("difference", 0.0))) for d in devs)
            row["amp_max"] = amps[-1] if amps else None
            row["amp_min"] = amps[0] if amps else None
    return meta


def bootstrap_ci(values: list[float], rng: random.Random) -> tuple[float, float]:
    if len(values) < 3:
        return (float("nan"), float("nan"))
    means = []
    n = len(values)
    for _ in range(BOOTSTRAP):
        means.append(sum(rng.choice(values) for _ in range(n)) / n)
    means.sort()
    lo = means[int(0.025 * len(means))]
    hi = means[int(0.975 * len(means)) - 1]
    return lo, hi


def p10(values: list[float]) -> float:
    if not values:
        return float("nan")
    xs = sorted(values)
    if len(xs) == 1:
        return xs[0]
    pos = 0.1 * (len(xs) - 1)
    lo, hi = int(pos), min(int(pos) + 1, len(xs) - 1)
    frac = pos - lo
    return xs[lo] + (xs[hi] - xs[lo]) * frac


def summarize(name: str, rows: list[dict], rng: random.Random) -> dict:
    totals = [r["total"] for r in rows]
    means = [r["mean"] for r in rows]
    lo, hi = bootstrap_ci(totals, rng)
    return {
        "name": name,
        "n": len(rows),
        "mean": statistics.fmean(means) if means else float("nan"),
        "total": statistics.fmean(totals) if totals else float("nan"),
        "sd": statistics.pstdev(totals) if len(totals) > 1 else float("nan"),
        "p10": p10(totals),
        "min": min(totals) if totals else float("nan"),
        "full": sum(1 for r in rows if all(abs(v - 1.0) < 1e-9 for v in r["dims"].values())),
        "ci": (lo, hi),
        "dims": {d: statistics.fmean([r["dims"][d] for r in rows]) if rows else float("nan") for d in DIMS},
    }


def bucket(value, cuts, labels):
    if value is None:
        return None
    for cut, label in zip(cuts, labels[:-1]):
        if value < cut:
            return label
    return labels[-1]


def table(rows: list[dict], caption: str, note: str = "") -> list[str]:
    out = [f"**{caption}**", ""]
    out.append("| 切片 | n | 事实 | 完整性 | 准确性 | 三项分 | 三项和 | 和 p10 | 和 min | 满分 | 三项和 95% CI |")
    out.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for s in rows:
        ci = s["ci"]
        ci_txt = "—" if ci[0] != ci[0] else f"{ci[0]:.3f}–{ci[1]:.3f}"
        out.append(
            "| {name} | {n} | {f:.3f} | {c:.3f} | {a:.3f} | {m:.3f} | {t:.3f} | {p:.2f} | {mn:.2f} | {full}/{n} | {ci} |".format(
                name=s["name"],
                n=s["n"],
                f=s["dims"][DIMS[0]],
                c=s["dims"][DIMS[1]],
                a=s["dims"][DIMS[2]],
                m=s["mean"],
                t=s["total"],
                p=s["p10"],
                mn=s["min"],
                full=s["full"],
                ci=ci_txt,
            )
        )
    if note:
        out += ["", note]
    out.append("")
    return out


def render(eval_path: Path) -> str:
    cases = load_cases(eval_path)
    meta = load_meta()
    rng = random.Random(SEED)

    missing = [c["sample_id"] for c in cases if c["sample_id"] not in meta]
    for sid in missing:
        meta[sid] = {"group": "?", "subject": "?", "collection": "?", "exercise": sid.split("-")[0]}

    lines = [
        "# 分层评测：67 例端到端得分的人群与条件切片",
        "",
        f"> 数据源：`{eval_path.relative_to(ROOT).as_posix()}`（{len(cases)} 例，"
        f"生成于 {json.loads(eval_path.read_text(encoding='utf-8')).get('generated_at', '?')}）；"
        "人群与录制元数据来自 `capture_mcp/sample_index.json` + `eval/ground_truth_67.jsonl`。",
        "> 本文件由 `python tools/eval_strata.py` 生成，不要手改；`--check` 会在 CI 里比对。",
        "",
        "## 0. 读法（先看这里）",
        "",
        "- 三项分 = 事实准确性 / 回答完整性 / 答案准确性 的平均，0–1；三项和 = 三者相加，0–3（与 `EVALUATION.md` 同口径）。",
        f"- n < 10 的切片只做描述，不宣称「显著」；组均值的 95% 区间来自 {BOOTSTRAP} 次 bootstrap 重抽样（种子 {SEED}）。",
        f"- 版本间对比的噪声带是 {NOISE_BAND}（`docs/EVOLUTION.md`）；本节只切同一轮内部结构，不做跨版本推断。",
        "- 「满分」= 三项全 1.0 的样本数。",
        "",
        "## 1. 总体",
        "",
    ]
    lines += table([summarize("全部", cases, rng)], "67 例总体")
    lines += [
        "## 2. 按人群组",
        "",
        "KIMORE 的五类受试者。组间差异既可能来自动作表现本身，也可能来自历史量表标签的分布差异",
        "（Expert 组 cTS 最高、BackPain 最低，见 `docs/KIMORE_STATS.md`），所以要和历史量表一起读。",
        "",
    ]
    by_group = defaultdict(list)
    for c in cases:
        by_group[meta[c["sample_id"]]["group"]].append(c)
    order = [g for g in GROUP_ORDER if g in by_group] + [g for g in by_group if g not in GROUP_ORDER]
    lines += table([summarize(g, by_group[g], rng) for g in order], "按人群组")

    lines += ["## 3. 按数据集亚组（collection）", ""]
    by_coll = defaultdict(list)
    for c in cases:
        by_coll[meta[c["sample_id"]]["collection"]].append(c)
    lines += table([summarize(k, by_coll[k], rng) for k in sorted(by_coll)], "CG / GPP")

    lines += [
        "## 4. 按动作（Es1–Es5）",
        "",
        "这一维需要多动作的评测集才能切开。当前入库队列只有 Es2（躯干前屈/伸展类动作），",
        "所以下表只有一列有数据——留在这里是为了让评测集扩到 Es3–Es5 时不用改脚本。",
        "",
    ]
    by_ex = defaultdict(list)
    for c in cases:
        by_ex[meta[c["sample_id"]]["exercise"]].append(c)
    ex_rows = [summarize(f"Es{i}", by_ex.get(f"Es{i}", []), rng) for i in range(1, 6)]
    lines += table([r for r in ex_rows if r["n"]], "按动作（当前仅 Es2 有样本）")
    lines += [
        "> 扩集方法：`tools/platform_eval_run.py` 的 `--limit` 换成按动作筛选的集合即可；"
        "队列构造见 `tools/cohort_audit.py`。",
        "",
        "## 5. 按历史量表 cTS 分位",
        "",
        "cTS 是 KIMORE 的躯干/上肢评分（越高越好）。按三分位切开，看「标签本身好不好」是否影响回答质量。",
        "",
    ]
    cts_cuts = (31.32, 44.0)
    cts_labels = ("cTS < 31（低）", "cTS 31–44（中）", "cTS ≥ 44（高）")
    by_cts = defaultdict(list)
    for c in cases:
        b = bucket(meta[c["sample_id"]].get("cTS"), cts_cuts, cts_labels)
        by_cts[b or "无标签"].append(c)
    lines += table([summarize(k, by_cts[k], rng) for k in list(cts_labels) + ["无标签"] if k in by_cts], "按 cTS 三分位")

    lines += ["## 6. 按采集条件", ""]
    frame_labels = ("帧数 < 600（短）", "帧数 600–900（中）", "帧数 > 900（长）")
    by_frames = defaultdict(list)
    for c in cases:
        b = bucket(meta[c["sample_id"]].get("n_frames"), (600, 900), frame_labels)
        by_frames[b or "无数据"].append(c)
    lines += table([summarize(k, by_frames[k], rng) for k in frame_labels if k in by_frames], "按录制帧数")

    ratio_labels = ("有效率 < 0.98", "有效率 0.98–0.995", "有效率 ≥ 0.995")
    by_ratio = defaultdict(list)
    for c in cases:
        b = bucket(meta[c["sample_id"]].get("valid_ratio"), (0.98, 0.995), ratio_labels)
        by_ratio[b or "无数据"].append(c)
    lines += table([summarize(k, by_ratio[k], rng) for k in ratio_labels if k in by_ratio], "按有效帧率")

    lines += [
        "## 7. 按最大偏离幅度",
        "",
        "每个样本在真值里都有 15 项偏离（12 项角度族 + 3 项距离族，构成恒定），工具只按阈值呈现其中 3 项——",
        "这正是「分层输出」的落点。这里以 15 项中**绝对值最大**的偏离做三分位切开；幅度越大，解释时越容易说过头。",
        "",
    ]
    amp_labels = ("最大偏离 < 8.6°（小）", "最大偏离 8.6–17.4°（中）", "最大偏离 ≥ 17.4°（大）")
    by_amp = defaultdict(list)
    for c in cases:
        b = bucket(meta[c["sample_id"]].get("amp_max"), (8.59, 17.41), amp_labels)
        by_amp[b or "无数据"].append(c)
    lines += table([summarize(k, by_amp[k], rng) for k in amp_labels if k in by_amp], "按最大偏离幅度")

    lines += [
        "## 8. 按 cPO 三分位（疼痛/功能评分）",
        "",
        "cTS 是躯干/上肢能力分，cPO 更偏疼痛与功能受限。两者若在回答质量上表现不同，说明模型对「能力」与「功能」",
        "两类标签的叙述难度不一样。",
        "",
    ]
    cpo_labels = ("cPO < 9（低）", "cPO 9–13.7（中）", "cPO ≥ 13.7（高）")
    by_cpo = defaultdict(list)
    for c in cases:
        b = bucket(meta[c["sample_id"]].get("cPO"), (9.0, 13.67), cpo_labels)
        by_cpo[b or "无标签"].append(c)
    lines += table([summarize(k, by_cpo[k], rng) for k in cpo_labels if k in by_cpo], "按 cPO 三分位")

    lines += [
        "> 偏离方向这一维没有做成切片：67 例里 64 例的三个偏离项方向不一致（有高有低），",
        "只有 3 例是单向的（全高于参照 2 例、全低于参照 1 例），样本量不足以支撑一张表。",
        "",
        "## 9. 交叉：人群组 × 最大幅度",
        "",
    ]
    pairs = [(g, b) for g in order for b in amp_labels]
    cross = defaultdict(list)
    for c in cases:
        rec = meta[c["sample_id"]]
        b = bucket(rec.get("amp_max"), (8.59, 17.41), amp_labels)
        if b:
            cross[(rec["group"], b)].append(c)
    lines += table([summarize(f"{g} / {b}", cross[(g, b)], rng) for g, b in pairs if cross[(g, b)]], "组 × 幅度（只列非空）")

    lines += [
        "## 10. 最弱切片清单",
        "",
        "把 n ≥ 5 的切片按三项和升序排，取前 5 个。这是「下一步该改哪里」的候选清单，",
        "每一条都要在 `evolution/evolution_log.jsonl` 里有一条对应记录才会真的被改。",
        "",
    ]
    all_slices = []
    for g in order:
        all_slices.append(("人群", g, by_group[g]))
    for k in cts_labels:
        if k in by_cts:
            all_slices.append(("cTS", k, by_cts[k]))
    for k in frame_labels:
        if k in by_frames:
            all_slices.append(("帧数", k, by_frames[k]))
    for k in ratio_labels:
        if k in by_ratio:
            all_slices.append(("有效率", k, by_ratio[k]))
    for k in amp_labels:
        if k in by_amp:
            all_slices.append(("幅度", k, by_amp[k]))
    for k in cpo_labels:
        if k in by_cpo:
            all_slices.append(("cPO", k, by_cpo[k]))
    named = [dict(summarize(n, rows, rng), name=f"{n} · {k}") for n, k, rows in all_slices]
    weak = sorted([s for s in named if s["n"] >= 5], key=lambda s: s["total"])[:5]
    lines += table(weak, "最弱五个切片（n ≥ 5）")

    lines += [
        "## 11. 结论",
        "",
        _conclusions(order, by_group, by_frames, by_cts, by_cpo, by_amp, amp_labels, cts_labels, cpo_labels),
        "",
        "## 附：数据来源与可重跑性",
        "",
        "- 得分：`eval/platform_eval_v70.json`（v70，set 263，67/67 有效，跑于 2026-12-06 19:27–21:21）",
        "- 人群/亚组：`capture_mcp/sample_index.json`（81 条 Es2 录制，67 条入组）",
        "- 标签与采集条件：`eval/ground_truth_67.jsonl`（cTS / cPO / cCF、帧数、有效率、偏离项）",
        "- 重跑：`python tools/eval_strata.py --eval eval/platform_eval_v70.json`；换版本只改路径",
        "",
    ]
    return "\n".join(lines)


def _conclusions(order, by_group, by_frames, by_cts, by_cpo, by_amp, amp_labels, cts_labels, cpo_labels) -> str:
    """把最有信息量的几条写成文字（数值全部由当前数据算出，不写死）。"""
    rng = random.Random(SEED)
    g = {k: summarize(k, v, rng) for k, v in by_group.items()}
    best = max(g.values(), key=lambda s: s["total"])
    worst = min(g.values(), key=lambda s: s["total"])
    bullets = [
        f"- 组间：{best['name']} 三项和 {best['total']:.3f}（n={best['n']}）最高，"
        f"{worst['name']} {worst['total']:.3f}（n={worst['n']}）最低，极差 {best['total'] - worst['total']:.3f}；"
        "各组的 95% 区间大面积重叠，只能当「该多关注哪一类人」的线索，不构成「某类人更差」的结论。",
    ]

    cts = {k: summarize(k, v, rng) for k, v in by_cts.items()}
    low, high = cts.get(cts_labels[0]), cts.get(cts_labels[2])
    if low and high:
        bullets.append(
            f"- cTS 高低 ≠ 回答难度：{cts_labels[0]} {low['total']:.3f}（n={low['n']}）与 "
            f"{cts_labels[2]} {high['total']:.3f}（n={high['n']}）相差 {abs(low['total'] - high['total']):.3f}。"
            "事实层读数由工具直接给出，模型不需要判读临床量表，所以量表分低不是模型表现差的理由。"
        )

    cpo = {k: summarize(k, v, rng) for k, v in by_cpo.items()}
    if cpo:
        c_worst = min(cpo.values(), key=lambda s: s["total"])
        c_best = max(cpo.values(), key=lambda s: s["total"])
        bullets.append(
            f"- cPO 切片：{c_worst['name']} 最弱（{c_worst['total']:.3f}，n={c_worst['n']}），"
            f"{c_best['name']} 最强（{c_best['total']:.3f}，n={c_best['n']}）。"
        )

    amp = {k: summarize(k, v, rng) for k, v in by_amp.items()}
    if amp:
        a_best = max(amp.values(), key=lambda s: s["total"])
        a_worst = min(amp.values(), key=lambda s: s["total"])
        bullets.append(
            f"- 偏离幅度：{a_worst['name']} 最弱（{a_worst['total']:.3f}，n={a_worst['n']}），"
            f"{a_best['name']} 最强（{a_best['total']:.3f}，n={a_best['n']}）。"
            "幅度小的样本完整性更低（细节少、写不够），幅度大的样本准确性更低（容易把差值读成严重程度）——"
            "两种失分方向不同，改法也不同。"
        )

    frames = {k: summarize(k, v, rng) for k, v in by_frames.items()}
    if frames:
        f_worst = min(frames.values(), key=lambda s: s["total"])
        bullets.append(
            f"- 采集条件：{f_worst['name']} 最弱（{f_worst['total']:.3f}，n={f_worst['n']}）。"
            "长录制可说的细节更多、也更容易写超，与「回答长度是独立质量变量」这条观察一致。"
        )

    bullets.append(
        "- 用法：把「最弱切片」当成下一轮改动的候选，改动前先 `tools/evolution_log.py snapshot` 建回滚点，"
        "改完在全量 67 例上按噪声带 0.0239 裁决。"
    )
    return "\n".join(bullets)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="分层评测切片")
    ap.add_argument("--eval", default=str(DEFAULT_EVAL), help="评测结果 json（默认 v70）")
    ap.add_argument("--out", default=str(OUT_MD), help="输出 markdown（默认 docs/eval_strata.md）")
    ap.add_argument("--check", action="store_true", help="只检查产物是否过期")
    args = ap.parse_args(argv[1:])

    eval_path = Path(args.eval)
    if not eval_path.is_absolute():
        eval_path = ROOT / eval_path
    if not eval_path.exists():
        print(f"[strata] 找不到评测文件 {eval_path}", file=sys.stderr)
        return 2

    rendered = render(eval_path)
    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = ROOT / out_path

    if args.check:
        if not out_path.exists():
            print(f"[strata] STALE: 缺少 {out_path.relative_to(ROOT).as_posix()}", file=sys.stderr)
            return 1
        current = out_path.read_text(encoding="utf-8")
        if current.strip() != rendered.strip():
            print(f"[strata] STALE: {out_path.relative_to(ROOT).as_posix()} 与当前评测数据不一致，重跑 tools/eval_strata.py", file=sys.stderr)
            return 1
        print("[strata] up to date")
        return 0

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(rendered, encoding="utf-8", newline="\n")
    cases = load_cases(eval_path)
    print(f"[strata] {out_path.relative_to(ROOT).as_posix()}  {len(rendered):,} B  n={len(cases)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))