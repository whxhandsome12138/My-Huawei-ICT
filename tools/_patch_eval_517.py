from pathlib import Path

p = Path("docs/EVALUATION.md")
t = p.read_text(encoding="utf-8")
anchor = "## 6. 评测暴露并已修复的缺陷"
assert anchor in t

section = """### 5.17 距离族改成相对阈值（criteria_version 1.2）：口径补齐了，报告内容没变（2026-12-07，未跑新回归）

**改了什么**：`hand_distance_median` / `shoulder_distance_median` / `hip_distance_median` 三个特征的单位是相机原始单位，跟角度族的「度」不同量纲，原先留在 `undefined_pending_review`（「什么都不能当偏离点讲」）。现在按参照中位数的相对幅度给阈值：手间距 18%、髋间距 14.5%、肩间距 13%，取值依据是 Expert 组自身 |Δ|/参照 的 p90（18.1% / 14.6% / 13.3%）下取整。本体里新增注解属性 `kimore:thresholdMode`（`absolute` / `relative_percent`），`ontology_thresholds.py` 据此切换比较方式，`shapes.ttl` 卡住「`relative_percent` 只能出现在长度/比值单位上」，`test_ontology_thresholds.py` 从 17 条扩到 23 条、`selfcheck.py` 从 30 项扩到 31 项，全部通过。

**为什么不是统一 5%**：5% 时只有 46/67（手）、46/67（髋）、41/67（肩）会带一项距离偏离，而 Expert 组自身的中位相对幅度就有 5.9%（髋）、6.5%（肩）——统一 5% 等于把健康参照人群的正常波动判成偏离。按特征取 p90 后，三族分别落在 13/67、16/67、10/67（19% / 24% / 15%），是「偶尔讲到」的量级。

**实测结论：这个改动对 `assess_exercise` 的输出没有任何可见变化**。`select_reportable()` 按 criteria 顺序取前 3 项且不重排，而 67 段里每一段都有至少 5 项角度特征的 |Δ| ≥ 1.0°（直方图：5 项 1 段、6 项 1 段、7 项 1 段、8 项 8 段、9 项 8 段、10 项 15 段、11 项 13 段、12 项 20 段），距离族在 criteria 顺序里排在角度族之后，**永远不会进入前 3**。67 段全量回放验证：改前改后都是「每段恰好 3 项偏离、全部来自角度族」，`explain_deviation` 对距离特征的请求仍返回「本次评估的证据里没有该特征」。

**所以没有跑新一轮 67 例回归**：工具对评测集的响应只多了 `criteria_version: "1.2"` 与 `query_criteria` 里更完整的阈值表（模型可能因此多一句「手间距阈值 18%」），没有改变「哪三项可报」这个决定分数的变量。按 5.15/5.16 的教训（改动的目标行为必须先量它在现有回答里出现几次），这一轮的目标行为在现有 67 条回答里出现次数为 0，跑全量只能测到判分抖动。

**这次改动真正的收益**在口径可解释性：`query_criteria` 不再有 3 个悬空阈值，治疗师问「手间距偏离 20% 算不算值得讲」时能拿到有依据的答案；阈值表里只剩 `repetition_count_left/right` 两项待定（其判据是布尔 `completed_expected`，不存在幅度阈值）。

**若要让它真的进入报告**，改的不是阈值而是选点规则（例如按族配额、或先按族内相对幅度归一后再排序），那会改变「哪三项可报」，属于会动分数的改动，必须走 67 例全量回归与噪声带 0.0239 的裁决。

"""
t = t.replace(anchor, section + anchor, 1)
p.write_text(t, encoding="utf-8", newline="\n")
print("evaluation patched:", len(t))