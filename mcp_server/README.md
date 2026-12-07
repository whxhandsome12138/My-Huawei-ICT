# 离线回放 MCP（kimore_eval）

## 这是什么

与 B 的 `exercise-assessment-kimore` **接口一致**的 MCP 服务：5 个冻结工具走 KIMORE 67 段真实回放，另加 2 个只读的**能力目录**工具与 2 个**随访账本**工具（共 9 个 MCP 工具）。默认 SSE 端口 9700（本机开发另可用 9100/9110）。

存在的理由只有一个：**把「等网络通」变成「改一个 endpoint」**。

## 快速开始

```powershell
python -m mcp_server.server --port 9700        # 启动
python -m mcp_server.selfcheck --port 9700     # 自测：38 项断言（A 发现 / B 工具 / C 失败 / D 能力目录 / E 随访账本）
python tools/gen_capabilities.py               # 重新生成 capabilities.json 与 docs/capability-graph.md
```

端点：SSE `http://0.0.0.0:9700/sse`；Streamable HTTP `http://0.0.0.0:9700/mcp`。

## 九个工具

| 工具 | 说明 |
| :-- | :-- |
| `list_samples` | 回放模式最多返回 5 条，`total_available` 是真实可用总数 |
| `assess_exercise` | 一条录制的运动学评估：质量位、17 特征、历史评分、参照分布、偏离项；`predicted_score` 恒为 null |
| `explain_deviation` | 偏离项的证据与「不能证明什么」 |
| `query_criteria` | 判定口径（含 `deviation_rule`：`criteria_version` 与阈值表摘要） |
| `plan_session` | 多段记录的对比与随访计划 |
| `search_capabilities` | 按关键词检索本智能体可用的能力：工具、技能、17 个特征、本体类 |
| `inspect_capability` | 一项能力的完整卡片：入参、产出、依赖与提供、错误码、关联本体类与上下游 |
| `record_assessment` | 把一条评估记进随访账本（去标识编号 + 日期），同一 `sample_id` 幂等覆盖 |
| `subject_history` | 取某人的时间线（默认 12 周）：逐对相邻记录的特征差值、间隔天数、可比性提示 |

中间两个是**只读的自我描述**，不产出任何病例数值：问「你们能检查视频质量吗」「随访是怎么做的」时，智能体先检索再回答，查不到就直说没有，而不是用通用医学知识编。

## 能力目录

`capabilities.json`（约 74 KB，14 个工具）由 `tools/gen_capabilities.py` 从四处来源生成，**不要手改**：

| 来源 | 贡献 |
| :-- | :-- |
| `mcp_server/fixtures/real_query_criteria.json` | 17 个特征的 id、单位、类别、证据等级、论文出处、关节 |
| `ontology/features.ttl` | 特征中文名、呈现阈值（`minReportableDifference`） |
| `ontology/ontology.ttl` | 12 个本体类 |
| `skills/S*/SKILL.md` + `references/*.md` | 6 个技能、11 份参考文档 |

目录规模：14 个工具 / 6 个技能 / 17 个特征 / 12 个类，100 条边（技能→工具、特征→类、工具→特征）。关系图见 `docs/capability-graph.md`（Mermaid，自动生成）。

## 随访账本（`record_assessment` / `subject_history`）

单次评估只回答「这一次怎么样」。随访需要时间线，所以服务里带一个**本地 SQLite 账本**，
只存去标识编号，不存量表分，也不判断「有没有进步」：

```python
record_assessment(subject_id="sub-007", sample_id="Es2-467acf3acb6a8191d6ef", recorded_on="2026-11-30", note="首评")
record_assessment(subject_id="sub-007", sample_id="Es2-fbab3ba3e46a4ea94233", recorded_on="2026-12-07")
subject_history(subject_id="sub-007", weeks=12)
```

`subject_history` 返回逐对相邻记录的 `changes[]`（`feature_id / before / after / delta / movement_direction`）、
`interval_days`、`median_interval_days`、`comparability`（只比同动作）和 `warnings`
（无记录 / 只有一条 / 跨动作 / 有效率低于 0.8）。**默认不算「进步/退步」**：3° 与 0.03 在不同特征上
意义不同，是否算改善由治疗师判断，本服务只给数值差。

边界（写在 `capabilities.json` 的 `does_not_carry` 里，也由 selfcheck 守着）：

