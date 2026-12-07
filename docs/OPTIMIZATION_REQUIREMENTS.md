# 算法与交互优化需求（issue #9）

> 对应 issue：https://github.com/whxhandsome12138/My-Huawei-ICT/issues/9
> 提出人：C（编排/进化）　执行人：B（评估内核）
> 依据：`_rubric.txt` 四项各 25%。本需求覆盖 **① 编排深度（B5）**、**③ 算法创新性（A1–A6）**、
> **④ 交互体验与能力沉淀（B1–B4、B6）**；② 业务价值由 A 的文档承担，本文只补「可复算的实证数字」。
> 所有数字均可在本仓库复算，复算脚本见文末「附录 A」。
> 原则：**只改内核行为与契约，不改对外 5 个工具名、不改信封结构、不加新工具。**

---

## 一、为什么要改：现状暴露的六个硬伤

### 1.1 选点算法是「按清单顺序取前 3」，不是「按重要性选 3」

`mcp_server/server.py:243-250` 现行逻辑：

```python
order = {fid: idx for idx, fid in enumerate(criteria_features())}
raw_devs = sorted(row.get("deviations") or [], key=lambda d: order.get(d.get("feature_id"), 10**6))
limit = row.get("deviations_returned_by_tool") or 3
for dev in raw_devs[:limit]:
```

`criteria` 的固定顺序是 `torso_tilt_left_peak` → `torso_tilt_right_peak` → `torso_tilt_left_range` → …，
所以 **67 段回放里被展示的永远是同三个特征**（各 67 次，合计 201 个点，覆盖 15 个可用特征中的 3 个）。

实测后果：

| 指标 | 数值 | 说明 |
|---|---|---|
| 样本内 `\|diff\|` 最大的点**未被展示** | **61 / 67 = 91%** | 讲的是次要偏离，漏的是主要偏离 |
| 存在「未展示但 `\|diff\| >= 10°`」的样本 | 39 / 67 | 最极端未展示：`knee_angle_right_median` diff = **−132.1°** |
| 展示点全部为 `degree` 单位 | 201 / 201 | 3 个 `source_length_unit` 特征 + 2 个 `count` 特征从未出现过 |
| 展示点 `\|diff\| < 1.0°` | 33 / 201 = **16.4%** | 低于测量分辨率，讲出来是噪声 |
| 展示点覆盖的特征族 | **1 族 / 3 个特征** | 只有 `torso_tilt`，15 个可用特征里 12 个从未出现 |

三个被展示的特征还是**同一族**（`torso_tilt` 的左/右峰值 + 左侧幅度），等于每次回答只谈躯干倾斜一个维度。

> 这直接打 ③「差异化、原创性算法优化方案」——评委看到的「算法」如果只是「按数组下标取前三个」，说服力为零。

### 1.2 已定义的最小可报告差异（MRD）没有落到运行时

`ontology/features.v2.ttl:50` 已经写入修正 `c-0001`：

```
calibrationNote "[c-0001] 引入最小可报告差异 minReportableDifference = 1.0°，|difference| 小于该值时不作为偏离点输出。"
```

但 `mcp_server/server.py` 与 `capture_mcp/*.py` **全文没有任何 `correction|mrd|minReportable|ontology` 引用**（grep 为空）。
`ontology/EVOLUTION_v1_v2.md` §5 自认「下一步（尚未执行）」。

后果：**本体进化的闭环断在最后一公里**——能生成 v2、能过 SHACL、但不能回到运行时改行为。
而这正是 ③ 里「半自动化本体构建效率优势」要证明的东西：光有产物不算，得证明产物改变了系统行为。

另外，直接用全局 `1.0°` 也不对：`hand/shoulder/hip_distance_median` 的单位是 Kinect 相机原始单位，量级只有 0.011–0.284，
一刀切 `1.0` 会把这一类 **201 个偏离点 100% 滤光**（度类 804 → 687，保留 85%；距离类 201 → 0，保留 0%）。

### 1.3 参照分位在载荷里丢了，文档承诺对不上

`docs/DEVIATION.md` 第 1 节写「三步都能在返回里核对：`reference.median / p25 / p75 / n_subjects`」，但实际：

- `assess_exercise.data.reference` 只有 `{reference_version, method, n_subjects}` —— **没有 median/p25/p75**
- `explain_deviation` 在 bulk 分支 `server.py:318-322` 只写 `{median, n_subjects, method}` —— **p25/p75 被丢掉**（fixture 模板 `real_explain_deviation.json` 本来是带的）

后果：
1. 模型无法判断「这个偏离是在四分位区间内还是外」，只能报裸差值，解释力弱一档（打 ② 决策溯源）
2. **1.2 的 MRD 自适应阈值没有输入**——`k * IQR` 算不出来

### 1.4 对比/随访流程实际跑不通（61/67 不可用）

- `plan_session` 只认 6 条样本（`KNOWN_LISTED` 5 条 + `FULL_SAMPLE`/`SECOND_SAMPLE`），**67 段里 61 条返回 `SAMPLE_NOT_FOUND`**
- `list_samples` 签名只有 `(exercise_id, limit)`，返回体只有 `{samples, total_available}`，**无 `offset`/`next_cursor`**；`limit=20` 实测仍只回 5 条，`total_available=77`

后果：S3（并排对比）、S4（随访趋势）两个 Skill 在真实样本上跑不起来，只剩 S1/S2 能演示。
④ 要求「可复用 Skill 工作流模板沉淀」——五个 Skill 里两个是空壳，这是硬伤。

### 1.5 附带的数据正确性问题（优先修，属 bug 不属优化）

`server.py:404` 的分支条件 `if sid in bulk and mode != "observed_label"` 导致：

| 场景 | 实测结果 | 应为 |
|---|---|---|
| bulk 样本 + `mode="observed_label"` | `SAMPLE_NOT_FOUND`（61/67） | 返回该样本 `observed_label` |
| `KNOWN_LISTED` 样本 + `observed_label` | 返回**模板样本的标签**：`Es2-099f0f68b24e82697bc2` → cTS 45.0 / cPO 13.667 / cCF 31.333 | cTS 49.667 / cPO 14.667 / cCF 35.0 |

> 归属说明：1.5 与 1.4 的 `plan_session` 白名单在 **C 侧回放层**（`mcp_server/server.py` 的 replay 分支），
> 但根因是内核 1.0.0 没有暴露「按 sample_id 取任意段」的能力。**建议 B 在内核侧先提供全量取数，C 侧同步改回放分支**（见 §4 分工）。

### 1.6 编排与第一屏：单智能体、空开场白　【对应 ① 与 ④】

线上 v45 实测（`GET /api/agent/3/versions/45/detail`）：

| 字段 | 实测值 | 意味着 |
|---|---|---|
| `is_main_agent` | `true` | 是主智能体 |
| `sub_agent_id_list` / `sub_agent_relations` | `[]` / `[]` | **没有任何子智能体**，12 工具 + 6 Skill 全在一个循环里 |
| `max_steps` | `15` | 12 个工具挤 15 步，采集质检与计划生成会抢预算 |
| `tools` | 12 个（5 评估 + 3 采集 + 3 多模态 + 1 知识库） | 职责全平铺 |
| `skills` | 6 个（S1–S6） | 同上 |
| `greeting_message` | `null` | **第一屏是空输入框** |
| `example_questions` | `null` | 用户不知道能问什么 |

