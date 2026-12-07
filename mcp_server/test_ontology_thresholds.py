"""ontology_thresholds 的单元测试。

用法：
    python mcp_server/test_ontology_thresholds.py      # 仓库根下
    cd mcp_server && python test_ontology_thresholds.py

为什么要有这份测试：阈值一旦写错，错的不是代码而是**临床表述**——
0.027° 的差被当成偏离点讲出去，是 c-0001 那条治疗师修正要拦的事。
所以这里钉住四类行为：解析、过滤、降级、与本体的一致性。
"""
from __future__ import annotations

import io
import os
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ontology_thresholds as ot  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name}  {detail}")


def dev(fid: str, delta: float) -> dict:
    return {"feature_id": fid, "observed": 0.0, "reference_value": 0.0, "difference": delta}


def main() -> int:
    ot.reset_cache()
    table = ot.load(reload=True)

    # 1. 解析：17 个特征全部读进来，角度族有阈值、其余显式待定
    check("读到 17 个特征", len(table.features) == 17, f"got={len(table.features)}")
    check("applied=True（默认开启）", table.applied is True, f"error={table.error}")
    check("口径版本 1.2", table.criteria_version == "1.2", f"got={table.criteria_version}")
    degree = [f for f in table.features.values() if f.unit == "degree"]
    check("角度族 12 个全部定阈值", len(degree) == 12 and all(f.min_delta == 1.0 for f in degree),
          f"degree={len(degree)} values={sorted({f.min_delta for f in degree})}")
    boolean = [f for f in table.features.values() if (f.mode or "absolute") == "boolean"]
    pending = [f for f in table.features.values() if f.min_delta is None and (f.mode or "absolute") != "boolean"]
    check("计次 2 个由布尔标记判定（无数值阈值，不是漏填）",
          len(boolean) == 2 and all(f.status == ot.BY_BOOLEAN for f in boolean),
          f"boolean={[f.feature_id for f in boolean]} status={[f.status for f in boolean]}")
    check("没有留下待评审的阈值（undefined_pending_review = 0）", len(pending) == 0,
          f"pending={[f.feature_id for f in pending]}")

    # 2. 过滤：0.027° 必须被挡下（c-0001 的原始场景）
    kept, suppressed = ot.select_reportable(
        [dev("torso_tilt_left_peak", 0.027), dev("torso_tilt_right_peak", -4.066),
         dev("torso_tilt_left_range", 0.239), dev("elbow_angle_left_median", 6.388)],
        limit=3,
    )
    check("+0.027° 与 +0.239° 都不算偏离点",
          [d["feature_id"] for d in suppressed] == ["torso_tilt_left_peak", "torso_tilt_left_range"],
          f"suppressed={[d['feature_id'] for d in suppressed]}")
    check("过滤后取前 3 条且保持原顺序",
          [d["feature_id"] for d in kept] == ["torso_tilt_right_peak", "elbow_angle_left_median"],
          f"kept={[d['feature_id'] for d in kept]}")
    check("抑制项带阈值以便回答里说明", suppressed[0]["threshold"] == 1.0, f"{suppressed[0]}")

    # 3. 边界：正好等于阈值算可报告；无阈值的特征永远可报告
    kept2, sup2 = ot.select_reportable([dev("torso_tilt_left_peak", -1.0)], limit=3)
    check("|Δ| 正好等于阈值算可报告", len(kept2) == 1 and not sup2)
    kept3, sup3 = ot.select_reportable([dev("hand_distance_median", 0.001)], limit=3)
    check("无阈值特征不被过滤", len(kept3) == 1 and not sup3)

    # 4. 数量上限：limit 生效，超出的不进 selected、也不算 suppressed
    kept4, sup4 = ot.select_reportable(
        [dev("torso_tilt_left_peak", 5.0), dev("torso_tilt_right_peak", 4.0),
         dev("torso_tilt_left_range", 3.0), dev("torso_tilt_right_range", 2.0)],
        limit=3,
    )
    check("limit=3 只返回 3 条", len(kept4) == 3 and not sup4, f"kept={len(kept4)} sup={len(sup4)}")

    # 4b. 相对幅度阈值：长度族的三个特征按 |Δ|/|参照| 判定
    rel = {f.feature_id: f for f in table.features.values() if f.mode == "relative_percent"}
    check("三个长度族特征改判相对幅度",
          set(rel) == {"hand_distance_median", "shoulder_distance_median", "hip_distance_median"},
          f"got={sorted(rel)}")
    check("相对阈值取值 18 / 13 / 14.5",
          {k: v.min_delta for k, v in rel.items()} ==
          {"hand_distance_median": 18.0, "shoulder_distance_median": 13.0, "hip_distance_median": 14.5},
          f"got={{k: v.min_delta for k, v in rel.items()}}")

    def rel_dev(fid, ref, diff):
        return {"feature_id": fid, "observed": ref + diff, "reference_value": ref, "difference": diff}

    _, sup_small = ot.select_reportable([rel_dev("hand_distance_median", 100.0, 5.0)], table=table)
    kept_big, sup_big = ot.select_reportable([rel_dev("hand_distance_median", 100.0, 30.0)], table=table)
    check("18% 阈值：5% 挡下、30% 留下", len(sup_small) == 1 and len(kept_big) == 1 and not sup_big,
          f"sup={len(sup_small)} kept={len(kept_big)}")
    check("被挡下的条目带 observed_relative_percent",
          sup_small and abs(float(sup_small[0]["observed_relative_percent"]) - 5.0) < 1e-6,
          f"{sup_small[:1]}")
    # 绝对单位相同但参照不同 → 结论应相反（证明判的是比例而不是差值）
    a = rel_dev("hip_distance_median", 100.0, 14.0)   # 14% < 14.5% → 挡下
    b = rel_dev("hip_distance_median", 50.0, 14.0)    # 14/50 = 28% → 留下
    kept_a, _ = ot.select_reportable([a], table=table)
    kept_b2, _ = ot.select_reportable([b], table=table)
    check("同样 14 单位差值，按参照比例给出相反结论", not kept_a and len(kept_b2) == 1,
          f"a={len(kept_a)} b={len(kept_b2)}")
    check("规则声明区分绝对/相对",
          (summary_modes := ot.rule_summary(table).get("threshold_modes") or {}).get("hand_distance_median") == "relative_percent"
          and summary_modes.get("torso_tilt_left_peak") == "absolute",
          f"{summary_modes}")

    # 5. 降级：本体读不到时退回「全部可报告」，并标 applied=False
    ot.reset_cache()
    broken = ot.load("no_such_file.ttl", reload=True)
    check("本体缺失时降级 applied=False", broken.applied is False and broken.error, f"{broken.error}")
    kept5, sup5 = ot.select_reportable([dev("torso_tilt_left_peak", 0.027)], limit=3, table=broken)
    check("降级时不丢偏离点", len(kept5) == 1 and not sup5)

    # 6. 开关：LYF_THRESHOLDS=off 等价于接入前的行为
    os.environ["LYF_THRESHOLDS"] = "off"
    try:
        off = ot.load(reload=True)
        check("LYF_THRESHOLDS=off 时 applied=False", off.applied is False, f"{off.error}")
        kept6, sup6 = ot.select_reportable([dev("torso_tilt_left_peak", 0.027)], limit=3, table=off)
        check("关闭后不再过滤", len(kept6) == 1 and not sup6)
    finally:
        os.environ.pop("LYF_THRESHOLDS", None)

    # 7. 响应里的规则声明可以自证来源
    ot.reset_cache()
    summary = ot.rule_summary(ot.load(reload=True))
    check("规则声明含来源与口径版本",
          summary["source"] == "ontology/features.ttl" and summary["criteria_version"] == "1.2",
          f"{summary['source']} {summary['criteria_version']}")
    check("规则声明列出 15 个阈值", len(summary["thresholds"]) == 15, f"{len(summary['thresholds'])}")

    print()
    print(f"通过 {PASS} 项，失败 {FAIL} 项")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
