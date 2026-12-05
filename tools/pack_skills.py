"""把 skills/S*/ 打包成 dist/S*.zip（多文件技能：SKILL.md + references/）。

渐进式披露要求技能包里带子文件，模型用 read_skill_md(additional_files=[...]) 按需读取。
包内路径相对技能根目录（SKILL.md 在根），平台按 SKILL.md 的 frontmatter name 命名技能。

用法：
    python tools/pack_skills.py            # 打包全部
    python tools/pack_skills.py S2 S6      # 只打包指定
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"
DIST_DIR = SKILLS_DIR / "dist"

# 只打这些扩展名，避免把 .DS_Store / 备份文件带进包
INCLUDE_SUFFIXES = {".md", ".yaml", ".yml", ".json", ".py", ".txt", ".csv"}


def pack(skill_dir: Path) -> tuple[Path, int, list[str]]:
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        raise SystemExit(f"缺少 SKILL.md：{skill_dir}")

    files = [p for p in sorted(skill_dir.rglob("*"))
             if p.is_file() and p.suffix.lower() in INCLUDE_SUFFIXES]
    # SKILL.md 必须排在最前，其余按相对路径排序
    files.sort(key=lambda p: (p.name != "SKILL.md", str(p)))

    DIST_DIR.mkdir(parents=True, exist_ok=True)
    out = DIST_DIR / f"{skill_dir.name.split('_')[0]}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            zf.write(f, f.relative_to(skill_dir).as_posix())
    return out, out.stat().st_size, [f.relative_to(skill_dir).as_posix() for f in files]


def main(argv: list[str]) -> int:
    picked = set(argv[1:])
    dirs = [d for d in sorted(SKILLS_DIR.iterdir())
            if d.is_dir() and d.name.startswith("S") and (not picked or d.name.split("_")[0] in picked)]
    if not dirs:
        raise SystemExit("没有找到技能目录")
    for d in dirs:
        out, size, names = pack(d)
        print(f"{out.name:8s} {size:6d} B  {len(names)} 文件  {', '.join(names)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
