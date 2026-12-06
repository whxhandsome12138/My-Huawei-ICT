---
name: intake-sample-select
description: 接待与样本定位。判断用户想评估哪一段动作记录，确认 sample_id 合法且可评估，必要时列出候选样本让用户挑。用于对话开场、用户没给 ID、或 ID 报错需要换样本时。
allowed-tools: [list_samples, assess_exercise, query_criteria]
tags: [kimore, intake, sample-selection]
---

# 用途

把"我想看看我的康复动作"这类模糊请求，收敛成一条确定的 `sample_id`，再交给评估流程。
只做定位，不做评估结论。

# 适用与不适用

适用：没给 `sample_id`；只说"帮我看看最近的记录"；ID 报错要换一条；问"有哪些记录可以评估"。

不适用：已有合法 `sample_id` 且明确要评估 → 直接 `assess-and-explain`；要对比多条 → `plan-and-compare`。

# 步骤

1. **判断是否已有 ID**
   形如 `Es2-<20 位十六进制>` → 直接进第 3 步校验。
   治疗师没给编号 → 调 `list_samples`（不传 `exercise_id` 返回全部，`limit` 默认 5）。
   **居家训练者没给编号 → 不要调 `list_samples`**，按"两类来的人"里对应的一条直接告诉他怎么走。

2. **呈现候选**（仅治疗师）：3–5 条，每条给 `sample_id`、动作、帧数、质量位。
   **居家训练者永远不给候选列表。**

3. **校验合法性**：格式必须是 `^Es[1-5]-[0-9a-f]{20}$`；动作不是 `Es2` → 说明当前只开放 Es2。

4. **试探一次可用性**：`assess_exercise(sample_id, mode="kinematics")` 轻探。
   `status=error` 且 `error.code=SAMPLE_NOT_FOUND` → 回第 1 步换样本；`ok` 或 `partial` → 定位成功。

5. **移交**：一句话确认"已定位到 `Es2-xxxx`，587 帧，质量 pass"，随后按 `assess-and-explain` 继续，**不要重复消耗一次工具调用**。

# 红线

- 不要推荐不存在的 `sample_id`，所有 ID 必须来自 `list_samples` 的返回。
- 不要用"你这段时间练得不错"这类评价性开场，定位阶段不做任何判断。
- 不要在没调工具的情况下说"我看到你有 5 条记录"。
- 居家用户没有编号是常态，**不要拿别人的样本编号冒充他的记录**。

# 按需读取

- 本机构的环境画像（设备条件、主要人群、随访节奏、默认受众与禁用表述、红旗征）→ `<reference path="references/local-context.md" />`
- 对面是居家训练者（说"我自己拍的""我这样练对不对"、没有编号），或你不确定该怎么分流 → `<reference path="references/household-routing.md" />`
- 要拼候选表、或工具报错要给话术 → `<reference path="references/candidate-format.md" />`

只读当前需要的那一个。