两处都不是 bug，是**没做**。① 评「智能体编排与 MCP/Skill 深度集成」，
单智能体平铺 12 工具拿不到编排层次的分；④ 评「交互贴合需求」，空开场白等于把「能问什么」
和「不做诊断」这条边界都交给用户猜。见 §3 的 B5、B6。

---

## 二、算法侧需求（A 组）

### A1　「1 主偏离 + 2 跨族辅证」选点　【核心，对应 ③】

把「按清单顺序取前 3」换成「1 条主偏离（按 `|diff|` 全局最大）+ 2 条辅证（族去重、优先跨层、按稳健 z）」。

**族（family）定义**：`feature_id` 去掉 `_left_/_right_` 与 `_peak/_range/_median/_excursion_up/_excursion_down` 后缀。
得到 7 族：`torso_tilt`、`elbow_angle`、`knee_angle`、`hand_distance`、`shoulder_distance`、`hip_distance`、`repetition_count`。

**层（tier）定义**（取 `query_criteria` 的 `kind` 字段，**不是** `role`）：

| 层 | kind | 特征 |
|---|---|---|
| L1 主结局 | `primary_outcome` / `primary_outcome_derived` | `torso_tilt_{left,right}_{peak,range,excursion_up,excursion_down}`（8 个） |
| L2 控制因素 | `control_factor` | `elbow_angle_{left,right}_median`、`knee_angle_{left,right}_median`、`hand/shoulder/hip_distance_median`（7 个） |
| L3 派生工程 | `derived_engineering` | `repetition_count_{left,right}`（2 个） |

**选点规则**：

1. **slot 1 = 主偏离**：全 15 个候选里 `|diff|` 最大的一条，**不受层约束**
2. **slot 2/3 = 辅证**：从剩余候选里按「先跨层、再族去重、再稳健 z 降序」取
3. 名额不足 → 允许同族补齐（按稳健 z），仍不足 → 走 A3 兜底
4. 输出每条带 `slot: "primary" | "supporting"`，让模型知道哪条是主线

**与提示词的衔接（v47 已对齐，B 改选点后不用再改提示词）**：

v47 起提示词写的是「偏离点的顺序必须与工具返回的 `deviations` 数组顺序完全一致，第一个讲的必须是数组里的第一条」——**它约束的是「照抄工具顺序」，不是「照抄某个特定顺序」**。所以 A1 把数组重排成「主偏离在前、辅证在后」时，提示词自动跟着变，不需要 C 再改一版。这条是刻意设计的解耦：顺序的权威在工具侧，提示词只负责不重排。

同理，v47 的读数表要求「列全部 17 项」也不受 A1 影响——选点只决定哪 3 条进主线，读数表仍是全量。

**关键发现（必须写进文档）**：样本内 `|diff|` 最大的点，**43/67 = 64% 落在 L2 控制因素**（`elbow_angle_left_median` 17 次、`elbow_angle_right_median` 11 次、`knee_angle_left_median` 8 次、`knee_angle_right_median` 7 次），只有 24/67 落在 L1 主结局。

> **所以不能「层优先」**。我试过「先 L1 再 L2 再 L3 + 稳健 z」和「每层各取 `|diff|` 最大」两种分层方案，
> 最大偏离被展示率分别是 45/67（67%）和 67/67，但前者丢主线、后者只覆盖 3 族。
> 正确做法是**主偏离只看幅度、辅证才做分层与族去重**。

**离线仿真结果**（`tools/probe_selection_gap.py`，67 段真实回放数据，一键可跑）：

| 方案 | 展示点 | 低于绝对门 | 最大偏离被展示 | 跨族 ≥2 | 覆盖族 | 覆盖特征 | 含相机单位 |
|---|---|---|---|---|---|---|---|
| 现状（清单顺序取前 3） | 201 | 33 | **6 / 67** | 0 / 67 | 1 | 3 | 0 / 67 |
| 全局 `\|diff\|` 排序 | 201 | 0 | 67 / 67 | 56 / 67 | 3 | 12 | 0 / 67 |
| 全局稳健 z 排序 | 201 | 0 | 48 / 67 | 58 / 67 | 6 | 15 | 37 / 67 |
| 层优先 + 稳健 z | 201 | 0 | 45 / 67 | 67 / 67 | 6 | 14 | 50 / 67 |
| 每层各取 `\|diff\|` 最大 | 201 | 2 | 67 / 67 | 67 / 67 | 3 | 12 | 0 / 67 |
| **1 主 2 辅（推荐）** | 201 | **0** | **67 / 67** | **67 / 67** | **6** | **15** | **49 / 67** |

> 读法：`全局 |diff| 排序` 和 `每层各取 |diff| 最大` 也能做到 67/67 主线覆盖，但**只覆盖 3 族 / 12 个特征、0 段含相机单位**——
> 因为角度类特征的量级天然比相机单位大一个数量级，纯幅度排序等于把 `hand/shoulder/hip_distance` 全部挤掉。
> `1 主 2 辅` 是唯一同时做到「主线不漏 + 覆盖 6 族 15 特征 + 相机单位进 49 段」的方案。

推荐方案展示特征分布（合计 201）：

| 特征 | 次数 | 层 | 单位 |
|---|---|---|---|
| `shoulder_distance_median` | 21 | L2 | source_length_unit |
| `knee_angle_left_median` | 20 | L2 | degree |
| `knee_angle_right_median` | 20 | L2 | degree |
| `hand_distance_median` | 19 | L2 | source_length_unit |
| `elbow_angle_right_median` | 19 | L2 | degree |
| `elbow_angle_left_median` | 18 | L2 | degree |
| `hip_distance_median` | 17 | L2 | source_length_unit |
| `torso_tilt_left_peak` | 14 | L1 | degree |
| `torso_tilt_right_range` | 14 | L1 | degree |
| `torso_tilt_left_excursion_up` | 10 | L1 | degree |
| `torso_tilt_right_excursion_up` | 7 | L1 | degree |
| `torso_tilt_right_excursion_down` | 7 | L1 | degree |
| `torso_tilt_right_peak` | 7 | L1 | degree |
| `torso_tilt_left_range` | 6 | L1 | degree |
| `torso_tilt_left_excursion_down` | 2 | L1 | degree |

单位分布 `degree 144 / source_length_unit 57`（**49/67 段至少有一条相机单位偏离**），层分布 `L1 67 / L2 134`。
**15 个特征里只有 `repetition_count_{left,right}` 永不出现**——因为它们 `diff` 恒为 0（67 段全部 `completed_expected: true`，count 与期望一致），本来就不是偏离点。这是对的，不用处理。

### A2　双门限可报告性（dual-threshold reportability）　【核心，对应 ③】

替代单一全局 `1.0°`，按单位分治 + 特征内自适应：

```
reportable(f) = |diff_f| >= MRD_abs[unit(f)]  AND  |diff_f| >= k * IQR_f
```

| 单位 | `MRD_abs` | 理由 |
|---|---|---|
| `degree` | `1.0` | 沿用 `c-0001` 已定值，可复算 |
| `count` | `1` | 重复次数是整数，差 0 次不算偏离 |
| `source_length_unit` | **不设绝对门限** | 相机单位量级 0.011–0.284，任何固定值都会误杀 |

- `k` 默认 **0.25**
- **稳健 z 分**：`z_f = |diff_f| / (IQR_f / 1.349)`，用于 A1 的辅证排序（除以 1.349 是把 IQR 折算成正态等效 σ，便于跨特征比较）

