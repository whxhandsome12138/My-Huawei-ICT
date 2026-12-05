# 「聊愈有方」Skill 包 S1–S6

六个可复用工作流模板，对应 Nexent 的 Skill 机制。目的是把「动作评估」从模型的自由发挥，变成**固定输入、固定步骤、固定输出结构**的流程。

包结构采用**渐进式披露**（progressive disclosure）：`SKILL.md` 只放主流程与不可让步的红线，长模板、对照表、错误话术拆进 `references/`，模型按需用 `read_skill_md(skill_name, additional_files=["references/xxx.md"])` 读取。

## 一览

| 编号 | 目录 | name | 干什么 | 挂在哪 |
|---|---|---|---|---|
| S1 | `S1_intake` | `intake-sample-select` | 收到模糊请求，收敛成一条合法 `sample_id` | 主控 Agent（对话入口） |
| S2 | `S2_assess_explain` | `assess-and-explain` | 评估 + 解释偏离，输出「结论—依据—边界」 | 评估 Agent |
| S3 | `S3_plan_compare` | `plan-and-compare` | 多条记录同口径对照，先可比性后数字 | 方案 Agent |
| S4 | `S4_followup` | `followup-trend` | 长期随访，分清「人的变化」与「采集的差异」 | 随访 Agent |
| S5 | `S5_override` | `clinician-override` | 治疗师改判 → 结构化修正条目（可进化闭环入口） | 主控 Agent / 治疗师端 |
| S6 | `S6_capture_check` | `capture-quality-check` | 自拍素材采集质检 → 重拍指引（居家入口） | 主控 Agent |

## 目录结构

```
S2_assess_explain/
├── SKILL.md                      # 主流程 + 四条硬规则 + 按需读取索引（约 1.8K 字符）
└── references/
    ├── output-template.md        # 三段式模板、读数表、措辞一致性
    ├── audience.md               # 治疗师 / 居家两套说法
    ├── feature-glossary.md       # 17 项特征 × display_name × 单位 × 证据等级
    └── errors.md                 # 错误码、降级路径、禁止项
```

六个技能共 **17 个文件**：6 个 `SKILL.md` + 11 个 `references/*.md`。

| 技能 | SKILL.md | references |
|---|---|---|
| S1 | 主流程 + 红线 | `household-routing.md`、`candidate-format.md` |
| S2 | 主流程 + 四条硬规则 | `output-template.md`、`audience.md`、`feature-glossary.md`、`errors.md` |
| S3 | 主流程 + 硬规则 | `compare-output.md` |
| S4 | 主流程 + 硬规则 | `followup-output.md` |
| S5 | 主流程 + 硬规则 | `override-entry.md` |
| S6 | 主流程 + 边界 | `retake-guide.md`、`output-templates.md` |

## 为什么这么拆

- **上下文只付一次**：`<available_skills>` 里只出现 name + description；模型决定用某个技能时才 `read_skill_md(name, [])` 拉主流程。拆分前六个 `SKILL.md` 合计约 33 KB，拆分后主流程合计约 18 KB（UTF-8 字节），且子文件只在真的需要时加载。
- **红线不能下沉**：`数字只能来自工具`、`不得说进步/退步`、`不得声称已更新本体` 这类约束留在 `SKILL.md`，因为模型不读子文件时也必须遵守。
- **长表按需**：17 项特征对照表只在用户问「这个特征是什么/单位/是不是论文指标」时才需要，平时不占上下文。
- **模板按需**：输出模板只在真要拼完整回答时用；一句话回复不必读。

## 平台机制（Nexent v2.8.2，已核实）

- 系统提示词的「技能使用要求」明确：先按 `<available_skills>` 的 description 判断是否匹配，再 `read_skill_md(skill_name="技能名", additional_files=[])`；读参考文件用 `additional_files=["examples.md"]`。
- 技能指南里出现 `<reference path="..." />`、`<use_script path="..." />`、单反引号路径、单行三反引号路径时，均视为「待按需读取的资源」，模型只读当前任务需要的文件。
- `read_skill_md` 的 `additional_files` 只读指定文件（不附带 SKILL.md），路径限制在技能目录内；`SKILL.md` 的 YAML frontmatter 会被自动剥离。

## 上传

```powershell
cd F:\deepseek-harness\华为ICT\repo
python tools\pack_skills.py        # 生成 skills\dist\S1.zip … S6.zip（含 references/）
python tools\upload_skills.py      # 逐个 PUT /api/skills/{name}/upload，并核对文件树
```

`upload_skills.py` 会做三件事：上传 ZIP、把 `SKILL.md` 正文（去 frontmatter）回写数据库 `content` 字段（否则 UI 预览还是旧长文）、用 `GET /skills/{name}/files` 核对文件树。

也可以走界面：Nexent → **Skill 仓库** → 上传 ZIP（`SKILL.md` 在压缩包根目录）。

## 与评分项的对应

| 评分项 | 对应 |
|---|---|
| 能力沉淀（可复用 Skill 工作流模板） | S1–S6 本身就是交付物；每个都有固定输出模板 |
| 智能体编排与 MCP 深度集成 | Skill 通过 `allowed-tools` 显式声明依赖哪几个 MCP 工具，编排关系可读 |
| 决策可溯源 | S2 要求"解释前先取判定口径"，S5 要求"每条修正附支撑证据" |
| 业务价值（沉睡数据激活） | S4 把单次评估扩展成随访链路；S6 覆盖居家自拍入口 |
| 算法创新性 | 渐进式披露 + 「红线常驻 / 长表按需」的分层，是本项目对 Skill 工程的落地 |

## 三条贯穿所有 Skill 的红线

1. **数字只能来自工具**。工具没返回就说「未提供」，不推测、不补算。
2. **不诊断、不评疗效、不给处方**。出现「诊断/确诊/疗效/治愈/处方/用药/剂量」即违规。
3. **参照不是常模**。数据集内相对描述 ≠ 临床正常值，任何「偏高/偏低」都要说明相对于谁。

## 需要人工确认的一处

`S2` 与 `S3` 里引用了动作名「Es2 躯干侧倾（双臂上举持杆）」，来自 `query_criteria` 的 `display_name`。需与论文原文核对：若论文未提「持杆」，则应修改工具的 `display_name`，而不是改 Skill。
