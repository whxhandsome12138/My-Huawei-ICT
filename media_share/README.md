# media_share —— 给多模态工具按 URL 取素材用的只读目录

Nexent 的 `analyze_image` / `analyze_video` 只接受 URL（`http(s)://` 或 `s3://`），
不接受本机路径。而 Nexent 跑在虚拟机（`192.168.138.128`）里，看不到宿主机的磁盘。
所以这里放一个只读 HTTP 服务，把本目录下的素材按 URL 暴露给虚拟机。

## 怎么用

1. 把照片或视频放进本目录（png / jpg / webp / bmp / gif / mp4 / mov / avi / webm / mkv）。
2. 服务默认监听 `9703`，由 `deploy/windows/watchdog.ps1` 托管（`launch_media.bat`）。
3. 在智能体对话里贴地址，主机部分用虚拟机能访问到的那一个：

   ```
   http://192.168.138.1:9703/文件名.png
   ```

   `192.168.138.1` 是宿主机在 VMware NAT 网段里的地址，虚拟机可以直接访问。
   本机自测用 `http://127.0.0.1:9703/文件名.png`。

## 目录里现成的测试素材

| 文件 | 类型 | 质检结论 | 用途 |
| :-- | :-- | :-- | :-- |
| `pose_good.mp4` | 720×1280 / 12 s | **PASS**（7 项全过） | 演示「素材合格 → 出双份报告」的正例 |
| `pose_stand.jpg` | 900×1255 | **PASS** + 二维体态读数 | 演示照片路径，含肩线/髋线倾斜读数 |
| `synth_good.mp4` | 720×1280 / 12 s | REJECT（人体覆盖 0%） | 反例：只有色块、检测不到人 |
| `frame0.png` | 640×272 | REJECT（过暗 + 分辨率低） | 反例：截图压缩过的图 |
| `voice_note.wav` | 10 s 语音 | — | 演示 `analyze_audio` 转写 |

`pose_good.mp4` 与 `pose_stand.jpg` 由 Pexels 免费素材裁切合成，**只用于功能演示**；
正式演示请换成真人实拍（同一个人、正面、全身入镜、12 秒左右）。

## 真机实测素材（2026-12-09）

两段真实侧弯视频与一张站姿照片的实测证据不在仓库里（`media_share/*` 被 gitignore，
且视频属于受试者素材），放在工作区 `media_share/capture_test/`，同时镜像到部署副本
`.../My-Huawei-ICT/media_share/capture_test/`。结论、逐项读数、复现命令与已知问题
见 `docs/CAPTURE_TEST_EVIDENCE.md`。

同步素材：`python tools\mirror_media.py`（只覆盖+新增，不删部署侧的 reports/uploads）。

## 边界

- 只读。没有上传、删除、列目录接口。
- 只服务本目录，`..` 穿越会被拒绝。
- 只放行白名单扩展名，其他后缀一律 404。
- 不做鉴权，仅限本机与 VMware NAT 网段使用；不要把这个端口映射到公网。

## 为什么不用它做质检

这里只是把文件递给多模态模型"看一眼"。素材合不合格要由
`capture_mcp`（工具 `check_video_capture` / `check_image_posture`）判定：
那套逻辑是 OpenCV + MediaPipe 算出来的固定阈值，可复现；
多模态模型对同一段视频两次可能给出不同描述，不能当门禁用。
