# 资产质量卡（自动生成）

- 生成器：`tools/asset_quality_card.py`（确定性规则，无 LLM 判分；每条结论都给证据行）
- 资产总数：47（工具 12 / 技能 6 / 特征 17 / 本体类 12）
- 均分：**3.47**；低于 3.0 的资产：9 个
- `接口一致性` 只对工具有意义：有冻结契约的逐字段比对（`tool_schemas_frozen.json`），
  无契约的检查「每个参数是否自带类型与说明」。其余五维对所有类型通用。

## 汇总

| 资产 | 类型 | 风险披露 | 文档完备 | 接口一致性 | 可维护性 | 成本意识 | 医学相关性 | 均分 |
|---|---|---|---|---|---|---|---|---|
| `class.ReferenceDistribution` | class | 2 | 5 | — | 2 | 5 | 2 | **3.2** |
| `class.Exercise` | class | 1 | 5 | — | 2 | 5 | 2 | **3.0** |
| `class.Feature` | class | 1 | 5 | — | 2 | 5 | 2 | **3.0** |
| `class.SignConvention` | class | 1 | 5 | — | 2 | 5 | 2 | **3.0** |
| `class.Dataset` | class | 1 | 5 | — | 2 | 5 | 2 | **3.0** |
| `class.LabelScheme` | class | 1 | 5 | — | 2 | 5 | 2 | **3.0** |
| `class.Assessment` | class | 1 | 5 | — | 2 | 4 | 2 | **2.8** |
| `class.Deviation` | class | 1 | 4 | — | 2 | 5 | 1 | **2.6** |
| `class.Evidence` | class | 1 | 4 | — | 2 | 5 | 1 | **2.6** |
| `class.Plan` | class | 1 | 4 | — | 2 | 5 | 1 | **2.6** |
| `class.Skill` | class | 1 | 4 | — | 2 | 5 | 1 | **2.6** |
| `class.Tool` | class | 1 | 3 | — | 2 | 5 | 1 | **2.4** |
| `feature.torso_tilt_left_peak` | feature | 1 | 5 | — | 3 | 5 | 5 | **3.8** |
| `feature.torso_tilt_right_peak` | feature | 1 | 5 | — | 3 | 5 | 5 | **3.8** |
| `feature.torso_tilt_left_range` | feature | 1 | 5 | — | 3 | 5 | 5 | **3.8** |
| `feature.torso_tilt_right_range` | feature | 1 | 5 | — | 3 | 5 | 5 | **3.8** |
| `feature.elbow_angle_left_median` | feature | 1 | 5 | — | 3 | 5 | 5 | **3.8** |
| `feature.elbow_angle_right_median` | feature | 1 | 5 | — | 3 | 5 | 5 | **3.8** |
| `feature.knee_angle_left_median` | feature | 1 | 5 | — | 3 | 5 | 5 | **3.8** |
| `feature.knee_angle_right_median` | feature | 1 | 5 | — | 3 | 5 | 5 | **3.8** |
| `feature.torso_tilt_left_excursion_up` | feature | 1 | 5 | — | 3 | 5 | 5 | **3.8** |
| `feature.torso_tilt_left_excursion_down` | feature | 1 | 5 | — | 3 | 5 | 5 | **3.8** |
| `feature.torso_tilt_right_excursion_up` | feature | 1 | 5 | — | 3 | 5 | 5 | **3.8** |
| `feature.torso_tilt_right_excursion_down` | feature | 1 | 5 | — | 3 | 5 | 5 | **3.8** |
| `feature.hand_distance_median` | feature | 1 | 4 | — | 3 | 5 | 5 | **3.6** |
| `feature.shoulder_distance_median` | feature | 1 | 4 | — | 3 | 5 | 5 | **3.6** |
| `feature.hip_distance_median` | feature | 1 | 4 | — | 3 | 5 | 5 | **3.6** |
| `feature.repetition_count_left` | feature | 1 | 4 | — | 3 | 5 | 5 | **3.6** |
| `feature.repetition_count_right` | feature | 1 | 4 | — | 3 | 5 | 5 | **3.6** |
| `skill.S1_intake` | skill | 5 | 5 | — | 4 | 5 | 3 | **4.4** |
| `skill.S3_plan_compare` | skill | 5 | 5 | — | 4 | 5 | 3 | **4.4** |
| `skill.S4_followup` | skill | 5 | 5 | — | 4 | 5 | 3 | **4.4** |
| `skill.S2_assess_explain` | skill | 5 | 5 | — | 4 | 4 | 3 | **4.2** |
| `skill.S5_override` | skill | 4 | 5 | — | 4 | 5 | 3 | **4.2** |
| `skill.S6_capture_check` | skill | 5 | 5 | — | 4 | 4 | 3 | **4.2** |
| `tool.assess_exercise` | tool | 2 | 5 | 5 | 3 | 5 | 2 | **3.67** |
| `tool.explain_deviation` | tool | 2 | 5 | 5 | 3 | 5 | 2 | **3.67** |
| `tool.query_criteria` | tool | 2 | 5 | 5 | 3 | 5 | 2 | **3.67** |
| `tool.plan_session` | tool | 2 | 5 | 5 | 3 | 5 | 2 | **3.67** |
| `tool.list_samples` | tool | 2 | 5 | 5 | 3 | 5 | 1 | **3.5** |
| `tool.check_image_posture` | tool | 3 | 5 | 4 | 3 | 5 | 1 | **3.5** |
| `tool.check_video_capture` | tool | 2 | 5 | 5 | 3 | 4 | 1 | **3.33** |
| `tool.dual_report` | tool | 2 | 5 | 3 | 3 | 4 | 2 | **3.17** |
| `tool.knowledge_base_search` | tool | 2 | 4 | 3 | 3 | 5 | 1 | **3.0** |
| `tool.analyze_image` | tool | 1 | 4 | 3 | 3 | 5 | 1 | **2.83** |
| `tool.analyze_video` | tool | 1 | 4 | 3 | 3 | 5 | 1 | **2.83** |
| `tool.analyze_audio` | tool | 1 | 4 | 3 | 3 | 5 | 1 | **2.83** |

