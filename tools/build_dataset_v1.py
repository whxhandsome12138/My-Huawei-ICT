#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把一次真实评测、65 段真值、本体修正与进化记录打成可复核的数据集。

产物目录 release/dataset_v1/：
  records.jsonl     67 条评估记录（每条 = 一个样本的读数 + 三项分数）
  feedback.jsonl    康复师反馈（当前 0 条；接口已就绪，见 datasheet §4）
  corrections.jsonl 本体修正条目（来自 ontology/corrections.jsonl）
  evolution.jsonl   版本演进记录（来自 evolution/evolution_log.jsonl）
  datasheet.md      数据集说明（动机/组成/采集/预处理/用途/限制/隐私）
  MANIFEST.json     体积、sha256、计数与源文件指纹
  README.md         一句话说明与复算命令

不把语料塞进来：KIMORE 原始数据、视频、媒体文件都不在仓库里，
这里只放「读数的派生记录」。这样数据集可以在 MIT 许可下给出，
而原始数据仍按上游授权使用（见 NOTICE）。

用法：
  python tools/build_dataset_v1.py            # 生成或覆盖
  python tools/build_dataset_v1.py --check     # 只校验是否过期（CI 用，过期 exit 1）
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "release" / "dataset_v1"

GT = REPO / "eval" / "ground_truth_67.jsonl"
EVAL = REPO / "eval" / "platform_eval_v74.json"
INDEX = REPO / "capture_mcp" / "sample_index.json"
CORR = REPO / "ontology" / "corrections.jsonl"
EVO = REPO / "evolution" / "evolution_log.jsonl"
FEEDBACK_CANDIDATES = [
    REPO / "evolution" / "therapist_feedback.jsonl",
    Path(r"E:\study\3u\ICT\test\My-Huawei-ICT\evolution\therapist_feedback.jsonl"),
]

SCORE_KEYS = ("事实准确性", "回答完整性", "答案准确性")
FAMILY = {
    "torso_tilt_left_range": "angle",
    "torso_tilt_right_range": "angle",
    "torso_tilt_left_peak": "angle",
    "torso_tilt_right_peak": "angle",
    "trunk_angle_left_range": "angle",
    "trunk_angle_right_range": "angle",
    "left_knee_angle_range": "angle",
    "right_knee_angle_range": "angle",
    "left_elbow_angle_range": "angle",
    "right_elbow_angle_range": "angle",
    "hand_distance_median": "length",
    "shoulder_distance_median": "length",
    "hip_distance_median": "length",
    "repetition_count_left": "count",
    "repetition_count_right": "count",
    "elbow_angle_left_median": "angle",
    "elbow_angle_right_median": "angle",
    "knee_angle_left_median": "angle",
    "knee_angle_right_median": "angle",
}


def family_of(feature_id: str | None) -> str:
    """单位族：优先查表，其次按命名推断（避免新增特征时掉进 unknown）。"""
    if not feature_id:
        return "unknown"
    if feature_id in FAMILY:
        return FAMILY[feature_id]
    if "distance" in feature_id:
        return "length"
    if "repetition" in feature_id:
        return "count"
    if any(token in feature_id for token in ("angle", "tilt", "excursion", "range", "peak")):
        return "angle"
    return "unknown"


def _lf_bytes(path: Path) -> bytes:
    """读原始字节并把 CRLF 归一成 LF。

    MANIFEST 里的 sources 指纹必须跨平台稳定：Windows（core.autocrlf=true）工作区是 CRLF，
    Linux 检出是 LF，直接对原始字节取 sha256 会让 CI 上 --check 恒判 STALE。
    """
    data = path.read_bytes()
    return data.replace(b"\r\n", b"\n")


def sha256(path: Path) -> str:
    return hashlib.sha256(_lf_bytes(path)).hexdigest()


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


def _selection_module():
    """按线上同一套规则挑出「报告里真正呈现的 3 项」。"""
    sys.path.insert(0, str(REPO / "mcp_server"))
    try:
        import selection  # type: ignore

        return selection
    except Exception:
        return None