> **仿真口径说明（重要，写文档时要如实标注）**：上面的仿真里 `IQR_f` 是用 **67 段上该特征 `|diff|` 分布的 IQR** 作代理
> （因为内核目前没有输出参照值的分位）。A4 落地后要换成**参照池特征值本身的 IQR**，
> 数值会变，但「主偏离看裸幅度、辅证看稳健 z」的结构不受影响。换真 IQR 后需重跑 §5 的 #1–#5 再定稿。

> 选型理由（写进文档时可引用）：KIMORE 参照池只有 71 人、无标准差无 z 分，
> 参数化 z 在小样本 + 非正态（角度分布常双峰）下不稳；用 IQR/MAD 这类稳健统计量是低资源场景的合理选择，
> 这也是 ③「针对低资源领域场景提出差异化方案」的落点。

### A3　兜底与显式空结果（never silently empty）　【必做】

过滤后不足 3 条时，按优先级补齐，并在每条上标注来源：

| 顺序 | 来源 | 标注字段 |
|---|---|---|
| 1 | 过双门限 | `reportability: "above_threshold"` |
| 2 | 过相对门、未过绝对门 | `reportability: "below_absolute_threshold"` |
| 3 | 族内稳健 z 最大（描述性） | `reportability: "descriptive_only"` |

一条都没有时（全部 `diff=0` 或特征全 `unavailable`）：

```json
"deviations": [],
"no_reportable_deviation": {
  "reason": "all_below_threshold | all_unavailable | no_deviation",
  "n_candidates": 0,
  "max_abs_diff": 0.0,
  "thresholds": {"mrd_abs_degree": 1.0, "k_iqr": 0.25}
}
```

并在 `warnings` 追加：「本次未检出超出可报告阈值的偏离，回答应只说这一点，不得编造偏离。」
**禁止返回静默空数组**——S2 拿到空数组会答不出话或编造。

### A4　参照分位补齐（reference quantiles）　【必做，A2 的前置】

内核需为 17 个特征各算并落盘：`p25 / p50 / p75 / IQR / n_subjects / n_records`。
数据源：`eval/cohort_67.csv` 或重跑内核；参照池口径沿用现有「查询时排除本人、71 人」。

载荷改动（**只加字段，不删不改已有字段**）：

- `assess_exercise.data.reference` 保留现有三项，新增 `n_records` 与 `method_note`
- `assess_exercise.data.deviations[]` 每项新增 `reference_stats: {p25, p50, p75, iqr}`
- `explain_deviation.data.evidence[].reference` **补回 `p25`/`p75`**（bulk 分支现在丢了，`server.py:318-322`）

> 改完 `docs/DEVIATION.md` §1 的「三步可核对」才成立；否则要改文档，不能两头不一致。

### A5　全量样本可评估（any-sample assessability）　【必做，解 1.4】

- `plan_session(sample_ids)`：接受 **任意** 67 段内的 `sample_id`，不再走白名单
- 可比性判断需要受试者标识：`ground_truth_67` 里没有 → 从 `manifest` 补 `subject_id`，或在返回里明确 `same_subject: null` + `reason: "受试者标识不可得"`（**不许猜**）
- `list_samples`：加 `offset` + `limit`（默认 20、上限 50），返回 `next_offset`；
  同时区分 `total_available`（77 有位置）与 `total_analyzable`（67 分析队列），避免口径混淆
- `S4_followup/SKILL.md` 第 1 步「`limit=20` 挑 2–5 条」依赖此项

### A6　本体 → 运行时闭环（ontology-driven runtime）　【核心叙事，对应 ③】

这是把 §1.2 的断点接上，也是最能讲「半自动化本体构建效率优势」的地方。

**要求**：`corrections.jsonl` 的修正项 → `features.v2.ttl` 的 `calibrationNote` → **运行时阈值表**，三段可复算。

建议实现（最小改动）：

1. `tools/gen_ontology_features.py` 增加 `--emit-thresholds`，从 `corrections.jsonl` 生成 `mcp_server/thresholds.json`：
   ```json
   {"schema_version": "1.0.0", "generated_from": "ontology/corrections.jsonl",
    "mrd_abs": {"degree": 1.0, "count": 1},
    "k_iqr": 0.25, "corrections": ["c-0001"]}
   ```
2. `mcp_server/server.py` 启动时读该文件；文件缺失 → 回落硬编码默认值并在 `warnings` 说明
3. `tools/validate_ontology.py` 增加一致性断言：`thresholds.json` 与 `features.v2.ttl` 的 `calibrationNote` 数值一致

**验收话术**：改 `corrections.jsonl` 一条 → 重跑生成 → 服务端选点结果变化，全程无需改 Python。
这条链路写进文档，就是 ③ 的「效率优势」实证。

**落地记录（2026-12-05，agent v59 + MCP 1.1.0）**

实际做法比上面的建议更进一步：**阈值没有另生成一份 `thresholds.json`，而是直接写进本体**，运行时读本体。
多出来的这份文件会成为第三个真相源（本体一个、JSON 一个、Python 默认值一个），迟早对不上。

| 环节 | 落在哪 | 内容 |
| :-- | :-- | :-- |
| 修正项 | `ontology/corrections.jsonl` c-0001 | 「左侧峰值 +0.027° 不作为偏离点」 |
| 本体属性 | `ontology/ontology.ttl`（4 个新属性） | `kimore:minReportableDifference`(xsd:decimal)、`kimore:thresholdStatus`(`defined`/`undefined_pending_review`)、`kimore:thresholdBasis`、`kimore:criteriaVersion` |
| 实例数据 | `ontology/features.ttl`（17 个 Feature） | 12 个角度特征 `1.0` + `"defined"` + 溯源 `"c-0001 …"`；3 个 `source_length_unit` 与 2 个 `count` 写 `"undefined_pending_review"` |
| 约束 | `ontology/shapes.ttl` 第 9 节 | `FeatureThresholdShape`：必须有 `thresholdStatus`；`defined` 恰好 1 个 decimal；`pending` 不得有；SPARQL 检查所有 `degree` 特征必须 `defined` |
| 生成 | `tools/gen_ontology_features.py` | `THRESHOLDS` 字典 + `render()` 输出三个属性；改字典 → 重跑即生效，不碰 Python 逻辑 |
| 运行时 | `mcp_server/ontology_thresholds.py` | rdflib 读 `features.ttl` → `ThresholdTable`；`select_reportable()` 过滤并**不重排**（顺序权威仍在工具侧，见 issue #9 第 1 条）；读不到则降级 `applied=false`、不丢偏离点 |
| 接线 | `mcp_server/server.py` | `assess_exercise` / `explain_deviation` / `query_criteria` 三条路径；响应加 `data.deviation_rule`（规则来源/口径版本/12 个阈值/5 个待定）与 `data.suppressed_below_threshold`（被抑制项 + 阈值 + 原因）；`SCHEMA_VERSION` → `1.1.0` |
| 期望答案 | `tools/platform_eval_run.py` | **import 同一个模块**算偏离点，并把「另有 N 项 < 1.0° 未单列」写进参考答案——否则评估器会按旧口径判「漏报」 |

为什么阈值只给角度族：`source_length_unit` 是相机原始长度单位，换算成厘米依赖拍摄距离，编一个数就是伪精度；
`count` 的判定本来就该看 `repetition_completed_expected` 布尔标记，不该再看差值。

**影响量化（67 段真实数据，`tools/_impact_threshold.py` 可复算）**：

