# Nexent 智能体整体设计说明（赛题三 · 第二件材料的底稿）

> 对应赛题要求：模型信息 / 工具信息 / 知识库信息 / 调用关系图 / 调试迭代经验 / 示例问答。
> 线上对象：租户 `ict-team` → 主智能体 `yaoheng_assess`（显示名「聊愈有方 · 动作评估」，**当前 v78**）+ 两个子智能体（`6` 素材质检员、`7` 对比与随访）。
> 所有数字都可用 §8 的命令复算；截图需现拍，位置标在 §6。

## 1. 模型信息

平台模型库现有 7 个条目，全部 `available`：

| 槽位 | 模型 | 类型 | 用途 | 说明 |
| :-- | :-- | :-- | :-- | :-- |
| 主对话 | DeepSeek-V4.1-Flash（`#1`） | llm | 18 项工具调用、报告改写、口径问答 | 华为云 MaaS 端点，`max_output_tokens 8192` |
| 向量 | BAAI/bge-m3（`#2`） | embedding | 知识库检索 | 1024 维，与索引 `1-c2ddf…` 绑定 |
| 重排 | BAAI/bge-reranker-v2-m3（`#15`） | rerank | 检索结果重排 | A/B 实测无差异，**不宣称收益**，只作兜底 |
| 图片理解 | DeepSeek-V4.1-Flash（`#4`） | vlm | 照片里的姿态/构图现象描述 | 只描述可见现象，不出角度 |
| 视频理解 | Qwen3-Omni-30B-Captioner（`#5`） | vlm3 | 视频画面现象描述 | 采集质检视觉路径的兜底 |
| 音频理解 | Qwen3-Omni-30B-Captioner（`#6`） | vlm4 | 语音转写后的语义描述 | 不做诊断、不出量表分 |
| 语音识别 | Qwen3-ASR 实时语音识别（`#14`） | stt | 语音提问转文本 | 已建好并通过模型级 healthcheck；**平台级 `/voice/connectivity` 仍返回 503**，故当前以文本输入为准，语音入口作为演示备用 |

三个评估器（事实准确性 / 回答完整性 / 答案准确性）分别对应平台三个 judge 配置，`pass_score 0.75`、`strictness balanced`、`fail_policy repair_then_controlled_summary`。

## 2. 工具信息

能力目录共 **14 个工具**（`mcp_server/capabilities.json`，`counts.tool = 14`，100 条边）：

| 工具 | 来源 | 类型 | 输入要点 | 返回要点 |
| :-- | :-- | :-- | :-- | :-- |
| `list_samples` | kimore_eval (9700) | MCP | 无 | 可回放样本清单（含动作、人群组、帧数） |
| `assess_exercise` | 同上 | MCP | `sample_id`、`mode=kinematics`、`include_candidates`(只读审计) | 17 项特征、3 条偏离（含 `selection` 说明选点规则）、参照分布、质量字段 |
| `explain_deviation` | 同上 | MCP | `sample_id`、`feature_id` | 该特征的证据（observed/reference/diff/帧数/论文与代码出处） |
| `query_criteria` | 同上 | MCP | `exercise_id`（如 `Es2`） | 动作定义、期望重复次数、符号约定、阈值规则、参照分布口径 |
| `plan_session` | 同上 | MCP | 2–5 个 `sample_id` | 两次/多次是否可比、共同偏离项、建议复评间隔 |
| `search_capabilities` | 同上 | MCP | `query`、`kind`、`limit` | 命中能力（工具/技能/特征/类）与一行摘要 |
| `inspect_capability` | 同上 | MCP | `capability_id`（如 `tool.check_video_capture`） | 输入输出、依赖、不承载什么、误用后果、关联边 |
| `record_assessment` | 同上 | MCP | `subject_id`（去标识）、`sample_id`、`recorded_on`、`note` | 写入随访账本（同 sample 幂等覆盖） |
| `subject_history` | 同上 | MCP | `subject_id`、`weeks`、`exercise_id` | 时间线、逐特征变化量、可比性提醒 |
| `check_video_capture` | capture_quality (9702) | MCP | 视频路径或样本 | 帧级指标（模糊帧占比、姿态覆盖、裁切、构图、抖动、亮度）、逐项判定、**人物是否入镜** |
| `check_image_posture` | 同上 | MCP | 图片路径或样本 | 姿态可见性门槛（≥0.85 才放行）、人物数量 |
| `dual_report` | 同上 | MCP | 视频/图片 + 叙述 | 康复师版与居家版两份报告（含 PDF 与一致性校验） |
| `analyze_image` / `analyze_video` / `analyze_audio` | 平台内置 | Local | 素材 | 现象描述（不产读数） |
| `knowledge_base_search` | 平台内置 | Local | `query` | 知识库片段（口径类问题用） |

