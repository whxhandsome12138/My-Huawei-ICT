# 「聊愈有方」评估标准本体 v1.1

## 文件清单

| 文件 | 作用 | 谁改 |
| :-- | :-- | :-- |
| `ontology.ttl` | 类、属性、动作与数据集实例 | 人工 |
| `features.ttl` | Es2 的 17 个特征个体 | **脚本生成，勿手改** |
| `shapes.ttl` | SHACL 约束（把评分表的承诺变成可执行规则；第 9 节管可报告阈值） | 人工 |
| `examples_good.ttl` | 一条完整合规链路（评估→证据→偏离→方案→技能） | 人工 |
| `examples_bad.ttl` | 故意违规的对照，用来证明约束真的会拦 | 人工 |
| `validation_report.md` | 校验输出，可直接截图进答辩 PPT | 脚本生成 |

## 为什么用 SHACL 而不是提示词

用提示词写「不要下诊断」，模型可能忘、可能被绕过、无法测试。
用 SHACL 写同一条，它是**可执行、可回归、可截图**的：

- 缺临床评分的样本，本体层面就不允许挂 `Deviation`；
- 方案文本里出现「诊断 / 处方 / 治愈 / 确诊」直接判违规；
- 每个特征必须带 `hasSourceLine`，否则不可进入解释。

`examples_bad.ttl` 就是证据：同一套 shapes，合规实例通过、违规实例被拦下 13 条（v1.1 的阈值约束又加了 2 条坏例）。

## 类边界注解（v1.1 补）

12 个类除了 `rdfs:label` 与 `rdfs:comment`，各带两条注解属性：

| 属性 | 含义 | 为什么要有 |
| :-- | :-- | :-- |
| `kimore:doesNotCarry` | 本类明确**不**表达什么 | 本体里最容易出的错，是把「有这个类」当成「有这个能力」 |
| `kimore:misuseConsequence` | 把它当成本类不承载的内容使用，会错在哪里 | 写具体后果，不写「注意」这类空话 |

这两条是纯注解（`owl:AnnotationProperty`），不参与推理、不影响 SHACL 校验结果，
但会进能力目录（`mcp_server/capabilities.json` 的 `provenance.does_not_carry / misuse_consequence`），
被 `tools/asset_quality_card.py` 的「风险披露」维度直接读取。

补这两条的动因很具体：质量卡一开始给 12 个类打出 2.4–2.6 分、「风险披露 1 分」——
类的注释只说了「它是什么」，没说「它不是什么」，这是资产本身的欠账，不是评分脚本的问题。
补完后 12 个类 3.4–4.0 分，`doesNotCarry` / `misuseConsequence` 各 12 条、0 缺失。

改 `ontology.ttl` 后跑一次 `python tools\_annotate_ontology_classes.py --check` 可查有没有漏补。

## 校验

```powershell
python -m pip install rdflib pyshacl
python tools\validate_ontology.py
```

期望输出：

```
[PASS] 合规实例通过约束
[PASS] 违规实例被拦下
[PASS] 违规原因不少于 4 条
good conforms=True  bad conforms=False  bad violations=13
```

## 17 个特征是怎么来的（半自动）

```
python tools\gen_ontology_features.py          # 重新生成 features.ttl
python tools\gen_ontology_features.py --check  # 只检查是否与契约同步
```

分工是明确的：

- **机器**：从 MCP 真实响应里读 `feature_id` 与 `unit`，保证本体和工具永不失配；
- **人**：证据等级、作者脚本行号、聚合口径、依赖关节、符号约定。

这就是赛题里「半自动本体构建效率优势」那 25% 想看到的东西——不是让模型凭空生成本体，而是**契约驱动生成 + 人工补证据**，并且生成结果可 diff、可回滚。

## 关键设计决定

1. **符号约定单列成类**。作者脚本左侧取负、右侧不取负（`feat_extract_Ex2.m:26/27`），这不是笔误；本体里把「左负右正」显式建模，解释文案才不会左右颠倒。
2. **角度特征必须声明是否依赖竖直轴**。`verticalReferenceIndependent=false` 的特征只能做相对比较，这条写进 shapes，写文案时绕不过去。
3. **重复次数不建模成精确值**。MATLAB `findpeaks` 与 scipy `find_peaks` 在平台段不等价（同一段 6 vs 5），v1 只用于「是否完成 5 次」的二值判断。
4. **数据集必须声明 `captureMode`**。回放就是回放，`offline_replay` 与 `realtime` 分开，杜绝「暗示实时」。

## 阈值：本体怎么管「够不够格讲」

v1.1 之前，「+0.027° 不该当作偏离点」这条治疗师修正只写在注释里，工具照旧把它排进前 3 条——本体是文档，不是运行时。

现在它是属性：

```turtle
kimore:feature_torso_tilt_left_peak
    a kimore:Feature ;
    kimore:minReportableDifference 1.0 ;
    kimore:thresholdStatus "defined" ;
    kimore:thresholdBasis "c-0001：治疗师修正…" .
```

三个约定：

1. **按单位族分别定口径**：角度族（12 个 `degree` 特征）用绝对阈值 1.0°；长度族（3 个 `source_length_unit`）改用相对幅度 18% / 14.5% / 13%；计次族（2 个 `count`）没有数值阈值，状态写成 `defined_by_boolean`、模式 `thresholdMode "boolean"`，由 `repetition.*.completed_expected` 布尔标记判定（与要求次数硬比会误判）。
2. **没定就显式写 `undefined_pending_review`**，把「还没定」变成可校验的事实。`shapes.ttl` 第 9 节强制 `degree` 特征必须 `defined`，所以漏填会被校验拦下。
3. **语义写清楚：这是呈现阈值，不是临床阈值**。小于 1.0° 不等于没有差异，只表示这个数据集的分辨率不足以支撑把它当偏离点讲。

