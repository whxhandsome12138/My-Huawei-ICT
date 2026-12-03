# -*- coding: utf-8 -*-
"""KIMORE 数据集结构统计，用于赛题三文档的事实依据。

用法：
    python tools\\kimore_stats.py [--zip <archive.zip 路径>] [--out tools\\kimore_stats.json]

KIMORE 原始包不入库（见 docs/DATA.md 下载方式），默认从环境变量
KIMORE_ARCHIVE 或 ./Kimore/archive.zip 读。
"""
import io
import os
import re
import json
import zipfile
import warnings
from collections import Counter
from pathlib import Path
from statistics import median

import openpyxl

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parent.parent
ZIP = os.environ.get("KIMORE_ARCHIVE") or str(ROOT / "Kimore" / "archive.zip")
z = zipfile.ZipFile(ZIP)
names = z.namelist()

subj = {}
for n in names:
    m = re.match(r"Kimore/([^/]+)/([^/]+)/([^/]+)/", n)
    if m:
        subj[m.group(3)] = (m.group(1), m.group(2))

groups = Counter(v[1] for v in subj.values())

# 每个受试者只取一份 ClinicalAssessment
labels = {}
for n in names:
    if n.endswith(".xlsx") and "ClinicalAssessment" in n:
        sid = re.search(r"ClinicalAssessment_(.+?)\.xlsx", n).group(1)
        if sid in labels:
            continue
        wb = openpyxl.load_workbook(io.BytesIO(z.read(n)), data_only=True)
        vals = list(wb.active.iter_rows(values_only=True))
        row = vals[1]
        labels[sid] = {
            "TS": row[1:6],
            "PO": row[6:11],
            "CF": row[11:16],
        }

supp = {}
for n in names:
    if n.endswith(".xlsx") and "SuppInfo" in n:
        sid = re.search(r"SuppInfo_(.+?)\.xlsx", n).group(1)
        if sid in supp:
            continue
        wb = openpyxl.load_workbook(io.BytesIO(z.read(n)), data_only=True)
        vals = list(wb.active.iter_rows(values_only=True))
        supp[sid] = vals[1]

frames = []
for n in names:
    if "JointPosition" in n:
        b = z.read(n)
        frames.append(len([x for x in b.splitlines() if x.strip()]))

def nums(xs):
    return [x for x in xs if isinstance(x, (int, float))]

def stats(xs):
    xs = nums(xs)
    if not xs:
        return None
    return {
        "n": len(xs),
        "min": round(min(xs), 2),
        "max": round(max(xs), 2),
        "mean": round(sum(xs) / len(xs), 2),
        "median": round(median(xs), 2),
    }

by_group = {}
for g in ["Expert", "NotExpert", "BackPain", "Stroke", "Parkinson"]:
    sids = [s for s, v in subj.items() if v[1] == g]
    ex = {}
    for i in range(5):
        ex[f"Ex{i+1}"] = {
            "TS": stats([labels[s]["TS"][i] for s in sids if s in labels]),
            "PO": stats([labels[s]["PO"][i] for s in sids if s in labels]),
            "CF": stats([labels[s]["CF"][i] for s in sids if s in labels]),
        }
    by_group[g] = {"subjects": len(sids), "exercises": ex}

missing = sum(
    1
    for s in labels
    for i in range(5)
    if not isinstance(labels[s]["TS"][i], (int, float))
)

out = {
    "zip": ZIP,
    "files": len(names),
    "subjects": len(subj),
    "groups": dict(groups),
    "label_subjects": len(labels),
    "supp_subjects": len(supp),
    "segments": len(frames),
    "missing_exercise_scores": missing,
    "frames": {
        "min": min(frames),
        "median": int(median(frames)),
        "max": max(frames),
        "lt100": sum(1 for f in frames if f < 100),
    },
    "overall": {
        "TS": stats([v for s in labels for v in labels[s]["TS"]]),
        "PO": stats([v for s in labels for v in labels[s]["PO"]]),
        "CF": stats([v for s in labels for v in labels[s]["CF"]]),
    },
    "by_group": by_group,
}
print(json.dumps(out, ensure_ascii=False, indent=2))
with open(ROOT / "tools" / "kimore_stats.json", "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=2)
