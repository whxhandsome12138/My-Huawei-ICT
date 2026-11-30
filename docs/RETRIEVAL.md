# 知识库检索验收（`liaoyudocs`，kb-m3 1024 维 + 重排）

> 对应任务清单 **C4** 的收尾项。演示前自查用；结论可直接引用到文档第 6 章（智能体构建）。
> 索引 `1-c2ddf4f406984294b2dcaf41137919d2` · 5 个文件 / 79 块 · 向量模型 `BAAI/bge-m3` · 重排 `BAAI/bge-reranker-v2-m3`（`rerank=true`，agent v16）

## 1. 结论

| 指标 | 结果 |
|---|---|
| top-3 命中率 | **6/7**（Q7 为设计错误，见 §5） |
| top-1 命中率 | **4/7** |
| 检索延迟 | min 211 ms / 中位 268 ms / max 394 ms |
| 重排是否可观测 | **无法判定**——响应无 rerank 字段，开/关对照未完成，见 §3 |

对手不需要知道「重排」这个词，只需要知道：**问口径类问题，知识库能召回正确文档；但同主题的两份文档会互相干扰**。

## 2. 逐条结果

| # | 问题 | 期望文档 | 排位 | 首位分数 | accurate / semantic |
|---|---|---|---|---|---|
| Q1 | `torso_tilt_left_range 37.489` 是怎么算出来的？ | DEVIATION.md | **1** | 0.7000 | 1.000 / 0.000 |
| Q2 | 374 个有效组合是怎么变成 371 的？ | COHORT_67_1.md | **1** | 0.9197 | 0.895 / 0.977 |
| Q3 | 样本编号不存在时应该怎么回答？ | ERROR_CODES.md | **1** | 0.5000 | 1.000 / 0.000 |
| Q4 | 重复次数怎么判断是否达标？ | LABELS_AND_REFERENCE.md | 3 | 0.9957（第 1 位是 ERROR_CODES.md） | 1.000 / 0.991 |
| Q5 | 质量位 partial 的样本能不能出结论？ | LABELS_AND_REFERENCE.md | 3 | 0.9968（第 1 位是 ERROR_CODES.md） | 1.000 / 0.994 |
| Q6 | 参照中位数是几个人算出来的，能不能叫临床常模？ | LABELS_AND_REFERENCE.md | **1** | 0.9308 | 0.891 / 0.971 |
| Q7 | 回放数据的来源是什么，会不会被当成实时数据？ | DEPLOYMENT.md | 未命中 | — | — |

## 3. 重排效果：未验证（缺对照条件）

分数恒等于 `0.7 × accurate + 0.3 × semantic`（Q2 验算：`0.7×0.895 + 0.3×0.977 = 0.9197`），响应体里**没有 rerank 字段**，`score_details` 只有 `accurate` / `semantic` / `retrieval_highlight_terms` 三项。

当前配置（`GET /api/agent/3/knowledge-capabilities`，agent v17）：`{"top_k":3,"search_mode":"hybrid","rerank":true,"rerank_model_name":"BAAI/bge-reranker-v2-m3"}`。

与重排模型接入前（v15 时期）的同一组问题相比，Q1/Q2/Q3 的排位与首位分基本重合（0.70 / 0.92 / 0.50）。但这**不足以定论**——两次测量相隔版本变更，无法把「无变化」归因于重排。

**开/关对照未完成**：`PUT /api/agent/3/knowledge-capabilities` 与 `POST /api/agent/update` 对 `evalbot` 账号均返回 **403 `You do not have permission to edit this agent`**，切换必须由归属账号 `whxhandsome@qq.com` 在 UI 完成（高级设置 / 知识库检索配置面板）。

建议口径（在对照完成前）：

> 检索采用混合检索（精确 + 语义）；重排模型已接入，但其对检索排序的可观测影响尚未完成 A/B 验证，**不宣称重排收益**。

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

1. **同主题文档互相干扰**：`ERROR_CODES.md` 与 `LABELS_AND_REFERENCE.md` 都写了「partial / 特征缺项」，问哪一类都会同时命中两份。缓解手段按代价排序：
   - 给每个 chunk 打主题标签，检索时用 `tag_predicates` 过滤（需重建索引）；
   - 把两份文档的口径段合并去重（改文档）；
   - 接受现状——两条都在 top-3 里，模型读到正确段落的概率仍然高。
2. **重排待验证**（§3）：重排模型已接入（`rerank=true`），但开/关对照做不了——切换权限在归属账号。对照完成前不宣称重排收益。
3. **延迟 211–394 ms**，对多轮对话可接受；若重排确实生效，预计再加 200–500 ms。

## 7. 复现

```bash
# 知识库侧（7 条问题，输出 top-3 与排位）
"C:\Python313\python.exe" tools/retrieval_acceptance.py

# 智能体侧（3 轮真实对话，抓 search_content 事件）
"C:\Python313\python.exe" tools/agent_retrieval_acceptance.py
```

索引名与账号写在脚本顶部常量里（`evalbot.liaoyu@gmail.com`，DEV 角色，只读检索）。
