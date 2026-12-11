# 资产激活与业务价值：从「躺在硬盘上的数据」到「能被调用的判定」

> 赛题评分项②「资产激活业务价值」的证据包。本文只写**已经跑通、可以用命令复算**的部分，
> 每条路径都给出「之前是什么状态 / 做了什么 / 现在能被谁调用 / 边界在哪」。
> 对应实现入口：`mcp_server/`、`capture_mcp/`、`ontology/`、`skills/`、`tools/`、`release/dataset_v1/`。

## 1. 「激活」在这套系统里指什么

资产不是「有文件」就算激活，要同时满足三条：

1. **可被程序调用**（有稳定的入参/出参、有错误码、有契约）；
2. **数字可追到出处**（每个读数能回到脚本行与论文页，而不是「模型觉得」）；
3. **有边界声明**（这个能力不承载什么、误用会怎样）。

三条缺一条，资产就还是「沉睡」的。下面五条路径按这个标准逐条过。

## 2. 五条激活路径

### 路径 A：KIMORE 原始录像 → 67 段可用样本

全数据集：78 名受试者 / 398 个场景 / 1,983 个文件（Es1–Es5 × 多机位 × 多受试者）；
标签审计：393 个工作簿 → **374 个有效「动作 × 受试者」组合**，74 人五项齐全，19 个组合无效（重复或缺失）。

本系统当前只打通 **Es2（躯干侧倾）**，漏斗如下（每个数字都能用 `docs/KIMORE_METHOD_ASSET_PLAN.md`
里的脚本复算）：

| 阶段 | 数量 | 被谁拦下 |
| :-- | --: | :-- |
| Es2 录制 | 80 | — |
| 骨骼可解析 | 77 | 相机文件缺失、帧解析失败 |
| 过质量门 | 76 | 帧有效率 < 0.8（预热/收尾帧过多） |
| 去重到人 | 72 人 | 同一人的多机位重复录制合并 |
| **有唯一临床标签** | **67 段** | 同一录制被标成两个动作、或标签缺失 |

**激活动作**：把「能不能用」的判断写成可执行的质量门（`mcp_server/server.py` 的 `bulk_rows()`），
每段附 `n_frames / valid_frames / valid_frame_ratio / quality_status`，不合格的样本在
`assess_exercise` 里直接返回 `QUALITY_GATE_FAILED`，而不是硬算一个数出来。

**边界**：只有 Es2（躯干侧倾）打通；Es1/Es3/Es4/Es5 的阈值与参照分布尚未标定，工具会明确说「暂无」。

### 路径 B：17 项运动学特征 → 带单位、阈值与出处的读数

| 事实 | 数字 | 命令 |
| :-- | :-- | :-- |
| 特征总数 | 17 | `python tools/gen_ontology_features.py` |
| 有论文出处的特征 | **17 / 17** | `capabilities.json` 里 `paper_citation` 非空计数 |
| 有呈现阈值的特征 | 15（12 角度 + 3 长度） | `query_criteria("Es2")` 的 `deviation_rule.thresholds` |
| 由布尔标记判定的特征 | 2（左右计次） | `repetition.repetition_count_*.completed_expected` |
| 每个样本可算偏离项 | 15（12 角度 + 3 距离） | `ground_truth_67.jsonl` 的 `deviations` 长度 |
| 实际呈现给用户的偏离项 | 3（角度 ≤2 + 长度 ≤1） | `deviation_rule.selection` |

**激活动作**：把「17 个数字」变成「17 个带单位、带阈值、带出处、带边界的特征」——
每个特征在本体里有 `unit`、`evidenceLevel`、`paperCitation`、`hasSourceLine`，
`capabilities.json` 里还有 `min_reportable_difference` 与 `threshold_mode`。

**边界**：阈值只决定「值不值得单独讲」，不是临床正常/异常线（`ontology/README.md` 明写）。

### 路径 C：临床量表（cTS / cPO / cCF）→ 分层评测，而不是训练目标

| 用途 | 做法 | 数字 |
| :-- | :-- | :-- |
| 分层评测 | 按 cTS 三分位、cPO 中段、帧数、偏离幅度切 12 个切片 | `docs/eval_strata.md` |
| 分组对比 | Expert 14 / NotExpert 22 / BackPain 8 / Stroke 8 / Parkinson 15 | `release/dataset_v1/datasheet.md` |
| 结果 | 全部 2.677（v70）；**cTS 低分组 2.780 反而高于高分组 2.607** | `docs/EVALUATION.md` §5.14 |

**激活动作**：量表分不进答案（`history.py` 明确不存量表分、不把 cTS 当「今天多少分」），
只用来回答「这套系统在哪类人身上更弱」。

**边界**：67 例、单一动作、区间重叠，只能当候选线索，不能下「对某类人更好」的结论。

### 路径 D：8 份口径文档 → 可检索的知识库

