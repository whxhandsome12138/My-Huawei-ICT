# -*- coding: utf-8 -*-
"""限流与配额。

三件事：
  1) 按账号的滑动窗口限流（对话、上传各自一条）；
  2) 对话并发闸门——一次评估要跑 40–70 秒，同一个人开两个标签页就是在烧额度；
  3) 磁盘水位 + 每账号每日上传配额，落盘在 app/data/usage.json（重启不清零）。

刻意做成内存态 + 单个 JSON 文件：这一版是「一台机器、几个人」的内部工具，
引入 Redis 或漏桶落库都不值。多实例部署时这里必须换掉（文件锁不跨进程）。"""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
from collections import deque
from datetime import date
from pathlib import Path

DATA = Path(os.environ.get("LYF_APP_DATA") or Path(__file__).resolve().parent / "data")
USAGE = DATA / "usage.json"


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return default


# 一次完整评估 40–70 秒，所以「每分钟 4 次」其实已经很宽松：正常人就一轮一轮问。
CHAT_PER_MIN = _int_env("LYF_CHAT_PER_MIN", 4)
CHAT_CONCURRENT = _int_env("LYF_CHAT_CONCURRENT", 1)
UPLOAD_PER_MIN = _int_env("LYF_UPLOAD_PER_MIN", 6)
UPLOAD_PER_HOUR = _int_env("LYF_UPLOAD_PER_HOUR", 40)
UPLOAD_DAILY_MB = _int_env("LYF_UPLOAD_DAILY_MB", 500)
MIN_FREE_GB = _float_env("LYF_MIN_FREE_GB", 3.0)
# 语音识别按次计费（按音频时长算），比对话便宜但也不该无限刷：一分钟 8 次
# 够一个康复师慢慢说，连点十下会被挡住。
STT_PER_MIN = _int_env("LYF_STT_PER_MIN", 8)

_lock = threading.Lock()
_window: dict[tuple[str, str], deque] = {}
_inflight: dict[str, int] = {}


def _allow(kind: str, key: str, limit: int, window_s: float) -> tuple[bool, int]:
    """滑动窗口；返回 (放行?, 建议重试秒数)。"""
    if limit <= 0:
        return True, 0
    now = time.time()
    with _lock:
        q = _window.setdefault((kind, key), deque())
        while q and now - q[0] > window_s:
            q.popleft()
        if len(q) >= limit:
            return False, max(1, int(window_s - (now - q[0])) + 1)
        q.append(now)
        return True, 0


def _today() -> str:
    return date.today().isoformat()


def _read_usage() -> dict:
    try:
        raw = json.loads(USAGE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict) or raw.get("date") != _today():
        return {}
    return raw


def _write_usage(data: dict) -> None:
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        tmp = USAGE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(USAGE)
    except OSError:
        pass  # 用量记不上不该阻断上传；限流本身还在内存里


def usage(key: str) -> dict:
    with _lock:
        raw = _read_usage()
    row = ((raw.get("accounts") or {}).get(key)) or {}
    return {"mb": round(float(row.get("mb") or 0), 1), "count": int(row.get("count") or 0)}


def add_upload(key: str, nbytes: int) -> None:
    with _lock:
        raw = _read_usage() or {"date": _today(), "accounts": {}}
        accounts = raw.setdefault("accounts", {})
        row = accounts.setdefault(key, {"mb": 0.0, "count": 0})
        row["mb"] = round(float(row.get("mb") or 0) + nbytes / 1024 / 1024, 3)
        row["count"] = int(row.get("count") or 0) + 1
        _write_usage(raw)
    return None


def disk_free_gb(folder: Path | str = DATA) -> float:
    try:
        target = Path(folder)
        while not target.exists() and target != target.parent:
            target = target.parent
        return round(shutil.disk_usage(str(target)).free / 1024**3, 1)
    except OSError:
        return -1.0


def chat_guard(key: str) -> tuple[bool, dict]:
    ok, retry = _allow("chat", key, CHAT_PER_MIN, 60)
    if not ok:
        return False, {
            "code": 429,
            "retry_after": retry,
            "message": "问得太快了（每分钟最多 %d 次）。%d 秒后再试。" % (CHAT_PER_MIN, retry),
        }
    with _lock:
        busy = _inflight.get(key, 0)
        if CHAT_CONCURRENT > 0 and busy >= CHAT_CONCURRENT:
            return False, {
                "code": 429,
                "retry_after": 15,
                "message": "上一次评估还在跑（一次约 40–70 秒），等它出结果再问；别开两个标签页同时评估。",
            }
        _inflight[key] = busy + 1
    return True, {}


def chat_release(key: str) -> None:
    with _lock:
        n = _inflight.get(key, 0) - 1
        if n > 0:
            _inflight[key] = n
        else:
            _inflight.pop(key, None)


def upload_guard(key: str, nbytes: int) -> tuple[bool, dict]:
    ok, retry = _allow("upload-min", key, UPLOAD_PER_MIN, 60)
    if not ok:
        return False, {
            "code": 429,
            "retry_after": retry,
            "message": "上传太频繁（每分钟最多 %d 个）。%d 秒后再试。" % (UPLOAD_PER_MIN, retry),
        }
    ok, retry = _allow("upload-hour", key, UPLOAD_PER_HOUR, 3600)
    if not ok:
        return False, {
            "code": 429,
            "retry_after": retry,
            "message": "这一小时上传了 %d 个，到上限了。%d 分钟后再试。" % (UPLOAD_PER_HOUR, max(1, retry // 60)),
        }
    free = disk_free_gb()
    need = nbytes / 1024**3
    if free >= 0 and (free < MIN_FREE_GB or need > free * 0.5):
        return False, {
            "code": 507,
            "message": "服务器磁盘只剩 %.1f GB（保留线 %.1f GB），这个文件 %.1f MB 传不进去。"
            "先清理旧素材再传。" % (free, MIN_FREE_GB, nbytes / 1024 / 1024),
        }
    used = usage(key)
    add_mb = nbytes / 1024 / 1024
    if UPLOAD_DAILY_MB > 0 and used["mb"] + add_mb > UPLOAD_DAILY_MB:
        return False, {
            "code": 429,
            "retry_after": 3600,
            "message": "今天的上传额度用完了（%d / %d MB，这个文件 %.1f MB）。明天再传，或找管理员加额度。"
            % (round(used["mb"]), UPLOAD_DAILY_MB, add_mb),
        }
    return True, {}


def stt_guard(key: str) -> tuple[bool, dict]:
    ok, retry = _allow("stt", key, STT_PER_MIN, 60)
    if not ok:
        return False, {
            "code": 429,
            "retry_after": retry,
            "message": "语音识别太频繁（每分钟最多 %d 次）。%d 秒后再试。" % (STT_PER_MIN, retry),
        }
    return True, {}


def snapshot() -> dict:
    return {
        "chat_per_min": CHAT_PER_MIN,
        "chat_concurrent": CHAT_CONCURRENT,
        "upload_per_min": UPLOAD_PER_MIN,
        "upload_per_hour": UPLOAD_PER_HOUR,
        "upload_daily_mb": UPLOAD_DAILY_MB,
        "min_free_gb": MIN_FREE_GB,
        "stt_per_min": STT_PER_MIN,
        "disk_free_gb": disk_free_gb(),
    }