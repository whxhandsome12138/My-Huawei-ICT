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
| `deploy` | 启动脚本、watchdog、端口 | 重启进程 | 否（自检 40 项） |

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

## 2.1 三层评测与吞吐天花板（P0-6 实测）

平台结构决定了加速的上限：

- 单个评测任务内的样本**串行**执行（eval 273 的 `update_time` 逐条间隔 60–110 s）
- 任务之间**可以并行**，评测由后端的 `Thread lane 'evaluation'` 消费
- 并发超过容量时样本直接判 FAILED，`error_message` 原文是 `Thread lane 'evaluation' is full (capacity=18, queued=12)`
- 这个容量**改不了**：没有接口可调，VM 也没有可用的 SSH 密钥（`BatchMode` 报 `Permission denied (publickey,password)`，仓库里的密码是占位符）

| 层 | 命令 | 规模 | 实测耗时 | 用途 |
|---|---|---|---|---|
| 快筛 | `platform_eval_shard.py --version <n> --preset fast` | 12 例 × 答案准确性 | **14.6 min**（1.2 min/例） | 改动方向明显错时 15 分钟内止损 |
| 分片全量 | `platform_eval_shard.py --version <n> --preset full` | 67 例 × 3 | 稳态 **1.3 min/例**，约 **70–80 min** | 正式裁决 |
| 串行基准 | `platform_eval_run.py` | 67 例 × 3 | 1.7–1.9 min/例，约 **1.9 h** | 与历史数字同条件（v57–v71 都这么跑） |

并发收益：3 个任务并行时聚合吞吐约 **0.9 min/例**（串行 1.7），约 1.8×。再往上不行——K=4（5 个任务）实测 6 例里 3 例 FAILED，`--shards` 默认值就是 2，不要调 4。

失败样本会进 `--retry-waves` 串行补跑：实测第一轮 5.8 min 有 1/6 失败，补跑 2.5 min 后 6/6 齐、总计 8.3 min。所以分片的正确姿势是「K=2 + 重试波兜底」，不是「把并发开到不报错」。

`--preset fast` 与 `--preset full` 只是把「样本数 × 评估器 × 分片数」这三项固定下来，等价于手写 `--subset stratified:12 --evaluators 1 --shards 2` 与 `--evaluators 1,2,6 --shards 2`；K 永远被压在 2。

快筛用哪一项，是量出来的、不是拍的：评估器 id 是 `1 答案准确性 / 2 回答完整性 / 6 事实准确性`（`GET /api/evaluators` 可查）。分层抽的这 12 例上，v70 的事实准确性已经到 **0.975**，天花板效应使它没有区分度；答案准确性同 12 例只有 **0.750**，还有空间。所以快筛跑 `--evaluators 1`。

用这 12 例对 v72 做快筛（答案准确性）：v72 **0.800** vs v70 **0.750**，12 例里 4 条打分不同（2 升 2 降）。样本量太小，只能当「方向没跑偏」的初筛，不能替代全量。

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

## 4. 读结果：别靠眼睛，靠 `tools/eval_guard.py`

跑完评测之后最容易犯的四个错，都固化成了脚本检查：

| 错法 | 后果 | 守卫怎么拦 |
|---|---|---|
| 按本地 json 的 case 顺序当评测顺序 | 把 A 的分数读成 B 的 | 一律按 `sample_id` 对齐（`report` / `compare`） |
| `--reuse-set` 传错集合号 | 拿 A 的样本比 B 的分数，平台不报错 | `platform_eval_run.py` 复用前先核对名单；`eval_guard.py set --set-id N` 可单独查 |
| 判分器偶发故障（`Judge model returned invalid JSON` / `Model is unavailable`）混进均值 | 一轮结论带反（v61 的 0.2 就是这么来的） | 自动剔除并报告剔除率；`check` 子命令在 CI 里挡住 |
| 只看均值 | 漏掉分布变化（v70 均值持平但 p10 2.1→2.3） | `report` 打印分布直方图、p10、满分条数、bootstrap CI |

```bash
python tools/eval_guard.py set --set-id 263                 # 集合名单 vs ground truth
python tools/eval_guard.py report eval/platform_eval_v70.json
python tools/eval_guard.py compare eval/platform_eval_v70.json eval/platform_eval_v72.json
python tools/eval_guard.py check eval/platform_eval_v70.json eval/platform_eval_v72.json
```

`compare` 用逐样本 delta 的 bootstrap 区间，而不是两轮均值相减——均值差 0.05 在 n=67 上可能完全不可辨。裁决仍然以噪声带 0.0239 为主判据，CI 只用来判断「这个差是不是有可能只是抖动」。

