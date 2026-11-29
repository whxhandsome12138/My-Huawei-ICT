#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""复算 Es2 分析队列（B1 口径）：80 段录制 → 76 段可用 → 71 段有标签 → 67 段入组。

只依赖标准库，直接读 KIMORE 原始目录，按 docs/COHORT_67.md 写下的规则逐条复算。
任何一步与文档不符就以非 0 退出，用来证明「换个环境也能得出同样的 67」。

    python tools/cohort_audit.py --data-root D:/datasets/Kimore
    python tools/cohort_audit.py --data-root D:/datasets/Kimore --csv cohort_67.csv
    python tools/cohort_audit.py --data-root D:/datasets/Kimore --manifest manifest.csv

规则（与 exercise_assessment 的 WP2 管线一致）：
  * 帧数下限 30 帧、有效帧比 ≥ 0.8；必要关节 = 双肩 + 双髋；掩码 = 原始 tracking code == 2
  * 同一受试者同一动作有多个录制后缀 → 该受试者全部录制不入组（评分表只有受试者×动作粒度）
  * 标签：单一 ClinicalAssessment 工作簿、A2 等于目录受试者、C1/H1/M1 标题为 Ex#2、
    数值落在量表区间、cTS = cPO + cCF
  * 骨架 CSV 不允许中间空行，去尾空字段后必须 100 列，数值必须有限
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import sys
import zipfile
from collections import defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

EXERCISE = "Es2"
RAW = re.compile(r"^(JointPosition|JointOrientation|TimeStamp)(\d+_\d+)\.csv$")
REQUIRED = ("ShoulderLeft", "ShoulderRight", "HipLeft", "HipRight")
JOINTS = (
    "SpineBase", "SpineMid", "Neck", "Head", "ShoulderLeft", "ElbowLeft", "WristLeft",
    "HandLeft", "ShoulderRight", "ElbowRight", "WristRight", "HandRight", "HipLeft",
    "KneeLeft", "AnkleLeft", "FootLeft", "HipRight", "KneeRight", "AnkleRight",
    "FootRight", "SpineShoulder", "HandTipLeft", "ThumbLeft", "HandTipRight", "ThumbRight",
)
REQUIRED_INDEX = tuple(JOINTS.index(name) for name in REQUIRED)
MIN_FRAMES = 30
MIN_RATIO = 0.8
LABEL_COLUMNS = (("C", "TS", 10, 50), ("H", "PO", 3, 15), ("M", "CF", 7, 35))
XLSX_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RULES = (
    "目录里有 JointPosition*.csv",
    "Foglio1!C2 是数值",
    "A2=受试者、C1/H1/M1=Ex#2、数值在量表内、cTS=cPO+cCF",
    "同一受试者 Es2 只有一个录制后缀",
    "无中间空行、100 列、数值有限",
    "帧数 ≥ %d 且四关节 code==2 的比例 ≥ %.0f%%" % (MIN_FRAMES, MIN_RATIO * 100),
)


def make_sample_id(subject: str, trial: str) -> str:
    identity = json.dumps(["KIMORE", subject, EXERCISE, trial], ensure_ascii=True, separators=(",", ":"))
    return EXERCISE + "-" + hashlib.sha256(identity.encode("ascii")).hexdigest()[:20]


def read_xlsx(path: Path) -> dict:
    """Return the first worksheet as {"A2": value, ...}; numbers stay numbers."""
    with zipfile.ZipFile(path) as book:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in book.namelist():
            root = ET.fromstring(book.read("xl/sharedStrings.xml"))
            for item in root.findall(XLSX_NS + "si"):
                shared.append("".join(node.text or "" for node in item.iter(XLSX_NS + "t")))
        sheet = ET.fromstring(book.read("xl/worksheets/sheet1.xml"))
    cells: dict = {}
    for cell in sheet.iter(XLSX_NS + "c"):
        ref, kind = cell.get("r"), cell.get("t")
        value = cell.find(XLSX_NS + "v")
        if ref is None or value is None:
            continue
        text = value.text or ""
        if kind == "s":
            cells[ref] = shared[int(text)]
            continue
        try:
            number = float(text)
        except ValueError:
            cells[ref] = text
        else:
            cells[ref] = int(number) if number.is_integer() else number
    return cells


