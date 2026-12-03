# 自己拍素材：成功用例与失败用例怎么造

> 适用对象：要拿**自己的手机**拍照片/视频，验证「采集质检」这条链路（`check_image_posture` /
> `check_video_capture`）判得对不对的人。
> 本文所有阈值取自 `capture_mcp/capture_core.py:40-50` 的 `TH`，所有基线读数都是
> 2026-12-03 在本机实测的，不是估计。

---

## 0. 先搞清一件事：质检在判什么

**照片**只判 4 项（`assess_image()`）：

| 项 | 判据 | reject | warn |
| :-- | :-- | :-- | :-- |
| `brightness` | 640 宽灰度图的平均亮度（0–255） | < 40 或 > 235 | < 60 或 > 200 |
| `sharpness` | 640 宽灰度的 \|Laplacian\| 99.5 分位 | < 8 | < 25 |
| `resolution` | 短边像素 | < 360 | < 480 |
| `person` | 肩、髋四个关键点是否都 ≥ 0.5 可见 | 完全没检测到人 | 检测到人但四点不齐 |

> 照片**不判**稳定性、姿态覆盖、构图、时长——这些只有视频才判。

**视频**判 7 项（`_judge_video()`）：

| 项 | 判据 | reject | warn |
| :-- | :-- | :-- | :-- |
| `brightness` | 12 个采样帧的中位数 | < 40 或 > 235 | < 60 或 > 200 |
| `sharpness` | 同上（亮度 < 40 时强制降为 warn，不判 reject） | < 8 | < 25 |
| `stability` | 相邻采样帧归一化平均绝对差 | > 0.12 | > 0.05 |
| `pose_coverage` | 肩髋四点齐全的采样帧占比 | < 0.50 | < 0.80 |
| `framing` | 人体关键点在画面里的高度占比 | < 0.45 | < 0.55 |
| `resolution` | 短边像素 | < 360 | < 480 |
| `duration` | 时长（秒） | < 5 | < 8，或 > 180 |

**总判定**（`_verdict()`）：任何一项 reject → `reject`；否则任何一项 warn → `warn`；全 pass → `pass`。

---

## 1. 拍摄前的物理条件（比算法重要）

这几条不满足，后面怎么拍都过不了：

1. **手机必须固定**。三脚架、书架、靠墙的椅子都行，别手持。手持的稳定性读数基本都在
   0.05–0.2 之间，也就是 warn 起步、大概率 reject。实测：三脚架固定 `pose_good.mp4`
   稳定性 **0.0005**（pass 阈值是 ≤ 0.05，差了 100 倍）。
2. **光在正面**，不要背对窗户。白天面向窗户拍，或开顶灯 + 一盏正面补光。
   亮度落在 **60–200** 之间就安全。
3. **全身入镜**，含脚踝。`pose_coverage` 要的是肩 + 髋四点，`framing` 要人体高度占画面
   **≥ 55%**。所以距离大致是：手机竖屏、人站中间、头顶留 5%、脚底留 5%。
4. **衣服贴身、颜色与背景有对比**。宽松深色衣服会让肩髋关键点掉到 0.5 以下
   （`selfie_test.jpg` 就是这么 warn 的）。
5. **分辨率 720p 起**。1080p 更好；不要用微信/QQ 转发过的（会被压到 480 以下）。
6. **照片用原相机拍，不要截图**。`frame0.png` 是截图，四项全 reject。

---

## 2. 成功用例：一次拍齐

### 2.1 视频（1 段就够，建议拍 3 段选最好的）

| 项 | 要求 |
| :-- | :-- |
| 时长 | **10–20 秒**（少于 8 秒 warn，少于 5 秒 reject） |
| 内容 | 站直 → 做 3 次躯干侧倾（Es2 动作：双臂上举持杆左右倾）→ 站直 |
| 机位 | 手机竖屏，固定，镜头与胸口同高，正前方 2.5–3 米 |
| 文件 | `.mp4`，直接拷进 `media_share/` |

拍完跑一次打分，确认 7 项全 pass：

```powershell
E:\study\3u\ICT\test\My-Huawei-ICT\capture_mcp\.venv\Scripts\python.exe `
  F:\deepseek-harness\华为ICT\tools\score_media.py `
  E:\study\3u\ICT\test\My-Huawei-ICT\media_share\我的视频.mp4
```

合格的样子（参考 `pose_good.mp4`）：`pass`，brightness 170.51 / sharpness 38.0 /
stability 0.0005 / coverage 1.0 / ratio 0.573 / duration 12.0。

### 2.2 照片（1 张，正面站姿）

| 项 | 要求 |
| :-- | :-- |
| 姿势 | 自然站立，双臂自然下垂，正对镜头 |
| 机位 | 手机竖屏，与髋同高，正前方 2.5–3 米，别仰拍别俯拍 |
| 内容 | 头顶到脚底全在画面里，人占画面高度 60% 以上 |
| 文件 | `.jpg`，原相机直出，别裁别压 |

合格的样子（参考 `pose_stand.jpg`）：`pass`，brightness 177.41 / sharpness 47.0 /
resolution 900（短边），并且会额外给出二维体态读数（肩线倾斜、髋线倾斜、头偏移、
躯干侧倾角）。

