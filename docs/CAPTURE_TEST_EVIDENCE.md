# 采集质检实测证据（真实手机素材）

2026-12-09 用两段真机竖拍视频 + 一张站姿照片，把采集质检链路从「工具层」到
「智能体层」完整跑了一遍，产出全部留在这里，可复现、可回溯。

- 素材原始文件：`source/`
- 工具层直接调用的双份报告（康复师版 / 居家版，PDF + Markdown）：`agent_run/`
- 智能体（App 9740）界面里的对话与截图：`app_run/`
- 关键帧骨架与角度标注图：`montage_*.png`、`peak_*.png`
- 结论汇总：本文

## 1 结论先看

| 素材 | 质检判定 | 结论 |
|---|---|---|
| `side_bend_A_back.mp4`（背面拍、手持手机举过头顶） | WARN | 亮度 113.13、清晰度 102.5、稳定性 0.0262、人体覆盖 100% 全部 PASS；**唯一不达标是 crop 0.083**——有 8.3% 的采样帧手臂/手机顶出画面。另外这是背面拍，左右要互换才能对上解剖侧，**建议重拍正面** |
| `side_bend_B_front.mp4`（正面拍、手持白色 A4 纸板举过头顶） | PASS | 九项全过：亮度 113.56、清晰度 102.0、稳定性 0.0359、覆盖 100%、模糊帧 0.0%、无裁切、人体高度占 0.747、短边 720 px、23.9 s |
| `standing_front.jpg`（1706×1280 原图） | WARN | 亮度 45.22 偏暗（合格线 60–200）；清晰度 112.0、短边 1280 px、人体检测 PASS |

两段视频都是 Es2（左右侧弯）动作，每侧约 **9 次**（KIMORE 论文口径要求每侧 5 次，
次数够）。两段都只有约 23.5 s，比指南建议的 10–20 s 略长，不算问题。

## 2 二维动作读数（本机按 `tools/verify_features.py` 口径复算）

口径：`atan2(肩中点x−髋中点x, 髋中点y−肩中点y)` → 3 阶 Butterworth 1 Hz 低通 →
左侧取负 → 丢前 29 帧；峰高度取均值、峰间距取 `n//10`，谷按 `n//8` 找。

| 特征 | A（背面） | B（正面） |
|---|---|---|
| `torso_tilt_left_peak` | 29.92° | 24.82° |
| `torso_tilt_left_range` | 48.89° | 47.92° |
| `torso_tilt_right_peak` | 29.21° | 17.11° |
| `torso_tilt_right_range` | 50.39° | 50.21° |
| 左侧峰数 / 谷数 | 9 / 5 | 9 / 5 |
| 右侧峰数 / 谷数 | 9 / 4 | 8 / 5 |
| `elbow_angle_left/right_median` | 174.66 / 175.67 | 173.66 / 162.94 |
| `knee_angle_left/right_median` | 177.02 / 178.59 | 178.29 / 175.75 |
| `shoulder_distance_median`（÷髋宽） | 1.632 | 1.380 |
| `hand_distance_median` | 1.828 | 1.757 |

读法：A 左右基本对称（峰差 0.7°）；B 左右差 7.7°（一侧 24.8°、另一侧 17.1°），
是**这一段**素材的不对称，不是诊断结论。

### 符号陷阱（必须写在任何对外材料里）

`_trunk_lean` 正方向 = **画面向右**。正面拍时「+ = 受试者左侧」，背面拍时
「+ = 受试者右侧」。所以 A（背面）的左右读数额外要互换，这也是「动作视频必须
正面拍」的技术理由之一。

### 和参照基线的关系

`mcp_server/fixtures/real_assess_success.json` 里的 `es2-ref-1`（71 人、每受试者
取中位数后再做分布）是 **Kinect 三维**口径：`left_peak` 26.497、`right_peak`
20.901、`left_range` 37.489、`right_range` 32.478。上面这套**手机二维投影**数值
不能直接当偏离量念，它只在「正面、水平、与胸口同高」机位下可与基线相互参照。

## 3 智能体端到端证据

链路：App（9740）→ Nexent 智能体 `yaoheng_assess`（3300）→ MCP 工具（9702）。

- `app_run/shots/app_chat_result.png`：App 界面里的一次完整对话，含提问、工具轨迹
  （`search_memory`、`read_skill_md`、`check_video_capture`、`check_image_posture`）、
  回答（视频九项逐条读数、照片唯一不及格项、Kinect 与二维读数的边界说明、下次怎么拍）。
  界面上标注「完成 · 58.4 秒 · 2177 字 · 工具 4 次」。
