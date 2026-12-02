# -*- coding: utf-8 -*-
"""把 sample_id 定位到 KIMORE 数据集里的具体位置，并给出这条记录在同批队列中的相对位置。

康复师拿到一份报告，最想先知道两件事：
    1. 这条数据到底在数据库的哪一块（哪个集合、哪个分组、哪个受试者、哪一次录制、五个文件在哪）；
    2. 这条记录的数值在同批 67 段里处于什么位置（分位、质量位、参照分布）。

本模块只读两个静态文件，不依赖网络、不依赖 cv2：
    - capture_mcp/sample_index.json     sample_id → 数据集路径（由 archive.zip 目录结构反解）
    - eval/ground_truth_67.jsonl       67 段入队记录的真实内核输出

sample_id 的构造规则（tools/cohort_audit.py:58-60）：
    "Es2-" + sha256(json.dumps(["KIMORE", subject, "Es2", trial]))[:20]
"""
from __future__ import annotations

import json
import statistics
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
_INDEX = _HERE / "sample_index.json"
_GT_CANDIDATES = (
    _HERE.parent / "eval" / "ground_truth_67.jsonl",
    _HERE / "ground_truth_67.jsonl",
)

GROUP_CN = {
    "Expert": "健康专家（物理治疗师）",
    "NotExpert": "健康非专家",
    "BackPain": "慢性腰痛患者",
    "Parkinson": "帕金森病患者",
    "Stroke": "卒中后患者",
}

COLLECTION_CN = {"CG": "CG（对照组）", "GPP": "GPP（患者组）"}

_CACHE: dict[str, Any] = {}


def _load_index() -> dict:
    if "index" in _CACHE:
        return _CACHE["index"]
    if not _INDEX.is_file():
        _CACHE["index"] = {}
        return {}
    data = json.loads(_INDEX.read_text(encoding="utf-8"))
    _CACHE["index"] = data.get("entries") or {}
    return _CACHE["index"]


def _load_gt() -> dict:
    if "gt" in _CACHE:
        return _CACHE["gt"]
    rows: dict[str, dict] = {}
    for p in _GT_CANDIDATES:
        if not p.is_file():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            sid = d.get("sample_id")
            if sid:
                rows[sid] = d
        break
    _CACHE["gt"] = rows
    return rows


def available() -> bool:
    return bool(_load_index())


def _pct_rank(value: float, pool: list[float]) -> float | None:
    """value 在 pool 中的百分位（0–100，越小越靠低端）。"""
    if not pool or value is None:
        return None
    below = sum(1 for x in pool if x < value)
    equal = sum(1 for x in pool if x == value)
    return round((below + 0.5 * equal) / len(pool) * 100, 1)


def _distribution(pool: list[float]) -> dict:
    if not pool:
        return {}
    s = sorted(pool)
    n = len(s)

    def q(p: float) -> float:
        if n == 1:
            return s[0]
        idx = p * (n - 1)
        lo = int(idx)
        hi = min(lo + 1, n - 1)
        return round(s[lo] + (s[hi] - s[lo]) * (idx - lo), 3)

    return {
        "n": n,
        "min": round(s[0], 3),
        "p25": q(0.25),
        "median": round(statistics.median(s), 3),
        "p75": q(0.75),
        "max": round(s[-1], 3),
    }


def locate(sample_id: str) -> dict:
    """返回 {found, sample_id, where:{...}, cohort:{...}, features:{...}, notes:[...]}。"""
    sid = (sample_id or "").strip()
    idx = _load_index()
    gt = _load_gt()

    entry = idx.get(sid)
    row = gt.get(sid)
    notes: list[str] = []

    if not entry and not row:
        return {
            "found": False,
            "sample_id": sid,
            "reason": "该编号不在 KIMORE Es2 的 81 次录制里，也不在 67 段入队队列中。",
            "notes": ["如果编号是手输的，请核对 20 位十六进制是否完整；"
                      "如果不是 KIMORE 记录，本报告无法定位到数据库。"],
        }

    where: dict[str, Any] = {}
    if entry:
        where = {
            "dataset": "KIMORE（KInematic assessment of MOvement in REhabilitation）",
            "collection": entry.get("collection"),
            "collection_cn": COLLECTION_CN.get(entry.get("collection"), entry.get("collection")),
            "group": entry.get("group"),
            "group_cn": GROUP_CN.get(entry.get("group"), entry.get("group")),
            "subject": entry.get("subject"),
            "trial": entry.get("trial"),
            "files": entry.get("files") or {},
            "in_cohort_67": bool(entry.get("in_cohort_67")),
            "exercise": "Es2（躯干侧倾，双臂上举持杆）",
        }
        if not where["in_cohort_67"]:
            notes.append("这次录制在数据集里存在，但没有通过 67 段队列的质量门，"
                         "因此没有进入参照分布与评测集；数值不可与队列内样本直接比较。")
    else:
        notes.append("67 段队列里有这条记录，但静态索引没匹配到数据集路径（可能索引未同步）。")

    cohort: dict[str, Any] = {}
    if row:
        feats = {k: v for k, v in (row.get("features") or {}).items()
                 if isinstance(v, (int, float))}
        pool = {}
        for other in gt.values():
            for k, v in (other.get("features") or {}).items():
                if isinstance(v, (int, float)):
                    pool.setdefault(k, []).append(float(v))

        ranks = {}
        for k, v in feats.items():
            if k in pool and len(pool[k]) >= 5:
                ranks[k] = {
                    "value": round(float(v), 3),
                    "percentile": _pct_rank(float(v), pool[k]),
                    "distribution": _distribution(pool[k]),
                }

        cts = (row.get("observed_label") or {}).get("cTS")
        cts_pool = [float((o.get("observed_label") or {}).get("cTS"))
                    for o in gt.values()
                    if (o.get("observed_label") or {}).get("cTS") is not None]

        cohort = {
            "n_cohort": len(gt),
            "quality_status": row.get("quality_status"),
            "n_frames": row.get("n_frames"),
            "valid_frames": row.get("valid_frames"),
            "valid_frame_ratio": row.get("valid_frame_ratio"),
            "observed_label": row.get("observed_label") or {},
            "expected_repetitions": row.get("expected_repetitions"),
            "reference_n_subjects": row.get("reference_n_subjects"),
            "n_features": row.get("n_features"),
            "deviations_returned": row.get("deviations_returned_by_tool"),
            "repetition": row.get("repetition") or {},
            "feature_ranks": ranks,
            "cts_distribution": _distribution(cts_pool),
            "cts_percentile": _pct_rank(float(cts), cts_pool) if cts is not None else None,
        }
        if row.get("quality_status") and row["quality_status"] != "pass":
            notes.append(f"该记录质量位是 {row['quality_status']}，"
                         "特征值只在质量门允许的范围内可比，解读时要说明这一点。")
    else:
        notes.append("这条记录不在 67 段入队队列里，因此没有分位数与参照位置可给。")

    return {
        "found": True,
        "sample_id": sid,
        "where": where,
        "cohort": cohort,
        "notes": notes,
    }