def load_records() -> list[dict]:
    gt = {r["sample_id"]: r for r in read_jsonl(GT)}
    index = {}
    if INDEX.exists():
        blob = json.loads(INDEX.read_text(encoding="utf-8"))
        entries = blob.get("entries") or {}
        if isinstance(entries, dict):
            index = entries
    selection = _selection_module()
    ev = json.loads(EVAL.read_text(encoding="utf-8"))
    cases = {c["sample_id"]: c for c in ev.get("cases", [])}

    records = []
    for sample_id in sorted(gt):
        truth = gt[sample_id]
        case = cases.get(sample_id, {})
        score = case.get("score") or {}
        meta = index.get(sample_id, {})
        raw = truth.get("deviations", [])
        kept = raw[:3]
        if selection is not None:
            try:
                kept, _suppressed = selection.select_deviations(raw, limit=3)
            except Exception:
                kept = raw[:3]
        devs = []
        for item in kept:
            feature_id = item.get("feature_id") or item.get("id")
            devs.append(
                {
                    "feature_id": feature_id,
                    "family": family_of(feature_id),
                    "unit": item.get("unit"),
                    "observed": item.get("observed"),
                    "reference": item.get("reference_value", item.get("reference")),
                    "difference": item.get("difference"),
                    "direction": item.get("direction"),
                }
            )
        label = truth.get("observed_label") or {}
        cts = label.get("cTS")
        if isinstance(cts, (int, float)):
            bucket = "low" if cts < 31.32 else ("mid" if cts < 44.0 else "high")
        else:
            bucket = "unknown"
        scores = {k: score.get(k) for k in SCORE_KEYS}
        total = None
        if all(isinstance(v, (int, float)) for v in scores.values()):
            total = round(sum(scores.values()), 4)
        records.append(
            {
                "sample_id": sample_id,
                "group": meta.get("group") or "unknown",
                "collection": meta.get("collection"),
                "label_bucket": bucket,
                "exercise": meta.get("exercise") or "Es2",
                "n_frames": truth.get("n_frames"),
                "valid_frame_ratio": truth.get("valid_frame_ratio"),
                "n_features": truth.get("n_features"),
                "n_candidates": len(raw),
                "deviations": devs,
                "features": truth.get("features"),
                "evaluation": {
                    "version": 74,
                    "mode": "full_67",
                    "scores": scores,
                    "sum": total,
                    "pass_status": case.get("pass_status"),
                    "answer_chars": len(case.get("answer") or ""),
                    "judge_status": case.get("status"),
                },
            }
        )
    return records


