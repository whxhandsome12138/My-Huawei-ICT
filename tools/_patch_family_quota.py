from pathlib import Path

p = Path("mcp_server/server.py")
t = p.read_text(encoding="utf-8")

# 1) 在 bulk_assess 之前插入按族配额选点的实现
anchor = "def bulk_assess(row: dict, mode: str = \"kinematics\") -> dict:"
assert anchor in t

block = '''LENGTH_FAMILY = ("hand_distance", "shoulder_distance", "hip_distance")
DEFAULT_FAMILY_QUOTA = {"angle": 2, "length": 1}
# 环境变量可关掉配额做 A/B：LYF_FAMILY_QUOTA=off，或自定义 "angle:2,length:1"。
QUOTA_ENV = "LYF_FAMILY_QUOTA"


def deviation_family(feature_id: str) -> str:
    """把特征分成「角度 / 长度 / 计数」三族。计数族不走幅度阈值，正常不会出现在偏离项里。"""
    fid = feature_id or ""
    if fid.startswith(LENGTH_FAMILY):
        return "length"
    if fid.startswith("repetition_count"):
        return "count"
    return "angle"


def family_quota() -> dict[str, int]:
    raw = os.environ.get(QUOTA_ENV, "").strip()
    if raw.lower() in ("off", "0", "none"):
        return {}
    if not raw:
        return dict(DEFAULT_FAMILY_QUOTA)
    out: dict[str, int] = {}
    for part in raw.split(","):
        if ":" not in part:
            continue
        k, v = part.split(":", 1)
        try:
            out[k.strip()] = int(v)
        except ValueError:
            continue
    return out or dict(DEFAULT_FAMILY_QUOTA)


def select_deviations(raw_devs: list[dict], limit: int = 3) -> tuple[list[dict], list[dict]]:
    """先过本体阈值，再按族配额取前 N 项。

    为什么要有配额（2026-12-07）：`select_reportable` 按 criteria 顺序截断，而长度族
    （手/肩/髋间距）在顺序里排在角度族之后，67 段里每段都有 ≥5 项角度偏离，因此长度族
    永远进不了前 3——阈值定得再准也看不到。配额把「讲不讲得到」从「顺序运气」变成
    「按族分配」：角度最多 2 项 + 长度最多 1 项，其余槽位仍按 criteria 顺序补。
    关掉配额时行为与旧版完全一致（返回前 limit 项）。
    """
    passed, suppressed = ot.select_reportable(raw_devs, limit=max(len(raw_devs), 1))
    quota = family_quota()
    if not quota:
        return passed[:limit], suppressed
    taken: list[dict] = []
    overflow: list[dict] = []
    used: dict[str, int] = {}
    for dev in passed:  # passed 已按 criteria 顺序
        fam = deviation_family(dev.get("feature_id") or "")
        cap = quota.get(fam)
        if cap is None or used.get(fam, 0) < cap:
            taken.append(dev)
            used[fam] = used.get(fam, 0) + 1
        else:
            overflow.append(dev)
    for dev in overflow:  # 族内超额但槽位还没满时，仍按 criteria 顺序补
        if len(taken) >= limit:
            break
        taken.append(dev)
    kept = taken[:limit]
    order = {fid: idx for idx, fid in enumerate(criteria_features())}
    kept.sort(key=lambda d: order.get(d.get("feature_id"), 10 ** 6))
    dropped = [d for d in passed if d not in kept]
    return kept, suppressed + dropped


'''
t = t.replace(anchor, block + anchor, 1)

# 2) bulk_assess 改用带配额的选点
old = """    kept, suppressed = ot.select_reportable(raw_devs, limit=limit)"""
new = """    kept, suppressed = select_deviations(raw_devs, limit=limit)"""
assert old in t
t = t.replace(old, new, 1)

# 3) deviation_rule 里补一句配额口径，便于自证（不含阈值数值）
old_rule = """    data["deviation_rule"] = {
        "applied": threshold_table.applied,
        "criteria_version": threshold_table.criteria_version,
        "source": threshold_table.source,
    }"""
new_rule = """    data["deviation_rule"] = {
        "applied": threshold_table.applied,
        "criteria_version": threshold_table.criteria_version,
        "source": threshold_table.source,
        # 选点口径：族配额生效时说明「每组最多几项」，避免模型以为偏离项一定是同一类特征
        "selection": (
            "family_quota:" + ",".join(f"{k}<={v}" for k, v in sorted(family_quota().items()))
            if family_quota()
            else "criteria_order"
        ),
    }"""
assert old_rule in t
t = t.replace(old_rule, new_rule, 1)

p.write_text(t, encoding="utf-8", newline="\n")
print("server patched")