"""偏离项的选取策略（阈值 + 按族配额）。

从 server.py 里抽出来的纯逻辑，供三处复用：
- mcp_server/server.py：assess_exercise / explain_deviation 的返回值；
- tools/platform_eval_run.py：生成参考答案时必须用同一套选点规则，
  否则标签与实际响应不一致（v75 首轮就是这么错的：工具返回长度族偏离，
  参考答案还按旧的「前 3 项角度」写，判分器判模型编造参照值）。
- tools/gen_capabilities.py 等只读资产的地方不需要它。

只依赖 ontology_thresholds（纯标准库），不依赖 FastMCP，因此离线脚本也能 import。
"""
from __future__ import annotations

import os

try:  # 作为包导入（server.py）
    from . import ontology_thresholds as ot
except ImportError:  # 平铺导入（离线脚本把 mcp_server 目录加进 sys.path）
    import ontology_thresholds as ot  # type: ignore[no-redef]

LENGTH_FAMILY = ("hand_distance", "shoulder_distance", "hip_distance")
DEFAULT_FAMILY_QUOTA = {"angle": 2, "length": 1}
QUOTA_ENV = "LYF_FAMILY_QUOTA"


def deviation_family(feature_id: str) -> str:
    fid = feature_id or ""
    if fid.startswith(LENGTH_FAMILY):
        return "length"
    if fid.startswith("repetition_count"):
        return "count"
    return "angle"


def family_quota() -> dict:
    raw = os.environ.get(QUOTA_ENV, "").strip()
    if raw.lower() in ("off", "0", "none"):
        return {}
    if not raw:
        return dict(DEFAULT_FAMILY_QUOTA)
    out = {}
    for part in raw.split(","):
        if ":" not in part:
            continue
        k, v = part.split(":", 1)
        try:
            out[k.strip()] = int(v)
        except ValueError:
            continue
    return out or dict(DEFAULT_FAMILY_QUOTA)


def describe_quota(quota: dict | None = None) -> str:
    q = family_quota() if quota is None else quota
    if not q:
        return "criteria_order"
    return "family_quota:" + ",".join(f"{k}<={v}" for k, v in q.items())


def select_deviations(raw_devs, limit=3, order=None):
    """先过本体阈值，再按族配额取前 limit 项；order 是 {feature_id: 次序} 的排序表。"""
    passed, suppressed = ot.select_reportable(raw_devs, limit=max(len(raw_devs), 1))
    quota = family_quota()
    if not quota:
        kept = list(passed[:limit])
        if order:
            kept.sort(key=lambda d: order.get(d.get("feature_id"), 10 ** 6))
        return kept, suppressed

    taken, overflow, used = [], [], {}
    for dev in passed:
        fam = deviation_family(dev.get("feature_id") or "")
        cap = quota.get(fam)
        if cap is None or used.get(fam, 0) < cap:
            taken.append(dev)
            used[fam] = used.get(fam, 0) + 1
        else:
            overflow.append(dev)
    for dev in overflow:
        if len(taken) >= limit:
            break
        taken.append(dev)
    kept = taken[:limit]
    if order:
        kept.sort(key=lambda d: order.get(d.get("feature_id"), 10 ** 6))
    dropped = [d for d in passed if d not in kept]
    return kept, suppressed + dropped
