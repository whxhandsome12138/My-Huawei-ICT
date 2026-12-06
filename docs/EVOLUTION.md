# 进化闭环：让每次改动可裁决、可回滚

这个目录是「可进化」的证据物，不是装饰。它回答四个问题：**改了什么、凭什么这么改、谁裁的、退回去是哪一版**。

起因是一次真实的负结果：2026-12-06 平台 `prompt/optimize/from_debug` 给出两条建议（禁止跨项排名、非 `_peak` 不报帧号），逐条看都对，但全量 67 例从 2.6888 掉到 2.5769（−0.1119，4.7 倍噪声带）。如果没有日志，这次改动会悄悄替换掉已知最好的 v67；有日志才能一眼看到「这条被回退过，理由在案」。

---

## 1. 四个作用域，风险递增

| 作用域 | 具体对象 | 生效方式 | 要不要过全量 67 例 |
|---|---|---|---|
| `reference` | `skills/*/references/*.md` | 按需读取，可单技能替换 | 否（影子 5–10 例） |
| `context_profile` | `context_profile.json` → `local-context.md` | 渲染进参考文档 | 否（影子） |
| `thresholds` | `ontology/features.ttl` 的 `minReportableDifference` | MCP 启动读取 | 是（会改判定口径） |
| `skill` | `skills/*/SKILL.md` | 上传平台 + 回写 DB `content` | 是（主流程会变） |
| `prompt` | `agent/system-prompt.md` | Nexent 版本重发 | **必须**（逐字放大） |
| `eval_label` | `tools/platform_eval_run.py` 的 `expected_answer()` | 下次评测即生效 | 是（改的是判分口径本身） |
| `capabilities` | `mcp_server/capabilities.json` | MCP 重启 | 否（跑 `--check` + selfcheck） |
| `ontology` | `ontology/*.ttl` | SHACL 校验 + 质量卡 | 否（结构校验） |
| `deploy` | 启动脚本、watchdog、端口 | 重启进程 | 否（自检 30 项） |

提示词为什么排最高：v66 里「读数表前 3 项即偏离项」这一句，被 60/67 条回答照抄成事实错误。自然语言系统提示词是全局逐字放大；`references` 是按需读取，改错的爆炸半径小一个量级。这也是为什么疗愈师画像走 `references/local-context.md` 而不是提示词。

## 2. 两段门

**第一段：影子（本地，5–10 例，不跑 LLM Judge）**

只比结构，不比措辞：

- 17 行读数表的数字逐字相同（`0.290` 不能变 `0.29`）
- 偏离项集合相同（哪些特征被判为偏离）
- 结论方向一致（上/下、活动范围/偏移）

这一步能挡掉「为了改措辞把数字改错」的改动，成本约 2 分钟/例。

**第二段：全量 67 例 × 三评估器**

```bash
cd repo
python tools/platform_eval_run.py --version <n> --limit 67 \
  --out eval/platform_eval_v<n>.json --md eval/platform_eval_v<n>.md \
  --poll-seconds 30 --max-wait-min 220 *> ..\_v<n>_eval.log   # 长跑必须重定向
```

裁决用**三项和**与**噪声带 0.0239**（同正文重复测量的经验值）：

- `Δ > +0.0239`：retain
- `Δ < −0.0239`：rollback
- 落在带内：看分布（p10、事实最低分、满分条数），不看均值

跑前跑后各两件事，都踩过坑：

1. **跑前探活**：`python tools/_model_healthcheck.py`（ADMIN 身份，POST `/api/model/healthcheck`）或直接 `python tools/_probe_budget.py 1`。判分器与智能体共用 `model_id=1`，key 一失效两边一起空跑。
2. **跑后剔除故障**：扫 `cases[].reason` 里的 `Judge model returned invalid JSON` 与 `Model is unavailable`，命中条目不计入均分（2026-12-06 一天出现 3 次）。

## 3. 一次改动的完整流程

```bash
# ① 建回滚点（改动前！）
python tools/evolution_log.py snapshot --scope prompt \
    --target agent/system-prompt.md --note "v72：边界句补 range/excursion" \
    --files agent/system-prompt.md --version 71

# ② 改文件；改 MCP 则重启 9700（WMI 起 launch_mcp.bat），改技能则上传

# ③ 影子比对（5–10 例，比数字不比措辞）

# ④ 全量 67 例

# ⑤ 裁决
python tools/evolution_log.py verdict EV-0016 --verdict retain \
    --reason "三项和 +0.04，跨项排名类错话 7/67→2/67" \
    --evidence sum_before=2.6769 sum_after=2.7169

# ⑥ 若 rollback：恢复文件后重新发布
python tools/evolution_log.py restore EV-0016 --apply
python tools/run_as_admin.py -- python tools/link_subagents.py --base-version 71 --apply
```