**第五个错（2026-12-07 补，代价最大）：改之前没数「目标行为」存不存在。**

v72 加了一条「不要把差值说成严重程度」，理由是 5.14 的分层切片里「最大偏离 ≥17.4°」那组的答案准确性最低。
跑完 67 例才发现：v70 的答案里「偏得明显 / 差异显著 / 偏差较大 / 正常上限 / 复查 / 转诊」出现 **0/67**——要修的行为根本不存在。

同样的落差还出现在读数上：原始报告里 v72 比 v70 低 0.05（看上去是回归），剔除 4/67 条判分器 JSON 故障后才 +0.0087（中性）。
两个问题叠在一起，会让一次真实无收益的改动在被回退之前先被误判成「有害」。

固化成两条：

1. **改之前先量**：`python -c` 一行正则，数清目标说法在当前版本答案里出现几次；为 0 就别改提示词，改去查那一刀切片的真实原因。
2. **`reason` 是一段 JSON 字符串，且比 `score` 晚落库**：跑完立刻读会全是 `null`，守卫就失效了。先 `python tools/eval_guard.py hydrate eval/platform_eval_v<n>.json` 回填，再 `report` / `compare`；`platform_eval_run.py` 已经会在 reason 全空时自动等 20 s 重拉一次。

### 4.1 改动前先量「目标行为现在出现几次」

v72（2026-12-07）是反面教材：为「差值被讲成严重程度」加了一条禁令，跑完 67 例才发现**这个说法在 v70 的 67 条答案里本来就 0 命中**——要修的行为不存在，改动只带来了长度 p90 从 3396 掉到 2122 字符（−37%）和一轮 1.9 小时的评测。

正确顺序是三步，全部在改提示词之前完成：

1. **量**：对上一轮的 `cases[].answer` 跑一行正则，数清「这条规则要禁止的说法现在出现几次」；
2. **读**：把该切片的 `reason` 判语逐条读一遍，确认扣分点到底在哪一句（v74 就是这样发现真因是「动作条件与次数要求没写全」「参照分布计算口径写错」，而不是「把差值讲成严重程度」）；
3. **再改**：若计数为 0，就不要改——去读判语找真正的扣分点。

### 4.2 改动工具的选择规则时，参考答案必须同一天改（v75 首轮的教训）

v75 把偏离点选点从「按 criteria 顺序取前 3」改成「角度 2 项 + 长度 1 项」。工具改了，
参考答案里的 `expected_answer()` 却还在用旧的 `ot.select_reportable()` 选那 3 项，
于是 **26 条样本的标签里写的第 3 项是角度活动范围、工具实际返回的是手/肩间距中位数**。
模型照工具报数，判分器照标签扣分：`事实准确性 0.7231 / 回答完整性 0.7623 / 答案准确性 0.7446`，
合计 2.2300、25 条掉到 1.2，判语原文是「回答却写成『双手间距中位数』，并为其编造了参照中位数 0.651」
——0.651 是工具真实返回值，不是编造。

修法不是改提示词，是把选点逻辑抽成 `mcp_server/selection.py`，**server 与参考答案 import 同一份**：

```python
# tools/platform_eval_run.py
kept, suppressed = selection.select_deviations(ordered_devs, limit=returned, order=order)
```

判据：**任何改动如果会改变工具返回的条目集合，就必须先跑一遍「标签 vs 工具」一致性检查**
（现在 `selfcheck` 只保证工具自洽，管不到标签）。这条比 v72 的教训更贵：
v72 是「改了一个不需要改的东西」，v75 是「改了需要改的东西，但只改了一半」。

### 4.3 长跑评测的两个基础设施坑：token 只有 2 小时、集合配额只有 50（v75 第三轮的教训）

一轮 67 例要 86 分钟，而平台的两条限制都短于这个尺度：

1. **token TTL = 7200 秒**。`/api/user/signin` 只把 token 放在 `Set-Cookie: nexent_access_token=...` 里（响应体只有 `user` 与 `session`，没有 token 字段），有效期 2 小时。轮询脚本若把 401 当成「任务还没有进度」，日志会一直打印 `0/67 None:0/0`——**任务其实早就跑完了**，只是脚本读不到。v75 第三轮就这样白等了 78 分钟，最后结果是从 `agent-evaluations 303/304` 直接取回的。修法：`platform_eval_shard.py` 的 `safe_call()` 遇 401 自动 `signin()` 再重试一次。
2. **评测集上限 = 50 个**。`POST /api/evaluation-sets` 超限返回 `429 {'code':'000302','message':'Evaluation set limit reached: 50'}`。一天内连踩两次。修法：遇 429 调 `cleanup_sets()`，按「`eval/*.json` 引用到的 id + 最近 3 个」保留、其余最老的先删，再重试一次。

