"""随访账本：把每次评估落成一条可追溯的时间线。

为什么要有它：评估内核（assess_exercise）只回答「这一次怎么样」，关掉页面就没了。
真实的康复场景问的是「这个人四周内有没有变化」，这需要三个东西：
同一个受试者的多次记录、可比的判定口径、以及一个能说清「哪些能比、哪些不能比」的汇总。

设计上的四条硬约束：

1. **只存去标识编号**。`subject_id` 必须形如 `sub-007`，不允许邮箱、手机号、姓名拼音串。
   校验是硬的（见 `validate_subject`），不是提示语。库文件落在本机 `mcp_server/data/history.db`，
   不上传任何地方。
2. **不存临床量表分**。cTS / cPO / cCF 是「受试者×动作」的历史临床评分，不是本次录制的分数，
   存进时间线会被误读成「这周进步了 3 分」。只存本次录制的运动学读数与偏离项。
3. **同一 sample_id 幂等**。重复记录同一段录制是覆盖，不是新增，避免时间线里出现两条一样的。
4. **默认不算「进步/退步」**。阈值之外的变化只写数值差，方向交给使用者判断；
   `movement_direction` 只是「数值变大了还是变小了」，不等于「变好了还是变差了」。
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

DB_PATH = Path(os.environ.get("LYF_HISTORY_DB") or Path(__file__).with_name("data") / "history.db")

SUBJECT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{1,31}$")
PHONE_RE = re.compile(r"^\d{11,}$")
EXERCISE_RE = re.compile(r"^Es[1-5]$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS assessments (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_id       TEXT NOT NULL,
    sample_id        TEXT NOT NULL UNIQUE,
    exercise_id      TEXT NOT NULL,
    recorded_on      TEXT,
    n_frames         INTEGER,
    valid_frame_ratio REAL,
    deviations_json  TEXT NOT NULL DEFAULT '[]',
    observed_json    TEXT NOT NULL DEFAULT '{}',
    note             TEXT,
    report_url       TEXT,
    created_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_assessments_subject ON assessments(subject_id, recorded_on);
"""


class HistoryError(ValueError):
    """参数不合规（调用方错误），由 server 转成 INVALID_ARGUMENT。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def validate_subject(subject_id: str) -> str:
    sid = (subject_id or "").strip()
    if not sid:
        raise HistoryError("INVALID_ARGUMENT", "subject_id 不能为空；请用去标识编号，例如 sub-007。")
    if "@" in sid:
        raise HistoryError("INVALID_ARGUMENT", "subject_id 不能包含邮箱；请用去标识编号，例如 sub-007。")
    if PHONE_RE.match(sid):
        raise HistoryError("INVALID_ARGUMENT", "subject_id 看起来像手机号；请用去标识编号，例如 sub-007。")
    if not SUBJECT_RE.match(sid):
        raise HistoryError(
            "INVALID_ARGUMENT",
            "subject_id 只能由字母、数字、下划线、点、短横线组成（2–32 位），例如 sub-007。",
        )
    return sid


def validate_date(value: str | None) -> str:
    if not value:
        return date.today().isoformat()
    text = str(value).strip()
    try:
        parsed = date.fromisoformat(text)
    except ValueError as exc:
        raise HistoryError("INVALID_ARGUMENT", "recorded_on 必须是 YYYY-MM-DD。") from exc
    if parsed > date.today() + timedelta(days=1):
        raise HistoryError("INVALID_ARGUMENT", "recorded_on 不能是未来日期。")
    return parsed.isoformat()


def connect(path: Path | None = None) -> sqlite3.Connection:
    target = Path(path or DB_PATH)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def record(
    subject_id: str,
    sample_id: str,
    *,
    exercise_id: str,
    deviations: list[dict],
    observed: dict,
    n_frames: int | None = None,
    valid_frame_ratio: float | None = None,
    recorded_on: str | None = None,
    note: str | None = None,
    report_url: str | None = None,
    path: Path | None = None,
) -> dict:
    """写入（或覆盖）一条记录。返回是否新插入、以及这位受试者现在有几条。"""
    sid = validate_subject(subject_id)
    day = validate_date(recorded_on)
    sid_sample = (sample_id or "").strip()
    if not sid_sample:
        raise HistoryError("INVALID_ARGUMENT", "sample_id 不能为空。")
    if not EXERCISE_RE.match(exercise_id or ""):
        raise HistoryError("INVALID_ARGUMENT", "exercise_id 必须形如 Es2。")

    payload = json.dumps(deviations, ensure_ascii=False)
    values = json.dumps(observed, ensure_ascii=False)
    conn = connect(path)
    try:
        existing = conn.execute("SELECT id FROM assessments WHERE sample_id = ?", (sid_sample,)).fetchone()
        if existing:
            conn.execute(
                """UPDATE assessments
                      SET subject_id = ?, exercise_id = ?, recorded_on = ?, n_frames = ?,
                          valid_frame_ratio = ?, deviations_json = ?, observed_json = ?,
                          note = ?, report_url = ?
                    WHERE sample_id = ?""",
                (sid, exercise_id, day, n_frames, valid_frame_ratio, payload, values,
                 note, report_url, sid_sample),
            )
            created = False
        else:
            conn.execute(
                """INSERT INTO assessments
                       (subject_id, sample_id, exercise_id, recorded_on, n_frames,
                        valid_frame_ratio, deviations_json, observed_json, note, report_url, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (sid, sid_sample, exercise_id, day, n_frames, valid_frame_ratio,
                 payload, values, note, report_url, _now()),
            )
            created = True
        conn.commit()
        count = conn.execute(
            "SELECT COUNT(*) AS n FROM assessments WHERE subject_id = ?", (sid,)
        ).fetchone()["n"]
    finally:
        conn.close()
    return {"subject_id": sid, "sample_id": sid_sample, "created": created,
            "replaced": not created, "records_for_subject": count}