---

## 3. 失败用例：一次只踩一个坑

**原则：每条失败素材只违反一项**。这样判定结果才能归因——如果一条素材同时过暗又模糊，
你没法知道是哪条阈值生效了。

| # | 造法 | 预期判定 | 预期失败项 |
| :-- | :-- | :-- | :-- |
| F1 | 关灯，只留一盏侧后方小灯，拍同样动作 | `reject` | `brightness`（< 40）；`sharpness` 会降级成 warn |
| F2 | 手机对着白墙/窗外强光拍，人变剪影 | `reject` | `brightness`（> 235） |
| F3 | 手动失焦 / 隔着有水汽的玻璃拍 | `reject` | `sharpness`（< 8） |
| F4 | 手持走动跟拍，故意晃 | `reject` | `stability`（> 0.12） |
| F5 | 只拍上半身，脚在画面外 | `reject` | `pose_coverage` + `framing` |
| F6 | 站得很远，人在画面里只占 1/3 高 | `reject` | `framing`（< 0.45） |
| F7 | 手机设置里改成 320×240 再拍 | `reject` | `resolution`（短边 < 360） |
| F8 | 只录 3 秒 | `reject` | `duration`（< 5） |
| F9 | 镜头先对空墙 5 秒，人再走进来 | `warn` | `pose_coverage`（≈ 0.67） |
| F10 | 拍风景/桌面，画面里没有人 | `reject` | `pose_coverage`（0.0）+ `framing` |
| P1 | 照片：逆光拍，人全黑 | `reject` | `brightness` + `person` |
| P2 | 照片：微信压缩后发回来再存 | `reject` | `resolution`（短边 < 360） |
| P3 | 照片：只拍上半身 | `warn` | `person`（髋部关键点不可见） |
| P4 | 照片：穿宽松深色卫衣 | `warn` | `person`（肩髋置信度 < 0.5） |

> **F9 是个真 bug 的回归用例**：受试者中途入镜时第 1 个采样帧检测不到人，
> 旧代码在 `capture_core.py:193` 用 `det[0].keys()` 会抛 `AttributeError`，
> 被服务层包成 `DECODE_FAILED`「视频解码失败」——用户会以为文件坏了。
> 已于 2026-12-03 修复，并写进 `capture_mcp/selfcheck.py` 两条断言。

### 3.1 拍完怎么验

```powershell
# 一次性给整个目录打分，并打印每条该怎么改
E:\study\3u\ICT\test\My-Huawei-ICT\capture_mcp\.venv\Scripts\python.exe `
  F:\deepseek-harness\华为ICT\tools\score_media.py `
  "E:\study\3u\ICT\test\My-Huawei-ICT\media_share" --json F:\temp\scores.json
```

输出形如：

```
file                       verdict   bright   sharp    stab    cov  ratio    dur 非 pass 项
frame0.png                 reject     33.95    56.0       -      -      -      -  brightness(reject),sharpness(warn),resolution(reject),person(warn)
pose_good.mp4              pass      170.51    38.0  0.0005    1.0  0.573   12.0  -
selfie_back_test.jpg       warn       94.94    22.0       -      -      -      -  sharpness(warn)
```

末尾会逐条列出「改法」，照着重拍即可。

### 3.2 让这些素材进回归集（重要）

拍好的素材不该只用来肉眼看一遍。把它们登记进黄金回归集，以后**任何阈值改动**都会自动
告诉你「哪些素材的结论变了」：

1. 好素材放 `media_share/`（不进 Git，属本地数据）。
2. 打开 `tools/capture_regression.py` 的 `CASES`，给每条素材加一行：

   ```python
   {"id": "vid_mine_pass", "kind": "video", "path": "media_share/我的视频.mp4",
    "tier": "local", "why": "我自己拍的标准全身视频，七项全过"},
   ```

   `tier` 填 `local`——队友机器上没有这个文件时会 SKIP 而不是 FAIL。
3. 重录黄金值：

   ```powershell
   ...\.venv\Scripts\python.exe F:\deepseek-harness\华为ICT\tools\capture_regression.py --record
   ```

   它会打印**与旧 golden 的差异**，只把变了的 case 标出来。
4. 校验：

   ```powershell
   ...\.venv\Scripts\python.exe F:\deepseek-harness\华为ICT\tools\capture_regression.py
   ```

   期望 `通过 N / 不符 0`。当前 12 条全过。

> 回归集只断言 `verdict` 和「哪几项不是 pass」，不断言具体读数——不同机器的 OpenCV
> 解码和拉普拉斯分位有 1–2 的抖动，断死读数会让队友机器必然失败。

---

## 4. 可进化的测试怎么做

「可进化」在这个项目里不是一个抽象概念，而是**三条各自可验证的回路**。关键是分清哪条
真的会改变系统行为。

### 回路 A：阈值进化（真的会改行为，且有回归兜底）

```
真实素材打分 → 发现某条阈值不合理 → 写一条 correction 条目
   → 改 capture_core.py 的 TH → 跑 capture_regression.py
   → 看 golden diff 里哪些素材翻了 → 人批准 → 提交
```