def datasheet(records: list[dict], feedback: list[dict], corrections: list[dict], evolution: list[dict]) -> str:
    groups: dict[str, int] = {}
    for r in records:
        groups[str(r.get("group"))] = groups.get(str(r.get("group")), 0) + 1
    fams: dict[str, int] = {}
    for r in records:
        for d in r["deviations"]:
            fams[d["family"]] = fams.get(d["family"], 0) + 1
    group_rows = "\n".join(f"| {k} | {v} |" for k, v in sorted(groups.items()))
    fam_rows = "\n".join(f"| {k} | {v} |" for k, v in sorted(fams.items()))
    return f"""# 反馈飞轮数据集 v1 · datasheet

本文件说明 `release/dataset_v1/` 里四个 jsonl 的来源、用途与边界。
**这不是训练集**：它记录的是「系统某次真实评测的读数与被判语」，用来做回归、
审计与（未来的）提示词/阈值改进，而不是用来训模型。

## 1. 动机

智能体改版时最大的风险不是「改坏代码」，而是「读数悄悄变了却没人发现」。
把每次评测的**输入（样本编号、帧数、17 项特征）**、**输出（3 条偏离项）**与
**评判（三项分数 + 是否满分）**绑成一条记录，才能回答：
「这次改动让哪几条样本变差、差在事实还是完整性」。

## 2. 组成

| 文件 | 条数 | 内容 |
| :-- | --: | :-- |
| `records.jsonl` | {len(records)} | 每条 = 一个样本：帧级质量、17 项特征、3 条偏离项、三项分数 |
| `feedback.jsonl` | {len(feedback)} | 康复师在复核页上的采纳/驳回（当前为空，接口已就绪） |
| `corrections.jsonl` | {len(corrections)} | 本体修正条目（阈值从「待定」到「已定」的每一次裁定） |
| `evolution.jsonl` | {len(evolution)} | 版本演进与裁决（retain / rollback / inconclusive） |

人群分布（`records.jsonl` 的 `group` 字段；`label_bucket` 是 cTS 三分位粗分档，用来做分层对比而不暴露原始量表分）：

| group | 条数 |
| :-- | --: |
{group_rows}

偏离项按单位族统计（每条记录 3 项）：

| family | 出现次数 |
| :-- | --: |
{fam_rows}

## 3. 采集与预处理

* 原始数据：KIMORE 数据集 Es2 场景（躯干侧倾），78 名受试者 / 398 个场景 / 1,983 个文件。
* 质量门：可解析 → 动作可识别 → 唯一标签 → **67 段 / 72 人**，参照池排除受试者本人后为 **71 人**。
* 读数：17 项运动学特征按 `mcp_server/server.py` 的 `bulk_assess()` 计算，偏离项按
  `criteria 1.2` 的呈现门槛（角度 1.0°、长度族相对 18%/14.5%/13%、计次族布尔）筛选，
  再按族配额（角度≤2 + 长度≤1）取 3 项。
* 评分：平台三项评估器（事实准确性 / 回答完整性 / 答案准确性），版本 v74，67 例全量。

## 4. 反馈部分为什么是空的

`feedback.jsonl` 来自复核页（9720）的「采纳 / 驳回」，字段为
`{{ts, report, sample_id, kind, verdict, reason_code, reason, reviewer}}`。
接口与校验（驳回必须选原因、原因码映射到改动作用域）已经上线并有自测，
但**还没有真实康复师使用**，所以文件为空。第一次有人点「驳回」时它就会出现，
不需要改代码——这正是「数据集会自己长大」的那一部分。

## 5. 用途

* 回归对比：新版本跑同一套 67 例，用 `tools/eval_guard.py compare` 出逐样本差值。
* 审计：任何一条分数都能追到样本编号 → 候选读数 → 偏离项 → 参考答案口径。
* 阈值标定：长度族 18%/14.5%/13% 就是在这套记录上按 Expert 组 p90 定的。

## 6. 限制（如实写）

1. 只有 Es2 一个动作；Es1/Es3/Es4/Es5 未接入，不能声称「五动作通用」。
2. 67 例、单一数据集、无外部验证集；区间较宽，只能做方向判断。
3. 三项分数是模型评判，存在偶发故障（本次 0 条被剔除，历史上有 4–5 条 JSON 故障）。
4. 与作者 MATLAB 流程存在已知预处理差异（见 `docs/EVALUATION.md` §7.1），
   因此**不可宣称与论文数值完全一致**。

## 7. 隐私与许可

* 只保留去标识的样本编号与数值，不含姓名、电话、影像。
* 读数派生自 KIMORE（上游授权见 `NOTICE`），本数据集本身按 MIT 提供。
* 反馈文件里的 `reviewer` 只允许填机构内代号，不填真名。
"""


def diagnose(records: list[dict]) -> None:
    """打印生成条件的指纹；CI 与本地不一致时先看这几行。"""
    sel = _selection_module()
    quota = {}
    if sel is not None:
        try:
            quota = sel.family_quota()
        except Exception as exc:  # noqa: BLE001
            quota = {"error": str(exc)}
    applied = None
    try:
        sys.path.insert(0, str(REPO / "mcp_server"))
        import ontology_thresholds as ot  # type: ignore

        table = ot.load()
        applied = getattr(table, "applied", None)
        criteria = getattr(table, "criteria_version", None)
        n_features = len(getattr(table, "features", {}) or {})
    except Exception as exc:  # noqa: BLE001
        criteria = f"unavailable: {exc}"
        n_features = None
    tally: dict[str, int] = {}
    for rec in records:
        for dev in rec.get("deviations", []):
            fam = dev.get("family") or "?"
            tally[fam] = tally.get(fam, 0) + 1
    print(f"[dataset] diag python={sys.version.split()[0]} selection={'ok' if sel else 'fallback'} "
          f"quota={quota} thresholds_applied={applied} criteria={criteria} features={n_features} "
          f"tally={dict(sorted(tally.items()))}")
    if applied is False and os.environ.get("LYF_ALLOW_DEGRADED", "").strip() not in {"1", "true", "yes"}:
        raise SystemExit(
            "[dataset] 阈值表没加载（applied=False）：records 会退化成「全部可报告」，"
            "与线上呈现不一致。请先 `pip install rdflib`；确要生成降级版本，设 LYF_ALLOW_DEGRADED=1。")