def read_label(book: Path, subject: str) -> dict:
    """Grade one clinical workbook and always expose the raw cTS cell."""
    try:
        cells = read_xlsx(book)
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError):
        return {"state": "unreadable_workbook", "cts": None}
    cts = cells.get("C2")
    cts_readable = isinstance(cts, (int, float)) and not isinstance(cts, bool)
    result = {"state": "ok", "cts": cts if cts_readable else None}
    if cells.get("A1") != "Subject ID" or cells.get("A2") != subject:
        return {**result, "state": "subject_mismatch"}
    scores = {}
    for column, metric, low, high in LABEL_COLUMNS:
        if cells.get(column + "1") != "clinical " + metric + " Ex#2":
            return {**result, "state": "header_mismatch"}
        value = cells.get(column + "2")
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return {**result, "state": "cTS_empty" if metric == "TS" else "score_missing"}
        if not low <= value <= high:
            return {**result, "state": "score_out_of_range"}
        scores["c" + metric] = float(value)
    if not math.isclose(scores["cTS"], scores["cPO"] + scores["cCF"], abs_tol=1e-8):
        return {**result, "state": "sum_mismatch"}
    return {**result, "state": "ok", "scores": scores}


def scan_skeleton(path: Path) -> tuple[int, int, str]:
    """Return (frames, frames whose four required joints are all code 2, failure).

    Leading blank lines are tolerated (the source files have them); an interior
    blank line is a failure, exactly as in the manifest builder.
    """
    frames = valid = 0
    previous = None
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        for number, raw in enumerate(stream, 1):
            if not raw.strip():
                continue
            if previous is not None and previous + 1 != number:
                return frames, valid, "interior_blank_rows"
            previous = number
            fields = raw.rstrip("\r\n").split(",")
            if fields and fields[-1] == "":
                fields.pop()
            if len(fields) != 100:
                return frames, valid, "unexpected_column_count"
            try:
                values = [float(item) for item in fields]
            except ValueError:
                return frames, valid, "non_numeric_values"
            if not all(math.isfinite(item) for item in values):
                return frames, valid, "nonfinite_values"
            frames += 1
            if all(values[3 + 4 * index] == 2 for index in REQUIRED_INDEX):
                valid += 1
    return frames, valid, "" if frames else "no_data_rows"


def collect(root: Path) -> tuple[list[dict], list[Path]]:
    folders = sorted(root.glob("*/*/*/" + EXERCISE))
    records: list[dict] = []
    for folder in folders:
        group, subgroup, subject, _ = folder.relative_to(root).parts
        trials: dict[str, dict[str, Path]] = defaultdict(dict)
        raw_dir = folder / "Raw"
        for path in sorted(raw_dir.glob("*.csv")) if raw_dir.is_dir() else []:
            match = RAW.match(path.name)
            if match:
                trials[match.group(2)][match.group(1)] = path
        books = sorted((folder / "Label").glob("ClinicalAssessment_*.xlsx"))
        if len(books) == 1:
            label = read_label(books[0], subject)
        else:
            label = {"state": "missing_workbook" if not books else "multiple_workbooks", "cts": None}
        for trial, streams in sorted(trials.items()):
            records.append({
                "group": group + "/" + subgroup,
                "subject": subject,
                "trial": trial,
                "sample_id": make_sample_id(subject, trial),
                "position": streams.get("JointPosition"),
                "label": label,
            })
    return records, folders


