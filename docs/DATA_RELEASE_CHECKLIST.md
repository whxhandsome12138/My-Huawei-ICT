# 数据交付合规核验单（B5）

> 边界：B 只出「授权 + 校验」两件事的核验结论，上传与发布由 C 执行（C5）。
> **结论：授权已取得、清单已发布、四件数据的哈希与 GitHub 上的 digest 一致。** 还有四处需要收口，见第 5 节。

## 1. 现状（2026-11-29 核验）

Release [`data-v1.0`](https://github.com/whxhandsome12138/My-Huawei-ICT/releases/tag/data-v1.0) 现有 6 个附件。

| 附件 | 字节 | GitHub digest（前 12 位） | 在 `data/SHA256SUMS.txt` 里 | B 侧核验 |
| :-- | --: | :-- | :-: | :-- |
| `CG-20261123T070200Z-1-001.zip` | 1,897,411,626 | `d5724dcae436` | 是 | 与清单一致（未本地留存，比对的是 GitHub digest） |
| `GPP-20261123T070200Z-1-001.zip` | 1,748,561,304 | `46b934cb1bfe` | 是 | 同上 |
| `archive.zip` | 186,678,342 | `ea1569e9bf34` | 是 | **本地副本实测哈希 = 清单 = GitHub digest，三方一致** |
| `draftKIMORE.pdf` | 1,980,143 | `18db6903e3ff` | 是 | 与清单一致；本地另有一份论文 PDF 哈希为 `b900182a6d8b`（2,220,996 字节），**不是同一份**，引用时以清单为准 |
| `liaoyuyoufang-agent-config-1.0.0.zip` | 60,904 | `4a9df9af0f10` | **否** | 它是代码产物（智能体配置包），不是数据。2026-12-05 拆出 `references/`（19 条目）；2026-12-06 随 v65 重打（19 → 21 条目，`agent.json.prompt.role` 8223 字符）→ v67（role 8492）→ v71（加 `references/local-context.md` 与能力目录两个工具，21 → 24 条目，role 8712）→ 2026-12-07 凌晨 v74（role 9135）→ **v76（role 9317 字符，含长度族单位与相对阈值两条新规则；与平台 v76 的 9318 差一个行尾换行）**；同一版内又补了包内 `README.md` 的「安全护栏必须单独补」一节（护栏属版本快照，不在 `agent.json` 里），55,539 → 56,393 B；随后把 `tools/set_guardrail.py` 也打进包（`--agent <id> --show` 看缺口、去掉 `--show` 幂等补齐 8 条），24 → **25 条目**、60,547 B → **2026-12-07 晚随 v78 重打（`agent.json.prompt.role` 9,687 字符，含【随访记账】四条；与平台 v78 的 9,688 差一个行尾换行），25 条目、60,904 B** |
| `SHA256SUMS.txt` | 1,036 | `e2f7e2a7adc0` | — | 清单自身没有自校验行；GitHub digest 可作外部锚点 |

复验命令（任何人可跑）：

```bash
sha256sum -c data/SHA256SUMS.txt              # Linux / macOS
python tools/check_data.py --root <放 zip 的目录>   # 跨平台，逐条报通过/缺失/大小不符/哈希不符
```

## 2. 授权链

| 位置 | 写了什么 | 是否一致 |
| :-- | :-- | :-: |
| `data/README.md` | 「经数据集作者同意再分发（2026-11-27）」 | ✓ |
| `NOTICE` 第 2 节 | 同上，并写明仅科研教学、需引用原文、论文草稿不构成再授权 | ✓ |
| Release 说明 | 同上，并留了「有异议请在 Issues 提出，会立即移除」 | ✓ |

三处口径一致，这一点做得对。**缺的是回执本身**：没有一封邮件/截图/文档存档说明「谁、在什么时候、以什么方式同意了哪几个文件」。评审或权利人追问时，只能指向这三处自述，属于「自证」。

## 3. 许可分开表述（已到位，引用时照抄）

> 代码以 MIT 发布（`LICENSE`）。KIMORE 数据不属于 MIT：版权归原论文作者，按作者条款仅限科研与教学，使用时须引用 Capecci et al., IEEE TNSRE 2019, 27(7):1436–1448。`data-v1.0` 中的论文草稿版权在 IEEE 与作者，随附件提供仅为便于核对口径，不构成对论文的再授权。

**禁止出现的表述**：「数据也是 MIT 开源」「可自由商用」。

## 4. B 侧的补充校验工具

| 工具 | 用途 | 是否需要数据副本 |
| :-- | :-- | :-: |
| `tools/check_data.py`（C 提供） | 比对 `data/SHA256SUMS.txt` 的 4 个数据文件 | 是 |
| `tools/cohort_audit.py`（B，本次新增） | 复算 67 段分析队列 | 是 |
| `tools/group_gradient.py`（B，本次新增） | 按组统计 cTS（描述性） | 是 |

三个都不依赖 openpyxl / pandas，只用标准库，数据副本放哪都能跑。

## 5. 还差什么（按重要性）

1. **授权回执存档**：把作者同意的原始邮件导出为 `data/AUTHORIZATION.md`（或截图 + 文字说明），写清同意范围（骨架 / 评分 / 深度视频 / 论文）。这是唯一还可能被追问的点。
2. **论文 PDF 的去留**：`draftKIMORE.pdf` 是 IEEE 出版物，作者对数据集的同意**不覆盖**论文版权。建议改成 DOI 链接（`https://doi.org/10.1109/TNSRE.2019.2923060`），或让作者在回执里一并确认。
3. **agent-config zip 与清单的关系**：它和数据集放在同一个 Release，但不在 `SHA256SUMS.txt` 里。要么补进清单，要么挪到代码 Release（`v1.0.1` 已存在，更合适）。
4. **Release 说明的笔误**：正文里 `^Grchive.zip` 应为 `archive.zip`（反引号被转义吃掉了）。

可选项：`SHA256SUMS.txt` 里加一行自校验（把清单自身哈希写进 Release 说明即可，不必自引用）。

## 6. 一句话给 A 用

> 数据经作者同意再分发，四个数据文件的 SHA256 已随 Release 发布，任何人可用 `sha256sum -c` 或 `python tools/check_data.py` 逐条复核；代码 MIT 与数据许可分开表述，数据仅限科研与教学。