def _row_to_record(row: sqlite3.Row) -> dict:
    return {
        "sample_id": row["sample_id"],
        "exercise_id": row["exercise_id"],
        "recorded_on": row["recorded_on"],
        "n_frames": row["n_frames"],
        "valid_frame_ratio": row["valid_frame_ratio"],
        "deviations": json.loads(row["deviations_json"] or "[]"),
        "observed": json.loads(row["observed_json"] or "{}"),
        "note": row["note"],
        "report_url": row["report_url"],
        "recorded_at": row["created_at"],
    }


def history(
    subject_id: str,
    *,
    weeks: int = 12,
    exercise_id: str | None = None,
    path: Path | None = None,
) -> dict:
    """按时间倒序返回这位受试者的记录，并给出与上一次的同特征差值。"""
    sid = validate_subject(subject_id)
    if weeks <= 0 or weeks > 260:
        raise HistoryError("INVALID_ARGUMENT", "weeks 必须在 1–260 之间。")
    if exercise_id is not None and not EXERCISE_RE.match(exercise_id):
        raise HistoryError("INVALID_ARGUMENT", "exercise_id 必须形如 Es2。")
    since = (date.today() - timedelta(weeks=weeks)).isoformat()

    conn = connect(path)
    try:
        sql = "SELECT * FROM assessments WHERE subject_id = ? AND COALESCE(recorded_on, '') >= ?"
        args: list[object] = [sid, since]
        if exercise_id:
            sql += " AND exercise_id = ?"
            args.append(exercise_id)
        sql += " ORDER BY COALESCE(recorded_on, '') ASC, id ASC"
        rows = conn.execute(sql, args).fetchall()
    finally:
        conn.close()

    records = [_row_to_record(r) for r in rows]
    # 同特征跨记录配对：只在上一条记录里也有这个特征时才算得出差值
    changes: list[dict] = []
    for prev, cur in zip(records, records[1:]):
        if prev["exercise_id"] != cur["exercise_id"]:
            continue
        prev_obs = prev["observed"] or {}
        for feature_id, now_value in (cur["observed"] or {}).items():
            before = prev_obs.get(feature_id)
            if not isinstance(before, (int, float)) or not isinstance(now_value, (int, float)):
                continue
            delta = round(float(now_value) - float(before), 3)
            if abs(delta) < 1e-9:
                continue
            changes.append({
                "feature_id": feature_id,
                "from_sample": prev["sample_id"],
                "to_sample": cur["sample_id"],
                "before": before,
                "after": now_value,
                "delta": delta,
                "movement_direction": "increased" if delta > 0 else "decreased",
            })

    gaps = []
    for prev, cur in zip(records, records[1:]):
        if prev["recorded_on"] and cur["recorded_on"]:
            try:
                d0 = date.fromisoformat(prev["recorded_on"])
                d1 = date.fromisoformat(cur["recorded_on"])
            except ValueError:
                continue
            gaps.append((d1 - d0).days)

    warnings: list[str] = []
    if not records:
        warnings.append(
            f"没有 {sid} 在最近 {weeks} 周内的记录。要让时间线成立，先调用 record_assessment 把这次评估存下来。"
        )
    elif len(records) == 1:
        warnings.append("只有一条记录，还看不出变化；下一次评估后才有可比的两点。")
    if len({r["exercise_id"] for r in records}) > 1:
        warnings.append("这些记录来自不同动作，跨动作的数值不可比；已按动作分组跳过差值计算。")
    if any(r["valid_frame_ratio"] is not None and r["valid_frame_ratio"] < 0.8 for r in records):
        warnings.append("其中有记录的逐帧有效率低于 0.8，读数稳定性会下降，比较时请留意。")

    return {
        "subject_id": sid,
        "window_weeks": weeks,
        "exercise_id": exercise_id,
        "n_records": len(records),
        "records": records,
        "changes": changes,
        "interval_days": gaps,
        "median_interval_days": sorted(gaps)[len(gaps) // 2] if gaps else None,
        "comparability": {
            "same_exercise_only": True,
            "note": "只有同一动作、相邻两次记录之间才计算差值；差值只说明数值变化，不说明好转或恶化。",
        },
        "warnings": warnings,
    }


def latest(subject_id: str, *, path: Path | None = None) -> dict | None:
    data = history(subject_id, weeks=260, path=path)
    return data["records"][-1] if data["records"] else None


if __name__ == "__main__":  # 手动自检：python history.py
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "t.db"
        record("sub-001", "Es2-a", exercise_id="Es2",
               deviations=[{"feature_id": "torso_tilt_left_range", "difference": -4.1}],
               observed={"torso_tilt_left_range": 37.5, "hand_distance_median": 0.65},
               recorded_on="2026-11-20", path=db)
        record("sub-001", "Es2-b", exercise_id="Es2",
               deviations=[{"feature_id": "torso_tilt_left_range", "difference": -2.0}],
               observed={"torso_tilt_left_range": 35.0, "hand_distance_median": 0.70},
               recorded_on="2026-12-04", path=db)
        out = history("sub-001", weeks=8, path=db)
        print("n_records =", out["n_records"], "| changes =", len(out["changes"]))
        for ch in out["changes"]:
            print(f"  {ch['feature_id']}: {ch['before']} -> {ch['after']} ({ch['delta']:+})")
        try:
            validate_subject("zhangsan@example.com")
        except HistoryError as exc:
            print("reject email ->", exc.code)