| 事实 | 数字 |
| :-- | :-- |
| 索引 | `1-c2ddf4f406984294b2dcaf41137919d2` |
| 文件 / 片段 | 8 / 99 |
| 验收（单跳） | top-3 命中 6/7，top-1 6/7，延迟 253–636 ms |
| 跨文档（两跳） | **4/4 问题在 top-3 内凑齐两份文档**，3/4 在 top-5 凑齐三份 |

**激活动作**：把「文档写在仓库里、只有开发者会读」变成「智能体在回答口径问题前先检索」，
并用 `docs/RETRIEVAL.md` 记录每次验收的命中与漏召。

**边界**：单次检索覆盖不了「解释 + 查错误码」这类多意图问题（M2 需要两步检索）；
`/api/indices/search/hybrid` 不走重排，对外不宣称重排收益。

### 路径 E：康复师判断 → 可记账的反馈

| 环节 | 实现 | 现状 |
| :-- | :-- | :-- |
| 一屏复核 | `tools/therapist_review.py`（9720）：报告列表 / 原文 / 采纳驳回 | 已上线 |
| 反馈落盘 | `evolution/therapist_feedback.jsonl`（拒绝必须给理由或原因码） | **0 条真实反馈** |
| 汇总到作用域 | `tools/feedback_digest.py`：原因码 → prompt / skill / reference / thresholds | 已上线，CI 有闸门 |
| 进数据集 | `release/dataset_v1/feedback.jsonl` | 空文件，datasheet 已说明 |

**激活动作**：把「专家口头说一句」变成结构化的、可统计的、能定位到改动作用域的记录。

**边界**：接口就绪但没有真实使用数据，所以**不能宣称「已有反馈飞轮在转」**，只能说「飞轮的记账端已建成」。

## 3. 决策溯源：一个数字怎么追到论文行

以报告里的一句「左侧躯干侧倾活动范围比参照中位数小 3.7°」为例：

```text
报告句子
  └─ deviations[0].difference = -3.7  (unit: degree)
       └─ feature.torso_tilt_left_range        (capabilities.json)
            ├─ unit: degree
            ├─ min_reportable_difference: 1.0  (relative to criteria 1.2)
            ├─ paper_citation: Capecci et al. 2019, Table 2（左侧躯干侧倾活动范围）
            ├─ hasSourceLine: feat_extract_Ex2.m:26-27（左侧取负）
            └─ ontology: kimore:Feature + SHACL 约束
                 └─ 阈值来源：ontology/corrections.jsonl 的 c-0001（1.0° 的裁定记录）
```

**可复算命令**：

```powershell
python mcp_server/selfcheck.py --port 9700            # 38 项契约与行为断言
python tools/gen_capabilities.py --check              # 能力目录与关系图是否过期
python tools/asset_quality_card.py --check            # 49 个资产的质量卡
python tools/validate_ontology.py                     # 本体 + SHACL（好例通过、坏例 13 项违规）
python tools/install_receipt.py                       # 安装/激活/启动/业务四级回执（24 项）
```

## 4. 三条价值主张（每条都带数字）

| 主张 | 支撑数字 | 前提 |
| :-- | :-- | :-- |
| **省时间**：不用人工翻录像、翻论文 | 一次评估 40–60 s；能力目录生成 0.06 s；一致性校验 1.4 s | 只覆盖 Es2；需要可用素材 |
| **降风险**：不让「看起来专业的话」变成医学结论 | 8 条 guardrail（7 条 block、1 条 pass 提示）；红旗征命中即置顶就医且不给处方（selfcheck 62/62 覆盖） | 红旗清单是 8 条常见信号，不是全部 |
| **可审计**：每个数字都有出处，每次改动都有裁决 | 17/17 特征有论文出处；14/14 工具有错误码与契约；28 条演进记录（25 retain / 2 rollback / 1 inconclusive） | 依赖仓库与本体同步更新 |

## 5. 明确不宣称的

* 不做诊断、不给治疗或训练处方、不承诺疗效——这三条写在系统提示词、guardrail 与报告免责声明里。
* 不用这几个数字训模型：`release/dataset_v1/` 是审计与回归记录集，datasheet 第一段就写「这不是训练集」。
* 不宣称「多跳推理已解决」：只证明 4/4 的两跳问题在 top-3 内凑得齐材料，其中 1 条需要两步检索。
* 不宣称「反馈飞轮在转」：记账端已建成，真实反馈 0 条。
* 不宣称「与作者 MATLAB 流程完全一致」：三处预处理差异（29 帧 / 15 帧 / 高点分布）见 `docs/EVALUATION.md` §7.1。

## 6. 已知不足（按影响排序）

1. 只打通 Es2；其余四个动作缺阈值与参照分布，演示时要说清。
2. 反馈飞轮没有真实数据，「闭环」目前是「记账 + 汇总额度」，不是「自动改提示词」。
3. 知识库检索是单轮的，多意图问题要两步；没有查询改写与重排。
4. 距离族三特征（手/肩/髋间距）临床信息量弱，只适合随访看个体变化。
5. 治疗师端只有一屏复核，没有排班、病历、批量导出。