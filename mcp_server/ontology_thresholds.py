"""把本体里的「最小可报告差异」接进运行时。

为什么单独一个模块
------------------
阈值有两种用法，两种都必须能追溯到同一个数：

    1. 运行时选偏离点（mcp_server/server.py）——决定哪几条差值值得单独讲；
    2. 参考答案生成（tools/platform_eval_run.py）——决定评估时期望回答写哪几条。

两处各写一遍规则，就会出现「工具按 1.0° 过滤了、期望答案还按旧口径写」的错配，
评测分掉下来还查不出原因。所以规则只在这里实现一次，两边都 import 它。

规则本身
--------
    可报告 <=> |observed - reference| >= kimore:minReportableDifference

阈值单位沿用特征的 `kimore:unit`，不做换算。没有阈值（thresholdStatus 为
`undefined_pending_review`）的特征一律可报告——「还没定阈值」不等于「不许讲」，
否则等于用缺失数据当规则用。

读不到本体时
------------
降级为「全部可报告」（即接入前的行为），并在响应里把 `applied` 标成 False，
让调用方知道这次不是按本体规则给的结果。服务不能因为本体文件坏了就整体不可用。

环境变量
--------
    LYF_ONTOLOGY_PATH   指定 features.ttl 路径（默认自动找仓库布局）
    LYF_THRESHOLDS=off  关闭阈值过滤（回滚开关，等价于接入前的行为）
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

KIMORE = "https://kimore.liaoyuyoufang.example/ontology#"

DEFINED = "defined"
PENDING = "undefined_pending_review"
BY_BOOLEAN = "defined_by_boolean"

# 单位族的兜底说明：响应里要能回答「为什么这个特征没有阈值」
UNIT_FAMILY_NOTE = {
    "degree": "角度族的呈现阈值为 1.0°（源自修正条目 c-0001）。",
    "source_length_unit": "长度族按相对幅度判定：手间距 18%、髋间距 14.5%、肩间距 13%（取健康专家组 |Δ|/参照 的 p90 下取整）；这三个数只决定「值不值得单独讲」，不是临床阈值。",
    "count": "计次类没有数值阈值（thresholdStatus = defined_by_boolean，thresholdMode = boolean）：由 repetition.repetition_count_*.completed_expected 布尔标记判定，与要求次数硬比会误判。",
}

_DEFAULT_CANDIDATES = (
    Path(__file__).resolve().parent.parent / "ontology" / "features.ttl",
    Path(__file__).resolve().parent.parent / "deliver" / "ontology" / "features.ttl",
)


@dataclass(frozen=True)
class Threshold:
    feature_id: str
    unit: str | None
    status: str
    min_delta: float | None
    basis: str | None
    mode: str | None = None

    @property
    def enforced(self) -> bool:
        return self.min_delta is not None and (self.mode or "absolute") != "boolean"

    def as_dict(self) -> dict[str, Any]:
        return {
            "unit": self.unit,
            "threshold_status": self.status,
            "min_reportable_difference": self.min_delta,
            "threshold_mode": self.mode or "absolute",
            "threshold_basis": self.basis,
        }


@dataclass
class ThresholdTable:
    features: dict[str, Threshold] = field(default_factory=dict)
    criteria_version: str | None = None
    source: str = ""
    applied: bool = False
    error: str | None = None

    def get(self, feature_id: str) -> Threshold | None:
        return self.features.get(feature_id)

    def threshold_of(self, feature_id: str) -> float | None:
        item = self.features.get(feature_id)
        return item.min_delta if item else None

    def unit_of(self, feature_id: str) -> str | None:
        item = self.features.get(feature_id)
        return item.unit if item else None


def _candidate_paths() -> list[Path]:
    override = os.environ.get("LYF_ONTOLOGY_PATH")
    if override:
        return [Path(override)]
    return list(_DEFAULT_CANDIDATES)


def _enforcement_enabled() -> bool:
    return os.environ.get("LYF_THRESHOLDS", "on").strip().lower() not in {"off", "0", "false", "no"}


def _parse(path: Path) -> ThresholdTable:
    from rdflib import Graph, URIRef  # 只在读本体时需要，导入失败由 load() 兜住

    graph = Graph()
    graph.parse(path, format="turtle")

    def one(subject, predicate):
        values = list(graph.objects(subject, URIRef(KIMORE + predicate)))
        return values[0] if values else None

    features: dict[str, Threshold] = {}
    for subject in graph.subjects(URIRef("http://www.w3.org/1999/02/22-rdf-syntax-ns#type"),
                                  URIRef(KIMORE + "Feature")):
        fid = one(subject, "featureId")
        if fid is None:
            continue
        fid = str(fid)
        status = str(one(subject, "thresholdStatus") or PENDING)
        raw = one(subject, "minReportableDifference")
        unit = one(subject, "unit")
        basis = one(subject, "thresholdBasis")
        features[fid] = Threshold(
            feature_id=fid,
            unit=str(unit) if unit is not None else None,
            mode=str(one(subject, "thresholdMode")) if one(subject, "thresholdMode") is not None else None,
            status=status,
            min_delta=float(raw) if raw is not None else None,
            basis=str(basis) if basis is not None else None,
        )

    criteria_version = None
    for subject in graph.subjects(URIRef(KIMORE + "criteriaVersion"), None):
        criteria_version = str(one(subject, "criteriaVersion"))
        break

    return ThresholdTable(
        features=features,
        criteria_version=criteria_version,
        source=str(path),
        applied=True,
    )


def load(path: Path | str | None = None, *, reload: bool = False) -> ThresholdTable:
    """读取阈值表；失败时返回 applied=False 的空表（即「全部可报告」）。"""
    global _CACHE

    if path is None and not reload and _CACHE is not None:
        return _CACHE

    targets = [Path(path)] if path else _candidate_paths()
    last_error = "未找到 features.ttl"
    for target in targets:
        if not target.exists():
            last_error = f"本体文件不存在：{target}"
            continue
        try:
            table = _parse(target)
        except Exception as exc:  # noqa: BLE001  降级是设计的一部分
            last_error = f"{type(exc).__name__}: {exc}"
            continue
        if not _enforcement_enabled():
            table.applied = False
            table.error = "LYF_THRESHOLDS=off，阈值过滤已关闭"
        _CACHE = table
        return table

    _CACHE = ThresholdTable(source=str(targets[0]), applied=False, error=last_error)
    return _CACHE


_CACHE: ThresholdTable | None = None


def reset_cache() -> None:
    global _CACHE
    _CACHE = None


def _delta(item: dict[str, Any]) -> float:
    value = item.get("difference")
    try:
        return abs(float(value))
    except (TypeError, ValueError):
        return 0.0


def _relative_delta(item: dict[str, Any]) -> float | None:
    """相对幅度：|Δ| / |参照值| * 100。参照值缺失或为 0 时返回 None。"""
    try:
        ref = float(item.get("reference_value"))
        diff = abs(float(item.get("difference")))
    except (TypeError, ValueError):
        return None
    if not ref:
        return None
    return diff / abs(ref) * 100.0


def _is_relative(item: Threshold, ) -> bool:
    return (item.mode or "absolute") == "relative_percent"


def _is_boolean(item: Threshold) -> bool:
    return (item.mode or "absolute") == "boolean"


def select_reportable(
    deviations: Sequence[dict[str, Any]],
    *,
    limit: int = 3,
    table: ThresholdTable | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """按本体阈值挑出「值得单独讲」的偏离点。

    入参 deviations 必须**已经按工具口径排好序**（本函数不重排）：排序规则是
    另一件事（A1 由内核改成按 |Δ| 排），阈值只负责「这条够不够格讲」。
    返回 (selected, suppressed)：selected 最多 limit 条；suppressed 是被阈值挡下的条目，
    带 `threshold` 字段，用来在回答里说明「还有 N 项差值小于阈值，未单列」。
    """
    active = table if table is not None else load()
    selected: list[dict[str, Any]] = []
    suppressed: list[dict[str, Any]] = []

    for item in deviations:
        fid = item.get("feature_id")
        threshold = active.threshold_of(fid) if active.applied else None
        rule = active.get(fid) if active.applied else None
        if rule is not None and _is_boolean(rule):
            suppressed.append({**item, "threshold": None, "threshold_mode": "boolean",
                               "suppressed_reason": "judged_by_boolean_flag"})
            continue
        if threshold is not None and rule is not None and _is_relative(rule):
            rel = _relative_delta(item)
            if rel is not None and rel < threshold:
                suppressed.append({**item, "threshold": threshold, "threshold_mode": "relative_percent",
                                   "observed_relative_percent": round(rel, 2),
                                   "suppressed_reason": "below_min_reportable_difference"})
                continue
        elif threshold is not None and _delta(item) < threshold:
            suppressed.append({**item, "threshold": threshold, "suppressed_reason": "below_min_reportable_difference"})
            continue
        if len(selected) < limit:
            selected.append(item)

    return selected, suppressed


def rule_summary(table: ThresholdTable | None = None) -> dict[str, Any]:
    """写进响应 `data.deviation_rule` 的规则声明：让每个数字都能被追问到底。"""
    active = table if table is not None else load()
    thresholds: dict[str, Any] = {}
    for fid, item in active.features.items():
        if item.min_delta is None:
            continue
        thresholds[fid] = item.min_delta
    modes = {fid: (item.mode or "absolute") for fid, item in active.features.items() if item.min_delta is not None}
    return {
        "rule": (
            "abs(observed - reference) >= minReportableDifference；"
            "thresholdMode = relative_percent 的特征改用 |observed - reference| / |reference| * 100 >= minReportableDifference；"
            "thresholdMode = boolean 的特征没有数值阈值，由布尔标记判定"
        ),
        "threshold_modes": modes,
        "source": "ontology/features.ttl",
        "criteria_version": active.criteria_version,
        "applied": active.applied,
        "error": active.error,
        "thresholds": thresholds,
        "boolean_features": sorted(
            fid for fid, item in active.features.items() if _is_boolean(item)
        ),
        "undefined_features": sorted(
            fid for fid, item in active.features.items()
            if item.min_delta is None and not _is_boolean(item)
        ),
        "semantics": (
            "呈现阈值：它决定什么差值值得单独拎出来讲，不表示小于该值就没有差异，"
            "更不是临床阈值。"
        ),
        "family_notes": UNIT_FAMILY_NOTE,
    }


def annotate(items: Iterable[dict[str, Any]], table: ThresholdTable | None = None) -> list[dict[str, Any]]:
    """给每个偏离项补上阈值与可报告性标记（不改顺序、不删条目）。"""
    active = table if table is not None else load()
    out = []
    for item in items:
        fid = item.get("feature_id")
        item = dict(item)
        threshold = active.threshold_of(fid) if active.applied else None
        rule = active.get(fid) if active.applied else None
        item["min_reportable_difference"] = threshold
        if rule is not None and _is_boolean(rule):
            item["threshold_mode"] = "boolean"
            item["reportable"] = False
            item["reportable_reason"] = "judged_by_boolean_flag"
        elif threshold is None:
            item["reportable"] = True
        elif rule is not None and _is_relative(rule):
            rel = _relative_delta(item)
            item["threshold_mode"] = "relative_percent"
            item["observed_relative_percent"] = round(rel, 2) if rel is not None else None
            item["reportable"] = rel is not None and rel >= threshold
        else:
            item["reportable"] = _delta(item) >= threshold
        out.append(item)
    return out
