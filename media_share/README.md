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
