# 知识库检索验收（`liaoyudocs`，kb-m3 1024 维 + 重排）

> 对应任务清单 **C4** 的收尾项。演示前自查用；结论可直接引用到文档第 6 章（智能体构建）。
> 索引 `1-c2ddf4f406984294b2dcaf41137919d2` · **8 个文件 / 99 块**（2026-12-07 12:25 复核；同一天两次重灌会让块数在 98–100 之间浮动） · 向量模型 `BAAI/bge-m3` · 重排 `BAAI/bge-reranker-v2-m3`

## 1. 结论

| 指标 | 结果 |
|---|---|
| top-3 命中率 | **6/7**（Q7 为设计错误，见 §5） |
| top-1 命中率 | **6/7**（去重前 4/7） |
| 检索延迟 | min 253 ms / 中位 326 ms / max 636 ms |
| 重排是否可观测 | **否**——开/关两版排位与首位分逐位相同，该端点不走重排，见 §3 |
| 同主题干扰 | **已消除**——§6 第 1 条已按「内容层去重」处理，Q4/Q5 由第 3 位升至第 1 位 |

对手不需要知道「重排」这个词，只需要知道：**问口径类问题，知识库能召回正确文档；但同主题的两份文档会互相干扰**。

## 2. 逐条结果（内容去重后，2026-12-01）

| # | 问题 | 期望文档 | 排位 | 首位分数 | 去重前排位 |
|---|---|---|---|---|---|
| Q1 | `torso_tilt_left_range 37.489` 是怎么算出来的？ | DEVIATION.md | **1** | 0.7000 | 1 |
| Q2 | 374 个有效组合是怎么变成 371 的？ | COHORT_67_1.md | **1** | 0.9074 | 1 |
| Q3 | 样本编号不存在时应该怎么回答？ | ERROR_CODES.md | **1** | 0.5000 | 1 |
| Q4 | 重复次数怎么判断是否达标？ | LABELS_AND_REFERENCE.md | **1** | 0.9533 | 3 |
| Q5 | 质量位 partial 的样本能不能出结论？ | LABELS_AND_REFERENCE.md | **1** | 1.0000 | 3 |
| Q6 | 参照中位数是几个人算出来的，能不能叫临床常模？ | LABELS_AND_REFERENCE.md | **1** | 0.9196 | 1 |
| Q7 | 回放数据的来源是什么，会不会被当成实时数据？ | DEPLOYMENT.md | 未命中 | — | 未命中 |

> 「内容去重」指 §6 第 1 条的处理：把「重复次数」与「质量位 partial」两段话从 `ERROR_CODES.md` 移到 `LABELS_AND_REFERENCE.md`，`ERROR_CODES.md` 只保留错误码与状态话术、末尾给出「本页不覆盖」索引。改完重灌两个文档，Q4、Q5 从第 3 位升到第 1 位。

## 3. 重排没有可观测效果（A/B 对照）

分数恒等于 `0.7 × accurate + 0.3 × semantic`（Q2 验算 `0.7×0.895 + 0.3×0.977 = 0.9197`），响应体里**没有 rerank 字段**，`score_details` 只有 `accurate` / `semantic` / `retrieval_highlight_terms` 三项。

为排除「只是没看出来」，由归属账号在「知识库检索配置」里切换重排开关，同一组 7 条问题各跑一遍（重排开：agent v17；重排关：agent v18，`rerank: false` 已复核）：

| # | 期望文档 | 重排开 | 重排关 | 排位变化 |
|---|---|---|---|---|
| Q1 | DEVIATION.md | 1（0.7000） | 1（0.7000） | 无 |
| Q2 | COHORT_67_1.md | 1（0.9197） | 1 | 无 |
| Q3 | ERROR_CODES.md | 1（0.5000） | 1 | 无 |
| Q4 | LABELS_AND_REFERENCE.md | 3（首位 ERROR_CODES 0.9957） | 3（首位 ERROR_CODES **0.9957**） | 无 |
| Q5 | LABELS_AND_REFERENCE.md | 3（首位 ERROR_CODES 0.9968） | 3（首位 ERROR_CODES **0.9968**） | 无 |
| Q6 | LABELS_AND_REFERENCE.md | 1（0.9308） | 1（**0.9308**） | 无 |
| Q7 | DEPLOYMENT.md | 未命中 | 未命中 | 无 |

**结论：排位零变化，首位分逐位相同（0.9957 / 0.9968 / 0.9308 完全一致）**，延迟也同量级（开 211–394 ms，关 182–416 ms）。→ **`/api/indices/search/hybrid` 这个知识库管理端点不经过重排**；`enable_rerank` 只可能在智能体检索链路里起作用，而该链路无法从 API 侧观测分数（只能看召回了哪份文档）。

对外口径：

> 检索采用混合检索（精确 + 语义）；重排在知识库管理端点无可观测效果，智能体链路的重排收益未做对照，**不宣称重排收益**。

