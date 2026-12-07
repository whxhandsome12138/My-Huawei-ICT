from pathlib import Path

p = Path("mcp_server/server.py")
t = p.read_text(encoding="utf-8")

old = """    limit = row.get("deviations_returned_by_tool") or 3
    kept, suppressed = ot.select_reportable(raw_devs, limit=limit)
    threshold_table = ot.load()
    evidence = []"""
new = """    limit = row.get("deviations_returned_by_tool") or 3
    # 与 assess_exercise 同一套选点（含族配额），否则会出现「报告里有手间距偏离、
    # explain 却说证据里没有」的自相矛盾。
    kept, suppressed = select_deviations(raw_devs, limit=limit)
    threshold_table = ot.load()
    evidence = []"""
assert old in t
t = t.replace(old, new, 1)

old_rule = """    data["deviation_rule"] = {
        "applied": threshold_table.applied,
        "criteria_version": threshold_table.criteria_version,
        "source": threshold_table.source,
    }
    env.setdefault("warnings", []).append("""
new_rule = """    data["deviation_rule"] = {
        "applied": threshold_table.applied,
        "criteria_version": threshold_table.criteria_version,
        "source": threshold_table.source,
        "selection": (
            "family_quota:" + ",".join(f"{k}<={v}" for k, v in sorted(family_quota().items()))
            if family_quota()
            else "criteria_order"
        ),
    }
    env.setdefault("warnings", []).append("""
assert old_rule in t
t = t.replace(old_rule, new_rule, 1)

p.write_text(t, encoding="utf-8", newline="\n")
print("bulk_explain patched")