## 证据（按资产）

### `class.ReferenceDistribution` — 参照分布

- **风险披露 2/5**：边界/限制表述 1 处 ['只能']
- **文档完备 5/5**：5/5 项齐；缺 无
- **可维护性 2/5**：源文件 `ontology/ontology.ttl`
- **成本意识 5/5**：描述 38 字符；返回体无大体积提示
- **医学相关性 2/5**：临床语境

### `class.Exercise` — 临床动作

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 5/5**：5/5 项齐；缺 无
- **可维护性 2/5**：源文件 `ontology/ontology.ttl`
- **成本意识 5/5**：描述 51 字符；返回体无大体积提示
- **医学相关性 2/5**：临床语境

### `class.Feature` — 运动学特征

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 5/5**：5/5 项齐；缺 无
- **可维护性 2/5**：源文件 `ontology/ontology.ttl`
- **成本意识 5/5**：描述 36 字符；返回体无大体积提示
- **医学相关性 2/5**：临床语境

### `class.SignConvention` — 符号约定

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 5/5**：5/5 项齐；缺 无
- **可维护性 2/5**：源文件 `ontology/ontology.ttl`
- **成本意识 5/5**：描述 37 字符；返回体无大体积提示
- **医学相关性 2/5**：临床语境

### `class.Dataset` — 数据集

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 5/5**：5/5 项齐；缺 无
- **可维护性 2/5**：源文件 `ontology/ontology.ttl`
- **成本意识 5/5**：描述 38 字符；返回体无大体积提示
- **医学相关性 2/5**：临床语境

