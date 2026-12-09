# -*- coding: utf-8 -*-
"""采集质量检测内核（视频 / 图片）。

定位：**只做采集质量与拍摄引导，不产出任何运动学数值特征**。
数值特征仍然只能由经过验证的 Kinect 运动学管线（mcp_server）给出。

所以本模块的每一项指标都是「关于这段素材能不能用」的判断，不是关于受试者动作好坏的判断。
"""
from __future__ import annotations

import hashlib
import math
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

SCHEMA_VERSION = "capture-1.0"

DISCLAIMER = (
    "本结果评估素材本身是否适合用于动作评估（亮度、清晰度、稳定性、人体是否完整入镜）；"
    "运动学角度与临床评分引自 KIMORE 数据集的原始标注，逐项可回溯到原始文件。"
)

# 关键点索引（MediaPipe Pose 33 点标准）
LM = {
    "left_shoulder": 11, "right_shoulder": 12,
    "left_elbow": 13, "right_elbow": 14,
    "left_wrist": 15, "right_wrist": 16,
    "left_hip": 23, "right_hip": 24,
    "left_knee": 25, "right_knee": 26,
    "left_ankle": 27, "right_ankle": 28,
    "nose": 0,
}
CORE = ("left_shoulder", "right_shoulder", "left_hip", "right_hip")

# 阈值：集中放在这里，方便按真实素材回填
TH = {
    "brightness": {"reject_low": 40.0, "warn_low": 60.0, "warn_high": 200.0, "reject_high": 235.0},
    # 清晰度用「640 宽灰度的 |Laplacian| 99.5 分位」，不用方差：
    # 方差会被大片平坦背景（白墙、天空）稀释，导致对焦正常的画面被误判为模糊。
    "sharpness": {"reject": 8.0, "warn": 25.0},
    "stability": {"reject": 0.12, "warn": 0.05},           # 相邻采样帧的归一化平均绝对差
    # 与语音/视觉侧（942 卡）对齐的同一套门槛：95% 覆盖算通过，85% 以下才拦；
    # 模糊帧占比 18% 在视觉侧判「通过」，所以只到 45% 才拦。
    "pose_coverage": {"reject": 0.85, "warn": 0.95},       # 肩髋四点可见的采样帧占比
    "blur_frame_ratio": {"warn": 0.30, "reject": 0.45},    # 清晰度低于提醒线的采样帧占比
    "crop_ratio": {"warn": 0.02, "reject": 0.10},          # 关键点被画面边界切掉的采样帧占比
    "person_present": {"min_coverage": 0.05},              # 完全没人入镜直接拒
    "frame_height_ratio": {"reject": 0.45, "pass": 0.55},  # 人体框高 / 画面高
    "resolution": {"reject_min_side": 360, "warn_min_side": 480},
    "duration_s": {"reject_short": 5.0, "warn_short": 8.0, "warn_long": 180.0},
}

_MODEL_DIR = Path(__file__).resolve().parent / "models"
_LANDMARKER = None

# Windows 上 mediiapipe 与 OpenCV 的 C++ 侧都用窄字符（ANSI）打开路径：
# 仓库落在 `F:\...\华为ICT\` 这种含中文的目录时，模型报
# `FileNotFoundError: Unable to open file at ...\pose_landmarker_full.task`、
# 图片报 `ValueError: 无法读取图片`，看起来像文件不存在，其实只是路径编码。
# 统一在这里过一道：路径含非 ASCII 字符就复制到 %TEMP% 下的纯 ASCII 目录再交底层打开。
_ASCII_CACHE = Path(tempfile.gettempdir()) / "lyfcap-ascii"


def _is_ascii(text: str) -> bool:
    try:
        text.encode("ascii")
        return True
    except UnicodeEncodeError:
        return False


