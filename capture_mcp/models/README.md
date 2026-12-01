# 姿态模型文件（不进 Git）

`capture_core.py` 用 MediaPipe Tasks API 的 PoseLandmarker，需要两个 `.task` 模型文件。
它们是 Google 发布的二进制，合计约 14.5 MB，**不纳入仓库**，首次运行前用脚本下载。

## 下载

```bat
cd capture_mcp
.venv\Scripts\python.exe download_models.py
```

或手动放到 `capture_mcp\models\`：

| 文件 | 大小 | 地址 |
| --- | --- | --- |
| `pose_landmarker_full.task` | 9,398,198 B | https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/latest/pose_landmarker_full.task |
| `pose_landmarker_lite.task` | 5,777,746 B | https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task |

## 两个文件的关系

- **full** 优先：关键点更稳，肩髋定位更准，采集质检用它。
- **lite** 兜底：full 缺失时自动降级，速度更快但抖动略大。

`_landmarker()` 里是惰性加载 + full 优先 + lite 兜底，两个都没有时抛
`RuntimeError: 找不到姿态模型文件`，按上面的命令下载即可。

## 校验

```bat
.venv\Scripts\python.exe -c "import hashlib,pathlib; [print(p.name, p.stat().st_size, hashlib.sha256(p.read_bytes()).hexdigest()[:16]) for p in pathlib.Path('models').glob('*.task')]"
```

下载完跑一次 `python selftest_core.py`，17 条断言应全绿——它会真正加载模型，
所以模型缺失会立刻暴露，不会拖到线上才发现。

## 许可

模型文件来自 MediaPipe，遵循 Apache License 2.0，见
https://github.com/google-ai-edge/mediapipe/blob/master/LICENSE 。
本仓库只提供下载脚本，不分发二进制。
