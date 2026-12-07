# 提交物清单（赛题三 · 初赛）

> 用途：把「这次要交什么、每件在哪、怎么验证」写成一张表，交给写文档的人直接取值、交给评审直接复核。
> 生成时间 2026-12-07，对应线上智能体 **v78**（随访账本）。
> 所有体积与哈希都可在仓库里用一节命令复算。

## 1. 赛题要求的两件材料

赛题只要求两样，其余都是附件：

| 要求 | 我们交什么 | 内容来源（写作时直接取） |
| :-- | :-- | :-- |
| ① 开发设计文档（Word） | 由 A 汇总的 Word，六章：项目概述 / 整体方案 / **知识图谱构建方案** / 智能体构建 / 原始数据 / 数据处理 | 知识图谱章 → [`docs/KG_CONSTRUCTION.md`](KG_CONSTRUCTION.md)；原始数据与处理 → [`docs/cohort_67.md`](cohort_67.md) + [`docs/FEATURE_PROVENANCE.md`](FEATURE_PROVENANCE.md)；方案与架构 → [`docs/ARCHITECTURE.md`](ARCHITECTURE.md)、[`docs/DEVIATION.md`](DEVIATION.md)；配图 → [`docs/A_配图清单与文档大纲.md`](A_配图清单与文档大纲.md) + [`docs/figures/`](figures) 21 张 |
| ② Nexent 智能体整体设计说明 | [`docs/PLATFORM_AGENT.md`](PLATFORM_AGENT.md) 的六节：模型信息 / 工具信息 / 知识库信息 / 调用关系图 / 调试迭代经验 / 示例问答 | 模型与工具 → 本文 §3；知识库 → §4；调用关系 → `GET /api/agent/call_relationship/3`（3 条关系，depth 1）；迭代经验 → [`docs/EVOLUTION.md`](EVOLUTION.md)、[`docs/EVALUATION.md`](EVALUATION.md) 5.x；示例问答 → 平台对话截图（需现拍，见 §6） |

## 2. 机器可读附件（评分项里「并附 json / MCP 文件说明」）

| 附件 | 路径 | 体积 | sha256 前 12 位 |
| :-- | :-- | --: | :-- |
| 智能体配置包（agent.json + 6 技能） | [`agent/dist/聊愈有方-agent-配置包.zip`](../agent/dist/聊愈有方-agent-配置包.zip) | 60,904 B / 25 条目 | `4a9df9af0f10` |
| 能力目录（12 类 / 17 特征 / 14 工具 / 6 技能 / 100 条边） | [`mcp_server/capabilities.json`](../mcp_server/capabilities.json) | 74,069 B | `f0b1824f4156` |
| 本体（类与属性） | [`ontology/ontology.ttl`](../ontology/ontology.ttl) | 18,986 B | `7ff42b2acf53` |
| 特征实例（17 个，含阈值与符号约定） | [`ontology/features.ttl`](../ontology/features.ttl) | 16,537 B | `34adb5a333d3` |
| SHACL 约束（9 形状 / 37 属性形状 / 8 段 SPARQL） | [`ontology/shapes.ttl`](../ontology/shapes.ttl) | 15,622 B | `14dc428876dc` |
| 能力关系图（Mermaid，由目录生成） | [`docs/capability-graph.md`](capability-graph.md) | — | — |
| 安装回执（四级验证，24 项） | [`release/install_receipt.json`](../release/install_receipt.json) | 4,783 B | `fc8ecde3e3a4` |
| 多模态串链证据（四步 16 项断言） | [`release/multimodal_chain.json`](../release/multimodal_chain.json) | 3,064 B | `8fe85885598e` |

6 个技能包（上传到 Nexent 用同版）：

