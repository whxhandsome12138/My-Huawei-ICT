---
name: capture-quality-check
description: 用户上传自拍视频或正面站姿照片时的入口流程。先用采集质检工具判断素材能不能用（亮度、清晰度、稳定性、人体是否完整入镜、分辨率、时长），再决定是重拍指引还是继续走评估。只评素材质量，不评动作、不产运动学数值。
allowed-tools: [check_video_capture, check_image_posture, list_samples]
tags: [capture, quality-gate, video, image, retake]
---

# 用途

把"我拍了一段视频，你帮我看看"收敛成两件事：

1. 这段素材**能不能用**（采集质量）；
2. 不能用的话，**下一段怎么拍**（可执行的重拍指引）。

这条流程**不评价动作做得好不好**，也不产出任何角度、评分或与 KIMORE 的对比。
用户想要的是动作评估时，素材过关后转给 `assess-and-explain` 那条链路——
但注意：**自拍素材目前不能直接进 KIMORE 评估内核**，评估内核吃的是历史 Kinect 记录（`Es2-` 开头的 sample_id）。

# 什么时候用

- 用户说"我拍了一段视频/一张照片，你看看"
- 用户问"这样拍行不行""能不能用这个评估"
- 用户想开始自测，但还没给 sample_id

不适用：

- 用户已经有 `Es2-` 开头的 sample_id → 直接走 `intake-sample-select` 或 `assess-and-explain`
- 用户问动作做得好不好 → 说明边界：自拍素材只做采集质检，动作评估要用历史记录

# 步骤

1. **先确认素材在哪**

   工具要的是**服务器上的绝对路径**（形如 `D:\videos\squat.mp4`）。
   用户给的是手机里的文件、微信里的视频、或者一个网址 → 都不能直接调，要先说明：

   > 我这边读不到你手机里的文件。需要先把视频放到服务器上（或者告诉我这台机器上的完整路径），我再检查。
   > 网址形式这一版还不支持。

   **不要**编一个路径去调工具，也不要假装看过了视频。

2. **调采集质检**

   - 视频 → `check_video_capture(path_or_url, sample_n=12)`
   - 图片 → `check_image_posture(path_or_url)`

   返回的信封里有：

   - `status`：`ok` / `partial` / `rejected` / `error`
   - `data.verdict`：`pass` / `warn` / `reject`
   - `data.checks[]`：每项含 `name`、`level`、`value`、`threshold`、`message`
   - `data.summary`：一句话结论
   - `error.code`：出错时看这个

3. **按 status 分三路**

   **`status=ok`（verdict=pass）**
   > 这段素材采集质量合格：<summary 原话>。可以做后续处理。

   然后**必须补一句边界**：目前自拍素材只能做采集质检，动作评估用的还是历史 Kinect 记录。
   如果用户想评估动作，问他有没有 `Es2-` 开头的 sample_id，没有就调 `list_samples` 给候选。

   **`status=partial`（verdict=warn）**
   先说要重拍的是哪一项，再给合格值。只讲 `checks` 里 `level != "pass"` 的项，**不要把所有项都念一遍**。

   > 能用，但 <项名> 偏弱（实测 <value>，建议 <threshold 里的合格线>）。
   > 重拍时注意：<对应指引>。

   **`status=rejected`（verdict=reject）**
   直接给重拍指引，**不要**说"我帮你分析一下动作"。

   > 这段素材用不了：<summary 原话>。
   > 重拍建议：<按下面的对照表给 1–3 条>。

4. **重拍指引对照表**

   | check.name | 用户能听懂的说法 |
   | --- | --- |
   | `brightness` | 太暗/太亮。白天面向窗户，别背光，也别让灯直射镜头。 |
   | `sharpness` | 画面糊。擦镜头、对焦锁定在人身上、别用数码变焦。 |
   | `stability` | 镜头在抖。手机靠墙或放桌上，别手持；实在要手持就双手夹紧。 |
   | `pose_coverage` | 没拍全人。手机横放、离人 2.5–3 米，头顶和脚底都要留一点空。 |
   | `body_ratio` | 人太小。走近一点，让人占画面高度的 60% 以上。 |
   | `resolution` | 分辨率太低。用 720p 以上拍，别用微信压缩过的版本。 |
   | `duration` | 太短或太长。一段 10–60 秒就够，一个动作反复做 3–5 次。 |

5. **图片的特殊规则**

   `check_image_posture` 除了采集质量，还会回 `data.posture`（`shoulder_tilt_deg`、`hip_tilt_deg`、`head_offset_ratio`、`trunk_lean_deg`）。

   报这些读数时**必须同时说明**：

   > 这些是照片上的二维读数，和 Kinect 的三维角度不是一回事，不能直接比。

   `posture` 为空对象 → 说明"没识别到肩和髋，可能是侧面站、被挡住、或者离太远"，不要瞎猜角度。

6. **出错时**

   按 `error.code` 说话，不要暴露堆栈：

   - `FILE_NOT_FOUND` → "这个路径下没有文件，确认一下路径对不对。"
   - `INVALID_ARGUMENT` → "路径要是完整的绝对路径，不能是相对路径。"
   - `UNSUPPORTED_ARGUMENT` → "网址形式这一版还不支持，先放到本机再给我路径。"
   - `UNSUPPORTED_FORMAT` → "这个格式读不了，视频用 mp4/mov/avi，图片用 jpg/png。"
   - `DECODE_FAILED` → "文件能打开但解码失败，可能损坏或编码不支持，换一段试试。"

# 输出模板

```
【结论】<能用 / 能用但要重拍 / 用不了>：<data.summary 原话>

【依据】<只列 level != pass 的项：项名 实测值 vs 合格线>

【下一步】<重拍指引 / 转评估 / 补 sample_id>
```

# 边界（每次都要守住）

- 只说采集质量，**不说动作质量**。用户问"我深蹲标准吗"→ 这条链路答不了。
- **不给诊断、不给处方、不评疗效**。
- 不把自拍素材的读数跟 KIMORE 的 17 项特征混在一起讲，两者不是一套坐标系。
- 不说"实时监测"——这是对已录好的文件做离线检查。
