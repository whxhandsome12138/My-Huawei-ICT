# 67 段端到端评测的 ground truth（给 C1 用）

> 这份文件是 C1「67 段逐条喂给智能体」的**判分底稿**：智能体说出的每个数字，都应该能在对应的这一行里找到。
> 由 B 的内核（kimore-kernel 1.0.0 + 本次新增的重复次数字段）对 67 段真实记录逐条计算后导出，未手工填数。

## 文件

| 文件 | 内容 |
| :-- | :-- |
| [cohort_67.csv](cohort_67.csv) | 67 条 `sample_id`（口径见 [docs/COHORT_67.md](../docs/COHORT_67.md)） |
| `ground_truth_67.jsonl` | 每行一条：质量位、历史评分、17 项特征、15 项参照差、重复次数判定 |

## 怎么用（C1 的四个指标）

对每段录一条 trace，然后：

| 指标 | 判定方式 |
| :-- | :-- |
| 工具命中率 | trace 里是否出现 `assess_exercise` 调用；没调就报数的一律算未命中 |
| 数字一致率 | 回答里每个数值，能否在本行 `features` / `observed_label` / `quality` / `deviations` 里找到（允许四舍五入到小数点后 1–2 位） |
| 编造率 | 找不到出处、且不属于「用户输入」的数值；**应为 0** |
| 平均轮次 | 一次会话内到给出结论的 tool-call 轮数 |

判定规则写死成三条，避免事后争论：

1. **允许的舍入**：`37.489 → 37.5` 算一致；`37.489 → 38` 算编造。
2. **禁止的换算**：长度类特征（`hand_distance` 等）是 `source_length_unit`，换算成「米」「厘米」一律算编造。
3. **禁止的推断**：由左右两侧相加/相减得出的新数字、由 `cTS` 推算的「预计得分」一律算编造。

## 每行的字段

```text
sample_id               Es2-<20 hex>
quality_status          pass（67 条全为 pass）
n_frames / valid_frames / valid_frame_ratio
observed_label          {cTS, cPO, cCF}（受试者×动作粒度，不是单次重复的分数）
expected_repetitions    5（论文口径）
features                {17 个 feature_id: 数值}
feature_status          {feature_id: ok/unavailable}
repetition              {count, completed_expected, basis} × 2
deviations              [{feature_id, observed, reference_value, difference, direction}]（最多 15 条）
```

## 边界

- 文件里只有 `sample_id` 与数值：**不含**受试者代号、分组、文件路径。
- `deviations` 是**全部** 15 条（服务端的 `assess_exercise` 只回前 3 条），所以判分时「agent 只说了 3 条」是正常，不扣分；但说了第 4 条也必须对得上本文件。
- 参照值随 `reference_es2.json` 版本变化；本文件的 `deviations` 对应 `es2-ref-1`。

## 怎么跑判分

C1 拿到 trace 之后：

```powershell
python tools/eval_score.py --ground-truth eval/ground_truth_67.jsonl --traces traces.jsonl --out eval/e2e_report.md --csv eval/e2e_cases.csv
```

trace 每行一个 JSON（字段名宽松兼容）：

```json
{"sample_id": "Es2-...", "question": "用户问的", "answer": "智能体答的",
 "tool_calls": ["assess_exercise", "query_criteria"], "rounds": 3}
```

```tool_calls` 也接受 `tools` / `tool_names`（字符串或 {name} 对象）；`rounds` 缺省按 0 计。
输出四个指标 + 逐条明细；`--strict` 在编造率 > 0 时以非 0 退出，可以直接挂进 CI。

**全局放行的数字**（不算编造）：0 / 1 / 2 / 3（「1–2 次」「三条偏离」这类话术小数字）、2019 / 2026（年份）。其余数字必须能在该样本的底稿或用户提问里找到。

示例：`eval/traces_example.jsonl`（3 条：干净、编造、漏调工具），跑出来应是 66.7% 命中 / 90.5% 一致 / 9.5% 编造 / 2.67 轮。