## 4. 日志字段

`evolution/evolution_log.jsonl`，一行一条，只追加：

| 字段 | 含义 |
|---|---|
| `id` | `EV-0001` 起，单调递增 |
| `ts` | ISO 时间（带时区） |
| `scope` | 上表 9 个作用域之一 |
| `target` | 改的对象（文件 / 工具 / 契约） |
| `change` | 一句话说明改了什么（要能当 changelog 读） |
| `evidence` | 数字或检查结果；裁决必须带它 |
| `verdict` | `pending` / `retain` / `rollback` / `inconclusive` |
| `reason` | 为什么这么裁（负结果要写清机制，不是「效果不好」） |
| `rollback_to` | `rollback` 必填，指回到哪一版 |
| `snapshot` | 快照目录（有快照才能 `restore`） |
| `versions` | `nexent_agent_version` + `commit` |

`inconclusive` 是专门给「评测本身坏了」的轮次（判分器不可用、上游 401），它**不进入证据链**，但必须留痕，否则下一个人会重新踩。

## 5. 回滚点

- **文件类**：`evolution/snapshots/EV-xxxx/<原路径>` + `meta.json`（SHA256）。`restore` 默认只预览，`--apply` 才覆盖，并逐个打印「一致 / 已改动 / 缺失」。
- **版本类**：Nexent 的 `version_no`（提示词）与 git commit。
- **重要**：文件恢复 ≠ 线上生效。提示词要 `link_subagents.py --base-version` 重发；技能要 `upload_skills.py` 上传并回写 DB `content`，否则平台预览仍是旧文。

## 6. 现状（截至 2026-12-06 夜）

- 日志 15 条：13 条历史（v54→v71）+ 1 条工具自测 + 1 条基线快照；`retain / rollback / inconclusive = 13 / 1 / 1`。
- 当前线上 **v71**；基线快照 `EV-0015`（31 个文件 / 197,478 B：提示词、6 个技能与 11 份 references、本体、能力目录、环境画像）。
- 分数链（口径见 `docs/EVALUATION.md` 5.8–5.13）：

| 版本 | 三项和 | 满分条数 | 说明 |
|---|---|---|---|
| v54 | 2.9836 | 64 | 口径 A（旧 label） |
| v57 | 2.9448 | 61 | 三智能体结构 |
| v64 | 2.4209 | 3 | **口径重锚**，与上面不可横比 |
| v66 | 2.5597 | 13 | 六处降噪生效 |
| v67 | 2.6888 | 21 | 删「前 3 项」与 90% 门槛 |
| v68 | 2.5769 | 13 | **rollback**（from_debug 两条建议） |
| v70 | 2.6769 | 16 | 能力目录；尾部抬升 |
| v71 | 冒烟 5 例持平 | — | 环境画像（证据等级低） |

## 7. 已知局限（不粉饰）

- **单轮 n=1**：判分器每家只跑一次，分辨率就是噪声带；小于 0.0239 的差异不能当结论。
- **慢**：67 例约 1.9 小时，一轮改动的最短反馈周期是半天。
- **判分器会坏**：今天 3 次 `Judge model returned invalid JSON`，必须剔除，不能算成模型答错。
- **影子评测还没脚本化**：「数字是否一致」目前靠人看，下一步做成 `tools/shadow_diff.py`。
- **疗愈师反馈未闭环**：`references/local-context.md` 是单向输出，采纳/驳回还没回写成数据。

## 8. 与 SageMed Harness 的差别

SageMed 的 `metaharness` 让 agent 按任务检索→组合→安装→运行→按反馈迭代，并保留版本与修改依据——这一点我们直接借鉴（`snapshot` + `evolution_log.jsonl` 就是它的「修改依据」）。

差别在门禁：它的质量信号是六维质量卡（风险披露、文档完备、接口一致性…），**没有真值闭环**；我们有 67 段 KIMORE 真值 + 三评估器 + 噪声带，改动不达标就回退。规模上我们不比组件数量，比的是**每条改动都能被审计、被复现、被推翻**——v68 的回退记录就是例子。