**通用判据**：任何超过 60 分钟的自动化跑批，都必须假设「登录态会在中途失效」和「配额会在中途用完」，把这两件事写成重试，而不是写进人工 checklist。

## 5. 日志字段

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

## 6. 回滚点

- **文件类**：`evolution/snapshots/EV-xxxx/<原路径>` + `meta.json`（SHA256）。`restore` 默认只预览，`--apply` 才覆盖，并逐个打印「一致 / 已改动 / 缺失」。
- **版本类**：Nexent 的 `version_no`（提示词）与 git commit。
- **重要**：文件恢复 ≠ 线上生效。提示词要 `link_subagents.py --base-version` 重发；技能要 `upload_skills.py` 上传并回写 DB `content`，否则平台预览仍是旧文。

## 7. 现状（截至 2026-12-07 凌晨）

- 日志 22 条：16 条历史（v54→v74）+ 1 条工具自测 + 1 条基线快照 + P0-4/P0-6 两条 + 距离族相对阈值一条（EV-0021）+ v75 按族配额一条（EV-0022）；`retain / rollback / inconclusive = 19 / 2 / 1`。
- 当前线上 **v75**（按族配额选点：角度 ≤2 + 长度 1，长度族偏离项首次进入报告 26/67 段；criteria_version 1.2）；基线快照 `EV-0015`（31 个文件 / 197,478 B：提示词、6 个技能与 11 份 references、本体、能力目录、环境画像）。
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
| v72 | 2.6849 | 17 | **rollback**：目标行为本来就 0/67（EV-0018） |
| v74 | **2.8060** | **37** | 口径完整性三处补丁（EV-0020） |
| v74 + 相对阈值 | 未跑（有意） | — | 距离族 18%/14.5%/13%（EV-0021）：67 段报告内容零变化，目标行为出现 0 次 |
| v75 | **2.7925** | **37** | 按族配额选点（EV-0022）：长度族进报告 26/67 段，Δ −0.0134 在噪声内，按「能力可观测 × 分数不越噪声带」判 retain |

## 8. 已知局限（不粉饰）

- **单轮 n=1**：判分器每家只跑一次，分辨率就是噪声带；小于 0.0239 的差异不能当结论。
- **慢**：67 例约 1.9 小时，一轮改动的最短反馈周期是半天。
- **判分器会坏**：今天 3 次 `Judge model returned invalid JSON`，必须剔除，不能算成模型答错。
- **影子评测还没脚本化**：「数字是否一致」目前靠人看，下一步做成 `tools/shadow_diff.py`。
- **疗愈师反馈只到「记账」，还没到「自动提补丁」**：`tools/therapist_review.py`（9720）已把
  采纳/驳回写进 `evolution/therapist_feedback.jsonl`，`tools/feedback_digest.py` 按原因聚类并
  指出该改哪一层（见 `docs/therapist_feedback.md`）；但「从一条驳回直接生成候选补丁」仍需人工
  写 `propose_patch`，前后对比也还没自动化。
- **只有 Es2 一个动作**：67 段全在 Es2，跨动作的推广只能靠本体与论文，不能靠样本。

## 9. 与 SageMed Harness 的差别

## 反馈从哪来（2026-12-07 起有第二个来源）

1. **评测里的退步样本**：`eval_guard.py compare` 列出的「最差 5 例」就是候选坏例。
2. **康复师的驳回**：9720 复核页的 `reject` + 原因，写进 `evolution/therapist_feedback.jsonl`。
   它比评测更接近真实业务口径——评测集只有 67 段 Es2，而康复师会直接指「这句话我不认」。

两条路径的处理方式相同：先 `snapshot`，再按「原因 → 作用域」表选题，最后走两段门。

SageMed 的 `metaharness` 让 agent 按任务检索→组合→安装→运行→按反馈迭代，并保留版本与修改依据——这一点我们直接借鉴（`snapshot` + `evolution_log.jsonl` 就是它的「修改依据」）。

差别在门禁：它的质量信号是六维质量卡（风险披露、文档完备、接口一致性…），**没有真值闭环**；我们有 67 段 KIMORE 真值 + 三评估器 + 噪声带，改动不达标就回退。规模上我们不比组件数量，比的是**每条改动都能被审计、被复现、被推翻**——v68 的回退记录就是例子。