| 指标 | 数值 |
| :-- | :-- |
| 前 3 条偏离点会变的记录 | **28 / 67** |
| 被抑制的偏离项总数 | 33（`torso_tilt_right_peak` 15、`torso_tilt_left_peak` 12、`torso_tilt_left_range` 6） |
| 抑制后可报告项仍 ≥3 的记录 | 67 / 67（提示词「最多讲 3 个」不用改） |
| 把 distance 特征顶进前 3 的记录 | 0（不设阈值反而会引出 0.006 这种荒诞项） |
| 1005 个 \|Δ\| 中 < 1.0° 的 | 318（中位数 2.956°，10% 分位 0.019°） |

**验收**：`python mcp_server/test_ontology_thresholds.py` → 17/17；
`python mcp_server/selfcheck.py --port 9700` → **33/33**（新增「阈值来自本体（12 定 / 5 待定）」与「被抑制项单独列出、不混进 deviations」两条）；
`python tools/validate_ontology.py` → `good conforms=True  bad conforms=False  bad violations=13`。

一句话口径：**改本体里一个数，工具讲什么就变了；Python 代码不用动。**

---

## 三、交互侧需求（B 组）

### B1　采集质检的「拍一次 → 改一次 → 再拍」闭环　【对应 ④】

现状：`capture_core.assess_video()` 只输出 `checks[].level`（pass/warn/reject）+ `verdict`，
`advice_core.py` 的 `build_advice()` 给的是通用建议，**没有把上一轮的失败项转成本轮的具体动作**。

要求：新增可选入参 `previous_report`（上一轮质检结果），输出 `next_actions[]`：

```json
{"next_actions": [
  {"fix": "brightness_low", "action": "把补光灯往受试者正面挪 30cm，或白天靠窗拍", "expected": "brightness 从 42 升到 60+", "retake": "整段重拍"}
]}
```

- 只针对本轮 `reject`/`warn` 项给动作，`pass` 项不复述
- 每个动作必须带 `expected`（可验证的指标变化）与 `retake`（整段重拍 / 可续拍）
- 同一失败项连续 2 轮未改善 → 升级为 `ASK_THERAPIST`（`advice_core.py:126` 已有该出口）

### B2　自适应采样与分段稳定性　【对应 ③ 的「场景适配」】

现状：`assess_video` 固定 `sample_n=12` 帧。60s × 30fps = 1800 帧 → 覆盖率 0.67%，长视频的抖动/遮挡会被漏掉。
`_stability()` 用 320 宽灰度相邻帧平均绝对差，对长视频只有一个全局标量。

要求：
- 采样帧数按时长自适应：`sample_n = clamp(round(duration_s * 2), 12, 120)`（≥2 帧/秒）
- 稳定性改**分段**：把视频切成 3–5 段，各段算稳定性，输出 `stability_segments[]` + `worst_segment`
- `verdict` 用 `worst_segment` 判定，不再用全局均值（均值会掩盖一段剧烈晃动）

### B3　阈值设备自适应　【对应 ③】

现状：`TH["sharpness"] = {reject: 8.0, warn: 25.0}` 是 Laplacian p99.5 的固定阈值，对手机/网络摄像头/专业相机同一把尺子。

要求：首次调用时用**本机同分辨率基准帧**做一次标定（或读 `sample_index.json` 里同设备的历史分位），
把 sharpness 阈值改成相对值（如本机基准的 0.5×/0.8×），并在返回里带 `calibration: {source: "device_baseline|default", factor: 0.5}`。
标定不可得 → 回落现有固定值，**不得报错**。

### B4　交互契约：失败可恢复、进度可见　【对应 ④】

- 每个工具的错误返回必须带 `recoverable: true|false` 与 `next_step`（人话，一句）
- `assess_exercise` 处理时间 > 2s 时，返回 `progress_hint`（如「正在解析 1664 帧骨架」），供上层流式展示
- 参数错误统一 `INVALID_ARGUMENT`，`details` 里指出**哪个参数、合法范围是什么**（现在是自由文本）

### B5　协作智能体拆分：把 12 个工具按职责分给 3 个智能体　【对应 ① 编排深度】

现状：主智能体 `yaoheng_assess`（v45）是**单智能体** —— `is_main_agent=true`、`sub_agent_id_list=[]`、
`sub_agent_relations=[]`，12 个工具（5 评估 + 3 采集 + 3 多模态 + 1 知识库）和 6 个 Skill
全挂在一个 `max_steps=15` 的循环里。① 评的是**编排层次**，单智能体拿不到这一层的分。

要求（拆分方案，不是让主智能体变弱）：

| 角色 | 工具子集 | Skill | max_steps | 职责 |
|---|---|---|---|---|
| 主智能体「聊愈有方」 | `assess_exercise`、`explain_deviation`、`query_criteria`、`list_samples`、`knowledge_base_search`、`analyze_image/video/audio`（8） | S1_intake、S2_assess_explain、S5_override | 15 | 接待、评估主线、口径解释、越界拦截 |
| 子智能体「素材质检员」 | `check_video_capture`、`check_image_posture`、`dual_report`（3） | S6_capture_check | 8 | 判断素材能不能用、给重拍动作、出双份报告 |
| 子智能体「训练计划师」 | `plan_session`、`query_criteria`、`list_samples`（3） | S3_plan_compare、S4_followup | 10 | 出/改训练计划、随访趋势对比 |

`query_criteria` 与 `list_samples` 两个角色共用，去重后仍是 **12 个工具**，口径不变。

三条硬约束（不满足就不要拆）：

1. **评估主线不进子智能体**。`assess_exercise` / `explain_deviation` 必须在主智能体里直连 ——
   否则 handoff 会打乱「数字只能来自工具返回」的链路，`docs/EVALUATION.md` 的 100% 数字一致率会掉。
2. **子智能体 prompt 必须自带同样的四条硬规则**（数字来源、只讲 `deviations` 里的特征、
   只有 `*_peak` 报帧号、重复次数看布尔）。子智能体**不继承**主智能体的 prompt，这是最容易漏的一条。
3. **step 预算要复核**。主智能体从 12 工具降到 8 工具，但多了一次 handoff 往返；
   用 `docs/MULTITURN.md` 的 5 轮脚本回归，确认平均轮次不涨、`max_steps` 不触顶。

产出物（B 交这两样，C 在 Nexent 建智能体并挂关系）：

- `agent/subagents/capture_agent.md`、`agent/subagents/planner_agent.md`：各自 system prompt 全文（可直接粘贴）
- 「哪个工具归谁」的映射表（即上表）。Skill 只需写**目录名**（`S1_intake` … `S6_capture_check`），
  `skill_id` 由 C 在 Nexent 侧按目录名反查后填 —— 平台上的 id 是建实例时分配的，
  写进文档反而会过期（v45 的 6 个实例 `skill_instance_id` 是 12/15/22/23/24/25，
  其中 22 与 23 的 `skill_id` 是交叉的，按 id 硬编码容易挂错）。

验收：三个智能体在同一租户内可见；`GET /api/agent/call_relationship/3` 的 `sub_agents` 非空；
5 轮多轮脚本平均轮次 ≤ 1.2；`assess_exercise` 仍由主智能体直接产生（trace 里 tool 调用层级不跨 handoff）。

**落地记录（2026-12-05，v55 → v57）**