## 4. 智能体侧表现（`/api/agent/run`）

| 问题 | 耗时 | 是否触发知识库 | 回答长度 |
|---|---|---|---|
| A1 37.489 怎么算 | 9.0 s | 否（直接调 MCP 取数） | 614 字 |
| A2 重复次数怎么判断 | 26.7 s | 否 | 644 字 |
| A3 质量位 partial 能不能出结论 | 34.7 s | **是**（召回 ERROR_CODES.md） | 505 字 |

智能体**按需**检索：能给数值的问题直接走 MCP，只有「怎么判断/能不能」这类口径问题才查知识库——这是设计预期，不是缺陷。但 A3 召回的是 `ERROR_CODES.md` 而不是 `LABELS_AND_REFERENCE.md`，与 Q5 的排序问题同源。

## 5. Q7 是设计错误

`DEPLOYMENT.md` **没有上传到知识库**（当前 5 个文件：`draftKIMORE.pdf`、`COHORT_67_1.md`、`DEVIATION.md`、`LABELS_AND_REFERENCE.md`、`ERROR_CODES.md`）。Q7 的期望文档不在库里，所以「未命中」不构成失败。若要补，把 `docs/DEPLOYMENT.md` 灌进去即可——但它含内网地址与端口，**不宜进演示知识库**，建议维持现状。

## 6. 已知问题与建议

1. ~~**同主题文档互相干扰**~~ **已解决（内容层去重，2026-12-01）**：`ERROR_CODES.md` 原来既讲错误码，又讲重复次数与 `partial` 状态，与 `LABELS_AND_REFERENCE.md` 内容重叠，问 Q4/Q5 时两份文档互相抢位（Q4/Q5 都排第 3）。处理方式：
   - 「重复次数：字段与话术」整节移到 `LABELS_AND_REFERENCE.md`（判定顺序：先看 `repetition_count_basis`，再读 `repetition_completed_expected`）；
   - `LABELS_AND_REFERENCE.md` 新增「质量位 `partial` 的边界」；
   - `ERROR_CODES.md` 只留错误码 + 四种状态话术，末尾改为「本页不覆盖的话题」索引（**不要写具体数值**，否则会像 `37.489` 那样被精确匹配抢走 Q1）。
   - 效果：Q4 3→**1**、Q5 3→**1**、Q6 保持 1，top-1 命中率 4/7→**6/7**。换文档后必须重灌（`tools/kb_reload_docs.py <文件名>`），旧块不会自动失效。
2. **重排无收益**（§3 A/B 已证）：该端点不走重排；对外不宣称重排收益。
3. **延迟 211–394 ms**，对多轮对话可接受；若重排确实生效，预计再加 200–500 ms。

## 7. 复现

```bash
# 知识库侧（7 条问题，输出 top-3 与排位）
"C:\Python313\python.exe" tools/retrieval_acceptance.py

# 智能体侧（3 轮真实对话，抓 search_content 事件）
"C:\Python313\python.exe" tools/agent_retrieval_acceptance.py
```

索引名与账号写在脚本顶部常量里（`evalbot.liaoyu@gmail.com`，DEV 角色，只读检索）。

## 8. 2026-12-07 增量：口径文档进库

阈值改成相对口径（`criteria_version 1.2`）、选点改成族配额（v75）之后，索引里必须同步，否则智能体会引到上一版说法。

**新增 3 份**（`repo/tools/upload_kb_docs.py`）：

| 文件 | 块数 | 为什么进库 |
| :-- | :-: | :-- |
| `ONTOLOGY_README.md` | 6 | 阈值 1.2 的来历与「距离族为什么用相对幅度」 |
| `FEATURE_PROVENANCE.md` | 8 | 17 个特征的证据等级、脚本行号、论文出处 |
| `RETRIEVAL.md` | 5 | 检索验收口径本身（被问到「你们怎么验证检索」时有据可依） |

**重灌 1 份**：`DEVIATION.md` 4 块 → 5 块。原文「按 `criteria.json` 顺序取前 3 条」已被 v75 推翻，改为「族配额（角度≤2 + 长度≤1）+ 6.1 呈现门槛表 + 6.2 选点原因」。

检索实测（top-1）：

| 问题 | 命中 |
| :-- | :-- |
| 为什么距离族用相对阈值 18% | `ONTOLOGY_README.md` 的 18%/14.5%/13% 表 |
| 为什么偏离项按族配额选（角度 2 长度 1） | `DEVIATION.md` §6 |
| 37.489 为什么不算异常 | `DEVIATION.md` + `RETRIEVAL.md` |

**操作要点**：改文档必须 `--rm` 再上传（旧块不会自动失效）；真正触发分块与向量化的是 `POST /api/file/process`，`POST /api/indices/{idx}/documents` 只登记、文件会停在 `WAIT_FOR_PROCESSING`。