| 包 | 体积 | sha256 前 12 位 |
| :-- | --: | :-- |
| `skills/dist/S1.zip`（接诊与边界） | 5,210 B | `2fb804a652c1` |
| `skills/dist/S2.zip`（评估与解释） | 9,755 B | `2f0340650429` |
| `skills/dist/S3.zip`（计划与对比） | 2,943 B | `79b4deb4a057` |
| `skills/dist/S4.zip`（随访趋势） | 4,334 B | `09be8e5a83df` |
| `skills/dist/S5.zip`（人工覆盖） | 2,896 B | `802481100ebe` |
| `skills/dist/S6.zip`（素材质检） | 5,397 B | `e83db0eccdef` |

### 2.1 反馈飞轮数据集（`release/dataset_v1/`）

| 文件 | 条数 | 说明 |
| :-- | --: | :-- |
| `records.jsonl` | 67 | 每条 = 一个样本：帧级质量、17 项特征、3 条呈现偏离项、三项分数与满分标记 |
| `feedback.jsonl` | 0 | 康复师采纳/驳回（接口与校验已上线，尚无真实反馈） |
| `corrections.jsonl` | 3 | 本体修正条目 |
| `evolution.jsonl` | 27 | 版本演进与裁决（retain / rollback / inconclusive） |
| `datasheet.md` | — | 动机、组成、采集与预处理、用途、七条限制、隐私与许可 |
| `MANIFEST.json` | — | 每个文件的体积与 sha256、四个来源文件的指纹 |

生成命令 `python tools/build_dataset_v1.py`，CI 用 `--check` 防漂移；
人群分布 Expert 14 / NotExpert 22 / BackPain 8 / Stroke 8 / Parkinson 15，
偏离项按族 angle 175 / length 26。**它是审计与回归用的记录集，不是训练集。**

## 3. 模型与工具（写「整体设计说明」直接抄）

**模型（6 个在用 + 1 个待用）**

| 用途 | 模型 | 备注 |
| :-- | :-- | :-- |
| 主对话 | `deepseek-v4.1-flash-1017`（vlm 同款另挂一个条目专做图片理解） | 华为云 MaaS 端点 |
| 向量 | `BAAI/bge-m3` | 知识库检索 |
| 重排 | `BAAI/bge-reranker-v2-m3` | 检索重排（当前 A/B 无差异，不宣称收益） |
| 视频 | `Qwen/Qwen3-Omni-30B-A3B-Captioner` | 采集质检的视觉兜底 |
| 音频 | 同上（vlm4 槽位） | 语音描述，不做诊断 |
| 语音识别（待用） | `qwen-audio-3.1-realtime-plus` | 已建为 `#11`、`STT_ID=11`、healthcheck 通过；平台 `/voice/connectivity` 仍 503，文本输入完全可用 |

**工具（14 个，全部在能力目录里可检索）**

| 服务 | 工具 | 干什么 |
| :-- | :-- | :-- |
| `kimore_eval`（MCP，9700） | `list_samples` / `assess_exercise` / `explain_deviation` / `query_criteria` / `plan_session` | 评估内核：算 17 项特征、判偏离、给证据、比两次 |
| 同上 | `search_capabilities` / `inspect_capability` | 能力目录：先查有什么、再查怎么用 |
| 同上 | `record_assessment` / `subject_history` | 随访账本：记账本、看趋势（去标识、幂等） |
| `capture_quality`（MCP，9702） | `check_video_capture` / `check_image_posture` / `dual_report` | 采集质检（943 与 942 同一张门槛表）与双份报告 |
| 平台内置 | `analyze_image` / `analyze_video` / `analyze_audio` / `knowledge_base_search` | 多模态描述与知识库检索 |

主智能体绑定 12 个（`[40,41,42,43,48,49,50,51,19,3,5,2]`），子 6 绑 3 个采集工具，子 7 绑 3 个规划工具。

## 4. 知识库

- 索引 `1-c2ddf4f406984294b2dcaf41137919d2`，**8 个文件 / 99 个片段**，全部 `COMPLETED`，绑定 agent 3。
- 文件：`draftKIMORE.pdf`（65 块）、`FEATURE_PROVENANCE.md`（8）、`ONTOLOGY_README.md`（6）、`COHORT_67_1.md`（5）、`DEVIATION.md`（5）、`LABELS_AND_REFERENCE.md`（4）、`RETRIEVAL.md`（4）、`ERROR_CODES.md`（2）。
- 检索验收与失败分析见 [`docs/RETRIEVAL.md`](RETRIEVAL.md)：7 条问题 top-3 命中 6/7，延迟 253–636 ms；重排 A/B 无差异。
- 更新方式：`python tools/upload_kb_docs.py <文件>`，改过的同名文件要 `--rm` 后重传（旧块不会自动失效）。

