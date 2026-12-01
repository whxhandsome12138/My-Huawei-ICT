# 错误码与失败话术（B 侧实测）

> 对应任务清单 **C3** 的「5 类错误各一句」。这里给出**真实服务返回的** `code`、`message`、`retryable`，以及建议的一句话；C 可以直接采用，不用再猜文案。
> 实测环境：评估内核 1.0.0，2026-11-29，本机。

## 一、五类错误（一条一句）

| # | 触发方式 | status | code | retryable | 服务端原文 | 建议话术（可直接用） |
| :-: | :-- | :-- | :-- | :-: | :-- | :-- |
| 1 | 不存在的 `sample_id` | error | `SAMPLE_NOT_FOUND` | false | 样本 ID 未在本地索引中找到。 | 这条记录不可用，请换一条；不要编造该样本的任何数值。 |
| 2 | 路径穿越 / 格式错的 ID | error | `INVALID_ARGUMENT` | false | sample_id 必须形如 Es2-<20 位小写十六进制>；不接受路径或 URL。 | 编号格式应为 Es2- 加 20 位十六进制，请核对后再试。 |
| 3 | `mode=baseline_prediction` | error | `MODEL_UNAVAILABLE` | false | 未验证任何评分预测模型，预测模式不开放。 | 预测打分能力尚未验证，当前不可用，只提供运动学描述。 |
| 4 | 未接入的动作（Es5） | error | `UNSUPPORTED_EXERCISE` | false | 当前只实现 Es2 的运动学特征。 | 目前只支持 Es2（躯干侧倾），其他动作暂不能评估。 |
| 5 | 未知 `feature_id` | error | `FEATURE_UNAVAILABLE` | false | 该样本没有这个 feature_id；可用值见 assess_exercise 的 features。 | 这个特征不在本次评估里；可以换一个已返回的特征，或先看评估结果里的 17 项。 |

共同点：**五个都走正常响应**（`status="error"`，业务错误在 `error.code`），不是 MCP 协议错误——Agent 不会崩，只需按上表换一句话。

## 二、另外四种状态（不是错误码，但话术要区分）

| 情况 | status | 应对 |
| :-- | :-- | :-- |
| 特征缺项（如样本 #2 的 6 项无参照） | `partial` | 明说「仅 N/17 项有数值」，不要补齐，不要用其他数据推 |
| 质量未过门（帧数/有效帧比不足） | `rejected` | 先报质量原因，再问是否继续；不给确定性结论 |
| 无参照分布 | `partial` + `REFERENCE_UNAVAILABLE` | 特征照报，但「不能判断偏高偏低」 |
| 骨架文件缺失/损坏 | `DATA_MISSING` / `INVALID_FORMAT` | 换一条；不要复述异常堆栈 |

## 三、一个必须知道的口径差异（B 侧已确认）

`NE_ID19`（`Es2-c818bacaf7fbe75bf6b9`）在两个层的判定不一样：

| 层 | 判定 | 原因 |
| :-- | :-- | :-- |
| WP2 manifest（67 段口径） | **rejected** | 只有 pass / rejected 两档，0.7941 < 0.80 |
| 服务端质量门 | **partial** | 三档（pass / partial / rejected），0.7941 ≥ 0.40 且帧数够 → partial |

所以：**它不在 67 段队列里，但服务端仍然会给一个 `partial` 的评估结果**。演示时如果被问到「这条为什么能评」，答案是「能评，但质量位是 partial，数值仅供复核」——不要说它「不合格被拒绝」。

## 四、本页不覆盖的话题

本页只讲错误码与失败话术。下列问题不属于错误处理：

- 重复次数与「是否达标」的判断 → [LABELS_AND_REFERENCE.md](LABELS_AND_REFERENCE.md)
- 历史评分粒度、能否预测评分 → [LABELS_AND_REFERENCE.md](LABELS_AND_REFERENCE.md)
- 参照人群规模与样本外原则 → [LABELS_AND_REFERENCE.md](LABELS_AND_REFERENCE.md)
- 偏离值的计算过程 → [DEVIATION.md](DEVIATION.md)
- 入组队列的筛选过程 → [COHORT_67.md](COHORT_67.md)