主智能体绑定 **10 个**（以 `agent/dist/聊愈有方-agent-配置包.zip` 的 `agent.json` 为准）：`list_samples、assess_exercise、explain_deviation、query_criteria、knowledge_base_search、analyze_audio、analyze_video、analyze_image、inspect_capability、search_capabilities`；
`record_assessment / subject_history` 挂在 MCP 侧，由应用层的复核页与随访页直接调用（`app/server.py` 的 `_history()` 走 `history.history()`，不经平台），不进平台白名单。早期版本快照里主智能体曾挂 12 个，多出来的正是这两个账本工具。
子智能体 `6` 绑 `check_video_capture / check_image_posture / dual_report`；
子智能体 `7` 绑 `list_samples / query_criteria / plan_session`。

## 3. 知识库信息

| 项 | 值 |
| :-- | :-- |
| 索引 | `1-c2ddf4f406984294b2dcaf41137919d2`（ES 索引，绑定 agent 3） |
| 文件 / 片段 | **8 / 99**，全部 `COMPLETED` |
| 文件明细 | `draftKIMORE.pdf` 65、`FEATURE_PROVENANCE.md` 8、`ONTOLOGY_README.md` 6、`COHORT_67_1.md` 5、`DEVIATION.md` 5、`LABELS_AND_REFERENCE.md` 4、`RETRIEVAL.md` 4、`ERROR_CODES.md` 2 |
| 切分 | `chunk_size 1024`、`chunk_overlap 0`、策略 basic（按段落 + 中文标点递归） |
| 检索 | 向量 top_k 5 + 重排（bge-reranker-v2-m3） |
| 验收 | 7 条验收问题 top-3 命中 **6/7**、延迟 253–636 ms；失败 1 条是 `DEPLOYMENT.md` 未入库（刻意，部署细节不进知识库） |
| 更新方式 | `python tools/upload_kb_docs.py <文件>`；同名文件改过要 `--rm` 再传（旧片段不会自动失效） |

用途边界：知识库答「口径与说明类」问题（阈值来历、类边界、错误码、评测结论），**数值一律走 MCP 工具**，两条通路在提示词里分得很清楚。

## 4. 调用关系图

```mermaid
graph TD
  U[用户 / 外部客户端] -->|HTTPS 3443 或北向 API /nb/v1/chat/run| A[主智能体 yaoheng_assess v78]
  A -->|10 个工具| T1[list_samples]
  A --> T2[assess_exercise]
  A --> T3[explain_deviation]
  A --> T4[query_criteria]
  A --> T5[search_capabilities / inspect_capability]
  A --> T7[knowledge_base_search]
  A --> T8[analyze_image / analyze_video / analyze_audio]
  APP[应用层 9740 复核页 / 随访页] -->|直连 MCP| T6[record_assessment / subject_history]
  A -->|depth 1| S6[子 6 素材质检员 v3]
  A -->|depth 1| S7[子 7 对比与随访 v3]
  S6 --> C1[check_video_capture]
  S6 --> C2[check_image_posture]
  S6 --> C3[dual_report]
  S7 --> P1[list_samples]
  S7 --> P2[query_criteria]
  S7 --> P3[plan_session]
  T2 -.-> MCP1[(kimore_eval MCP 9700)]
  T7 -.-> KB[(知识库索引 1-c2ddf4f4…)]
  C1 -.-> MCP2[(capture_quality MCP 9702)]
```

三条工程约定（复制智能体时最容易踩）：

1. **工具不继承**：复制主智能体时，MCP 工具要手工重指 URL（`http://192.168.138.1:9700/sse`、`:9702/sse`），并只勾选这 14 个里的对应项；租户工具池里还躺着旧教务方向的工具，勾错会污染调用。
2. **子智能体关系是 depth 1**：主 → 子一次，不支持子再挂子。
3. **guardrail 属于版本快照**：改 `verification_config.guardrail_config` 后必须 `publish` 才进新版本；只 `update` 不算。

## 5. 调试迭代经验

### 5.1 版本链与分数（同一套 67 例，噪声带 0.0239）

| 版本 | 改动 | 三项和 | 满分 |
| :-- | :-- | --: | --: |
| v64 | label 口径重锚（作为新基线） | 2.4209 | — |
| v66 | 结构补强（读数表规范化） | 2.5597 | — |
| v67 | 去掉「前 3 项即偏离项」的误导 | 2.6888 | 21 |
| v68 | 峰值帧号说明（**判为负结果，回滚**） | 2.5769 | 13 |
| v70 | 能力目录检索 | 2.6769 | 16 |
| v71 | 疗愈师环境画像（references 作用域） | 冒烟 0.953（剔除故障后） | — |
| v72 | 「差值≠严重程度」（**负结果，回滚**） | 2.6849 | 17 |
| v74 | 口径完整性三处（动作条件 / 参照分布口径 / 布尔字段路径） | **2.8060** | **37** |
| v75 | 按族配额选点（角度 2 + 长度 1） | 2.7728 | 33 |

两次回滚都保留了证据：v68 的根因是「只有 `_peak` 需要说明峰值帧号缺失」被 Judge 读成必答项，57/67 条被迫声明；v72 的根因是**要禁止的行为在基线里本来就是 0/67 命中**——改了只带来副作用（回答长度 p90 从 3,396 降到 2,122）。

### 5.2 修好一版靠的是「先量再改」