- `app_run/app_case1.md`、`app_run/app_case2.md`：同一批素材经 App 接口
  （`/api/upload` + `/api/chat`）拿到的回答原文。
- `app_run/manifest.json`：两次调用的上传路径、工具序列、耗时。

> 说明：`app_run/shots/app_chat_sidebend.png` 是修复前的原始整页截图，里面出现了**同一份回答渲染两遍**。
> 该问题已于 2026-12-09 在 App 层修好（`docs/APP.md` §2.5：后端只发增量 + 前端 `collapseRepeat` 兜底），
> 复检 `tools\_live_chat_check.py` 三题字数 1632 / 1501 / 47，开头片段各只出现一次；此图留作「修复前」证据。
> 修复后的浏览器整链路复检：`app_shots/ui_chat_answer_top.png`（780×1700）
> 与 `app_shots/ui_chat_answer_new.png`（780×6232 整页），界面标注「完成 · 52.7 秒 · 1644 字 · 工具 3 次」，
> 回答只出现一次；空白状态展示用 `app_shots/ui_chat_new.png`。

- `agent_run/clinician_case1.pdf` / `layperson_case1.pdf`：工具层 `dual_report` 直接出的
  康复师版 / 居家版报告（背面素材，无照片无语音）。
- `agent_run/clinician_case2.pdf` / `layperson_case2.pdf`：正面素材 + 站姿照 + 语音自述，
  康复师版 2545 字、居家版 2395 字；报告里带「语音转写（原文引用）」与「训练者自述（原文引用）」。
- `agent_run/shots/*.png`：四份报告的整页截图，可直接进说明文档 PPT。
- `evidence_compare_crop.png`：合格 / 需重拍的对照图（左=正面全身入镜，右=背面拍手腕越过画面上沿，
  取视频 A 第 45 帧 t=1.50 s，手腕最高点 y=−0.083，即 8.3% 出画）。

## 4 复现

```powershell
# 1) 工具层：两段视频 → 双份报告（PDF 落在部署侧 media_share/reports）
python tools\_agent_capture_test.py

# 2) 智能体层：App 接口走一遍并留回答原文
python tools\_agent_app_test.py

# 3) App 界面截图（Chrome headless + CDP，登录→提问→等完成→整页截）
python tools\_app_chat_shot.py

# 4) 合格 vs 需重拍对照图（取视频 A 第 45 帧，手腕越过画面上沿那一帧）
python tools\_build_compare.py
```

三个脚本都在 `F:\deepseek-harness\华为ICT\tools\`（工作区侧，不进仓库），依赖：
本机 9740 在跑、9702 在跑、`C:\Python313` 里有 mediapipe 与 opencv。

## 5 已知问题

1. ~~**智能体偶尔把回答渲染两遍**~~ → **2026-12-09 已修**。根因：Nexent 的 `final_answer` 一次运行会出多段，
   每段都是「截至目前的完整答案」，App 却按增量拼接。修法在 App 层（`docs/APP.md` §2.5）：
   后端按公共前缀只发差集，前端 `collapseRepeat` 兜底；复检脚本 `tools\_live_chat_check.py`。
   修复前 2177 / 2286 / 10368 字，修复后 1632 / 1501 / 47 字，开头片段各只出现一次。
2. **9702 端口被长期占用的部署版服务占用**：自检要换空闲端口（`--port 9712`），否则连到旧进程。
3. 中文路径下 mediapipe / OpenCV 打不开模型与图片——已在 `capture_mcp/capture_core.py` 修复
   （`_ascii_copy`、`_read_image`），提交 `47d8fd4`。
4. ~~`capture_mcp/regression/golden.json` 与当前阈值有 5 项既有漂移~~ → 2026-12-09 已重录为
   v1.1（带阈值指纹与素材指纹），现为「通过 11 / 不符 0 / 跳过 1」；旧基线存
   `capture_mcp/regression/golden.v1.json`，口径见 `capture_mcp/regression/README.md`。

## 6 边界

本目录所有结果只回答「这段素材拍得够不够清楚、能不能用来做动作评估」，不回答
「动作做得好不好、角度偏离多少」。后者只能由 Kinect 三维运动学管线（`mcp_server`）
对实验室记录给出；手机二维读数只作面诊时的对照线索，不构成诊断，不替代面诊。