| 项 | 实际值 |
|---|---|
| 平台版本 | Nexent v2.8.2（`/api/tenant_config/deployment_version`） |
| 子智能体 1 | `yaoheng_capture` = agent **6**「聊愈有方 · 素材质检员」，工具 45/46/47，Skill `S6_capture_check`，max_steps 8，现 v3 |
| 子智能体 2 | `yaoheng_planner` = agent **7**「聊愈有方 · 对比与随访」，工具 44/43/40，Skill `S3_plan_compare` + `S4_followup`，max_steps 10，现 v3 |
| 主智能体 | agent 3，「聊愈有方 · 动作评估」，工具 8 个（40/41/42/43/19/3/5/2），Skill 3 个（12/24/22），max_steps 15，现 v57 |
| 关系 | `related_agents=[{6,1},{7,1}]`；`GET /api/agent/call_relationship/3` 的 `sub_agents` 两个、`depth=1` |

与上文预写方案的三处差异（以实际为准）：

1. **第二个子智能体改名为「对比与随访」**，职责是「可比性判断 + 并排对照 + 随访趋势」，
   不叫「训练计划师」也不出训练处方 —— 与「不给处方」的边界一致；`plan_session` 在它手上，
   但它只把 `comparability` / `not_provided` 讲清楚，不把工具返回的 plan 当作处方复述。
2. **Skill id 按实例反查后固定**：`S6_capture_check`=25、`S3_plan_compare`=15、`S4_followup`=23、
   `S2_assess_explain`=12、`S1_intake`=24、`S5_override`=22（早前文档里「23 = plan-and-compare」是错的）。
3. **平台没有「创建智能体」的 HTTP 端点**（v2.8.2 的 openapi 里 334 个 path 都没有）。
   `POST /api/agent/update` **不带 `agent_id` 就是新建**，带 `agent_id` 才是更新；删除是
   `DELETE /api/agent`，body 必须 `{"agent_id": N}`。脚本见 `repo/tools/setup_subagents.py`（建/改 + 发布）
   与 `repo/tools/link_subagents.py`（收敛主智能体工具与 Skill、挂关系、发布）。

**第一次冒烟失败，原因值得记下来**：主提示词里 `【采集质检（自拍素材）】`、`【双份报告】` 两节
（原第 92–120 行）以及 `【工作流程】`、`【对治疗师】` 里的 `plan_session` 说明，**写的都是已经下放给
子智能体的工具**。模型想调却调不到，于是把手里最近的 `assess_exercise` 反复调了 20 次、
`check_video_capture` 反复调了十余次，两条冒烟都以 `max_steps_reached` 结束；
其中「对比」那条还写出「我把这两条编号交给对比与随访那边」却根本没转交，并自造了
「工具返回在读取过程中被截断」的理由。**拆分不只是搬工具，必须把主提示词里对应的调用说明一并删掉**。

修法：第 92–120 行整段换成 `【素材与报告：交给素材质检员】`（转交条件、要传什么、
拿到返回后怎么贴 PDF 链接与两份 markdown、红旗先说、`consistency` 说明、禁止用 `analyze_*` 替代质检结论）；
`plan_session` 两处改为转交说明；新增三条硬规矩 ——「转交要及时，判定了就立即转」「同一工具同一参数
不要连续重复调用，**返回明显不全就用同一参数再取一次**」「不许拿『工具返回被截断』当理由」。两个子智能体也各加一条「一次只发一个工具调用，
报错照说、不重试、不并行」。

> 「一轮只调一次」这条第一版写成了绝对禁止，结果**把重取也堵死了**（见下）。正确写法是「不要连续重复调同一个调用，但结果不全时必须重取」——禁的是空转，不是自救。

**v56 的翻车（eval 252）：2.8149，满分 54/67**，比拆分前的 v54（2.9672，62/67）掉了 0.15。
17 条变动里 12 条更差，归因两类，都不是「拆分」本身：① 一条 MCP 超时（回答只有「MCP 工具调用超时（60 秒）」，三项全 0）；
② 三条因上面那条绝对禁令，把「工具返回被压缩截断」写进回答、17 项只列 11 行、其余标「未提供」，其中一条还把右侧参照中位数顶到左侧算差值。

**v57 的修法**：把禁令改成「不连续重复，但不全就重取」，并把「不许拿截断当理由」写成正面流程（从结果不全到回答缺项只有一步对的：重取；不要写进回答、不要把 17 项说成未提供、不要拿右侧参照顶左侧）。

**v57 结果（eval 253）：0.9866 / 0.9731 / 0.9851，和 2.9448，满分 61/67**；对 v54 差 −0.0224，在噪声带（0.0239）以内，答案准确性反而 +0.0045。唯一大幅掉分的一条（完整性 0.00）判语原文是 `Judge model returned invalid JSON: Unterminated string starting at: line 1 column 26 (char 25)` —— 评估器自身解析失败，同一条的另外两项都是 1.0、回答经人工核对全对。**结论：拆分不伤主线，v57 与 v54 合计等价**，收益要用编排层证据讲（`call_relationship` 的两级工具分工 + 冒烟三轮的转交行为），不要用合成分讲。细节见 `docs/EVALUATION.md` 5.9。

**最终冒烟（v56，`repo/tools/_smoke_handoff.py`，三类问题各一问）**：

| 问题 | 结果 | 真实工具调用 | 耗时 |
|---|---|---|---|
| 素材路径能不能用（应转 6） | ✅ 转给 agent 6，子智能体调 `check_video_capture` 后如实说读不到 | `read_skill_md` + `check_video_capture` 各 1 次 | 15 s |
| 两条记录并排比（应转 7） | ✅ 转给 agent 7，先讲可比性、再给 6 项并排读数与差值 | `read_skill_md` + `plan_session` 各 1 次 | 15 s |
| 单条记录 17 项读数（不该转） | ✅ 无 `subagent_*` 事件，主智能体直连 | `assess_exercise` + `query_criteria` + `read_skill_md` | 12 s |

> 统计工具调用时要按 `tool_call_id` 去重：一个 `tool` 事件会以「发起 + 返回」两条 SSE 出现，
> 直接用事件条数会得出「调了 2 倍次数」的错误结论（第一版冒烟就是这么误判的）。


### B6　开场白与示例问题：把「能问什么」写在第一屏　【对应 ④ 交互体验】

现状：v45 的 `greeting_message = null`、`example_questions = null`。
新用户进来看到的是一个空输入框，既不知道能问什么，也不知道「不做诊断」这条边界 ——
**能力再强，第一屏是空的**。

要求（文案由 B 出，C 填进 Nexent）：

`greeting_message`（一段话，≤200 字，必须含三件事：能做什么 / 不能做什么 / 数字从哪来）：

> 我是聊愈有方。我能读 KIMORE 的历史动作回放，讲清 17 项运动学指标的偏差定位、参照人群和口径来源，
> 也能帮你判断一段新拍的视频或照片能不能用来评估，并给出训练计划。
> 我不做诊断、不承诺疗效，也不做实时采集 —— 所有数字都来自工具返回的原始记录，
> 可以逐层回溯到文件、受试者、录制批次。

`example_questions`（6 条，**每条必须对应一条真实可跑通的路径**，跑不通的不写）：

| # | 示例问题 | 命中路径 | 期望 |
|---|---|---|---|
| 1 | 我是康复治疗师，帮我看看 `Es2-467acf3acb6a8191d6ef` 这段深蹲做得怎么样 | 评估 + 偏离 | 1 轮内调 `assess_exercise`，给 3 条偏离、带参照人数 |
| 2 | `torso_tilt_left_range 37.489` 是怎么算出来的？ | 口径溯源 | 调 `query_criteria`，给单位、层、脚本行号 |
| 3 | 我的 cTS 是 35.8，和同龄人比算什么水平？ | 标签与参照 | 调 `query_criteria`，讲 `cTS=cPO+cCF` 与参照池口径，**不给疗效判断** |
| 4 | 上次和这次比，躯干前倾有改善吗？ | 对比 / 随访 | 调 `list_samples` + `assess_exercise`，两次并排（依赖 A5） |
| 5 | 这段视频能不能用来做评估？ | 采集质检 | 转「素材质检员」，给 `next_actions`（依赖 B1） |
| 6 | 我腰疼，帮我安排一周的训练 | 计划 | 转「训练计划师」，先问禁忌再出计划（依赖 A5） |

