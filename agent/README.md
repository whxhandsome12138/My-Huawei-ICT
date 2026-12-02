# 智能体

| 文件 | 说明 |
| :-- | :-- |
| `system-prompt.md` | 完整系统提示词（v41，含采集质检、多模态与双份 PDF 报告段），直接贴进 Nexent「模型与提示词 → 系统提示词」 |
| `dist/聊愈有方-agent-配置包.zip` | 可导入的配置包：`agent.json` + 六个 `skills/*/SKILL.md`（1.3.1） |
| `build_agent_package.py` | 生成配置包的脚本（见 `../tools/build_agent_package.py`） |

## 配置包在哪

仓库里就有：`agent/dist/聊愈有方-agent-配置包.zip`（28,168 B，8 个条目）。
Release 上另有早期版本 `liaoyuyoufang-agent-config-1.0.0.zip`（只有五个技能），
**以仓库里这份为准**。

`agent.json` 的结构照 Nexent 官方导出格式（`name` / `version` / `model` /
`prompt{role,requirements,examples}` / `tools[]` / `skills[]` / `collaborators[]` / `memory`）。

当前包内容：版本 `1.3.1`、**12 个工具**（评估 5 + 质检 3 + 多模态 3 + 知识库 1）、
**6 个技能**（S1–S6）、提示词 6,053 字符。

## 为什么不是「Nexent 原生导出」的

本项目使用的 Nexent v2.5.0 这一版，前端**没有**导出入口：

- 「Agent 仓库 → 我的 Agent」卡片上的 `...` 菜单只有 `申请上架 / 评估 / 调用与分享 / 删除`；
- 配置页（`/zh/agents/<id>?from=agent-space&tab=mine`）的 `...` 里也没有导出。

官方文档（`integration-out/agents-export.html`）描述的字段结构仍然可用，所以按文档结构
从仓库单一真源重建了一份等价配置包——**提示词与技能都取自本仓库**，可逐字核对。

## 自己重建一份

```bash
python tools/build_agent_package.py          # 生成 agent/dist/聊愈有方-agent-配置包.zip
python tools/build_agent_package.py --check  # 只校验真源是否齐全
```

改了 `system-prompt.md` 或任一 `skills/*/SKILL.md` 之后重跑即可，包内文件随之更新。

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
| 协作 Agent | 需手动重新指定 |

3. 名称或变量名冲突时，可选「直接导入（自动加后缀）」或「LLM 重新生成名称」。

导完把两个 MCP 地址改成本机的，点一次工具列表左边的 ⟳ 复验，看到 **12 个工具**
（评估 5 + 质检 3 + 多模态 3 + 知识库 1）就算接好。多模态三个工具还需要在
「模型管理」里配好图片理解与视频/音频理解两个槽位，否则会报模型未配置。