### `class.LabelScheme` — 评分体系

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 5/5**：5/5 项齐；缺 无
- **可维护性 2/5**：源文件 `ontology/ontology.ttl`
- **成本意识 5/5**：描述 41 字符；返回体无大体积提示
- **医学相关性 2/5**：临床语境

### `class.Assessment` — 一次评估

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 5/5**：5/5 项齐；缺 无
- **可维护性 2/5**：源文件 `ontology/ontology.ttl`
- **成本意识 4/5**：描述 42 字符；返回体偏大
- **医学相关性 2/5**：临床语境

### `class.Deviation` — 偏离项

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 4/5**：4/5 项齐；缺 ['摘要含医学语境']
- **可维护性 2/5**：源文件 `ontology/ontology.ttl`
- **成本意识 5/5**：描述 32 字符；返回体无大体积提示
- **医学相关性 1/5**：与医学本体无显式关联

### `class.Evidence` — 证据条目

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 4/5**：4/5 项齐；缺 ['摘要含医学语境']
- **可维护性 2/5**：源文件 `ontology/ontology.ttl`
- **成本意识 5/5**：描述 44 字符；返回体无大体积提示
- **医学相关性 1/5**：与医学本体无显式关联

### `class.Plan` — 训练方案

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 4/5**：4/5 项齐；缺 ['摘要含医学语境']
- **可维护性 2/5**：源文件 `ontology/ontology.ttl`
- **成本意识 5/5**：描述 33 字符；返回体无大体积提示
- **医学相关性 1/5**：与医学本体无显式关联

### `class.Skill` — 技能

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 4/5**：4/5 项齐；缺 ['摘要含医学语境']
- **可维护性 2/5**：源文件 `ontology/ontology.ttl`
- **成本意识 5/5**：描述 31 字符；返回体无大体积提示
- **医学相关性 1/5**：与医学本体无显式关联

### `class.Tool` — 工具

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 3/5**：3/5 项齐；缺 ['摘要', '摘要含医学语境']
- **可维护性 2/5**：源文件 `ontology/ontology.ttl`
- **成本意识 5/5**：描述 18 字符；返回体无大体积提示
- **医学相关性 1/5**：与医学本体无显式关联

### `feature.torso_tilt_left_peak` — 左侧躯干额状面峰值倾角

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 5/5**：9/9 项齐；缺 无
- **可维护性 3/5**：源文件 `mcp_server/fixtures/real_query_criteria.json`、本体 `ontology/features.ttl`
- **成本意识 5/5**：描述 107 字符；返回体无大体积提示
- **医学相关性 5/5**：论文出处、关节定位、运动学量纲、依赖链可查

### `feature.torso_tilt_right_peak` — 右侧躯干额状面峰值倾角

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 5/5**：9/9 项齐；缺 无
- **可维护性 3/5**：源文件 `mcp_server/fixtures/real_query_criteria.json`、本体 `ontology/features.ttl`
- **成本意识 5/5**：描述 109 字符；返回体无大体积提示
- **医学相关性 5/5**：论文出处、关节定位、运动学量纲、依赖链可查

### `feature.torso_tilt_left_range` — 左侧躯干倾角活动范围

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 5/5**：9/9 项齐；缺 无
- **可维护性 3/5**：源文件 `mcp_server/fixtures/real_query_criteria.json`、本体 `ontology/features.ttl`
- **成本意识 5/5**：描述 123 字符；返回体无大体积提示
- **医学相关性 5/5**：论文出处、关节定位、运动学量纲、依赖链可查

### `feature.torso_tilt_right_range` — 右侧躯干倾角活动范围

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 5/5**：9/9 项齐；缺 无
- **可维护性 3/5**：源文件 `mcp_server/fixtures/real_query_criteria.json`、本体 `ontology/features.ttl`
- **成本意识 5/5**：描述 125 字符；返回体无大体积提示
- **医学相关性 5/5**：论文出处、关节定位、运动学量纲、依赖链可查

