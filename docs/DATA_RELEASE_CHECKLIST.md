# 数据交付合规清单（B5）

> 边界：**B 只出「授权文件 + 校验清单」，上传与发布由 C 执行（C5）。**
> 结论先说：**校验机制已就绪，书面授权还没拿到。** 未拿到之前，不建议把原始数据放进公开 release。

## 0. 状态一览

| # | 要求 | 当前状态 | 谁做 |
| :-: | :-- | :-- | :-- |
| 1 | 作者书面再分发授权 | **未取得**（只有 Kaggle 镜像入口，条款未书面确认） | B 拟稿 → 用户/导师发信 |
| 2 | SHA256 校验清单 | **机制就绪**：`tools/checksums.py` 生成/校验；待对实际资产跑一遍 | B 出格式与脚本，C 在发布目录执行 |
| 3 | 代码 MIT 与数据许可**分开表述** | 代码侧已分开（`LICENSE` + `NOTICE` 第 2 节）；**发布说明还没写** | C 写 release note，用第 3 节的模板 |

## 1. 作者再分发授权（最关键，且目前是空的）

### 已知事实（有出处的）

- 数据来源：Kaggle 镜像 [kimore-dataset](https://www.kaggle.com/datasets/dineshmanideep/kimore-dataset/data)，本地 ZIP SHA-256 `ea1569e9bf3472423b3cdc2f3abd2f76d1023c4793f4742517bcb4e32842b09a`（1,983 文件）。
- 论文 §II.F 写明 RGB 视频需要向作者申请并签 EULA；**骨架 CSV 的再分发条款没有找到书面说明**。
- 本地材料里明确记录：「作者包与该镜像的对应关系、数据使用和再分发条款仍待确认」（B 侧证据：`exercise_assessment/reports/data_audit.md`，内部材料，不进公开仓库）。
- 仓库 `NOTICE` 第 2 节已经写了「本仓库不包含原始数据，也未再分发其任何派生原始记录」。

### 风险

`data-v1.0` 如果确实带了 3.5 GB 数据集，就构成**对 KIMORE 原始数据的再分发**。在没有书面授权的情况下，风险是「被要求下架 / 追责」，属于中高风险，且发生在评审期内最难处理。

### 两条出路（选一条）

| 方案 | 做法 | 代价 |
| :-- | :-- | :-- |
| A. 先要授权（推荐） | 用附录 A 的信发一封邮件给论文通讯作者，拿到书面同意后再公开数据资产 | 等待时间不可控；可先把 release 设为草稿/私有 |
| B. 指路 + 校验 | 数据资产换成「下载说明 + SHA256 清单 + 摆放脚本」，代码与 fixtures 照常公开 | 评委会多一步下载；但不违规 |

在授权到手之前，**数据资产至少要保持私有或仅评审可见**，并在发布说明里写清「数据按原作者条款使用」。

## 2. SHA256 校验清单

### 生成与校验（一条命令）

```powershell
# 在发行目录里生成（路径按字典序，格式与 sha256sum 兼容）
python tools/checksums.py make --root dist\data-v1.0 --out dist\data-v1.0\SHA256SUMS.txt

# 换一台机器校验（任何不符都会非 0 退出并列出缺失/不符/多余）
python tools/checksums.py verify --root dist\data-v1.0 --sums dist\data-v1.0\SHA256SUMS.txt
```

清单格式（GNU coreutils 兼容，所以 `sha256sum -c SHA256SUMS.txt` 也能用）：

```text
<sha256>  <relative/path>
```

### 「三件套」指的是

1. **`SHA256SUMS.txt`**：每个资产一行，覆盖 release 里的全部文件；
2. **资产映射表**（第 4 节）：每个资产 → 来源 → 授权依据 → 哈希，评委照表能追到源头；
3. **校验说明**：发布说明里给出上面两条命令，以及清单文件自身的哈希。

### 本地已核过的哈希（可作为示范行）

| 文件 | SHA-256 | 出处 |
| :-- | :-- | :-- |
| `kaggle_archive.zip`（数据集镜像） | `ea1569e9bf3472423b3cdc2f3abd2f76d1023c4793f4742517bcb4e32842b09a` | `exercise_assessment/reports/data_audit.md` |
| KIMORE 原论文 PDF（13 页） | `b900182a6d8b195270350ece48fddca4e1266e80368a59d109d24b156625004e` | 同上 |
| `Es2-467acf3acb6a8191d6ef` 的骨架位置文件 | `698c50b546f1920abdb2caceee2ae21f839519e9a15512e4fcef552a35c9660f` | `manifest.csv → source_hash` |

## 3. 许可分开表述（发布说明可直接抄）

```text
许可说明

本仓库的代码（含 mcp_server / ontology / skills / demo / deploy / tools）以 MIT 许可发布，
版权归本团队所有，条款见 LICENSE。

data-v1.0 中的 KIMORE 数据**不属于 MIT 许可范围**：其版权归原论文作者所有，
按作者条款仅限科研与教学使用，使用时须引用：

  Capecci M, Ceravolo M G, Ferracuti F, et al. The KIMORE dataset: KInematic assessment of
  MOvements and clinical scores for telerehabilitation of low back pain. IEEE TNSRE, 2019,
  27(7): 1436-1448.

本团队不主张对上述数据的任何额外权利，也不对其适用性作任何担保。
```

**禁止出现的表述**：「本项目全部开源（MIT）」「数据也已 MIT 授权」「可自由商用」。

## 4. 六个资产映射表（待 C 填）

> 表结构先定下来，C 把 `data-v1.0` 的实际资产名填进去；每个资产必须能追到「一纸授权说明」。

| # | 资产名 | 内容 | 来源 | 授权依据 | SHA-256 | 状态 |
| :-: | :-- | :-- | :-- | :-- | :-- | :-- |
| 1 | （待填） | | | | | |
| 2 | （待填） | | | | | |
| 3 | （待填） | | | | | |
| 4 | （待填） | | | | | |
| 5 | （待填） | | | | | |
| 6 | （待填） | | | | | |

「授权依据」一栏只能填三种值：**作者书面同意** / **仅指路不分发（引用作者条款）** / **本团队自有**。填不出来的资产，就不该出现在公开 release 里。

## 5. 还差什么

- [ ] 书面授权：需要用户/导师决定是否发附录 A 这封信（B 不代发）。
- [ ] 六个资产清单：等 C 提供 `data-v1.0` 的资产名与体量。
- [ ] 发布说明：C 写，用第 3 节模板。
- [ ] 跑一次 `tools/checksums.py make`：C 在发行目录执行，把 `SHA256SUMS.txt` 一起发布。

## 附录 A：授权申请书（中英对照，可整段发）

> 主题：KIMORE 数据集在开源仓库中的使用与引用说明

```text
尊敬的 Capecci 教授及各位作者：

我们是同济大学参加华为 ICT 大赛（赛题三：可进化决策智能体）的学生团队。
我们的作品「聊愈有方」把 KIMORE 数据集的骨架序列做成可调用的动作评估工具，
并在开源仓库中提供可复现的演示。我们**不希望**在未经允许的情况下再分发原始数据。

想向您确认三件事：
1. 我们的用法（离线科研复现 + 竞赛演示，不商用）是否在您允许的范围内；
2. 是否允许我们在仓库中**再分发**骨架 CSV 与临床评分工作簿；如不允许，
   我们会改为只提供下载指引与 SHA-256 校验清单；
3. 引用格式与致谢文字是否以上述论文为准。

如需我们补充说明或签署任何形式的协议，请告知。感谢您公开这份数据。

此致
敬礼
「聊愈有方」团队
```

```text
Subject: KIMORE dataset — use and redistribution in an open-source repository

Dear Prof. Capecci and co-authors,

We are a student team from Tongji University taking part in the Huawei ICT Competition
(Track 3: evolvable decision agents). Our project packages the KIMORE skeleton sequences
into callable movement-assessment tools and ships a reproducible demo in an open repository.

We are writing to confirm:
1. whether our use (offline research reproduction plus a competition demo, non-commercial)
   is within the terms you allow;
2. whether we may redistribute the skeleton CSVs and clinical score workbooks in the
   repository; if not, we will publish download instructions and a SHA-256 manifest only;
3. whether the citation above is the correct form of attribution.

We are happy to sign any agreement you require. Thank you for making the dataset available.

Kind regards,
Team Liaoyuyoufang
```
