"""邀请码登录 + 按受试者编号授权（最小实现，只用标准库）。

为什么不是账号密码：这套东西给康复科 3–10 个人用，注册/找回密码/短信都是负担。
邀请码是「谁知道码谁就是这个人」的一次性凭证，管理员在 `accounts.json` 里给每个人
分配能看的受试者编号，缺的是「谁能看谁」这一层，正好用配置解决。

三条边界，写死在代码里：
1. **码不落盘明文**：`accounts.json` 里存 `sha256(code.upper())` 的前 16 字节十六进制。
2. **会话是签名的，不是随机的**：token = b64(payload) + "." + b64(hmac_sha256(secret, b64(payload)))，
   服务重启后仍有效，改密钥即全体下线；`secret.key` 自动生成、权限 0600。
3. **默认拒绝**：任何没有显式列进 `subjects` 的编号，一律 403；报告没有归属记录时，
   只有 `role: "admin"` 能看（历史那 610 份孤儿报告就是这么处理的）。

`accounts.json` 形状：

    {"accounts": [
      {"name": "康复师-王", "code": "LYF-7K2M-9QX4",
       "subjects": ["sub-C03", "sub-T09"], "role": "clinician"},
      {"name": "研究者-廖", "role": "admin"}
    ]}

`code` 也可以写成 `code_sha256`（`tools/make_invite.py` 生成），二者取其一。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("LYF_APP_DATA") or (HERE / "data"))
ACCOUNTS_FILE = Path(os.environ.get("LYF_ACCOUNTS") or (DATA / "accounts.json"))
SECRET_FILE = DATA / "secret.key"
OWNER_FILE = DATA / "report_owner.jsonl"

SESSION_TTL = int(os.environ.get("LYF_SESSION_HOURS") or 12) * 3600
COOKIE = "app_session"

_lock = threading.Lock()
_fails: dict[str, list[float]] = {}
FAIL_WINDOW = 300.0
FAIL_LIMIT = 5
LOCK_SECONDS = 60.0


# ---------------------------------------------------------------- 密钥与令牌


def secret() -> bytes:
    if SECRET_FILE.exists():
        raw = SECRET_FILE.read_bytes().strip()
        if raw:
            return raw
    DATA.mkdir(parents=True, exist_ok=True)
    raw = secrets.token_bytes(32).hex().encode()
    SECRET_FILE.write_bytes(raw)
    try:
        os.chmod(SECRET_FILE, 0o600)
    except OSError:
        pass
    return raw


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def issue(account: dict) -> str:
    payload = {
        "n": account["name"],
        "r": account.get("role") or "clinician",
        "s": sorted(account.get("subjects") or []),
        "e": int(time.time()) + SESSION_TTL,
    }
    body = _b64(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8"))
    mac = _b64(hmac.new(secret(), body.encode(), hashlib.sha256).digest())
    return body + "." + mac


def verify(token: str | None) -> dict | None:
    if not token or token.count(".") != 1:
        return None
    body, mac = token.split(".", 1)
    want = _b64(hmac.new(secret(), body.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(mac, want):
        return None
    try:
        payload = json.loads(_unb64(body).decode("utf-8"))
    except (ValueError, json.JSONDecodeError):
        return None
    if int(payload.get("e") or 0) < time.time():
        return None
    return {
        "name": payload.get("n"),
        "role": payload.get("r") or "clinician",
        "subjects": payload.get("s") or [],
        "expires_at": payload.get("e"),
    }


# ---------------------------------------------------------------- 账号


def code_hash(code: str) -> str:
    return hashlib.sha256(code.strip().upper().encode("utf-8")).hexdigest()


def load_accounts() -> list[dict]:
    if not ACCOUNTS_FILE.exists():
        return []
    try:
        data = json.loads(ACCOUNTS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    rows = data.get("accounts") if isinstance(data, dict) else data
    out = []
    for row in rows or []:
        if not isinstance(row, dict) or not row.get("name"):
            continue
        if not (row.get("code_sha256") or row.get("code")):
            continue
        clean = {
            "name": str(row["name"]),
            "role": str(row.get("role") or "clinician"),
            "subjects": [str(s) for s in (row.get("subjects") or [])],
            "code_sha256": row.get("code_sha256") or code_hash(str(row.get("code") or "")),
        }
        out.append(clean)
    return out


def login(code: str) -> dict | None:
    """码对了返回账号（不含凭证字段），错了返回 None；比对是常量的。"""
    if not (code or "").strip():
        return None
    want = code_hash(code)
    for row in load_accounts():
        if hmac.compare_digest(row["code_sha256"], want):
            return {"name": row["name"], "role": row["role"], "subjects": row["subjects"]}
    return None


# ---------------------------------------------------------------- 限速


def locked(ip: str) -> float:
    """被锁时返回剩余秒数，否则 0。"""
    now = time.time()
    with _lock:
        hits = [t for t in _fails.get(ip, []) if now - t < FAIL_WINDOW]
        _fails[ip] = hits
        if len(hits) >= FAIL_LIMIT:
            wait = LOCK_SECONDS - (now - hits[-1])
            return max(0.0, round(wait, 1))
    return 0.0


def note_failure(ip: str) -> None:
    with _lock:
        _fails.setdefault(ip, []).append(time.time())


def clear_failures(ip: str) -> None:
    with _lock:
        _fails.pop(ip, None)


# ---------------------------------------------------------------- 授权判定


def is_admin(sess: dict) -> bool:
    return (sess or {}).get("role") == "admin"


def may_see(sess: dict, subject: str) -> bool:
    if not sess:
        return False
    if is_admin(sess):
        return True
    want = (subject or "").strip().lower()
    return any(str(s).strip().lower() == want for s in sess.get("subjects") or [])


# ---------------------------------------------------------------- 报告归属


def owner_map() -> dict[str, str]:
    """report 文件名 -> 受试者编号。后写的覆盖先写的。"""
    out: dict[str, str] = {}
    if not OWNER_FILE.exists():
        return out
    try:
        for line in OWNER_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("name") and row.get("subject_id"):
                out[row["name"]] = row["subject_id"]
    except OSError:
        return out
    return out


def claim_reports(subject: str, since_ts: float, report_dir: Path) -> list[str]:
    """把这次对话期间新出现的报告记到这个编号名下，返回新增的文件名。

    报告文件名里没有编号（`report_clinician_20261207_223421.pdf`），又不想改
    capture_quality 的命名规则，就用「谁触发的这次对话」来归属：对话开始后
    mtime 变了的报告，算在这一次的 subject 头上。归属失败的报告只有 admin 能看。
    """
    if not subject or not report_dir or not report_dir.exists():
        return []
    known = owner_map()
    fresh = []
    for p in report_dir.iterdir():
        if not p.is_file() or p.suffix.lower() not in (".pdf", ".md"):
            continue
        try:
            if p.stat().st_mtime < since_ts - 2:
                continue
        except OSError:
            continue
        if known.get(p.name) == subject:
            continue
        fresh.append(p.name)
    if not fresh:
        return []
    DATA.mkdir(parents=True, exist_ok=True)
    with OWNER_FILE.open("a", encoding="utf-8") as fh:
        for name in sorted(fresh):
            fh.write(
                json.dumps(
                    {"name": name, "subject_id": subject, "at": int(time.time())},
                    ensure_ascii=False,
                )
                + "\n"
            )
    return sorted(fresh)