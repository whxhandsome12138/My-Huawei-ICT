# 知识图谱构建方案（评估口径图）

> 面向赛题三评分项③「算法创新性：低资源、差异化原创、半自动化本体构建效率优势明显」。
> 本文回答三个问题：这张图建了什么、怎么半自动建出来的、为什么它比手工维护口径更省。
> 所有数字都可在仓库里复算（命令写在每节末尾）。

## 1. 图的边界：这不是通用医学知识图谱

我们建的是一张**评估口径图（assessment-criteria graph）**，不是「腰痛知识图谱」。它只描述
「一次动作评估里，什么算什么、什么不算什么」，不描述疾病、不描述治疗。

| 维度 | 数量 | 说明 |
| :-- | --: | :-- |
| 类（`owl:Class`） | 12 | Exercise / Feature / Assessment / ReferenceDistribution / Deviation / Evidence / Plan / Skill / SignConvention / Dataset / LabelScheme / Tool |
| 对象属性 | 12 | 如 `hasDeviation`、`usesFeature`、`supportedBy`、`hasSignConvention` |
| 数据属性 | 20 | 如 `minReportableDifference`、`thresholdMode`、`featureId`、`unit` |
| 注解属性 | 2 | `doesNotCarry`（不承载什么）、`misuseConsequence`（误用后果） |
| 命名个体 | 14 | 5 个工具个体、4 条符号约定、5 个动作族等 |
| 特征（`kimore:feature_*`） | 17 | 12 个角度族 + 3 个长度族 + 2 个计次族 |
| SHACL 形状 | 9 | 9 个 `sh:targetClass`、37 个属性形状、8 段 SPARQL 约束 |
| 能力目录边 | 100 | 由本体派生，不是手写 |

规模刻意压得小：一张 12 类的图，团队三个人能在半天里读完并指出错处；
换成几百类的通用图谱，评审读不完，我们也维护不动。

> 复算：`python tools/validate_ontology.py`（打印 `good conforms=True / bad conforms=False / violations=13`）

## 2. 三条建模决策（每条都对应一次踩坑）

**决策一：结论只能挂在 `Assessment` 上。**
`Deviation`、`Evidence`、`Plan` 都不能独立存在，必须由某次 `Assessment` 派生。
理由：我们最早把「偏离项」当成一等实体到处传，结果同一条偏离在两个页面显示不同的参照值。
改成「唯一挂载点」后，`Assessment` 的 `owl:subClassOf` 直接约束了
`hasDataset minCardinality 1`，缺数据集来源的评估片段会被 SHACL 拦下。

**决策二：`Deviation` 明确「不承载诊断」。**
每个类都有一条 `kimore:doesNotCarry` 和一条 `kimore:misuseConsequence`，例如：

```turtle
kimore:Deviation
    rdfs:label "偏离项"@zh ;
    kimore:doesNotCarry "不承载异常判定、病因推断与治疗优先级；方向与幅度只描述与参照的差异。"@zh ;
    kimore:misuseConsequence "把偏离项读成「异常 / 病变」，或据此排治疗优先顺序，越过评估边界进入诊断。"@zh .
```

这不是装饰。能力目录的 `inspect_capability` 会把它返回给智能体，资产质量卡的
「风险披露」维度直接读这两条给分——12 个类的风险披露分从 1 涨到 4，靠的就是把
「不能做什么」写成机器可读的注解，而不是写在文档里靠人记。

**决策三：`Evidence` 必须能追到文件与行号。**
`Evidence` 的每条都带 `hasSourceLine`（脚本行号）或 `paperCitation`（论文页码）。
特征清单在 `docs/FEATURE_PROVENANCE.md` 里逐行对应，`features.ttl` 由生成器写入，
`selfcheck` 有一条断言检查「每个被报告的特征都有证据」。这条约束让我们在答辩时
能对任意一个数字说「它来自 `feat_extract_Ex2.m` 第 26 行」或「Capecci 2019 表 2」。

## 3. 半自动构建流水线

```
源材料（三处）                  生成器（可复算）              人工审（必做）        守门（自动）
──────────────                ─────────────────           ──────────────      ──────────────
criteria 17 特征 JSON   ─┐
论文定义（Capecci 2019）─┼─→  tools/gen_ontology_features.py ─→ 人工逐条核对 ─→ tools/validate_ontology.py
代码行号（.m 脚本）      ─┘        ↓ 0.06 秒                      ↓                （SHACL 9 形状 + 8 SPARQL）
                              ontology/features.ttl           corrections.jsonl      ↓
                                    ↓                                                  ↓
                        tools/gen_capabilities.py ──→ mcp_server/capabilities.json（14 工具 / 6 技能 / 17 特征 / 100 边）
                        tools/asset_quality_card.py ─→ docs/asset_quality_cards.md（49 资产的六维质量卡）
```

四个环节各自的职责：

1. **源材料不手抄进 ttl。** `features.ttl` 头部写着「由 `tools/gen_ontology_features.py` 生成，勿手改」。
   17 个特征的 `featureId / unit / evidenceLevel / paperCitation / hasSourceLine / aggregation /
   usesJoint / hasSignConvention / minReportableDifference / thresholdMode` 全在生成器的
   `METADATA`、`THRESHOLDS`、`THRESHOLD_MODE` 三张表里，改一处重跑一次即可。
2. **人工审是硬环节，不是可选项。** 生成器只保证「结构和来源一致」，语义对不对要人看。
   审出来的每条修正都写进 `ontology/corrections.jsonl`（当前 3 条：c-0001 角度族阈值 1.0°、
   左右符号约定、长度族改相对阈值），带 `id / 发现方式 / 结论 / 影响面` 四个字段。