def build() -> dict[str, str]:
    records = load_records()
    diagnose(records)
    feedback: list[dict] = []
    for cand in FEEDBACK_CANDIDATES:
        if cand.exists():
            feedback = read_jsonl(cand)
            break
    corrections = read_jsonl(CORR)
    evolution = read_jsonl(EVO)

    files: dict[str, str] = {}
    files["records.jsonl"] = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
    files["feedback.jsonl"] = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in feedback)
    files["corrections.jsonl"] = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in corrections)
    files["evolution.jsonl"] = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in evolution)
    files["datasheet.md"] = datasheet(records, feedback, corrections, evolution)

    sources = []
    for path in (GT, EVAL, INDEX, CORR, EVO):
        if path.exists():
            sources.append({"file": path.relative_to(REPO).as_posix(), "bytes": len(_lf_bytes(path)), "sha256": sha256(path)})
    manifest = {
        "dataset": "liaoyuyoufang-feedback-v1",
        "license": "MIT (derived records); upstream KIMORE terms for the raw data",
        "criteria_version": "1.2",
        "evaluation_version": 74,
        "counts": {
            "records": len(records),
            "feedback": len(feedback),
            "corrections": len(corrections),
            "evolution": len(evolution),
        },
        "files": [
            {"name": name, "bytes": len(text.encode("utf-8")), "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}
            for name, text in sorted(files.items())
        ],
        "sources": sources,
    }
    files["MANIFEST.json"] = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    files["README.md"] = (
        "# 反馈飞轮数据集 v1\n\n"
        "由 `tools/build_dataset_v1.py` 从 67 段真实评测、本体修正与版本演进记录生成。\n"
        "说明见 `datasheet.md`，指纹见 `MANIFEST.json`。\n\n"
        "```powershell\n"
        "python tools/build_dataset_v1.py            # 重新生成\n"
        "python tools/build_dataset_v1.py --check     # 校验是否过期\n"
        "```\n\n"
        "**不要把它当训练集**：它记录读数与被判语，用来做回归、审计与阈值标定。\n"
    )
    return files


def _print_diff(name: str, have: str, want: str) -> None:
    """校验失败时打印差异摘要，让 CI 日志直接说明哪里不同。"""
    lines = list(difflib.unified_diff(
        have.splitlines(), want.splitlines(), fromfile="committed", tofile="regenerated", lineterm="", n=0))
    print(f"[dataset] DIFF {name}: {len(lines)} 行差异，前 12 行：")
    for line in lines[:12]:
        print("  " + line[:300])
    if len(lines) > 12:
        print(f"  ... 还有 {len(lines) - 12} 行")


def main(argv: list[str]) -> int:
    files = build()
    if "--check" in argv:
        stale = []
        for name, text in sorted(files.items()):
            path = OUT / name
            if not path.exists() or path.read_text(encoding="utf-8") != text:
                stale.append(name)
                have = path.read_text(encoding="utf-8") if path.exists() else ""
                _print_diff(name, have, text)
        for name in stale:
            print(f"[dataset] STALE: release/dataset_v1/{name}")
        if stale:
            print("[dataset] 过期，请跑 python tools/build_dataset_v1.py")
            return 1
        print(f"[dataset] up to date  {len(files)} 个文件")
        return 0

    OUT.mkdir(parents=True, exist_ok=True)
    for name, text in sorted(files.items()):
        (OUT / name).write_bytes(text.encode("utf-8"))
        print(f"  {name:<20} {len(text.encode('utf-8')):>9} B")
    manifest = json.loads(files["MANIFEST.json"])
    print(f"[dataset] records={manifest['counts']['records']} feedback={manifest['counts']['feedback']} "
          f"corrections={manifest['counts']['corrections']} evolution={manifest['counts']['evolution']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))