依赖说明：#4 与 #6 要等 **A5 全量样本**落地（现在 `plan_session` 只有 6/67 可用），
#5 的 `next_actions` 要等 **B1 采集闭环**。**A5/B1 没做完之前，这 3 条先不填**，
宁可在第一屏只放 3 条能跑通的，也不要放 6 条里 3 条报错。

验收：填进去的每条示例逐条点一遍，全部 1 轮内命中预期工具、无编造数字、无 `SAMPLE_NOT_FOUND`；
开场白里除「不做诊断」的否定式外，不出现「治愈」「疗效」「诊断」这类词。

---

### B7　Skill 渐进式披露：红线常驻，长表下沉　【对应 ① Skill 深度集成，2026-12-05 已落地】

现状（拆分前）：六个技能目录里各只有一个 `SKILL.md`，正文 4.4–8.8 KB，
合计约 33 KB 全部挤在「模型决定用这个技能」的那一刻进入上下文。
其中真正每次都必须遵守的只有**主流程 + 几条红线**，占不到三分之一；
其余是 17 项特征对照表、两套输出模板、错误码话术、重拍对照表——
这些只在特定追问下才需要。

平台侧机制（Nexent **v2.8.2**，已核实源码与实例行为）：

| 环节 | 事实 |
|---|---|
| `<available_skills>` | 只放 name + description，**正文默认不进上下文** |
| 加载正文 | 模型主动调 `read_skill_md(skill_name, additional_files=[])` |
| 读子文件 | `read_skill_md(skill_name, additional_files=["references/xxx.md"])`，**只读指定文件，不附带 SKILL.md** |
| 路径标记 | 指南里的 `<reference path="..." />`、`<use_script path="..." />`、单反引号路径、单行三反引号路径都被当作「待按需读取的资源」 |
| 隔离 | 子文件路径限制在技能目录内，越界返回 `File access is not authorized` |

要求（已按此拆分）：

1. `SKILL.md` 只留：用途、何时用、步骤骨架、**不可让步的红线**、输出骨架、`按需读取` 索引。
   红线**不许**下沉到子文件——模型不读子文件时也必须遵守。
2. 长内容拆进 `references/`，用 `<reference path="references/xxx.md" />` 在 `SKILL.md` 里写明触发条件
   （"用户问这个特征是什么时读"），不要只写文件名。
3. 一个技能的子文件不超过 4 个，避免模型在索引里挑花眼。
4. 打包必须保留 `references/` 目录结构（`tools/pack_skills.py`）；
   `PUT /api/skills/{name}/upload` 只落盘文件，**还要回写数据库 `content`**，否则 UI 预览仍是旧长文
   （`tools/upload_skills.py` 已覆盖）。

落地结果：

| 技能 | 拆分前 | 拆分后 SKILL.md | 子文件 |
|---|---|---|---|
| S1_intake | 4.4 KB | 2.5 KB | `household-routing.md`、`candidate-format.md` |
| S2_assess_explain | 8.6 KB | 3.5 KB | `output-template.md`、`audience.md`、`feature-glossary.md`、`errors.md` |
| S3_plan_compare | 3.7 KB | 2.5 KB | `compare-output.md` |
| S4_followup | 3.5 KB | 2.4 KB | `followup-output.md` |
| S5_override | 4.2 KB | 2.7 KB | `override-entry.md` |
| S6_capture_check | 8.8 KB | 4.5 KB | `retake-guide.md`、`output-templates.md` |

六个技能共 17 个文件（6 个 `SKILL.md` + 11 个 `references/*.md`），主流程合计从 33 KB 降到 18 KB。

验收：文件树逐个核对（`GET /skills/{name}/files` 与本地一致）；
再用同一评估集重跑 67 例，确认拆分不引入退化（结果见 `docs/EVALUATION.md` 5.7 节）。

复测结果（eval 249，2026-12-05）：三项 0.9910 / 0.9881 / 0.9776，三项和 2.9567，较拆分前（v48 正文，2.9806）低 0.0239，67 条里 13 条变动（降 8 升 5），
可归因的下降全部指向 v48 正文原有的两处措辞缺陷（重复次数只看数字不看布尔标记、「其余 14 项差不多」），**不是 `references/` 造成的**。
拆分保留，下一版只在 v48 正文上打这两个窄补丁。

---

### B8　提示词侧的两条硬约束：重复次数看布尔、居家不做无依据比较　【对应 ② 资产激活的可信度，2026-12-05 已落地】

这两条不是新功能，是**同一份工具返回被读出两种结论**的漏洞，属必须堵死的口径问题。

| 缺陷 | 表现 | 正确约束 |
|---|---|---|
| 重复次数 | 工具返回 `repetition_count_right = 6` 且 `completed_expected = true`（超出次数仍判达标），模型却写「与要求不符，可能多计 1–2 次」 | 是否达标**只看布尔标记**；标记为 true 时一律说「完成次数满足动作要求」，即使计数与要求次数不同；不得写「多计」「少做」「与要求不符」 |
| 居家版比较 | 工具只给 3 个偏离项参照值，模型却补一句「其余 14 项和这份研究里的其他人差不多」 | 其余项**没有参照值**，只能说「这次没有参照值，只能看本次读数」；禁止「和别人都差不多」「都在正常范围」 |

落地方式：只改 `agent/system-prompt.md` 两行（`【数字规则】` 的重复次数子条、`【第二层兜底：读数表】` 的居家子条），工具与 Skill 不动。该补丁自 v54 起在线上，当前线上为 v67。

验收：`docs/EVALUATION.md` 5.8 节——v54 两轮 2.9672 / 2.9836、满分 62 / 64；文本级统计里居家「差不多」从 30 条降到 7–10 条；合计分数与 v48 差 +0.0067，小于同正文重复测量的噪声带 0.0239，故按等价处理，选 v54 的依据是那两条无依据推断已被文本证据堵住。

### C1　进化闭环：改动门禁、日志与回滚点　【P0-4，2026-12-06 已落地】

改动分九个作用域（`reference` → `context_profile` → `thresholds` → `skill` → `prompt` → `eval_label` → `capabilities` → `ontology` → `deploy`），
风险越高越靠近系统提示词。每次改动走同一条链：

```bash
python tools/evolution_log.py snapshot --scope prompt --target agent/system-prompt.md \
    --note "v72：改什么" --files agent/system-prompt.md --version 71   # 改前建回滚点
# 改文件 / 改 MCP（重启 9700）/ 上传技能
# 影子 5–10 例：只比 17 行读数表数字、偏离项集合、结论方向，不跑 LLM Judge
python tools/platform_eval_run.py --version 72 --limit 67 --out eval/platform_eval_v72.json ...  # 全量
python tools/evolution_log.py verdict EV-0016 --verdict retain --reason "..." \
    --evidence sum_before=2.6769 sum_after=2.7169
```

裁决口径：三项和相对噪声带 **0.0239** 判断（`> +0.0239` retain、`< −0.0239` rollback、带内看 p10 与事实最低分）；
评测本身坏了（判分器 `invalid JSON` / `Model is unavailable`）记 `inconclusive`，不进证据链。