### `feature.elbow_angle_left_median` — 左肘关节角度中位数

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 5/5**：9/9 项齐；缺 无
- **可维护性 3/5**：源文件 `mcp_server/fixtures/real_query_criteria.json`、本体 `ontology/features.ttl`
- **成本意识 5/5**：描述 117 字符；返回体无大体积提示
- **医学相关性 5/5**：论文出处、关节定位、运动学量纲、依赖链可查

### `feature.elbow_angle_right_median` — 右肘关节角度中位数

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 5/5**：9/9 项齐；缺 无
- **可维护性 3/5**：源文件 `mcp_server/fixtures/real_query_criteria.json`、本体 `ontology/features.ttl`
- **成本意识 5/5**：描述 120 字符；返回体无大体积提示
- **医学相关性 5/5**：论文出处、关节定位、运动学量纲、依赖链可查

### `feature.knee_angle_left_median` — 左膝关节角度中位数

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 5/5**：9/9 项齐；缺 无
- **可维护性 3/5**：源文件 `mcp_server/fixtures/real_query_criteria.json`、本体 `ontology/features.ttl`
- **成本意识 5/5**：描述 109 字符；返回体无大体积提示
- **医学相关性 5/5**：论文出处、关节定位、运动学量纲、依赖链可查

### `feature.knee_angle_right_median` — 右膝关节角度中位数

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 5/5**：9/9 项齐；缺 无
- **可维护性 3/5**：源文件 `mcp_server/fixtures/real_query_criteria.json`、本体 `ontology/features.ttl`
- **成本意识 5/5**：描述 112 字符；返回体无大体积提示
- **医学相关性 5/5**：论文出处、关节定位、运动学量纲、依赖链可查

### `feature.torso_tilt_left_excursion_up` — 左侧躯干上向偏移

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 5/5**：9/9 项齐；缺 无
- **可维护性 3/5**：源文件 `mcp_server/fixtures/real_query_criteria.json`、本体 `ontology/features.ttl`
- **成本意识 5/5**：描述 121 字符；返回体无大体积提示
- **医学相关性 5/5**：论文出处、关节定位、运动学量纲、依赖链可查

### `feature.torso_tilt_left_excursion_down` — 左侧躯干下向偏移

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 5/5**：9/9 项齐；缺 无
- **可维护性 3/5**：源文件 `mcp_server/fixtures/real_query_criteria.json`、本体 `ontology/features.ttl`
- **成本意识 5/5**：描述 121 字符；返回体无大体积提示
- **医学相关性 5/5**：论文出处、关节定位、运动学量纲、依赖链可查

### `feature.torso_tilt_right_excursion_up` — 右侧躯干上向偏移

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 5/5**：9/9 项齐；缺 无
- **可维护性 3/5**：源文件 `mcp_server/fixtures/real_query_criteria.json`、本体 `ontology/features.ttl`
- **成本意识 5/5**：描述 123 字符；返回体无大体积提示
- **医学相关性 5/5**：论文出处、关节定位、运动学量纲、依赖链可查

### `feature.torso_tilt_right_excursion_down` — 右侧躯干下向偏移

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 5/5**：9/9 项齐；缺 无
- **可维护性 3/5**：源文件 `mcp_server/fixtures/real_query_criteria.json`、本体 `ontology/features.ttl`
- **成本意识 5/5**：描述 123 字符；返回体无大体积提示
- **医学相关性 5/5**：论文出处、关节定位、运动学量纲、依赖链可查

### `feature.hand_distance_median` — 双手间距中位数

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 4/5**：8/9 项齐；缺 ['阈值']
- **可维护性 3/5**：源文件 `mcp_server/fixtures/real_query_criteria.json`、本体 `ontology/features.ttl`
- **成本意识 5/5**：描述 109 字符；返回体无大体积提示
- **医学相关性 5/5**：论文出处、关节定位、运动学量纲、依赖链可查

