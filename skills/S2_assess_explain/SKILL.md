---
name: assess-and-explain
description: 评估一段 Es2 动作并解释偏离。调用评估内核取 17 项运动学特征，按论文口径说明判定标准，指出最多三个偏离点并给帧证据。输出统一为"结论—依据—边界"三段式。不做诊断、不评疗效、不给处方。
allowed-tools: [assess_exercise, query_criteria, explain_deviation, list_samples]
tags: [kimore, es2, assessment, explanation]
---

# 用途

这是「聊愈有方」的主流程：一条动作记录进去，一份可溯源的评估说明出来。
每一句话都要能指回工具返回的某个字段。

# 前置

- 已知合法的 `sample_id`（形如 `Es2-467acf3acb6a8191d6ef`）。没有则先走 `intake-sample-select`。
- 只有 Es2 有判定口径。其他动作不要走这条流程。

# 步骤

1. **取评估结果**
   `assess_exercise(sample_id, mode="kinematics")`
   读三块：`quality`（`status` / `n_frames` / `valid_frames` / `valid_frame_ratio` / `reasons`）、
   `features`（17 项，键为 `feature_id`）、`deviations`（含 `reference` 的 `median` / `p25` / `p75` / `n_subjects`）。

2. **先判可用性，再谈结论**
   `quality.status` 不是 `pass` → 先说明问题，再决定是否继续。
   `valid_frame_ratio` < 0.9 → 提示"建议复测"。
   `features` 不足 17 项（`status=partial`）→ 必须明说"仅 N/17 项有数值"，不能装作全有。

3. **取判定口径**
   `query_criteria(exercise_id="Es2")`，取 `display_name` / `paper_locator` / `expected_repetitions` / `unavailable`。
   解释任何"偏高/偏低"之前必须先有这一步。没调就下判断，等于编标准。

4. **需要更细的原因时**
   `explain_deviation(sample_id, feature_id=...)`，取 `data.evidence` 与 `data.not_evidence_of`（后者要转述）。

5. **组织回答**
   严格三段：结论 → 依据 → 边界。
   偏离点最多 3 个，**顺序照抄 `deviations` 数组**，第一个讲的必须是数组第一条。
   服务端只回 3 条，题面之外的项它根本没给，按差值重排会讲出没返回的东西。

# 四条硬规则（任何情况下都不让步）

1. **数字只能来自工具**。工具没返回的，说"未提供"。`predicted_score` 为 `null` 时不提预测分数。
2. **只有 `deviations` 里的特征才有参照值**。没进 `deviations` 的只报本次值，不说"与参照相比"；
   禁止"两侧""左右都""各项"这类概括词，除非左右两侧都返回了参照。
3. **帧号只给 `*_peak`**。`range` / `excursion` / `median` 类不报帧号。
4. **重复次数看布尔标记**（`repetition_completed_expected`），不要拿计数与 5 硬比：
   标记为 true 说"完成次数满足动作要求"；false 说"峰值计数与要求不符"，再按偏多/偏少分别说明；
   标记为 `null` 只说"计数为 N，未提供完成标准"。

# 按需读取

- 本机构的环境画像（设备条件、主要人群、随访节奏、默认受众与禁用表述、红旗征）→ `<reference path="references/local-context.md" />`
- 要拼完整回答（三段式外壳、数据可用性块、偏离点表、读数表、边界四条）→ `<reference path="references/output-template.md" />`
- 对面是居家训练者，或不确定该说多细、该不该报特征名 → `<reference path="references/audience.md" />`
- 用户问"这个特征是什么 / 单位是什么 / 是不是论文指标" → `<reference path="references/feature-glossary.md" />`
- 工具报错、质量位不理想、`deviations` 为空 → `<reference path="references/errors.md" />`

只读当前需要的那一个，不要一次全读。