3. **守门是自动的。** `validate_ontology.py` 用两份样例跑 SHACL：`examples_good.ttl` 必须
   `conforms=True`，`examples_bad.ttl` 必须 `conforms=False` 且命中 13 条违规。CI 里这一步是红的就合不进去。
4. **派生层不手写。** 能力目录（`capabilities.json`，74,069 B / 100 条边）、能力关系图
   （`docs/capability-graph.md`，Mermaid）、资产质量卡（47 个资产）都是从 ttl 与技能文件派生出来的，
   `--check` 模式会在 CI 里检查「派生文件是否过期」。

## 4. 效率：半自动到底省在哪（实测数字）

| 动作 | 手工维护（改造前） | 现在（半自动） | 实测依据 |
| :-- | :-- | :-- | :-- |
| 新增/修改 1 个特征的 10 个字段 | 改 `features.ttl` + `capabilities.json` + 质量卡 + 自检 4 处，约 15–25 分钟，且易漏 | 改生成器一张表 → 重跑 3 条命令 | `gen_ontology_features.py` **0.06 s**、`gen_capabilities.py --check` **0.06 s**、`asset_quality_card.py --check` **0.06 s** |
| 一致性校验（含 8 段 SPARQL） | 人工比对，无标准 | 一条命令 | `validate_ontology.py` **1.4 s**，good/bad 两样例 |
| 偏差能否被发现 | 靠人眼与记忆 | 改坏一个字段立刻红 | 负向测试：删 `doesNotCarry` → 13 条违规；改 `thresholdMode` 为非法值 → SPARQL 命中 |
| 派生文档是否过期 | 无概念 | CI 强制 | `gen_capabilities.py --check` 与 `asset_quality_card.py --check` 均返回非 0 |
| 17 个特征的证据链 | 散落在论文与代码里 | 生成时写入 `hasSourceLine`/`paperCitation`，逐行对应 `FEATURE_PROVENANCE.md` | `docs/FEATURE_PROVENANCE.md`（17 特征 × 脚本行 × 论文） |

一句话：**把「知识」放进一张可复算的表，而不是放进三个文件的手工同步里**。
这也解释了为什么从 v54 到 v78、阈值改过 5 次、特征口径改过 3 次，
能力目录与质量卡从来没有和本体不一致过——它们不是手写的。

> 复算：`python tools/gen_ontology_features.py && python tools/gen_capabilities.py --check && python tools/asset_quality_card.py --check`

## 5. 图怎么被用起来（不是建完就放着）

三处真实消费：

1. **能力目录检索。** `search_capabilities` / `inspect_capability` 两个 MCP 工具读
   `capabilities.json`，它的 `class.*` 条目与 `edges` 全部来自本体。智能体被要求
   「先查目录再回答」，实测一次问答里会连调 1 次检索 + 2–3 次 inspect。
2. **阈值判定。** `ontology_thresholds.py` 运行时加载 `features.ttl`：12 个角度族用绝对 1.0°、
   3 个长度族用相对幅度（18% / 14.5% / 13%）、2 个计次族用布尔标记。
   **阈值不在代码里，在本体里**——这就是「本体接运行时」。
3. **关系图。** `docs/capability-graph.md` 由 `capabilities.json` 的 100 条边生成，
   答辩时可以直接说「17 个特征都挂在 Feature 类下，被 Deviation 引用，由 Evidence 支撑」。

## 6. 演进：图是长出来的，不是一次画完的

- `ontology/EVOLUTION_v1_v2.md` 记录 v1 → v2 的结构变化（类边界注解、阈值模式）。
- `ontology/corrections.jsonl` 记录每条人工修正的来历，可追溯到具体发现方式（评测判语 / 论文复核 / 代码对拍）。
- `criteria_version` 从 1.0 走到 **1.2**：1.1 加「角度族 1.0°」，1.2 加「长度族相对幅度 + 计次族布尔」。
  每次升版都伴随一次全量回归（v59 / v74 / v75），并在 `docs/EVOLUTION.md` 留痕。

## 7. 已知不足（写清楚比藏起来强）

1. **本体没有进向量检索。** 知识库是文档块检索，本体是结构化文件；「为什么这个特征用相对阈值」
   这类问题靠 `ONTOLOGY_README.md` 的文档块，不靠图查询。
2. **类边界注解是自然语言。** `doesNotCarry` 现在是中文字符串，机器只能判「有没有」，判不了「对不对」。
3. **SHACL 只覆盖 9 个类。** `ReferenceDistribution`、`LabelScheme`、`Tool` 还没有形状约束。
4. **没有推理机。** 不做 OWL 推理（没引 HermiT/ELK），所有约束都是 SHACL 校验，够用但不完备。
5. **人工审仍是瓶颈。** 生成器把「写」的成本降到近零，但「审」的成本还在人身上；
   当前 17 个特征还能逐条读，扩到 100 个就必须引入抽样审 + 双人复核。

## 8. 一页数字（答辩可直接引）

| 指标 | 数值 |
| :-- | --: |
| 类 / 对象属性 / 数据属性 / 注解属性 | 12 / 12 / 20 / 2 |
| 命名个体 | 14 |
| 受约束特征 | 17（12 角度 + 3 长度 + 2 计次） |
| SHACL 形状 / 属性形状 / SPARQL 约束 | 9 / 37 / 8 |
| 能力目录条目 / 关系边 | 49（14+6+17+12）/ 100 |
| 生成耗时 | 0.06 s（特征）/ 0.06 s（目录）/ 0.06 s（质量卡） |
| 一致性校验耗时 | 1.4 s，bad 样例必命中 13 条违规 |
| 人工修正记录 | 3 条（c-0001 起） |
| criteria 版本 | 1.2 |