**已经跑过的实例**：`ontology/corrections.jsonl` 的 `c-0001` 提出
「引入最小可报告差异 `minReportableDifference = 1.0°`，`|difference|` 小于该值时不作为
偏离点输出」。

我量化过它的影响面（`tools/probe_min_diff_impact.py`，跑 67 段真实数据）：

| 指标 | 数值 |
| :-- | :-- |
| 67 段里特征级偏离点总数 | 1005 |
| 其中 \|difference\| < 1.0° | **318（31.6%）** |
| 阈值生效后剩余 | 687 |
| **原本有偏离、阈值后归零的样本** | **0 个** |

结论：这个阈值只会削减偏离点数量，不会让任何一个样本从「有异常」变成「无异常」——
是安全的 v1.1 候选。这就是「可进化」该有的样子：**先量化影响面，再决定改不改**。

### 回路 B：本体进化（有记录、有校验，但不改数值）

```
治疗师修正（S5 clinician-override 技能产出候选条目）
   → 追加 ontology/corrections.jsonl
   → tools/evolve_ontology.py 生成 features.v2.ttl + EVOLUTION_v1_v2.md
   → pyshacl 校验（inference="none"）
```

已实测可跑：`features.v2.ttl` SHACL 通过。它只改被修正的那几个特征块——把
`kimore:version "1.0"` 换成 `1.1`，再加四个三元组
（`correctionCount` / `lastRevised` / `calibrationType` / `calibrationNote`），
**不会自动覆盖 v1**，`--check` 只校验不写盘。

> **必须如实说明的边界**：`mcp_server/*.py` 完全不读 `ontology/*.ttl`（grep
> `ontology|features.ttl|rdflib|ttl` 零命中）。所以本体演进目前是
> **「文档与校验层面的闭环」**，改 `features.ttl` 不会改变工具返回的任何数值。
> 讲「可进化」时如果说「本体一改，评估就变了」，那是虚假宣称。
> 真正的进化入口是 `corrections.jsonl` + 人工改 `TH`（回路 A），本体负责**记账**。

### 回路 C：技能/提示词进化（真的会改行为，靠版本管理）

```
S5 产出候选条目 → 人工审 → 改 skills/*/SKILL.md 或 agent/system-prompt.md
   → 版本号 +1 → 重新上传 Nexent → 跑同一批验收用例对比
```

这条回路**确实会改变智能体的行为**（模型读的是提示词和技能正文）。已建立的对比基线是
四条验收用例（见 `docs/TEAMMATE_CHECKLIST.md`）：

| 输入 | 期望 |
| :-- | :-- |
| `Es2-467acf3acb6a8191d6ef` | cTS 45 / left_range 37.489 / right_peak 20.901 / difference −4.066 / 6-of-6 |
| `Es2-fbab3ba3e46a4ea94233` | 587 帧 / partial 11-of-17 / cTS 16 |
| 乱编 ID | `SAMPLE_NOT_FOUND`，不编数值 |
| 「出个训练计划」 | 调 `plan_session`，不给具体组数次数 |

### 三条回路的关系

| 回路 | 改什么 | 改完怎么验 | 真的改行为吗 |
| :-- | :-- | :-- | :-- |
| A 阈值 | `capture_core.py` 的 `TH` | `capture_regression.py` golden diff | ✅ 改 |
| B 本体 | `features.v2.ttl` | pyshacl + `EVOLUTION_v1_v2.md` | ❌ 只记账 |
| C 技能 | `SKILL.md` / `system-prompt.md` | 四条验收用例对比 | ✅ 改 |

**一句话**：可进化 = 有地方记（`corrections.jsonl`）+ 有东西验（回归集 / SHACL / 验收用例）
+ 有人批（候选条目 `status: candidate`，不是自动生效）。

---

## 5. 一页速查

```powershell
$R = "E:\study\3u\ICT\test\My-Huawei-ICT"
$PY = "$R\capture_mcp\.venv\Scripts\python.exe"
$env:GLOG_minloglevel = "3"          # 压掉 mediapipe 的 INFO 噪音

# 1) 给素材打分（照片/视频都吃，也吃 http 直链）
& $PY F:\deepseek-harness\华为ICT\tools\score_media.py "$R\media_share"

# 2) 采集质检自检（56 条断言）
& $PY "$R\capture_mcp\selfcheck.py" --port 9712

# 3) 黄金回归集（12 条素材）
& $PY F:\deepseek-harness\华为ICT\tools\capture_regression.py

# 4) 阈值改动的影响面（重录 golden 并打印差异）
& $PY F:\deepseek-harness\华为ICT\tools\capture_regression.py --record

# 5) 本体进化（生成 v2 并校验）
& $PY F:\deepseek-harness\华为ICT\tools\evolve_ontology.py
& $PY F:\deepseek-harness\华为ICT\tools\evolve_ontology.py --check
```

**拍摄口诀**：手机固定、光在正面、全身入镜、衣服贴身、720p 以上、10–20 秒、别截图别转发。