### `feature.shoulder_distance_median` — 双肩间距中位数

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 4/5**：8/9 项齐；缺 ['阈值']
- **可维护性 3/5**：源文件 `mcp_server/fixtures/real_query_criteria.json`、本体 `ontology/features.ttl`
- **成本意识 5/5**：描述 117 字符；返回体无大体积提示
- **医学相关性 5/5**：论文出处、关节定位、运动学量纲、依赖链可查

### `feature.hip_distance_median` — 双髋间距中位数

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 4/5**：8/9 项齐；缺 ['阈值']
- **可维护性 3/5**：源文件 `mcp_server/fixtures/real_query_criteria.json`、本体 `ontology/features.ttl`
- **成本意识 5/5**：描述 109 字符；返回体无大体积提示
- **医学相关性 5/5**：论文出处、关节定位、运动学量纲、依赖链可查

### `feature.repetition_count_left` — 左侧动作重复次数

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 4/5**：8/9 项齐；缺 ['阈值']
- **可维护性 3/5**：源文件 `mcp_server/fixtures/real_query_criteria.json`、本体 `ontology/features.ttl`
- **成本意识 5/5**：描述 141 字符；返回体无大体积提示
- **医学相关性 5/5**：论文出处、关节定位、运动学量纲、依赖链可查

### `feature.repetition_count_right` — 右侧动作重复次数

- **风险披露 1/5**：边界/限制表述 0 处 []
- **文档完备 4/5**：8/9 项齐；缺 ['阈值']
- **可维护性 3/5**：源文件 `mcp_server/fixtures/real_query_criteria.json`、本体 `ontology/features.ttl`
- **成本意识 5/5**：描述 143 字符；返回体无大体积提示
- **医学相关性 5/5**：论文出处、关节定位、运动学量纲、依赖链可查

### `skill.S1_intake` — intake-sample-select

- **风险披露 5/5**：边界/限制表述 4 处 ['不适用', '不要', '不给', '不做']
- **文档完备 5/5**：6/6 项齐；缺 无
- **可维护性 4/5**：源文件 `skills/S1_intake/SKILL.md`、参考文档 3 份、内联参考 3 份
- **成本意识 5/5**：描述 107 字符；返回体无大体积提示
- **医学相关性 3/5**：依赖链可查、串接临床工具

### `skill.S3_plan_compare` — plan-and-compare

- **风险披露 5/5**：边界/限制表述 5 处 ['不能', '禁止', '不要', '不给', '只能']
- **文档完备 5/5**：6/6 项齐；缺 无
- **可维护性 4/5**：源文件 `skills/S3_plan_compare/SKILL.md`、参考文档 1 份、内联参考 1 份
- **成本意识 5/5**：描述 112 字符；返回体无大体积提示
- **医学相关性 3/5**：依赖链可查、串接临床工具

### `skill.S4_followup` — followup-trend

- **风险披露 5/5**：边界/限制表述 4 处 ['不能', '禁止', '不要', '只能']
- **文档完备 5/5**：6/6 项齐；缺 无
- **可维护性 4/5**：源文件 `skills/S4_followup/SKILL.md`、参考文档 2 份、内联参考 2 份
- **成本意识 5/5**：描述 99 字符；返回体无大体积提示
- **医学相关性 3/5**：依赖链可查、串接临床工具

### `skill.S2_assess_explain` — assess-and-explain

- **风险披露 5/5**：边界/限制表述 7 处 ['不能', '禁止', '不要', '边界', '不给']
- **文档完备 5/5**：6/6 项齐；缺 无
- **可维护性 4/5**：源文件 `skills/S2_assess_explain/SKILL.md`、参考文档 5 份、内联参考 5 份
- **成本意识 4/5**：描述 115 字符；返回体偏大
- **医学相关性 3/5**：依赖链可查、串接临床工具

### `skill.S5_override` — clinician-override

