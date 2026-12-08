# -*- coding: utf-8 -*-
"""语音转文字：把一段 WAV 交给 DashScope 的 Qwen3-ASR-Flash。

为什么用同步 HTTP 而不是实时 WebSocket：App 里是「点一下开始说、再点一下停」，
一次拿整段就够；实测 11 秒音频 1.1 秒出文字，不需要边说边出。Nexent 自己那条
`/api/voice/stt/ws` 要浏览器把 api_key 塞进首帧、还要 8192 字节定长分片，我们
在服务端做整段反而更简单。

Key 从哪来（按顺序找）：`LYF_STT_KEY` → `DASHSCOPE_API_KEY` →
`app/data/stt_key.txt` → `%TEMP%\\stt_key.txt`。**Key 不写进仓库**，
`app/data/` 在 .gitignore 里。

只收 16 bit PCM WAV：安卓壳自己用 AudioRecord 录的就是它；浏览器 MediaRecorder
出的 webm/opus 服务端解不了（不想为了这个装 ffmpeg），接口会明确回 415。
"""

from __future__ import annotations

import array
import base64
import io
import json
import os
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent

URL = "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"
MODEL = os.environ.get("LYF_STT_MODEL") or "qwen3-asr-flash"
TIMEOUT = float(os.environ.get("LYF_STT_TIMEOUT") or 90)
MAX_SECONDS = float(os.environ.get("LYF_STT_MAX_SECONDS") or 90)
MIN_SECONDS = 0.4
TARGET_RATE = 16000


class SttError(Exception):
    """带 HTTP 状态码的失败，server.py 直接把 code/message 回给前端。"""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def key() -> str | None:
    for name in ("LYF_STT_KEY", "DASHSCOPE_API_KEY"):
        value = (os.environ.get(name) or "").strip()
        if value:
            return value
    for path in (
        HERE / "data" / "stt_key.txt",
        Path(os.environ.get("TEMP") or "/tmp") / "stt_key.txt",
    ):
        try:
            value = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if value:
            return value
    return None


def _mono(samples: array.array, channels: int) -> array.array:
    if channels <= 1:
        return samples
    frames = len(samples) // channels
    out = array.array("h", bytes(2 * frames))
    for i in range(frames):
        base = i * channels
        total = 0
        for c in range(channels):
            total += samples[base + c]
        out[i] = int(total / channels)
    return out


def _resample(samples: array.array, rate: int, target: int = TARGET_RATE) -> array.array:
    if rate == target or not len(samples):
        return samples
    n_out = int(len(samples) * target / rate)
    out = array.array("h", bytes(2 * n_out))
    step = rate / target
    for i in range(n_out):
        pos = i * step
        j = int(pos)
        frac = pos - j
        a = samples[j] if j < len(samples) else samples[-1]
        b = samples[j + 1] if j + 1 < len(samples) else a
        out[i] = int(a + (b - a) * frac)
    return out


def normalize(raw: bytes) -> tuple[bytes, float]:
    """任意 PCM WAV → 16 kHz / 单声道 / 16 bit，返回 (wav 字节, 秒数)。"""
    try:
        with wave.open(io.BytesIO(raw), "rb") as src:
            channels = src.getnchannels()
            width = src.getsampwidth()
            rate = src.getframerate()
            frames = src.getnframes()
            data = src.readframes(frames)
    except Exception as exc:  # noqa: BLE001 - wave 抛的异常类型很杂
        raise SttError(415, "这不是有效的 WAV 文件（%s）。安卓壳直接录 PCM 就行，浏览器录的 webm 要先转成 WAV。" % exc)
    if width != 2:
        raise SttError(415, "只收 16 bit 的 WAV，当前是 %d bit。" % (width * 8))
    if not data:
        raise SttError(400, "音频是空的，什么都没录到。")

    samples = array.array("h")
    samples.frombytes(data)
    samples = _resample(_mono(samples, channels), rate)
    seconds = len(samples) / float(TARGET_RATE)

    out = io.BytesIO()
    with wave.open(out, "wb") as dst:
        dst.setnchannels(1)
        dst.setsampwidth(2)
        dst.setframerate(TARGET_RATE)
        dst.writeframes(samples.tobytes())
    return out.getvalue(), seconds


def transcribe(raw: bytes, language: str = "zh") -> dict:
    """整段识别。成功返回 {text, seconds, ms, language, emotion, request_id}。"""
    secret = key()
    if not secret:
        raise SttError(
            503, "服务器没有语音识别的 Key：设 LYF_STT_KEY，或把 sk-… 写进 app/data/stt_key.txt。"
        )
    wav, seconds = normalize(raw)
    if seconds < MIN_SECONDS:
        raise SttError(400, "太短了（%.2f 秒），按住了多说两个字再松开。" % seconds)
    if seconds > MAX_SECONDS:
        raise SttError(413, "超过 %d 秒了，分两段说。" % int(MAX_SECONDS))

    payload = {
        "model": MODEL,
        "input": {
            "messages": [
                {
                    "role": "user",
                    "content": [{"audio": "data:audio/wav;base64," + base64.b64encode(wav).decode()}],
                }
            ]
        },
        "parameters": {"asr_options": {"enable_lid": False, "language": language or "zh"}},
    }
    req = urllib.request.Request(URL, data=json.dumps(payload).encode("utf-8"), method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", "Bearer " + secret)

    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:240]
        raise SttError(502, "识别服务回了 %d：%s" % (exc.code, detail))
    except Exception as exc:  # noqa: BLE001
        raise SttError(504, "连不上识别服务（%s: %s）——这台机器的出站要能到 dashscope.aliyuncs.com。"
                       % (type(exc).__name__, exc))

    try:
        node = body["output"]["choices"][0]["message"]["content"][0]
        text = (node.get("text") or "").strip()
    except (KeyError, IndexError, TypeError):
        raise SttError(502, "识别服务返回的形状不认识：%s" % json.dumps(body, ensure_ascii=False)[:240])
    if not text:
        raise SttError(422, "没听清（可能是静音或太吵），再说一遍？")

    meta = {}
    for ann in (((body.get("output") or {}).get("choices") or [{}])[0].get("message") or {}).get("annotations") or []:
        if ann.get("type") == "audio_info":
            meta = ann
            break
    return {
        "text": text,
        "seconds": round(seconds, 1),
        "ms": int((time.time() - started) * 1000),
        "language": meta.get("language") or (language or "zh"),
        "emotion": meta.get("emotion") or "",
        "request_id": body.get("request_id") or "",
    }