## 5. 四评分项 → 证据位置

| 评分项（各 25%） | 我们的证据 | 在哪 |
| :-- | :-- | :-- |
| ① 编排与 MCP/Skill 深度集成 | 14 工具 / 6 技能 / 100 条边的能力目录；主 + 2 子智能体调用关系；技能渐进式披露（SKILL.md + 11 份 references） | `capabilities.json`、`docs/ARCHITECTURE.md`、`skills/` |
| ② 资产激活业务价值 | 398 个场景 → 67 段唯一标签；数据漏斗 80/77/76/72/67；决策溯源到脚本行与论文页（[`docs/CAPABILITY_ENABLEMENT.md`](CAPABILITY_ENABLEMENT.md) 五条路径逐条给证据）；**跨文档多跳实测 4/4 在 top-3 内凑齐两份文档**（1 条需两步检索） | `docs/cohort_67.md`、`docs/FEATURE_PROVENANCE.md`、`docs/DEVIATION.md`、`docs/RETRIEVAL.md` §9 |
| ③ 算法创新性 | 半自动本体构建（生成 0.06 s / 校验 1.4 s / 13 条违规必抓）；相对阈值 18/14.5/13%；族配额选点 | `docs/KG_CONSTRUCTION.md`、`ontology/`、`docs/ONTOLOGY_*` |
| ④ 交互与能力沉淀 | 双份报告（康复师版 / 居家版）；复核页采纳驳回入账；随访排期；进化日志 27 条含 2 次回滚 | `capture_mcp/`、`tools/therapist_review.py`、`evolution/`、`docs/EVOLUTION.md` |

## 6. 示例问答截图怎么拍（评委要看「真跑过」）

1. 浏览器开 `https://127.0.0.1:3443/zh`（首次导入 `deploy/tls/server.cer`），用 DEV 账号登录租户 `ict-team`。
2. 依次发这三条，各截一张（含工具调用卡片）：
   - `用 Es2-467acf3acb6a8191d6ef 看一下这次评估，重点说偏离项和依据`
   - `为什么距离族用相对阈值而不是 1.0 度？`
   - `帮我看看 Es2-fbab3ba3e46a4ea94233 这次，两次之间有没有可比性`
3. 截图要求：卡片标题、工具名、关键数字都要在画面里；不要裁掉右侧。

## 7. 自检（评委/队友复算）

```powershell
cd <仓库根>
python mcp_server/selfcheck.py --port 9700        # 期望 38 PASS / 0 FAIL
python tools/install_receipt.py                   # 期望 24/24，四级全 passed
python tools/gen_capabilities.py --check          # 期望 up to date, edges=100
python tools/asset_quality_card.py --check        # 期望 up to date, 49 资产 均分 3.74
python tools/validate_ontology.py                 # 期望 good True / bad False / violations 13
```

## 8. 刻意不随提交物打包的东西

| 不打包 | 原因 |
| :-- | :-- |
| KIMORE 原始数据集（1.9 GB CG + 1.7 GB GPP） | 版权归原作者，走 GitHub Release `data-v1.0` 单独下载（已获再分发授权，见 `NOTICE`） |
| `capture_mcp/models/*.task`（MediaPipe 权重） | 体积与许可分开管理，按 `capture_mcp/models/README.md` 自行下载 |
| `mcp_server/data/history.db`（随访账本） | 内含演示记录，属运行时数据，不入包 |
| `deploy/tls/server.key` | 私钥，`.gitignore` 排除，证书随部署现场生成 |
| 评测原始 task（67 份长回答） | 已在 `eval/platform_eval_v*.json` 里，按需引用不重复打包 |