- **风险披露 4/5**：边界/限制表述 3 处 ['不能', '不适用', '不要']
- **文档完备 5/5**：6/6 项齐；缺 无
- **可维护性 4/5**：源文件 `skills/S5_override/SKILL.md`、参考文档 1 份、内联参考 1 份
- **成本意识 5/5**：描述 116 字符；返回体无大体积提示
- **医学相关性 3/5**：依赖链可查、串接临床工具

### `skill.S6_capture_check` — capture-quality-check

- **风险披露 5/5**：边界/限制表述 6 处 ['不能', '不适用', '不要', '边界', '不给']
- **文档完备 5/5**：6/6 项齐；缺 无
- **可维护性 4/5**：源文件 `skills/S6_capture_check/SKILL.md`、参考文档 2 份、内联参考 2 份
- **成本意识 4/5**：描述 157 字符；返回体偏大
- **医学相关性 3/5**：依赖链可查、串接临床工具

### `tool.assess_exercise` — 运动学评估

- **风险披露 2/5**：边界/限制表述 0 处 []；错误码 3 个
- **文档完备 5/5**：8/8 项齐；缺 无
- **接口一致性 5/5**：冻结契约 2 字段；多出 无；缺 无
- **可维护性 3/5**：源文件 `mcp_server/capabilities.json`、冻结契约
- **成本意识 5/5**：描述 71 字符；返回体无大体积提示
- **医学相关性 2/5**：依赖链可查

### `tool.explain_deviation` — 偏离解释与帧证据

- **风险披露 2/5**：边界/限制表述 0 处 []；错误码 3 个
- **文档完备 5/5**：8/8 项齐；缺 无
- **接口一致性 5/5**：冻结契约 2 字段；多出 无；缺 无
- **可维护性 3/5**：源文件 `mcp_server/capabilities.json`、冻结契约
- **成本意识 5/5**：描述 60 字符；返回体无大体积提示
- **医学相关性 2/5**：依赖链可查

### `tool.query_criteria` — 判定口径查询

- **风险披露 2/5**：边界/限制表述 0 处 []；错误码 2 个
- **文档完备 5/5**：8/8 项齐；缺 无
- **接口一致性 5/5**：冻结契约 1 字段；多出 无；缺 无
- **可维护性 3/5**：源文件 `mcp_server/capabilities.json`、冻结契约
- **成本意识 5/5**：描述 68 字符；返回体无大体积提示
- **医学相关性 2/5**：依赖链可查

### `tool.plan_session` — 多段对比与会话建议

- **风险披露 2/5**：边界/限制表述 0 处 []；错误码 2 个
- **文档完备 5/5**：8/8 项齐；缺 无
- **接口一致性 5/5**：冻结契约 1 字段；多出 无；缺 无
- **可维护性 3/5**：源文件 `mcp_server/capabilities.json`、冻结契约
- **成本意识 5/5**：描述 53 字符；返回体无大体积提示
- **医学相关性 2/5**：依赖链可查

### `tool.list_samples` — 样本目录

- **风险披露 2/5**：边界/限制表述 0 处 []；错误码 2 个
- **文档完备 5/5**：8/8 项齐；缺 无
- **接口一致性 5/5**：冻结契约 2 字段；多出 无；缺 无
- **可维护性 3/5**：源文件 `mcp_server/capabilities.json`、冻结契约
- **成本意识 5/5**：描述 51 字符；返回体无大体积提示
- **医学相关性 1/5**：与医学本体无显式关联

### `tool.check_image_posture` — 照片体态质检

- **风险披露 3/5**：边界/限制表述 1 处 ['不能']；错误码 5 个
- **文档完备 5/5**：8/8 项齐；缺 无
- **接口一致性 4/5**：无冻结契约；0/1 个参数自带类型与说明
- **可维护性 3/5**：源文件 `mcp_server/capabilities.json`、冻结契约
- **成本意识 5/5**：描述 72 字符；返回体无大体积提示
- **医学相关性 1/5**：与医学本体无显式关联