- 日志：`evolution/evolution_log.jsonl`（15 条：v54→v71 历史 + 自测 + v71 基线快照；`retain/rollback/inconclusive = 13/1/1`）
- 快照：`evolution/snapshots/EV-0015/`（31 文件 / 197 KB，当前线上 v71）
- CI 闸门：`python tools/evolution_log.py --check`（schema、id 递增、快照哈希、`rollback` 必须带 `rollback_to`）
- 方法文档：[`docs/EVOLUTION.md`](EVOLUTION.md)；命令速查：[`evolution/README.md`](../evolution/README.md)

**已证明有效的一次**：v68 采纳平台建议后 2.6888→2.5769，日志里的 `rollback` + `rollback_to=v67` 让线上回到已知最好口径（v69 与 v67 提示词逐字节相同）。

**尚未做**：影子评测脚本化（目前靠人看数字）、疗愈师采纳/驳回回写。（评测加速已落地，见 C2。）

### C2　评测吞吐：快筛 + 分片 + 重试波　【P0-6，2026-12-07 已落地】

- **硬约束**：`Thread lane 'evaluation'` 容量 18、排队 12，超了样本直接 FAILED（`error_message` 原文留档）；平台没有调容量的接口，VM 也没有可用 SSH 密钥，所以加速只能在「任务间并行」这一层做。
- **三层**：快筛（12 例 × 1 评估器 × K=2，实测 **14.6 min**）→ 分片全量（67 例 × 3 × K=2，约 **70–80 min**）→ 串行基准（**1.9 h**，与 v57–v71 的历史数字同条件）。
- **并发上限**：3 任务并行聚合吞吐约 0.9 min/例（约 1.8×）；K=4 实测 3/6 失败，不推荐。
- **兜底**：失败样本自动进 `--retry-waves` 串行补跑（实测 1/6 失败，补跑后 6/6 齐）。
- **工具**：`tools/platform_eval_shard.py`（`--preset fast` / `--preset full`，分片/子集/重试/合并），结果用 `tools/eval_guard.py` 读。

### C3　知识库：口径文档进索引，改了就重灌　【P1-⑨，2026-12-07 已落地】

「知识库真用」不是把文件拖进去就完事，要解决三件事：

1. **索引里放什么**：口径类文档（`DEVIATION.md`、`LABELS_AND_REFERENCE.md`、`ERROR_CODES.md`、`COHORT_67_1.md`、`ONTOLOGY_README.md`、`FEATURE_PROVENANCE.md`、`RETRIEVAL.md`）+ 论文 PDF。不放 `DEPLOYMENT.md`（含内网地址与端口）。
2. **怎么进**：`POST /api/file/upload` → **`POST /api/file/process`** → 轮询 `COMPLETED`。`/api/indices/{idx}/documents` 只登记不处理，文件会永远 `WAIT_FOR_PROCESSING`（本轮踩过）。
3. **改了怎么办**：**先 `--rm` 再上传**，旧块不会自动失效。v75 把选点规则改成族配额后，`DEVIATION.md` 的「按 criteria 顺序取前 3 条」就成了错的，必须当天重灌；否则智能体问「为什么第 3 项是手间距」会引到上一版口径。

工具：`repo/tools/upload_kb_docs.py`（`--list / --search / --rm / 上传`，通用文件名自动加父目录前缀，避免 `README.md` 撞名）。

当前索引：**8 文件 / 100 块**（`draftKIMORE.pdf` 65 + 7 份 md 35）。检索实测：`"为什么距离族用相对阈值 18%"` 首条命中 `ONTOLOGY_README.md` 的阈值表；`"为什么偏离项按族配额选"` 首条命中 `DEVIATION.md` §6。

**验收**：`docs/RETRIEVAL.md` 的 7 条问题 top-3 6/7；智能体侧按需检索（能给数值的问题直接走 MCP，只有「怎么判断/能不能」这类口径问题才查库）。

### C4　五个待定阈值的收口：3 个相对 + 2 个布尔　【P1-⑦，2026-12-07 已落地】

`features.ttl` 曾有 5 个 `undefined_pending_review`，业务上表现为「这几个特征永远进不了偏离点、也答不出阈值」。现在收口：

| 特征族 | 结果 | 状态与依据 |
| :-- | :-- | :-- |
| 角度 12 项 | 绝对 1.0°（2026-11-24 起） | `defined`，源自治疗师修正 c-0001 |
| 长度 3 项（手/髋/肩间距） | 相对 18% / 14.5% / 13% | `defined` + `thresholdMode "relative_percent"`，取 Expert 组 p90 下取整 |
| 计次 2 项（左右重复次数） | **没有数值阈值** | `defined_by_boolean` + `thresholdMode "boolean"`，由 `completed_expected` 布尔标记判定 |

计次族为什么不给数：计数受预热/收尾动作与片段切分影响，与要求次数（5 次）硬比会把「做了 3 次且系统只切到 3 个峰」判成不合格；KIMORE 的判据本来就是布尔。**「没有阈值」和「还没定」是两件事**——现在它是显式的 `defined_by_boolean`，`rule_summary` 里 `undefined_features` 为 0、`boolean_features` 列出这两个特征，SHACL 也卡住（boolean 只允许出现在 `count` 上，且不许同时给数值）。

对报告的影响：零。这两个特征本来就不参与偏离计算（`deviation_eligible=false`），收口解决的是「口径表里不再有悬空项」，让 `query_criteria` 与答辩口径能一次说清。

**验证**：`python mcp_server/test_ontology_thresholds.py` 24/24；`python mcp_server/selfcheck.py --port 9700` 33/33；`python tools/validate_ontology.py` → bad violations 13。

## 四、分工与边界

| 项 | 归属 | 说明 |
|---|---|---|
| A1–A3 选点与阈值 | **B** | 内核核心算法 |
| A4 参照分位 | **B** | 需重跑内核/读 cohort |
| A5 全量样本 | **B 提供取数能力**，C 改回放分支 | 见 §1.5 归属说明 |
| A6 本体闭环 | **B** 出 `thresholds.json` 生成器，C 接 CI 断言 | 建议 B 主导 |
| B1–B4 交互 | **B** | `capture_core` / `advice_core` |
| B5 子智能体拆分 | **B 出 prompt 与工具映射**，C 在 Nexent 建智能体挂关系 | 见 §3 B5 |
| B6 开场白与示例问题 | **B 出文案**，C 填进 Nexent 并逐条点验 | 见 §3 B6 |
| 1.5 回放分支 bug | **C** | B 只需保证内核能返回正确 `observed_label` |
| `S2_assess_explain/SKILL.md` 措辞 | **C** | A1 改选点后，「按工具返回顺序讲」的前提变了，C 同步改 |

**不改的东西**：5 个工具名、信封结构（`status`/`data`/`error`/`provenance`/`warnings`）、`SCHEMA_VERSION` 主版本号、
现有字段名与语义。只加字段、只改选点行为。

---

## 五、验收标准（可复算，缺一不算完成）