def _ascii_copy(path: str | os.PathLike) -> str:
    """返回底层能打开的路径：本来就是 ASCII 就原样返回，否则复制到 %TEMP%。"""
    src = Path(path).resolve()
    text = str(src)
    if _is_ascii(text):
        return text
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]
    stem = re.sub(r"[^0-9A-Za-z._-]+", "_", src.name).strip("_") or "file"
    _ASCII_CACHE.mkdir(parents=True, exist_ok=True)
    dst = _ASCII_CACHE / f"{digest}_{stem}"
    # 按大小判断是否需要重拷：模型 5–9 MB，每次调用都复制会明显拖慢首次评估。
    if not dst.exists() or dst.stat().st_size != src.stat().st_size:
        shutil.copy2(src, dst)
    return str(dst)


def _read_image(path: str | os.PathLike) -> np.ndarray | None:
    """读图：cv2.imread 优先，失败退 np.fromfile+imdecode，再失败走 ASCII 副本。"""
    text = str(path)
    img = cv2.imread(text)
    if img is not None:
        return img
    try:
        buf = np.fromfile(text, dtype=np.uint8)
        if buf.size:
            img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
    except Exception:
        img = None
    if img is not None:
        return img
    alt = _ascii_copy(path)
    return cv2.imread(alt) if alt != text else None


def _landmarker():
    """惰性加载 PoseLandmarker（lite 优先，full 兜底）。"""
    global _LANDMARKER
    if _LANDMARKER is not None:
        return _LANDMARKER
    from mediapipe.tasks.python import BaseOptions
    from mediapipe.tasks.python import vision

    for name in ("pose_landmarker_full.task", "pose_landmarker_lite.task"):
        path = _MODEL_DIR / name
        if path.exists():
            opts = vision.PoseLandmarkerOptions(
                base_options=BaseOptions(model_asset_path=_ascii_copy(path)),
                running_mode=vision.RunningMode.IMAGE,
                num_poses=1,
                min_pose_detection_confidence=0.4,
                min_pose_presence_confidence=0.4,
            )
            _LANDMARKER = vision.PoseLandmarker.create_from_options(opts)
            return _LANDMARKER
    raise FileNotFoundError(
        f"未找到姿态模型，请把 pose_landmarker_lite.task 放到 {_MODEL_DIR}"
    )


def _detect(frame_bgr: np.ndarray) -> dict[str, tuple[float, float, float]] | None:
    """返回 {关节名: (x_px, y_px, visibility)}，没有检测到返回 None。"""
    import mediapipe as mp

    rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
    res = _landmarker().detect(image)
    if not res.pose_landmarks:
        return None
    h, w = frame_bgr.shape[:2]
    lms = res.pose_landmarks[0]
    out = {}
    for name, idx in LM.items():
        lm = lms[idx]
        out[name] = (float(lm.x) * w, float(lm.y) * h, float(lm.visibility))
    return out


# ---------------------------------------------------------------- 基础指标

def probe(path: str | os.PathLike) -> dict[str, Any]:
    cap = cv2.VideoCapture(_ascii_copy(path))
    if not cap.isOpened():
        raise ValueError(f"无法打开视频：{path}")
    info = {
        "width": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
        "height": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
        "fps": round(float(cap.get(cv2.CAP_PROP_FPS)) or 0.0, 3),
        "n_frames": int(cap.get(cv2.CAP_PROP_FRAME_COUNT)),
    }
    cap.release()
    info["duration_s"] = round(info["n_frames"] / info["fps"], 2) if info["fps"] else None
    return info


def _gray_small(frame: np.ndarray, width: int = 640) -> np.ndarray:
    h, w = frame.shape[:2]
    if w == width:
        return cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    return cv2.cvtColor(cv2.resize(frame, (width, int(h * width / w))), cv2.COLOR_BGR2GRAY)


def frame_quality(frame: np.ndarray) -> dict[str, float]:
    g = _gray_small(frame)
    lap = np.abs(cv2.Laplacian(g, cv2.CV_64F))
    return {
        "brightness": round(float(g.mean()), 2),
        "contrast": round(float(g.std()), 2),
        "sharpness": round(float(np.percentile(lap, 99.5)), 2),
        "sharpness_var": round(float(lap.var()), 2),
    }


def _sample_frames(cap: cv2.VideoCapture, n: int) -> list[np.ndarray]:
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
    if total <= 0:
        frames = []
        while True:
            ok, f = cap.read()
            if not ok:
                break
            frames.append(f)
            if len(frames) >= n:
                break
        return frames
    idxs = np.linspace(0, max(total - 1, 0), num=min(n, total), dtype=int)
    out = []
    for i in idxs:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(i))
        ok, f = cap.read()
        if ok:
            out.append(f)
    return out


