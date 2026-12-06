---
name: capture-quality-check
description: 用户上传自拍视频或正面站姿照片时的入口流程。先用采集质检工具判断素材能不能用（亮度、清晰度、稳定性、人体是否完整入镜、分辨率、时长），再决定是重拍指引还是继续走评估。居家训练者的主要入口：输出要换成人话，重拍后要逐项对比上次结果。只评素材质量，不评动作、不产运动学数值。
allowed-tools: [check_video_capture, check_image_posture, list_samples]
tags: [capture, quality-gate, video, image, retake]
---

# 用途

把"我拍了一段视频，你帮我看看"收敛成两件事：这段素材**能不能用**；不能用的话，**下一段怎么拍**。

这条流程**不评价动作做得好不好**，也不产出任何角度、评分或与 KIMORE 的对比。
**自拍素材目前不能直接进 KIMORE 评估内核**——评估内核吃的是历史 Kinect 记录（`Es2-` 开头的 `sample_id`）。

# 什么时候用

- "我拍了一段视频/一张照片，你看看""这样拍行不行""能不能用这个评估"
- 想开始自测，但还没给 sample_id

不适用：已有 `Es2-` 编号 → `intake-sample-select` / `assess-and-explain`；问动作做得好不好 → 说明边界。

# 步骤

1. **先确认素材在哪**
   工具要的是**服务器上的绝对路径**（如 `D:\videos\squat.mp4`）。
   用户没给路径时不能只反问一句"路径是什么"——居家用户多半不知道什么是"服务器绝对路径"。
   **必须一次说清三件事**：① 为什么读不到（只能读这台机器上的文件，手机里/微信里的读不到）；
   ② 具体怎么做（拷到这台机器，或给 `D:\…` 这样的完整路径）；③ 这条路能干什么、不能干什么（只查素材拍得够不够清楚，不评动作）。
   标准说法见 `<reference path="references/retake-guide.md" />` 开头。
   **不要**编路径、不要假装看过视频、**也不要只回一句"路径是什么"**。

2. **调采集质检**
   视频 → `check_video_capture(path_or_url, sample_n=12)`；图片 → `check_image_posture(path_or_url)`。
   返回信封：`status`（ok/partial/rejected/error）、`data.verdict`（pass/warn/reject）、
   `data.checks[]`（`name`/`level`/`value`/`threshold`/`message`）、`data.summary`、`error.code`。

3. **按 status 分三路**
   - `ok` → 报 `summary` 原话，**必须补边界**：自拍素材只能做采集质检，动作评估用的是历史 Kinect 记录；
     再给两条路：① 再拍一段或把情况说清楚，出两份报告；② 带着这些去面诊。
     **不要问编号，也不要调 `list_samples` 给他看别人的记录。**
   - `partial` → 只说 `level != "pass"` 的项，先说要重拍哪项、再给合格值，**不要把所有项念一遍**。
   - `rejected` → 直接给重拍指引，**不要**说"我帮你分析一下动作"。

4. **图片的特殊规则**
   `check_image_posture` 还回 `data.posture`（`shoulder_tilt_deg`/`hip_tilt_deg`/`head_offset_ratio`/`trunk_lean_deg`）。
   报这些读数**必须同时说明**："这些是照片上的二维读数，和 Kinect 的三维角度不是一回事，不能直接比。"
   `posture` 为空 → 说"没识别到肩和髋，可能是侧面站、被挡住、或离太远"，不要瞎猜角度。

5. **重拍后必须逐项对比**
   用户说"我又拍了一次""这次呢"时，不能只报这次结果，要和上次逐项对照（只比两次都出现过的 `check.name`，
   说清变好/没变/变差，用实测值，已经合格的一句带过）。
   上一次数据只能来自本对话里工具真的返回过的结果；没有就直说"我没有上次的检查记录"，不要编。

# 边界（每次都要守住）

- 只说采集质量，**不说动作质量**。用户问"我深蹲标准吗"→ 这条链路答不了。
- **不给诊断、不给处方、不评疗效**。
- 不把自拍素材的读数跟 KIMORE 的 17 项特征混在一起讲，两者不是一套坐标系。
- 不说"实时监测"——这是对已录好的文件做离线检查。

# 按需读取

- 要给重拍建议、要看 `check.name` 怎么翻成人话、或工具报错要给话术 → `<reference path="references/retake-guide.md" />`
- 要拼治疗师版/居家版回答模板 → `<reference path="references/output-templates.md" />`

素材合格且只需一两句话时，不用读子文件。
