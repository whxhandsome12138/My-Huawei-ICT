"""v75 专项检查：跨单位报数、长度族是否真进报告、口径错话是否回潮。"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

LEN_NAMES = ("手间距", "肩间距", "髋间距", "间距中位数")
DEG_MISUSE = re.compile(r"(手间距|肩间距|髋间距)[^。；\n]{0,24}?°")
BAD_PHRASES = {
    "前3项": re.compile(r"前\s*3\s*项|前三项|前三行"),
    "峰值帧号": re.compile(r"峰值帧号|第\s*\d+\s*帧"),
    "跨项排名": re.compile(r"差值最大|差得最多|最明显|最值得说"),
    "90%门槛": re.compile(r"低于\s*90\s*%"),
}


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def answers(report: dict) -> list[dict]:
    return [c for c in report.get("cases", []) if c.get("answer")]


def main() -> int:
    v74 = load(ROOT / "eval/platform_eval_v74.json")
    v75 = load(ROOT / "eval/platform_eval_v75.json")
    a74 = {c["sample_id"]: c["answer"] for c in answers(v74)}
    a75 = {c["sample_id"]: c["answer"] for c in answers(v75)}

    def stats(amap: dict[str, str], tag: str) -> dict:
        n = len(amap)
        has_len = sum(1 for a in amap.values() if any(k in a for k in LEN_NAMES))
        misuse = sum(1 for a in amap.values() if DEG_MISUSE.search(a))
        out = {"n": n, "mention_length_family": has_len, "length_written_as_degree": misuse}
        for key, pat in BAD_PHRASES.items():
            out[key] = sum(1 for a in amap.values() if pat.search(a))
        print(f"[{tag}] " + json.dumps(out, ensure_ascii=False))
        return out

    stats({k: v for k, v in a74.items()}, "v74")
    stats(a75, "v75")

    # 长度族真正进偏离清单的样本（v75 有答案的）
    only75 = [s for s in a75 if any(k in a75[s] for k in LEN_NAMES)]
    print("v75 提到长度族的样本数:", len(only75))
    return 0


if __name__ == "__main__":
    sys.exit(main())
