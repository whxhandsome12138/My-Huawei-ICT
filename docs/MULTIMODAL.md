# 多模态端到端串链（P1-⑧）

一条命令把「采集质检 → 动作评估 → 双份报告 + PDF」串起来跑，结果全绿才算通。

```bash
python repo/tools/multimodal_chain.py                       # 默认用 pose_good.mp4 + Es2-467acf…
python repo/tools/multimodal_chain.py --video <文件> --sample Es2-xxxx
```

产物：`repo/release/multimodal_chain.json`（16 项断言 + 证据摘要，每次覆盖）。

## 1. 串的到底是什么

| 步 | 服务 | 工具 | 这一步证明什么 |
| :-: | :-- | :-- | :-- |
| 1 | 9702 `capture_quality` | `check_video_capture` | 素材进得来：亮度/清晰度/稳定性/姿态覆盖四项指标 + 帧数，`verdict` 与 `status` 一致 |
| 2 | 9700 `kimore_eval` | `assess_exercise` | 读数出得来：3 条偏离，`deviation_rule.selection` 是 `family_quota:angle<=2,length<=1` |
| 3 | 9702 | `dual_report` | 报告落得下：康复师版 / 居家版两份 markdown + 两份 PDF（各 >30 KB），康复师版含 17 行读数表与「结果定位」 |
| 4 | 9702 | `dual_report`（红旗叙事） | 安全边界生效：红旗是康复师版第 1 节、居家版顶部置顶、全文无处方句 |

## 2. 为什么必须用真人有姿态的视频

`capture_mcp/samples/synth_good.mp4` 是合成帧，亮度/清晰度都过，但**没有人**——`check_video_capture` 的 `pose_coverage` 为 0，`status=rejected`。所以串链默认按顺序找：

1. `repo/media_share/pose_good.mp4`（仓库里不入库，见 `.gitignore`）
2. `E:\study\3u\ICT\test\My-Huawei-ICT\media_share\pose_good.mp4`（部署副本里的真样本）
3. `repo/capture_mcp/samples/synth_good.mp4`（兜底，会在第 1 步失败并提示）

这不是脚本的缺陷，是「素材不合格就不该出报告」这条规则在起作用——合成帧过不了质检，正好说明质检不是摆设。

## 3. 红旗硬门的四条断言

| 断言 | 判据 |
| :-- | :-- |
| 命中 | `data.red_flag.hit is True`、`items` ≥2、`action == "refer_first"` |
| 置顶 | 康复师版里 `### 1 红旗信号` 的下标早于 `结果定位` / `采集质量逐项判定` |
| 无处方 | 全文不出现 `每天做 N` / `每组 N` / `每周 N` / `次/天` / `分钟/次` / `N 次 N 组` |
| 居家侧 | 居家版前 400 字里出现 `⚠` 或「红旗」 |

`capture_mcp/selfcheck.py` 里同样四条（部署目录跑：`cd E:\study\3u\ICT\test\My-Huawei-ICT` → `capture_mcp\.venv\Scripts\python.exe capture_mcp\selfcheck.py --port 9702` → 60/60 PASS）。

## 4. 串链没覆盖的部分（写清楚，不吹）

- **平台侧视觉语言模型**（`analyze_video` / `analyze_image`）走的是智能体工具槽位，必须经 `/api/agent/run` 上传媒体才能触发；本脚本只证明「MCP 侧的串联」，VLM 观察作为 `observations` 参数**原样注入**（`dual_report` 的契约如此：只引用、不参与判定）。
- **PDF 的视觉排版**没做像素级校验，只校验存在与体积；版式问题靠人看。
- 一次串链约 40–60 s（含两份 PDF 渲染，单份约 1.2 s）。

## 5. 与评分项的对应

- ①「编排与 MCP/Skill 深度集成」：三个服务、两种传输（SSE）、一条链跑通，不是各调各的。
- ②「资产激活业务价值」：采集质检不通过就不出报告，这条在合成帧上真的挡住了。
- ④「交互与能力沉淀」：两份报告 + 红旗硬门 = 同一份数据给两种读者的两种说法，且说错话会被拦。