- 不存姓名、手机号、邮箱、病历号；`subject_id` 只接受 `sub-007` 这类 2–32 位编号，
  邮箱与 11 位以上纯数字直接被拒（`INVALID_ARGUMENT`）。
- 不存 cTS / cPO / cCF 量表分，也不写「疗效」结论。
- 同一 `sample_id` 重复记录是幂等覆盖（`created=false, replaced=true`），不会把同一段录制算两次。
- 存储位置 `mcp_server/data/history.db`，可用环境变量 `LYF_HISTORY_DB` 改到别处；不上传云端。

## 只读候选视图（`assess_exercise(include_candidates=true)`）

默认响应只有 3 条偏离项，这是**呈现**口径。审计、对拍与「为什么这一项没进报告」的问题需要另一条路：

```python
assess_exercise(sample_id="Es2-099f0f68b24e82697bc2", include_candidates=True)
```

`data.candidates[]` 把 17 项特征里的 15 个可算偏离项全部摊开，每项带
`{evidence_id, feature_id, family, unit, observed, reference_value, difference, direction,
threshold{mode,value,status}, passed, selected, suppressed_reason, observed_relative_percent}`；
`deviation_rule.candidates_included` 标明是否开启。

**为什么默认关闭**：2026-12-05 的 eval 254/255 出现过「回答把被阈值挡下的项也讲出来」的
连锁复述（齐刷刷掉分）。默认响应不带候选，模型就无从复述阈值；需要审计时显式打开，并自行承担
「不要整段复述」的约束（工具描述里已写明）。

## 偏离点按族配额选取

实现在 `selection.py`（纯标准库，不依赖 FastMCP），`server.py` 与离线脚本
`tools/platform_eval_run.py` 都 import 它——参考答案必须跟工具用同一套选点规则。

`select_deviations()` 先用 `ontology_thresholds.select_reportable()` 过滤到达标项，再按族配额取：
角度族最多 2 项、长度族最多 1 项（`LYF_FAMILY_QUOTA=angle:2,length:1`，设 `off` 关闭），
超额项按 criteria 顺序回填剩余槽位。响应里 `deviation_rule.selection` 写明实际生效口径
（`family_quota:angle<=2,length<=1` 或 `criteria_order`）。长度族用相对幅度阈值
（手 18% / 髋 14.5% / 肩 13%），单位是相机原始长度单位，不是度。

## 阈值接入运行时

`ontology_thresholds.py` 把 `features.ttl` 里的 `minReportableDifference` 读成运行时表（`criteria_version=1.1`，12 个角度族 = 1.0°，5 个待人工评审），`assess_exercise` 与 `query_criteria` 都通过它标注：只有达到阈值的偏离才会出现在 `deviations` 里，完整阈值表只在 `query_criteria` 返回。

## coverage 语义（重要）

每个响应都带 `provenance.replay`：

```json
{ "mode": "replay_67", "fixture": "ground_truth_67.jsonl", "coverage": "exact", "note": "..." }
```

| coverage | 含义 | 使用方式 |
| :-- | :-- | :-- |
| `exact` | 与真实回放数据逐字同源 | 可以直接演示 |
| `derived` | 由真实数据裁剪/过滤得到 | 可以演示，需说明 |
| `absent` | 本来就没有 | 只能演示「无数据」路径 |
| `synthetic` | 编的 | **禁止作为证据引用** |

非 `exact` 会自动追加一条 `warnings`，防止这些数字被当成真实结果写进文档。

多模态工具（`analyze_image` / `analyze_video` / `analyze_audio`）在目录里带
`does_not_carry` / `misuse_consequence`，并锚定到 `class.Evidence`：它们产出的是证据条目，
不是运动学读数——这条边界由 `selfcheck.py` 守着（多模态边界那条断言）。

## 已知限制

- 只实现 Es2；`query_criteria` 对其他动作返回 `UNSUPPORTED_EXERCISE`（与 B 一致）。
- 17 个特征里有 5 个阈值待人工评审（`source_length_unit` 类与 3 个距离类），目前 `undefined_pending_review`，不会作为偏离项呈现。
- 能力目录是静态快照：加了新工具要重跑 `gen_capabilities.py`，并重启服务。
- 不实现 SSE 保活帧的时间语义（真实服务约 15 秒一次），长时间挂着可能需要重连。