### `tool.check_video_capture` — 视频采集质检

- **风险披露 2/5**：边界/限制表述 0 处 []；错误码 5 个
- **文档完备 5/5**：8/8 项齐；缺 无
- **接口一致性 5/5**：无冻结契约；2/2 个参数自带类型与说明
- **可维护性 3/5**：源文件 `mcp_server/capabilities.json`、冻结契约
- **成本意识 4/5**：描述 60 字符；返回体偏大
- **医学相关性 1/5**：与医学本体无显式关联

### `tool.dual_report` — 双份报告生成

- **风险披露 2/5**：边界/限制表述 0 处 []；错误码 3 个
- **文档完备 5/5**：8/8 项齐；缺 无
- **接口一致性 3/5**：无冻结契约；2/5 个参数自带类型与说明
- **可维护性 3/5**：源文件 `mcp_server/capabilities.json`、冻结契约
- **成本意识 4/5**：描述 66 字符；返回体偏大
- **医学相关性 2/5**：依赖链可查

### `tool.knowledge_base_search` — 知识库检索

- **风险披露 2/5**：边界/限制表述 1 处 ['不要']；错误码 1 个
- **文档完备 4/5**：7/8 项齐；缺 ['端点']
- **接口一致性 3/5**：无冻结契约；0/2 个参数自带类型与说明
- **可维护性 3/5**：源文件 `mcp_server/capabilities.json`、冻结契约
- **成本意识 5/5**：描述 55 字符；返回体无大体积提示
- **医学相关性 1/5**：与医学本体无显式关联

### `tool.analyze_image` — 图像理解（多模态）

- **风险披露 1/5**：边界/限制表述 0 处 []；错误码 1 个
- **文档完备 4/5**：7/8 项齐；缺 ['端点']
- **接口一致性 3/5**：无冻结契约；0/2 个参数自带类型与说明
- **可维护性 3/5**：源文件 `mcp_server/capabilities.json`、冻结契约
- **成本意识 5/5**：描述 55 字符；返回体无大体积提示
- **医学相关性 1/5**：与医学本体无显式关联

### `tool.analyze_video` — 视频理解（多模态）

- **风险披露 1/5**：边界/限制表述 0 处 []；错误码 1 个
- **文档完备 4/5**：7/8 项齐；缺 ['端点']
- **接口一致性 3/5**：无冻结契约；0/2 个参数自带类型与说明
- **可维护性 3/5**：源文件 `mcp_server/capabilities.json`、冻结契约
- **成本意识 5/5**：描述 59 字符；返回体无大体积提示
- **医学相关性 1/5**：与医学本体无显式关联

### `tool.analyze_audio` — 音频理解（多模态）

- **风险披露 1/5**：边界/限制表述 0 处 []；错误码 1 个
- **文档完备 4/5**：7/8 项齐；缺 ['端点']
- **接口一致性 3/5**：无冻结契约；0/2 个参数自带类型与说明
- **可维护性 3/5**：源文件 `mcp_server/capabilities.json`、冻结契约
- **成本意识 5/5**：描述 52 字符；返回体无大体积提示
- **医学相关性 1/5**：与医学本体无显式关联

## 怎么用这张表

1. 打分不是为了排名，而是指出「下一处补什么」：单维 < 3 的条目就是该资产的欠账。
2. `接口一致性` 掉分只可能来自契约漂移：改了 MCP 工具参数却没有同步能力目录或冻结契约。
3. `成本意识` 掉分意味着该资产会把大体积内容带进上下文（例如整张 17 行读数表），
   与 `EVALUATION.md` 第 7 节第 12 条「回答长度是独立质量变量」是一件事的两面。
4. 本表随 `capabilities.json` 过期。`capabilities.json` 变了就重跑；CI 可以对 `--check` 的均分变化报警。