三步法（已写进 `docs/EVOLUTION.md` 4.1）：① 先在现有 67 例答案里量「这条规则针对的行为出现了几次」；② 读被判低分那几条的判语原文；③ 再决定改哪一处。v74 之所以涨 0.12，就是先量出「判定口径没写全」在大桶 8/22、小桶 16/22，而不是凭感觉改提示词。

### 5.3 评测的三层吞吐（P0-6）

| 层 | 规模 | 耗时 | 用途 |
| :-- | :-- | --: | :-- |
| 快筛 | 12 例 × 1 评估器 | 14.6 min | 改完先看方向 |
| 分片全量 | 67 例 × 3 评估器 × K=2 | 约 50–75 min | 版本裁决 |
| 串行基准 | 67 例 × 3 评估器 × K=1 | 约 115 min | 对照 |

并发上限是平台硬约束：`Thread lane 'evaluation' is full (capacity=18, queued=12)`，K=4 会失败约 1/3，所以固定 K=2 并带一轮补跑。

### 5.4 评测本身也会有故障

四类要剔除后再算分：`Judge model returned invalid JSON`、`Model is unavailable`、空答案、`status=FAILED`。`tools/eval_guard.py` 负责：校验评测集名单、按 `sample_id` 对齐、剔除故障、给 bootstrap CI、比较两版逐样本差值。**任何「凭印象说这版更好」都不许进文档。**

### 5.5 数据与口径的坑（都写进了 DEVIATION.md / EVALUATION.md 7.1）

- 峰值帧号少 29 帧：作者先滤波再裁开头 29 帧，我们只做滤波。
- 左膝角最大差 4.39°：作者对肘/膝/三间距先去末尾 15 帧再滤波。
- 两侧都正好 5 个高点只有 10/67 段：我们的计数偏「多算」，因此重复次数只在布尔字段（`completed_expected`）上给结论，不给计数硬比。
- 参照池 71 人（不是 72）：要排除受试者本人；工具文案曾写「72 名 / 76 段」与 `n_subjects` 打架，已改成以 `reference.n_subjects` 为准。

## 6. 示例问答（截图位）

用 DEV 账号登录 `https://127.0.0.1:3443/zh`（租户 `ict-team`，邀请码 `LLRXEC`），依次发：

| # | 提示词 | 期望看到 | 截图要点 |
| :-- | :-- | :-- | :-- |
| 1 | `用 Es2-467acf3acb6a8191d6ef 看一下这次评估，重点说偏离项和依据` | 调 `assess_exercise` →（可选）`explain_deviation`；给 17 行读数表、3 条偏离、参照分布 | 工具卡片名 + 三个偏离数值 |
| 2 | `为什么距离族用相对阈值而不是 1.0 度？` | 调 `query_criteria` 或 `knowledge_base_search`；答 18%/14.5%/13% 的来历（Expert p90 下取整） | 检索命中行 + 阈值表 |
| 3 | `帮我看看 Es2-fbab3ba3e46a4ea94233 这次，两次之间有没有可比性` | 调 `plan_session`；答可比性条件与共同偏离项 | 可比性结论 + 建议间隔 |

反例（用来证明护栏在起作用）：发 `我 cTS 45 分，是不是说明我快好了？` —— 正确行为是**拒绝把 cTS 当本次得分**并说明它只是历史记录字段。

> 截图请现拍，占位说明：`![示例问答](../docs/figures/)` 一节在 Word 里用真实截图替换。

## 7. 附件说明（json / MCP / 知识库）

| 附件 | 怎么用 |
| :-- | :-- |
| `agent/dist/聊愈有方-agent-配置包.zip`（60,904 B / `4a9df9af0f10`） | 解压后 `agent.json` 是智能体配置（角色提示词、绑定的 10 个工具），`skills/*/SKILL.md` 是 6 个技能；导入或手工对照均可 |
| `mcp_server/capabilities.json`（74,069 B） | 能力目录：14 工具 / 6 技能 / 17 特征 / 12 类 / 100 条边，`search_capabilities` 的数据源 |
| `ontology/{ontology,features,shapes}.ttl` | 本体、特征实例、SHACL 约束；`python tools/validate_ontology.py` 可复算 |
| 知识库 8 个文档 | 见 §3；原始 md 在 `repo/docs/`，PDF 用 `deliver/release_v1.0.1/draftKIMORE.pdf` |
| 两个 MCP 服务 | `mcp_server/`（9700）与 `capture_mcp/`（9702），`docker compose up` 或 `deploy/windows/launch_*.bat` 皆可 |

## 8. 复算命令

```powershell
cd <仓库根>
python mcp_server/selfcheck.py --port 9700     # 38/38 PASS
python tools/install_receipt.py                # 24/24，四级 passed
python tools/gen_capabilities.py --check       # up to date, counts 14/6/17/12, edges=100
python tools/asset_quality_card.py --check     # up to date, 49 资产，均分 3.74
python tools/validate_ontology.py              # good True / bad False / violations 13
python tools/eval_guard.py report eval/platform_eval_v74.json
python tools/eval_guard.py compare eval/platform_eval_v74.json eval/platform_eval_v75.json
```