运行时读它：`mcp_server/ontology_thresholds.py` 用 rdflib 加载 `features.ttl`，`select_reportable()` 过滤但不重排（顺序权威仍在工具侧）。读不到就降级为「全部可报告」并标 `applied=false`，不会整体不可用。

**验证**：`python mcp_server/test_ontology_thresholds.py`（24 条断言）；
`python mcp_server/selfcheck.py --port 9700`（33 条，含阈值、相对幅度、布尔判定与能力目录断言）。

### 距离族三特征改成相对阈值（2026-12-07 已实施，criteria_version 1.2）

`hand_distance_median` / `shoulder_distance_median` / `hip_distance_median` 的单位是相机原始单位（`source_length_unit`），和角度族的「度」不在一个量纲上，用同一个 1.0 判绝对差值没有意义。上一版把它们留在 `undefined_pending_review`，代价是「什么都不能当偏离点讲」。

现在的口径是**按参照中位数的相对幅度**判定：

| 特征 | 阈值 | 依据 | 67 段中达到阈值的段数 |
|---|---|---|---|
| 手间距中位数 | 18% | Expert 组 \|Δ\|/参照 的 p90 = 18.1%，下取整 | 13/67 |
| 髋间距中位数 | 14.5% | Expert 组 p90 = 14.6%，下取整 | 16/67 |
| 肩间距中位数 | 13% | Expert 组 p90 = 13.3%，下取整 | 10/67 |

本体里写成 `kimore:minReportableDifference 18.0 ; kimore:thresholdMode "relative_percent"`，
`thresholdMode` 是新增注解属性（`sh:in ( "absolute" "relative_percent" "boolean" )`；`relative_percent` 只允许出现在 `source_length_unit` / `ratio` 上，`boolean` 只允许出现在 `count` 上，都由 shapes 卡住）。运行时由 `mcp_server/ontology_thresholds.py` 解释：绝对模式比 `|difference|`，相对模式比 `|difference| / |reference_value| * 100`。

为什么不用统一 5%：5% 只有 46/67、41/67 会带一项距离偏离（68.7% / 61.2%），已经低于 Expert 组自身的中位相对幅度（髋 5.9%、肩 6.5%）——等于把健康参照人群的正常波动判成偏离。按特征取 p90 后，三族都落在「约五分之一到四分之一的录制会讲到」这个量级。

**实施后必须知道的一件事（实测）**：这个改动对 `assess_exercise` 的输出**没有任何可见变化**。`select_reportable()` 按 criteria 顺序取前 3 项，而 67 段里每一段都有至少 5 项角度特征的 \|Δ\| ≥ 1.0°，距离族在 criteria 顺序里排在角度族之后，因此**永远不会进入前 3**。67 段回放实测：改前改后都是「每段 3 项偏离、全部来自角度族」。所以这次改动解决的是**口径完整性问题**（阈值表不再有 3 个悬空项，`query_criteria` 与 `explain_deviation` 能给出有依据的说法），不是报告内容变化。若要让距离族真正进入报告，改的不是阈值而是**选点规则**（例如按族配额），那才是会动分数的改动。

`repetition_count_left/right` 现在也收口了（2026-12-07）：状态 `defined_by_boolean` + `thresholdMode "boolean"`，依据写成「由 `repetition.*.completed_expected` 布尔标记判定（不设数值阈值）」——它们的判据是布尔，不存在「差值幅度」，所以仍然没有数值阈值，但**不再挂在待评审上**（`undefined_features` = 0）。布尔模式下 `Threshold.enforced` 为假、`select_reportable` 直接以 `judged_by_boolean_flag` 挡下（这两个特征本来就不参与偏离计算），不改变任何报告内容。

## 扩展到 Es3–Es5 的三步

1. 找到对应 `feat_extract_Ex3/4/5.m`，按同样方式定位行号；
2. 在 `tools\gen_ontology_features.py` 的 `METADATA` 里加条目，并在 `LABELS` 加中文名；
3. 重跑生成脚本 + `validate_ontology.py`，改 `exercise_Es3` 的 `version` 到 `1.0`。

每加一个动作，只需人写 17 行元数据，其余全自动——这是版本演进能持续的原因。

## 与智能体的衔接

智能体不直接读 ttl，而是通过 MCP：

- `query_criteria(exercise_id)` 返回判定标准时，带上 `has_source_line`（对应 `kimore:hasSourceLine`）；
- `explain_deviation` 返回的 `data.evidence[].reference` 对应 `kimore:ReferenceDistribution` 的分位；
- 治疗师修正落库时，先过一遍 shapes，不合规的修正不进入回归队列；
- `assess_exercise` 返回的 `data.deviation_rule` 就是本体阈值的自证：规则来源、口径版本（当前 1.2）、15 个阈值（12 个绝对 + 3 个相对）、2 个待定项。**阈值表与被抑制项的具体数值刻意不放进评估响应**——放进去模型就会复述，被审阅者判成「编造未给出的规则」，完整表只通过 `query_criteria` 给。

这样「本体」不是文档里的图，而是**卡在每一步前面的检查**。
