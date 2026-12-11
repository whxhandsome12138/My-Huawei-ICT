# 智能体

三智能体结构：主智能体「聊愈有方 · 动作评估」之下挂两个协作智能体。

| 文件 | 说明 |
| :-- | :-- |
| `system-prompt.md` | 主智能体完整系统提示词（v56），贴进 Nexent「模型与提示词 → 系统提示词」 |
| `subagents/capture_agent.md` | 「素材质检员」提示词（3 工具 + S6，max_steps 8） |
| `subagents/planner_agent.md` | 「对比与随访」提示词（3 工具 + S3/S4，max_steps 10） |
| `dist/聊愈有方-agent-配置包.zip` | 可导入的配置包：`agent.json` + `subagents/*.md` + 六个技能 + 护栏脚本共 25 个文件（1.4.0） |

## 三个智能体各拿什么

| 角色 | 工具 | Skill | max_steps |
| :-- | :-- | :-- | :-- |
| 主智能体（agent 3） | `list_samples`、`assess_exercise`、`query_criteria`、`explain_deviation`、`search_capabilities`、`inspect_capability`、`knowledge_base_search`、`analyze_image/video/audio`（10） | S1_intake、S2_assess_explain、S5_override | 15 |
| 素材质检员（agent 6） | `check_video_capture`、`check_image_posture`、`dual_report`（3） | S6_capture_check | 8 |
| 对比与随访（agent 7） | `plan_session`、`query_criteria`、`list_samples`（3） | S3_plan_compare、S4_followup | 10 |

**评估主线不进子智能体**：`assess_exercise` 必须由主智能体直连，否则 handoff 会打乱
「数字只能来自工具返回」的链路。三个角色去重后合计 14 个（`query_criteria`、`list_samples`
两个角色共用，与 `mcp_server/capabilities.json` 的 14 条工具条目对上）；`record_assessment`、
`subject_history` 两个账本工具不进平台白名单，由应用层的复核页与随访页直连 MCP 调用。

## 配置包在哪

仓库里就有：`agent/dist/聊愈有方-agent-配置包.zip`（60,904 B，25 个条目）。
Release 上另挂同名旧包，**以仓库里这份为准**（版本号写在 `agent.json.version`）。

`agent.json` 的结构照 Nexent 官方导出格式（`name` / `version` / `model` /
`prompt{role,requirements,examples}` / `tools[]` / `skills[]` / `collaborators[]` / `memory`），
`collaborators[]` 里是两个字智能体的提示词、工具、Skill 与 `max_steps`。

## 为什么不是「Nexent 原生导出」的

本项目使用的 Nexent 前端**没有**导出入口：

- 「Agent 仓库 → 我的 Agent」卡片上的 `...` 菜单只有 `申请上架 / 评估 / 调用与分享 / 删除`；
- 配置页（`/zh/agents/<id>?from=agent-space&tab=mine`）的 `...` 里也没有导出。

官方文档（`integration-out/agents-export.html`）描述的字段结构仍然可用，所以按文档结构
从仓库单一真源重建了一份等价配置包——**提示词与技能都取自本仓库**，可逐字核对。

## 自己重建一份

```bash
python tools/build_agent_package.py          # 生成 agent/dist/聊愈有方-agent-配置包.zip
python tools/build_agent_package.py --check  # 只校验真源是否齐全
```

改了 `system-prompt.md`、`subagents/*.md` 或任一 `skills/*/SKILL.md` 之后重跑即可，包内文件随之更新。

> `system-prompt.md` 由 `tools/extract_agent_prompt.py` 从
> `deliver/C_delivery/02_智能体配置.md` 的 `~~~text` 块生成，**要改提示词请改源头那份**，
> 再依次跑 `extract_agent_prompt.py` → `build_agent_package.py`。

## 导入到另一套 Nexent

1. **智能体配置** 页 → 导入入口 → 上传 zip（「我的 Agent」页不再提供导入入口）。
2. 系统会做**依赖预检**，五类依赖逐个确认：

| 依赖 | 会怎样 |
| :-- | :-- |
| 模型 | 需选你自己环境里可用的模型 |
| 知识库 | 跟导入者的权限走，可能为空 |
| **MCP 服务** | **不会自动带过来，必须手动加两个**（见 `docs/QUICKSTART.md` 第 2 步） |
| Skill | 随 ZIP 自动导入 |
| 协作 Agent | **不会自动带过来**，先按 `subagents/*.md` 各建一个智能体，再回主智能体挂上 |

3. 名称或变量名冲突时，可选「直接导入（自动加后缀）」或「LLM 重新生成名称」。

导完把两个 MCP 地址改成本机的，点一次工具列表左边的 ⟳ 复验：主智能体 **10 个工具**、
素材质检员 3 个、对比与随访 3 个，去重后合计 14 个，就算接好。多模态三个工具还需要在
「模型管理」里配好图片理解与视频/音频理解两个槽位，否则会报模型未配置。

## 一个容易踩的坑

Nexent v2.8.2 的 openapi 里**没有「创建智能体」的端点**：`POST /api/agent/update`
**不带 `agent_id` 就是新建**，带 `agent_id` 才是更新；删除用 `DELETE /api/agent`，
body 必须 `{"agent_id": N}`。脚本见 `repo/tools/setup_subagents.py` 与 `repo/tools/link_subagents.py`。