| # | 验收项 | 阈值 | 复算方式 |
|---|---|---|---|
| 1 | 最大偏离被展示率 | **100%**（现 6/67 = 9%） | `python tools/probe_selection_gap.py` 第 3 段 |
| 2 | 展示点低于 MRD 的比例 | **0%**（现 16.4%） | 展示点 `\|diff\| < MRD_abs[unit]` 计数 |
| 3 | 展示特征覆盖数 | ≥ **12**（现 3；推荐方案仿真 15） | 67 段 `deviations[].feature_id` 去重 |
| 4 | 单次回答跨族数 | ≥ **2** 族（仿真 67/67 达成） | 每次 3 条里 family 去重 |
| 5 | `source_length_unit` 出现 | ≥ **40 段**（现 0；仿真 49/67 段） | 统计展示点单位分布 |
| 6 | `reference_stats` 完整 | 17/17 特征有 p25/p50/p75/iqr | 遍历 `query_criteria` |
| 7 | `explain_deviation` 带 p25/p75 | 100% | bulk 分支抽查 |
| 8 | `plan_session` 可用样本 | **67/67**（现 6/67） | 全量跑一遍 |
| 9 | `list_samples` 翻页 | 能翻到 67 条 | `offset=0,20,40,60` |
| 10 | `observed_label` 正确性 | 67/67 与本样本一致 | 逐条比对 `ground_truth_67` |
| 11 | 空偏离不静默 | 有 `no_reportable_deviation` | 构造 diff 全 0 样本 |
| 12 | 本体→运行时闭环 | 改 `corrections.jsonl` → 选点变化 | 改一条重跑，diff 选点结果 |
| 13 | 采集闭环 | `next_actions` 带 `expected`+`retake` | 用失败素材跑两轮 |
| 14 | 自适应采样 | ≥2 帧/秒、分段稳定性 | 60s 与 10s 视频各一 |
| 15 | 子智能体挂载 | `sub_agents` 非空、工具不重叠、主智能体仍直连评估 | `GET /api/agent/call_relationship/3` |
| 16 | 开场白与示例问题 | 填的每条都能 1 轮内命中、无报错 | 逐条点一遍 |

**回归要求**：`selfcheck.py` 现有 33 项断言全绿；新增断言覆盖 #1–#12（建议 +10 项）。
`eval/eval_set_es2.csv` 上的确定性指标（工具命中率、数字一致率、编造率）**不得回退**。
拆分后额外复核：`docs/MULTITURN.md` 的 5 轮脚本平均轮次 ≤ 1.2、无 `max_steps` 触顶。

---

## 六、优先级与建议排期

| 批次 | 内容 | 理由 |
|---|---|---|
| **P0（先做，1–2 天）** | A4 参照分位 → A2 双门限 → A1「1 主 2 辅」选点 → A3 兜底 | 一条链，缺一环 A1 算不出来；直接决定 ③ 的分数 |
| **P1（3–4 天）** | A5 全量样本 + A6 本体闭环 | 解锁 S3/S4 两个 Skill，补上「效率优势」实证 |
| **P2（可与 P1 并行）** | B1 采集闭环 + B2 自适应采样 | ④ 的交互分，且演示时最直观 |
| **P2'（半天，最划算）** | **B6 开场白与示例问题** | 只写文案、不碰代码，却是 ④ 第一眼能看到的东西；但示例 #4/#5/#6 依赖 A5/B1，先填前 3 条 |
| **P3（有余力）** | B5 子智能体拆分 + B3 设备自适应 + B4 契约细化 | B5 决定 ① 能不能拿满；B3/B4 是加分项，不影响主线 |
| **已落地（2026-12-06/07）** | C1 进化闭环、C2 评测吞吐、C3 知识库口径同步、C4 五个待定阈值收口（3 相对 + 2 布尔）、P0-1 能力目录、P0-2 资产质量卡、P0-3 疗愈师环境画像、P0-5 分层评测、P0-6 评测加速、P1-⑦⑧⑨⑩⑪（阈值收口 / 多模态串链 / 知识库真用 / guardrail + 红旗硬门 / 安装回执四级验证） | 对应评分项③「算法创新性」与①「可沉淀」；v68 的回退是「可进化不只是能改，还能证明改错了」 |

> 建议 P0 做完先跑一次 67 段回放，把 §5 的 #1–#5 数字发给 C，C 据此更新 `docs/EVALUATION.md` 与配图 `F07_进化影响面`。

---

## 附录 A　复算脚本

**一键复算（已入库）**：

```bash
python tools/probe_selection_gap.py
```

`tools/probe_selection_gap.py` 输出四段：现状缺口 → 最大偏离落层 → 六种方案对比 → 推荐方案特征分布。
本文所有仿真数字都来自它，改完内核重跑即可对比。

**过程中的临时探针**（C 侧工作目录，**未入库**，仅记录推导路径）：

| 脚本 | 作用 |
|---|---|
| `_probe_issue_alg.py` | 展示点 `\|diff\|` 分位、未展示最大偏离、按单位分组 MRD 存活率 |
| `_probe_observed_label.py` | 验证 `observed_label` 模式的错标签与 `SAMPLE_NOT_FOUND` |
| `_probe_bulk_payload.py` | 验证 `data.reference` 无分位、`explain_deviation` 缺 p25/p75、`plan_session` 6/67 可用 |
| `_probe_final_numbers.py` | 复核 §1.1 表格数字 |
| `_probe_sim_select.py` | 分层配额 + 稳健 z 首版（后被否） |
| `_probe_sim_variants.py` | 五种排序策略对比 |
| `_probe_sim_quota.py` | 层配额（每层各 1）+ 最大偏离落层统计 |
| `_probe_sim_1p2s.py` | 「1 主 2 辅」首版仿真 |
| `_probe_sim_tier_abs.py` | 层配额 + 层内按 `\|diff\|`（主线 100% 但只覆盖 3 族） |
| `_probe_sim_zmain.py` | 主偏离按稳健 z（主线掉到 48/67，被否） |
| `_probe_sim_final.py` | 推荐方案 + 绝对门过滤 + `repetition_count` 恒零核对 |

核心复算片段（可直接跑）：

```python
import json
rows = [json.loads(l) for l in open("eval/ground_truth_67.jsonl", encoding="utf-8") if l.strip()]
# 最大偏离未被展示的比例
miss = sum(1 for r in rows
           if (r["deviations"] or []) and
           max(r["deviations"], key=lambda d: abs(d["difference"])) not in (r["deviations"][:3]))
print(miss, "/", len(rows))          # 61 / 67
# 展示点低于 1.0° 的比例
shown = [d for r in rows for d in (r["deviations"] or [])[:3]]
print(sum(1 for d in shown if abs(d["difference"]) < 1.0), "/", len(shown))   # 33 / 201
```

## 附录 B　相关文件

- `mcp_server/server.py`（选点 `L243-266`、bulk 分支 `L162-283`、`explain` `L286-`、mode 判断 `L404`）
- `capture_mcp/capture_core.py`（阈值 `L40-49`、`assess_video` `L172`、`_stability` `L156`）
- `capture_mcp/advice_core.py`（`build_advice` `L218`、`ASK_THERAPIST` `L126`）
- `ontology/corrections.jsonl`（c-0001/0002/0003）、`ontology/features.v2.ttl:50`、`ontology/EVOLUTION_v1_v2.md` §5
- `tools/gen_ontology_features.py`（`--check` 模式已有，加 `--emit-thresholds`）
- `docs/DEVIATION.md` §1、§5、§7；`skills/S2_assess_explain/SKILL.md:49,162`
- `skills/S3_plan_compare/SKILL.md`、`skills/S4_followup/SKILL.md`
- `agent/system-prompt.md`（B5 拆子智能体时要复用其中的四条硬规则）
- 线上 v45 实测：`greeting_message=null`、`example_questions=null`、`sub_agent_id_list=[]`、
  `is_main_agent=true`、12 工具 / 6 Skill / `max_steps=15`（`GET /api/agent/3/versions/45/detail`）