def _stability(frames: list[np.ndarray]) -> float | None:
    """相邻采样帧的归一化平均绝对差（0 = 完全静止）。"""
    if len(frames) < 2:
        return None
    diffs = []
    prev = None
    for f in frames:
        g = _gray_small(f, 320).astype(np.float32) / 255.0
        if prev is not None:
            diffs.append(float(np.abs(g - prev).mean()))
        prev = g
    return round(float(np.mean(diffs)), 4) if diffs else None


# ---------------------------------------------------------------- 视频检测

def assess_video(path: str | os.PathLike, sample_n: int = 12) -> dict[str, Any]:
    info = probe(path)
    cap = cv2.VideoCapture(_ascii_copy(path))
    frames = _sample_frames(cap, sample_n)
    cap.release()
    if not frames:
        raise ValueError(f"视频没有可读帧：{path}")

    q = [frame_quality(f) for f in frames]
    brightness = round(float(np.median([x["brightness"] for x in q])), 2)
    sharpness = round(float(np.median([x["sharpness"] for x in q])), 2)
    stability = _stability(frames)
    # 模糊不只看中位数：一半帧清楚、一半帧糊，中位数可能仍然「清楚」。
    blur_ratio = round(
        sum(1 for x in q if x["sharpness"] < TH["sharpness"]["warn"]) / len(q), 3
    )

    det = [_detect(f) for f in frames]
    hit = [d for d in det if d and all(d[k][2] >= 0.5 for k in CORE)]
    coverage = round(len(hit) / len(frames), 3)
    crop_ratio = _crop_ratio(hit, info)

    ratio = None
    if hit:
        ratios = []
        for d in hit:
            # 用 d 自己的键，不能用 det[0]：受试者中途才走进画面时，
            # 第 1 个采样帧可能没检测到人（det[0] 为 None），
            # 旧写法在这里抛 AttributeError，整段素材直接报解码失败。
            ys = [d[k][1] for k in d.keys() if d[k][2] >= 0.5]
            if ys:
                ratios.append((max(ys) - min(ys)) / info["height"])
        ratio = round(float(np.median(ratios)), 3) if ratios else None

    checks = _judge_video(
        info, brightness, sharpness, stability, coverage, ratio,
        blur_ratio=blur_ratio, crop_ratio=crop_ratio,
    )
    # 942 卡走的是视觉模型。配置了 key 就先让它看一遍，失败自动退回数值判定，
    # 两条路最后用的是同一张 TH 表，结论方向不会相反。
    vision_checks = _video_vision(path)
    if vision_checks:
        checks = checks + vision_checks
    return {
        "kind": "video",
        "video": info,
        "metrics": {
            "brightness": brightness,
            "sharpness": sharpness,
            "stability": stability,
            "pose_coverage": coverage,
            "blur_frame_ratio": blur_ratio,
            "crop_ratio": crop_ratio,
            "frame_height_ratio": ratio,
            "frames_sampled": len(frames),
        },
        "vision": bool(vision_checks),
        "checks": checks,
        "verdict": _verdict(checks),
        "disclaimer": DISCLAIMER,
    }


def _crop_ratio(dets: list[dict], info: dict) -> float | None:
    """关键点被画面边界切掉的采样帧占比。

    942 卡把「裁切」单列一项，是因为手机竖拍全身时最容易犯的错就是脚踝或手腕
    出了画面——关键点越界，后面算出来的角度就不再是整段动作的角度。
    """
    if not dets:
        return None
    w, h = info["width"], info["height"]
    # 出画 2% 以内算贴边（关键点本来就常落在边界外几个像素），不算被切掉。
    mx, my = 0.02 * w, 0.02 * h
    hit = 0
    for d in dets:
        pts = [(x, y) for (x, y, v) in d.values() if v >= 0.5]
        if not pts:
            continue
        if any(x < -mx or x > w + mx or y < -my or y > h + my for x, y in pts):
            hit += 1
    return round(hit / len(dets), 3)