def funnel(records: list[dict]) -> list[tuple[str, list[dict], list[tuple[dict, str]]]]:
    """Apply the six rules in order; return each stage with what it dropped."""
    stages = []
    current = [r for r in records if r["position"] is not None]
    stages.append(("有位置文件的录制", list(current), [
        (r, "no_position") for r in records if r["position"] is None]))
    current = [r for r in current if r["label"]["cts"] is not None]
    stages.append(("+ 能读到 cTS", list(current), []))
    kept = [r for r in current if r["label"]["state"] == "ok"]
    stages.append(("+ 标签整表通过校验", kept, [(r, r["label"]["state"]) for r in current if r["label"]["state"] != "ok"]))
    counts: dict[str, int] = defaultdict(int)
    for record in kept:
        counts[record["subject"]] += 1
    kept = [r for r in kept if counts[r["subject"]] == 1]
    stages.append(("+ 受试者只有一段录制", kept,
                   [(r, "subject_has_%d_recordings" % counts[r["subject"]]) for r in current if counts[r["subject"]] > 1]))
    after = []
    for record in kept:
        frames, valid, failure = scan_skeleton(record["position"])
        record.update(frames=frames, valid=valid, failure=failure)
        if not failure:
            after.append(record)
    stages.append(("+ 骨架可解析", after, [(r, r["failure"]) for r in kept if r["failure"]]))
    kept = []
    for record in after:
        ratio = record["valid"] / record["frames"] if record["frames"] else 0.0
        record["ratio"] = ratio
        if record["frames"] < MIN_FRAMES:
            record["failure"] = "too_few_frames"
        elif ratio < MIN_RATIO:
            record["failure"] = "low_valid_frame_ratio"
        else:
            kept.append(record)
    stages.append(("+ 通过质量门", kept, [(r, r["failure"]) for r in after if r["failure"]]))
    return stages


def main() -> int:
    parser = argparse.ArgumentParser(description="复算 Es2 分析队列（B1 口径）")
    parser.add_argument("--data-root", required=True, type=Path, help="KIMORE 根目录（其下是 CG/ 和 GPP/）")
    parser.add_argument("--csv", type=Path, help="把入组的 sample_id 写到这个文件")
    parser.add_argument("--manifest", type=Path, help="可选：与 WP2 的 manifest.csv 交叉核对")
    arguments = parser.parse_args()
    root = arguments.data_root.resolve()
    if not root.is_dir():
        parser.error("--data-root 不是目录：" + str(root))

    records, folders = collect(root)
    if not folders:
        parser.error("没有找到 " + EXERCISE + " 目录，确认 --data-root 指向 Kimore/ 这一层")
    stages = funnel(records)
    final = stages[-1][1]

    print("KIMORE 根目录：" + str(root))
    print("受试者×动作目录 %d 个；录制后缀 %d 个（其中 %d 个没有 JointPosition）"
          % (len(folders), len(records), len(stages[0][2])))
    print()
    print("| 步骤 | 通过 | 本步排除 | 规则 |")
    print("| :-- | --: | --: | :-- |")
    previous = len(records)
    for (label, rows, dropped), rule in zip(stages, RULES):
        print("| %s | %d | %d | %s |" % (label, len(rows), previous - len(rows), rule))
        previous = len(rows)
    print()
    print("入组：%d 段 / %d 名受试者" % (len(final), len({r["subject"] for r in final})))
    print()

    for label, rows, dropped in stages:
        if label.startswith("+") and dropped:
            print(label + " 被排除的条目：")
            for record, why in sorted(dropped, key=lambda item: item[1]):
                print("  - %-24s %-16s %-8s %s" % (record["sample_id"] or "-", record["group"], record["subject"], why))
            print()

    if len(final) != 67:
        print("失败：期望 67 段，实得 %d 段。" % len(final), file=sys.stderr)
        return 1
    print("检查：67 段 ✓")

    if arguments.csv:
        arguments.csv.parent.mkdir(parents=True, exist_ok=True)
        with arguments.csv.open("w", encoding="utf-8", newline="") as stream:
            stream.write("sample_id\n")
            for record in sorted(final, key=lambda item: item["sample_id"]):
                stream.write(record["sample_id"] + "\n")
        print("已写出：" + str(arguments.csv))

    if arguments.manifest:
        with arguments.manifest.open(encoding="utf-8-sig", newline="") as stream:
            expected = {row["sample_id"] for row in csv.DictReader(stream)
                        if row.get("label_present") == "True" and row.get("parse_status") == "ok"
                        and row.get("quality_status") == "pass"}
        got = {record["sample_id"] for record in final}
        if got != expected:
            print("失败：与 manifest 不一致，多 %d 条、少 %d 条。"
                  % (len(got - expected), len(expected - got)), file=sys.stderr)
            return 1
        print("与 manifest 交叉核对：%d 条 sample_id 完全一致。" % len(got))
    return 0


if __name__ == "__main__":
    sys.exit(main())
