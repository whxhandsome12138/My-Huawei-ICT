# 聊愈有方 · KIMORE 动作评估智能体（开源版）

> **聊愈有方**（谐音「疗愈有方」）——
> **聊**：对话式智能体，语音引导、结果解释、随访对话；
> **愈**：愈合进展追踪；
> **有方**：干预有方法。
>
> 把 KIMORE 数据集里五个临床动作，做成**可调用、可溯源、可版本化**的评估工具；
> 让 Nexent 上的智能体在「选动作 → 评动作 → 解释 → 调方案 → 吸收治疗师修正」的闭环里越用越准。
>
> ⚠️ 本项目是**科研与竞赛原型**，不构成医疗器械，不做诊断、不评估疗效、不开处方。

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![MCP](https://img.shields.io/badge/MCP-2025--11--25-blue)](https://modelcontextprotocol.io)
[![Nexent](https://img.shields.io/badge/Nexent-v2.5.0-green)](https://github.com/ModelEngine-Group/nexent)

---

## 这是什么

一句话：**给「AI 读得懂动作」配一张能核对的底稿。**

腰痛患者的居家康复动作（如躯干侧倾、单腿站立）做得对不对，传统上靠治疗师看视频打分（EAAQ 量表）。我们把这件事拆成三段可验证的链路：

```
骨架序列 → 17 项运动学特征 → 与 71 人参照分布的偏离 → 结论 + 证据 + 边界
```

其中每一段都能回溯到具体出处：

| 段 | 产物 | 凭什么可信 |
| :-- | :-- | :-- |
| 特征 | 17 个特征（倾角、范围、峰值、重复次数…） | 逐条对应 KIMORE 作者 MATLAB 脚本的行号，见 [`docs/FEATURE_PROVENANCE.md`](docs/FEATURE_PROVENANCE.md) |
| 偏离 | 分位数对照（median / p25 / p75） | 参照分布来自同数据集的**其他 71 名受试者**，不是临床常模 |
| 结论 | 五段式输出 + 置信度 | 由本体（OWL + SHACL）约束「什么特征能下什么结论」 |

---

## 五个部分

| 目录 | 是什么 | 给谁用 |
| :-- | :-- | :-- |
| [`mcp_server/`](mcp_server/) | MCP 服务，5 个工具：`list_samples` / `assess_exercise` / `explain_deviation` / `query_criteria` / `plan_session` | 想让任何一个 MCP 客户端（Nexent、Claude、自研 Agent）接进来的人 |
| [`capture_mcp/`](capture_mcp/) | 采集质检 MCP，3 个工具：`check_video_capture` / `check_image_posture` / `dual_report` | 想让用户自己拍视频/照片进来、先判断素材能不能用、并一次拿到两份报告的人 |
| [`ontology/`](ontology/) | 本体 `ontology.ttl` + 特征实例 + SHACL 约束，管「不许说什么」 | 关心可解释性与合规的人 |
| [`skills/`](skills/) | 6 个 Nexent 技能（S1–S6），管「应该怎么说」 | 用 Nexent 搭智能体的人 |
| [`docs/`](docs/) | 溯源表、数据说明、评测报告、分层评测、进化闭环、多模态串链、知识库验收、**知识图谱构建方案**（[`docs/KG_CONSTRUCTION.md`](docs/KG_CONSTRUCTION.md)）、**资产激活证据包**（[`docs/CAPABILITY_ENABLEMENT.md`](docs/CAPABILITY_ENABLEMENT.md)）、三分钟讲稿、排障 | 想核对数字或自己跑一遍的人 |
| [`evolution/`](evolution/) | 进化日志与回滚点：每次改动一行（改了什么 / 证据 / 裁决 / 退回到哪一版） | 想知道「你们怎么保证改完没变差」的人 |
| [`docs/figures/`](docs/figures/) | 21 张成品配图（架构、本体、进化影响面、平台截图），配 [`docs/A_配图清单与文档大纲.md`](docs/A_配图清单与文档大纲.md) 逐图说明用在哪 | 写文档、做答辩 PPT 的人 |

### 采集质检是干什么的

评估内核只能吃别人已经做好的 `JointPosition_*.csv`。用户拿手机拍一段，进不了这条流水线。
`capture_mcp` 补的是**入口那一段**：判断素材本身能不能用，不能就告诉他怎么重拍。

它回答七个问题——亮度、清晰度、稳定性、人体是否完整入镜、人体占画面比例、分辨率、时长，
然后给一句「能用 / 凑合 / 用不了」和三到六条具体重拍建议。

素材来源两种都收：本机绝对路径，或 http(s) 直链（自动下载后检测，200 MB 上限、30 秒超时，
只收白名单扩展名，临时文件用完即删）。

它**不**评动作质量、**不**产运动学数值、**不**和 Kinect 三维角度比较。单目相机拍出来的二维读数
和 Kinect 的三维骨架不是一回事，这个边界在 `capture_core.py` 的 `DISCLAIMER` 里写死了，
提示词和技能里也各写了一遍。

自己拍素材怎么造成功/失败用例、拍完怎么打分、阈值改了怎么确认没改坏，
见 [`docs/CAPTURE_TEST_GUIDE.md`](docs/CAPTURE_TEST_GUIDE.md)；配套两条命令：

```bash
# 给一批照片/视频打分，并打印每条该怎么重拍
.venv/Scripts/python.exe tools/score_media.py media_share/

# 黄金回归集：12 条素材，--record 重录并打印「改了阈值，哪些结论变了」
.venv/Scripts/python.exe tools/capture_regression.py
```

### 双份报告：一次输入，两个读者

`dual_report` 是采集质检的第三个工具。用户给素材（视频/照片，路径或网址）加一句自述，
一次返回两份报告：

- **康复师版**：结果定位（集合/受试者/录制批次/五个原始文件路径/同批 67 段分位）、
  素材清单（含 SHA256）、逐项判定（含读数与处理建议）、判定阈值表、
  画面原始指标、二维体态读数、画面观察、自述原文、本次评估范围、总体判定。每一项都能拿去复核。
- **居家训练者版**：同一批数字换成人话（`brightness` → 「光线」、`pose_coverage` →
  「人有没有完整在画面里」），含素材整改分步、面诊前安全事项与面诊提问清单，
  结尾固定是「带着这份报告去正规康复师面诊」。

两份都出 PDF（浏览器无头打印，字体已嵌入），链接直接给到 `media_share/reports/`。

两份**不是两次生成**，而是同一份结构化条目的两种渲染。居家版逐条由康复师版条目派生，
`report_core.py` 里的 `consistency` 字段会校验「居家版出现的每个数字都能在康复师版里找到」，
不一致就返回 warning。所以「换说法不换数字」是代码保证的，不是靠提示词祈祷。

v39 起两份各出一份 **PDF**（`pdf_core.py` 走本机 Edge/Chrome 无头打印，零新增依赖），
落在 `media_share/reports/`，由 `tools/media_server.py`（9703）暴露成可点链接。
回答里两个链接放在最前面。

**康复师版的第一节是「结果定位」**：给了 `Es2-` 编号时，报告开头先交代这份数据在库里的
哪一部分——数据集 / 集合 / 分组 / 受试者 / 录制批次、五个原始文件的相对路径、在 67 段队列里
的位置（质量位、有效帧比、历史 cTS/cPO/cCF、cTS 百分位、参照人群 71 名）、关键特征的分位。
康复师不用翻文档就能对上号。

**居家版有一节「怎么改：一步一步来」**：按本轮实际没通过的项给 3–5 条具体操作
（清晰度不行 → 支架 / 点屏锁定对焦 / 退到 2–3 米 / 擦镜头 / 定时拍摄）。**不开处方**：
不写动作名、组数、次数、时长、频次。红旗信号命中时（大小便功能改变、鞍区麻木、下肢无力、
发热、外伤、体重下降、夜间痛、进行性加重）整节置顶，第一句就让人去医院。

### 多模态是干什么的

智能体另外绑了平台内置的 `analyze_image` / `analyze_video` / `analyze_audio`，
用来回答**「画面里是什么样、说了什么」**。它和采集质检是两条线，不能互相替代：

| | `check_*`（本仓库） | `analyze_*`（平台内置） |
| :-- | :-- | :-- |
| 回答 | 能不能用、差在哪一项 | 画面里有什么、说了什么 |
| 输出 | 结构化数值 + `verdict` | 自然语言 |
| 可复现 | 同一文件永远同一结果 | 同一文件两次可能不同 |
| 用途 | 当门禁、当重拍依据 | 当补充说明 |

「亮度 47.77 低于阈值 60」必须能被复核，所以判定走本地 OpenCV + MediaPipe 计算，不走 VLM。
VLM 只在用户问「画面里是什么样」时出场，且回答里必须声明「这是模型看到的内容，不是质检结论」。

用多模态需要在租户里配好视觉模型，**三个槽位分别配**（漏一个对应工具就报模型未配置）：
`vlm` → 图片、`vlm3` → 视频、`vlm4` → 音频。本队用 SiliconFlow 的
`Qwen/Qwen3-VL-8B-Instruct` 做图片，`Qwen/Qwen3-Omni-30B-A3B-Instruct` 做视频和音频。

```bash
cd capture_mcp
python -m venv .venv && .venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python download_models.py   # 两个 .task 模型，约 14.5 MB，不进 Git
.venv\Scripts\python server.py --port 9702
# SSE: http://127.0.0.1:9702/sse
.venv\Scripts\python selftest_core.py     # 17 项内核断言
.venv\Scripts\python selfcheck.py --port 9702   # 56 项端到端断言
```

---

## 三种用起来的方式

### 1. 什么都不装：先看讲稿和抓包

读 [`docs/VIDEO_SCRIPT.md`](docs/VIDEO_SCRIPT.md)——三分钟讲稿，每条输入都能直接粘进 Nexent 试。
想看工具真实返回，看 [`mcp_server/fixtures/`](mcp_server/fixtures/)（15 个真实抓包，自检和评测都基于它们）。

### 2. 只要评估能力：起 MCP 服务

```bash
cd mcp_server
pip install -r requirements.txt
python server.py --port 9100
# SSE: http://127.0.0.1:9100/sse     Streamable HTTP: http://127.0.0.1:9100/mcp
python selfcheck.py --port 9100      # 40 项自检，应全 PASS
```

或 Docker：

```bash
docker compose -f mcp_server/compose.yml up -d --build
```

### 3. 要完整智能体：Nexent + 本仓库

```bash
# ① 先按官方文档部署 Nexent（约 30 分钟，4C8G 起）
git clone https://github.com/ModelEngine-Group/nexent.git
cd nexent && bash deploy.sh docker --image-source mainland

# ② 在 Nexent 里注册 MCP：资源仓库 → MCP 仓库 → 添加 → 远程
#    名称 kimore_eval   URL http://<你的IP>:9100/sse

# ③ 导入智能体：智能体配置页 → 导入 → 选 liaoyuyoufang-agent-config-1.0.0.zip
#    （「我的 Agent」页不提供导入入口；本版前端也没有导出按钮，包由 tools/build_agent_package.py 重建）
# ④ 上传技能：skills/dist/S1.zip ... S5.zip
```

详细步骤见 [`docs/QUICKSTART.md`](docs/QUICKSTART.md)。

---

## 数据从哪来（重要）

本仓库的 Git 历史里**不放** KIMORE 原始数据，它放在 Release 附件里（**经数据集作者同意再分发**）：

**https://github.com/whxhandsome12138/My-Huawei-ICT/releases/tag/data-v1.0**

| 文件 | 大小 | 说明 |
| :-- | --: | :-- |
| `CG-….zip` | 1.81 GB | 健康组作者包（含作者 MATLAB 脚本与深度 AVI） |
| `GPP-….zip` | 1.67 GB | 患者组作者包（`BackPain` / `Stroke` / `Parkinson`） |
| `archive.zip` | 178 MB | 精简包（只有骨架 + 标签），只要跑服务下这个就够 |
| `draftKIMORE.pdf` | 1.9 MB | 论文草稿（口径依据） |
| `liaoyuyoufang-agent-config-1.0.0.zip` | 16 KB | 智能体配置包（`agent.json` + 五个技能），导入 Nexent 用 |
| `SHA256SUMS.txt` | 1 KB | 上述文件的 SHA256 |

为什么走 Release 不走 `git add`：Git 单文件硬上限 100 MB，`CG`/`GPP` 合计 3.5 GB 会被直接拒收；
免费 Git LFS 只有 1 GB 额度；Release 附件单文件上限 2 GiB，正好放得下，也不拖慢 `git clone`。

下载后先校验，再按 [`docs/DATA.md`](docs/DATA.md) 摆放：

```bash
sha256sum -c SHA256SUMS.txt                       # Linux / macOS
python tools/check_data.py --root <放 zip 的目录>   # 跨平台，逐条报通过/缺失/大小不符/哈希不符
```

引用：

> Capecci M, Ceravolo M G, Ferracuti F, et al. **The KIMORE dataset: KInematic assessment of
> MOvements and clinical scores for telerehabilitation of low back pain.** *IEEE Transactions on
> Neural Systems and Rehabilitation Engineering*, 2019, 27(7): 1436–1448.

数据仅用于科研与教学。仓库里带的 `mcp_server/fixtures/` 是**脱敏后的工具返回值**，
用于自检与评测，不是原始骨架。

---

## 部署到云上（一台机器搞定）

只想要评估服务公网可访问，2C2G 就够：

```bash
# 全新的 Ubuntu 22.04/24.04 上，一条命令
curl -fsSL https://raw.githubusercontent.com/<org>/My-Huawei-ICT/main/deploy/bootstrap.sh | bash
```

或者本地已 clone：

```bash
bash deploy/bootstrap.sh
```

脚本会装 Docker、拉代码、起 compose、跑 17 项自检，最后打印访问地址。
详细说明（安全组、HTTPS、SSE 反代为什么必须关缓冲）见 [`deploy/README.md`](deploy/README.md)。

---

## 我们刻意没做的事

写在前面，省得误会：

- **不做实时视频姿态估计**。MediaPipe / MMPose 已经把这件事做到工业级，我们用它当输入，不当卖点。
- **不预测临床评分**。数据集只公开了三层汇总分（cTS/cPO/cCF），没有 EAAQ 的 10 个分项；
  拿汇总分去训一个「预测分数」的模型，看起来漂亮但没有解释力，我们没做。
- **不宣称疗效**。参照分布是「同一数据集里其他人」的相对位置，不是临床常模。

---

## 引用

```bibtex
@misc{liaoyuyoufang2026,
  title  = {聊愈有方: 面向腰痛居家康复的可进化动作评估与随访决策智能体},
  author = {Tongji University Liaoyu Youfang Team},
  year   = {2026},
  note   = {Built on Nexent (MIT, Huawei Technologies Co., Ltd.) and the KIMORE dataset}
}
```

## 许可证

本仓库代码以 [MIT](LICENSE) 发布。第三方组件与数据集的授权见 [NOTICE](NOTICE)。