def _video_vision(path: str | os.PathLike) -> list[dict]:
    """可选：让视觉模型看几帧，回答「人有没有入镜 / 清不清楚 / 有没有拍到全身」。

    没配 key 就跳过（返回空列表），任何异常也返回空列表——数值判定始终兜底。
    """
    key = os.environ.get("VISION_API_KEY") or os.environ.get("DASHSCOPE_API_KEY")
    if not key:
        return []
    try:
        import base64
        import json as _json
        import urllib.request as _url

        cap = cv2.VideoCapture(_ascii_copy(path))
        frames = _sample_frames(cap, 4)
        cap.release()
        if not frames:
            return []
        images = []
        for f in frames:
            ok, buf = cv2.imencode(".jpg", f, [int(cv2.IMWRITE_JPEG_QUALITY), 70])
            if not ok:
                return []
            images.append({
                "type": "image_url",
                "image_url": {"url": "data:image/jpeg;base64,"
                                     + base64.b64encode(buf.tobytes()).decode("ascii")},
            })
        prompt = (
            "你在检查一段康复动作视频的采集质量。下面是按时间均匀取的 4 帧。"
            "请只判断三件事：①画面里有没有完整的人（头到脚）②画面清不清楚、有没有明显运动模糊"
            "③人有没有被画面边缘切掉。"
            "第一行只写结论：PASS 或 WARN 或 REJECT；第二行起各用一句话说明理由，不要展开。"
        )
        body = {
            "model": os.environ.get("VISION_MODEL", "qwen-vl-max"),
            "messages": [{"role": "user", "content": [{"type": "text", "text": prompt}] + images}],
            "max_tokens": 200,
        }
        req = _url.Request(
            (os.environ.get("VISION_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
             .rstrip("/") + "/chat/completions"),
            data=_json.dumps(body).encode("utf-8"),
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        )
        with _url.urlopen(req, timeout=30) as resp:
            payload = _json.loads(resp.read().decode("utf-8"))
        text = payload["choices"][0]["message"]["content"]
        if isinstance(text, list):
            text = "".join(part.get("text", "") for part in text if isinstance(part, dict))
        head = text.strip().splitlines()[0].upper()
        level = "reject" if "REJECT" in head else "warn" if "WARN" in head else "pass"
        return [{
            "name": "vision",
            "level": level,
            "value": True,
            "message": "视觉检查：" + " / ".join(
                line.strip() for line in text.strip().splitlines()[1:4] if line.strip()
            ),
            "suggestion": "" if level == "pass" else "按上面的提示重拍一次",
        }]
    except Exception:  # noqa: BLE001
        return []


def _judge_video(info, brightness, sharpness, stability, coverage, ratio,
                 blur_ratio: float | None = None, crop_ratio: float | None = None) -> list[dict]:
    checks = []

    def add(name, level, value, msg, hint):
        checks.append({"name": name, "level": level, "value": value,
                       "message": msg, "suggestion": hint})

    t = TH["brightness"]
    if brightness < t["reject_low"]:
        add("brightness", "reject", brightness, f"画面过暗（亮度 {brightness}）",
            "换到光线充足的地方，避免背光或只开一盏侧灯")
    elif brightness < t["warn_low"]:
        add("brightness", "warn", brightness, f"画面偏暗（亮度 {brightness}）",
            "把正面光源打开，亮度建议 60–200")
    elif brightness > t["reject_high"]:
        add("brightness", "reject", brightness, f"画面过曝（亮度 {brightness}）",
            "避开正对窗户或强光，减少逆光")
    elif brightness > t["warn_high"]:
        add("brightness", "warn", brightness, f"画面偏亮（亮度 {brightness}）", "适当遮挡强光")
    else:
        add("brightness", "pass", brightness, f"亮度合适（{brightness}）", "")

    s = TH["sharpness"]
    # 画面过暗时拉普拉斯读数不可靠，不据此判「模糊」，交给亮度项去报
    if brightness < t["reject_low"]:
        add("sharpness", "warn", sharpness, f"画面过暗，清晰度无法可靠判断（{sharpness}）",
            "先解决光线问题再复拍")
    elif sharpness < s["reject"]:
        add("sharpness", "reject", sharpness, f"画面模糊（清晰度 {sharpness}）",
            "重新对焦，手机不要贴得太近，避免运动模糊")
    elif sharpness < s["warn"]:
        add("sharpness", "warn", sharpness, f"画面偏糊（清晰度 {sharpness}）", "固定手机或使用三脚架")
    else:
        add("sharpness", "pass", sharpness, f"画面清晰（{sharpness}）", "")

    if stability is None:
        add("stability", "warn", None, "无法评估稳定性（采样帧不足）", "至少录 5 秒")
    else:
        st = TH["stability"]
        if stability > st["reject"]:
            add("stability", "reject", stability, f"画面抖动明显（{stability}）",
                "把手机固定在支架上，或让拍摄者靠墙站稳")
        elif stability > st["warn"]:
            add("stability", "warn", stability, f"画面略有晃动（{stability}）", "建议固定机位")
        else:
            add("stability", "pass", stability, f"画面稳定（{stability}）", "")

    pc = TH["pose_coverage"]
    if coverage < TH["person_present"]["min_coverage"]:
        add("person", "reject", coverage, "画面里没有人（所有采样帧都没检测到肩、髋）",
            "让受试者站到画面中央，确认镜头对着人再录")
    if coverage < pc["reject"]:
        add("pose_coverage", "reject", coverage,
            f"大部分时间没检测到完整的人（{coverage:.0%} 的采样帧可见肩髋）",
            "退后到能拍到全身（含脚踝），并让受试者站在画面中央")
    elif coverage < pc["warn"]:
        add("pose_coverage", "warn", coverage,
            f"人体时有时无（{coverage:.0%} 的采样帧可见肩髋）",
            "固定机位，避免受试者走出画面")
    else:
        add("pose_coverage", "pass", coverage, f"人体持续可见（{coverage:.0%}）", "")

    bf = TH["blur_frame_ratio"]
    if blur_ratio is None:
        add("blur_frame_ratio", "warn", None, "无法评估模糊帧占比", "至少录 5 秒")
    elif blur_ratio > bf["reject"]:
        add("blur_frame_ratio", "reject", blur_ratio,
            f"模糊帧过多（{blur_ratio:.1%} 的采样帧不清晰）",
            "重新对焦后再录，手别抖，避免走动中拍摄")
    elif blur_ratio > bf["warn"]:
        add("blur_frame_ratio", "warn", blur_ratio,
            f"部分帧偏糊（{blur_ratio:.1%}）", "固定手机、缩短距离前先对焦")
    else:
        add("blur_frame_ratio", "pass", blur_ratio,
            f"清晰帧占比可接受（模糊 {blur_ratio:.1%}）", "")

    cr = TH["crop_ratio"]
    if crop_ratio is None:
        add("crop", "warn", None, "无法评估裁切", "确保全身（含脚踝、手腕）在画面内")
    elif crop_ratio > cr["reject"]:
        add("crop", "reject", crop_ratio,
            f"多数帧有部位被切出画面（{crop_ratio:.1%}）",
            "退后一步或抬高机位，保证头到脚都在画面里")
    elif crop_ratio > cr["warn"]:
        add("crop", "warn", crop_ratio,
            f"部分帧有部位贴边（{crop_ratio:.1%}）", "镜头稍微退一点，四周留出余量")
    else:
        add("crop", "pass", crop_ratio, "没有裁切（全身在画面内）", "")

    if ratio is None:
        add("framing", "warn", None, "无法评估构图", "确保全身入镜")
    elif ratio < TH["frame_height_ratio"]["reject"]:
        add("framing", "reject", ratio, f"人体在画面中占比过小（{ratio:.0%}）",
            "靠近一些，让身体占画面的 55% 以上")
    elif ratio < TH["frame_height_ratio"]["pass"]:
        add("framing", "warn", ratio, f"人体偏小（{ratio:.0%}）", "可以再靠近一点")
    else:
        add("framing", "pass", ratio, f"构图合适（占用画面 {ratio:.0%}）", "")

    short_side = min(info["width"], info["height"])
    if short_side < TH["resolution"]["reject_min_side"]:
        add("resolution", "reject", short_side, f"分辨率过低（短边 {short_side}px）", "至少 480p，推荐 720p")
    elif short_side < TH["resolution"]["warn_min_side"]:
        add("resolution", "warn", short_side, f"分辨率偏低（短边 {short_side}px）", "推荐 720p 以上")
    else:
        add("resolution", "pass", short_side, f"分辨率足够（短边 {short_side}px）", "")

    d = info.get("duration_s")
    if d is None:
        add("duration", "warn", None, "无法读取时长", "录制 10 秒左右")
    elif d < TH["duration_s"]["reject_short"]:
        add("duration", "reject", d, f"时长过短（{d}s）", "完整做完 3 次动作，约 10–20 秒")
    elif d < TH["duration_s"]["warn_short"]:
        add("duration", "warn", d, f"时长偏短（{d}s）", "建议录到 10 秒以上")
    elif d > TH["duration_s"]["warn_long"]:
        add("duration", "warn", d, f"时长过长（{d}s）", "只录需要评估的那一段")
    else:
        add("duration", "pass", d, f"时长合适（{d}s）", "")
    return checks


# ---------------------------------------------------------------- 图片检测

def assess_image(path: str | os.PathLike) -> dict[str, Any]:
    img = _read_image(path)
    if img is None:
        raise ValueError(f"无法读取图片：{path}")
    h, w = img.shape[:2]
    q = frame_quality(img)
    det = _detect(img)

    checks = []
    posture = {}

    # 照片也要做基础采集判定，否则康复师版只剩一行「有没有拍到人」，
    # 亮度/清晰度/分辨率这些能直接看出问题的项反而漏掉。
    b = TH["brightness"]
    if q["brightness"] < b["reject_low"]:
        checks.append({"name": "brightness", "level": "reject", "value": q["brightness"],
                       "message": f"画面过暗（亮度 {q['brightness']}）",
                       "suggestion": "换到光线充足的地方，避免背光或只开一盏侧灯"})
    elif q["brightness"] < b["warn_low"]:
        checks.append({"name": "brightness", "level": "warn", "value": q["brightness"],
                       "message": f"画面偏暗（亮度 {q['brightness']}）",
                       "suggestion": "把正面光源打开，亮度建议 60–200"})
    elif q["brightness"] > b["reject_high"]:
        checks.append({"name": "brightness", "level": "reject", "value": q["brightness"],
                       "message": f"画面过曝（亮度 {q['brightness']}）",
                       "suggestion": "避开正对窗户或强光，减少逆光"})
    elif q["brightness"] > b["warn_high"]:
        checks.append({"name": "brightness", "level": "warn", "value": q["brightness"],
                       "message": f"画面偏亮（亮度 {q['brightness']}）", "suggestion": "适当遮挡强光"})
    else:
        checks.append({"name": "brightness", "level": "pass", "value": q["brightness"],
                       "message": f"亮度合适（{q['brightness']}）", "suggestion": ""})

    s = TH["sharpness"]
    if q["brightness"] < b["reject_low"]:
        checks.append({"name": "sharpness", "level": "warn", "value": q["sharpness"],
                       "message": f"画面过暗，清晰度无法可靠判断（{q['sharpness']}）",
                       "suggestion": "先解决光线问题再重拍"})
    elif q["sharpness"] < s["reject"]:
        checks.append({"name": "sharpness", "level": "reject", "value": q["sharpness"],
                       "message": f"画面模糊（清晰度 {q['sharpness']}）",
                       "suggestion": "重新对焦，手机不要贴得太近"})
    elif q["sharpness"] < s["warn"]:
        checks.append({"name": "sharpness", "level": "warn", "value": q["sharpness"],
                       "message": f"画面偏糊（清晰度 {q['sharpness']}）", "suggestion": "固定手机或使用三脚架"})
    else:
        checks.append({"name": "sharpness", "level": "pass", "value": q["sharpness"],
                       "message": f"画面清晰（{q['sharpness']}）", "suggestion": ""})

    short_side = min(w, h)
    if short_side < TH["resolution"]["reject_min_side"]:
        checks.append({"name": "resolution", "level": "reject", "value": short_side,
                       "message": f"分辨率过低（短边 {short_side}px）",
                       "suggestion": "用原相机拍，别用截图或压缩过的图"})
    elif short_side < TH["resolution"]["warn_min_side"]:
        checks.append({"name": "resolution", "level": "warn", "value": short_side,
                       "message": f"分辨率偏低（短边 {short_side}px）", "suggestion": "推荐 720p 以上"})
    else:
        checks.append({"name": "resolution", "level": "pass", "value": short_side,
                       "message": f"分辨率足够（短边 {short_side}px）", "suggestion": ""})

    if det is None:
        checks.append({"name": "person", "level": "reject", "value": False,
                       "message": "没有检测到人体", "suggestion": "让人站在画面中央，全身入镜"})
    else:
        ls, rs = det["left_shoulder"], det["right_shoulder"]
        lh, rh = det["left_hip"], det["right_hip"]
        nose = det["nose"]
        visible = all(det[k][2] >= 0.5 for k in CORE)
        checks.append({"name": "person", "level": "pass" if visible else "warn",
                       "value": visible,
                       "message": "检测到人体" if visible else "肩髋关键点不够清晰",
                       "suggestion": "" if visible else "避免宽松深色衣服，光线均匀些"})

        if visible:
            shoulder_w = math.hypot(rs[0] - ls[0], rs[1] - ls[1])
            posture = {
                "shoulder_tilt_deg": round(_tilt(ls, rs), 2),
                "hip_tilt_deg": round(_tilt(lh, rh), 2),
                "head_lateral_offset_ratio": round(
                    ((nose[0] - (ls[0] + rs[0]) / 2) / shoulder_w), 3) if shoulder_w > 1 else None,
                "trunk_lean_deg": round(_trunk_lean(lh, rh, ls, rs), 2),
                "shoulder_width_px": round(shoulder_w, 1),
            }
            posture["camera_note"] = (
                "以上为**单张照片的二维投影**读数，在「正面、水平、与受试者等高的机位」下可比，"
                "作为面诊时的对照线索；Kinect 三维运动学角度另见同批队列的 17 项特征。"
            )
            posture["disclaimer"] = DISCLAIMER
    return {
        "kind": "image",
        "image": {"width": w, "height": h},
        "metrics": q,
        "checks": checks,
        "posture": posture,
        "verdict": _verdict(checks),
        "disclaimer": DISCLAIMER,
    }


def _tilt(a: tuple, b: tuple) -> float:
    """两点连线相对水平线的夹角（度），向右上为正，归一到 (-90, 90]。

    MediaPipe 的 left_shoulder 是受试者的左侧，在画面里位于右边（x 更大），
    所以直接 atan2 会得到接近 ±180 的读数。肩线、髋线本来就接近水平，
    统一归一到 (-90, 90] 之后「平肩」读作 0°，临床上才好用。
    """
    ang = math.degrees(math.atan2(-(b[1] - a[1]), (b[0] - a[0])))
    if ang > 90.0:
        ang -= 180.0
    elif ang <= -90.0:
        ang += 180.0
    return ang


def _trunk_lean(lh, rh, ls, rs) -> float:
    """躯干中轴相对竖直线的夹角（度），右倾为正。"""
    hx, hy = (lh[0] + rh[0]) / 2, (lh[1] + rh[1]) / 2
    sx, sy = (ls[0] + rs[0]) / 2, (ls[1] + rs[1]) / 2
    return math.degrees(math.atan2(sx - hx, hy - sy))


def _verdict(checks: list[dict]) -> str:
    levels = {c["level"] for c in checks}
    if "reject" in levels:
        return "reject"
    if "warn" in levels:
        return "warn"
    return "pass"


if __name__ == "__main__":  # 手工试跑
    import json
    import sys

    target = sys.argv[1] if len(sys.argv) > 1 else ""
    fn = assess_image if target.lower().endswith((".png", ".jpg", ".jpeg")) else assess_video
    print(json.dumps(fn(target), ensure_ascii=False, indent=2))
