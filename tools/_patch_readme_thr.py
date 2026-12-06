from pathlib import Path

p = Path("ontology/README.md")
t = p.read_text(encoding="utf-8")

t = t.replace(
    "**验证**：`python mcp_server/test_ontology_thresholds.py`（17 条断言）；\n"
    "`python mcp_server/selfcheck.py --port 9700`（30 条，含阈值与能力目录断言）。",
    "**验证**：`python mcp_server/test_ontology_thresholds.py`（23 条断言）；\n"
    "`python mcp_server/selfcheck.py --port 9700`（31 条，含阈值、相对幅度与能力目录断言）。",
)

old_start = "### 5 个待定阈值的敏感性分析（2026-12-07，供决策，尚未改）"
old_end = "## 扩展到 Es3–Es5 的三步"
i = t.index(old_start)
j = t.index(old_end)
new_section = """### 距离族三特征改成相对阈值（2026-12-07 已实施，criteria_version 1.2）

`hand_distance_median` / `shoulder_distance_median` / `hip_distance_median` 的单位是相机原始单位（`source_length_unit`），和角度族的「度」不在一个量纲上，用同一个 1.0 判绝对差值没有意义。上一版把它们留在 `undefined_pending_review`，代价是「什么都不能当偏离点讲」。

现在的口径是**按参照中位数的相对幅度**判定：

| 特征 | 阈值 | 依据 | 67 段中达到阈值的段数 |
|---|---|---|---|
| 手间距中位数 | 18% | Expert 组 \\|Δ\\|/参照 的 p90 = 18.1%，下取整 | 13/67 |
| 髋间距中位数 | 14.5% | Expert 组 p90 = 14.6%，下取整 | 16/67 |
| 肩间距中位数 | 13% | Expert 组 p90 = 13.3%，下取整 | 10/67 |

本体里写成 `kimore:minReportableDifference 18.0 ; kimore:thresholdMode "relative_percent"`，
`thresholdMode` 是新增注解属性（`sh:in ( "absolute" "relative_percent" )`，且 `relative_percent` 只允许出现在 `source_length_unit` / `ratio` 上，由 shapes 卡住）。运行时由 `mcp_server/ontology_thresholds.py` 解释：绝对模式比 `|difference|`，相对模式比 `|difference| / |reference_value| * 100`。

为什么不用统一 5%：5% 只有 46/67、41/67 会带一项距离偏离（68.7% / 61.2%），已经低于 Expert 组自身的中位相对幅度（髋 5.9%、肩 6.5%）——等于把健康参照人群的正常波动判成偏离。按特征取 p90 后，三族都落在「约五分之一到四分之一的录制会讲到」这个量级。

**实施后必须知道的一件事（实测）**：这个改动对 `assess_exercise` 的输出**没有任何可见变化**。`select_reportable()` 按 criteria 顺序取前 3 项，而 67 段里每一段都有至少 5 项角度特征的 \\|Δ\\| ≥ 1.0°，距离族在 criteria 顺序里排在角度族之后，因此**永远不会进入前 3**。67 段回放实测：改前改后都是「每段 3 项偏离、全部来自角度族」。所以这次改动解决的是**口径完整性问题**（阈值表不再有 3 个悬空项，`query_criteria` 与 `explain_deviation` 能给出有依据的说法），不是报告内容变化。若要让距离族真正进入报告，改的不是阈值而是**选点规则**（例如按族配额），那才是会动分数的改动。

`repetition_count_left/right` 仍是 `undefined_pending_review`——它们的判据是布尔 `completed_expected`，不存在「差值幅度」，留在待定是准确的。

"""
t = t[:i] + new_section + t[j:]

t = t.replace(
    "- `assess_exercise` 返回的 `data.deviation_rule` 就是本体阈值的自证：规则来源、口径版本、12 个阈值、5 个待定项；`data.suppressed_below_threshold` 说明「哪几项因为差值太小没单列」。",
    "- `assess_exercise` 返回的 `data.deviation_rule` 就是本体阈值的自证：规则来源、口径版本（当前 1.2）、15 个阈值（12 个绝对 + 3 个相对）、2 个待定项。**阈值表与被抑制项的具体数值刻意不放进评估响应**——放进去模型就会复述，被审阅者判成「编造未给出的规则」，完整表只通过 `query_criteria` 给。",
)

p.write_text(t, encoding="utf-8", newline="\n")
print("readme patched:", len(t), "chars")