"""把 skills/dist/S*.zip 覆盖上传到 Nexent 平台，并核对文件树。

平台接口：PUT /api/skills/{skill_name}/upload，multipart 字段名 file（可传 SKILL.md 或 ZIP）。
技能名取自 SKILL.md 的 frontmatter name，不是目录名。

用法：
    python tools/upload_skills.py            # 全部上传并核对
    python tools/upload_skills.py S2         # 只上传 S2
"""

from __future__ import annotations

import io
import json
import os
import re
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

BASE = os.environ.get("NEXENT_BASE", "http://127.0.0.1:3300/api")
TOKEN_FILE = Path(os.environ.get("NEXENT_TOKEN_FILE", r"C:\Users\haixiang\AppData\Local\Temp\nexent_tok.txt"))
SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"
DIST_DIR = SKILLS_DIR / "dist"

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")


def token() -> str:
    return TOKEN_FILE.read_text(encoding="utf-8").strip()


def headers() -> dict[str, str]:
    t = token()
    return {"Authorization": f"Bearer {t}", "Cookie": f"nexent_access_token={t}", "Accept": "application/json"}


def get_json(path: str):
    req = urllib.request.Request(BASE + path, headers=headers())
    return json.loads(urllib.request.urlopen(req, timeout=60).read().decode("utf-8"))


def skill_name_of(skill_dir: Path) -> str:
    text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    m = re.search(r"^name:\s*(\S+)\s*$", text, re.MULTILINE)
    if not m:
        raise SystemExit(f"{skill_dir} 的 frontmatter 没有 name")
    return m.group(1)


def upload(skill_name: str, zip_path: Path) -> str:
    boundary = "----dsh" + uuid.uuid4().hex
    body = io.BytesIO()
    body.write(f"--{boundary}\r\n".encode())
    body.write(b'Content-Disposition: form-data; name="file"; filename="' + zip_path.name.encode() + b'"\r\n')
    body.write(b"Content-Type: application/zip\r\n\r\n")
    body.write(zip_path.read_bytes())
    body.write(f"\r\n--{boundary}--\r\n".encode())
    data = body.getvalue()

    h = headers()
    h["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    req = urllib.request.Request(BASE + f"/skills/{skill_name}/upload", data=data, headers=h, method="PUT")
    try:
        return urllib.request.urlopen(req, timeout=120).read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}"


def tree_files(node: dict, prefix: str = "") -> list[str]:
    out = []
    if node.get("type") == "file":
        out.append(prefix + node["name"])
    for child in node.get("children") or []:
        out.extend(tree_files(child, prefix + (node["name"] + "/" if node.get("type") == "directory" and prefix == "" and node.get("name") else "")))
    return out


def sync_db_content(skill_name: str, skill_dir: Path) -> str:
    """把 SKILL.md 正文（去 frontmatter）回写数据库 content 字段。

    upload 只落盘文件，不改 content 列；不回写会导致 UI 预览里还是旧的长文，
    而运行时 read_skill_md 读的是磁盘，两边内容不一致。
    """
    text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    body = re.sub(r"^---\s*\n.*?\n---\s*\n", "", text, count=1, flags=re.DOTALL).strip() + "\n"
    skill_id = None
    for s in get_json("/skills")["skills"]:
        if s["name"] == skill_name:
            skill_id = s["skill_id"]
            break
    if skill_id is None:
        return f"未找到技能 {skill_name}"
    payload = json.dumps({"content": body}, ensure_ascii=False).encode("utf-8")
    h = headers()
    h["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + f"/skills/{skill_id}", data=payload, headers=h, method="PUT")
    try:
        urllib.request.urlopen(req, timeout=60).read()
        return f"content 已回写（{len(body)} 字符）"
    except urllib.error.HTTPError as e:
        return f"回写失败 HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:200]}"


def verify(skill_name: str, expected: list[str]) -> bool:
    d = get_json(f"/skills/{skill_name}/files")
    def walk(n, path):
        here = path + n["name"]
        if n.get("type") == "file":
            return [here]
        res = []
        for c in n.get("children") or []:
            res.extend(walk(c, here + "/"))
        return res
    actual = [p[len(skill_name) + 1:] if p.startswith(skill_name + "/") else p for p in walk(d, "")]
    ok = sorted(actual) == sorted(expected)
    print(f"  {'OK ' if ok else 'MISMATCH'} 期望 {sorted(expected)}")
    if not ok:
        print(f"          实际 {sorted(actual)}")
    return ok


def main(argv: list[str]) -> int:
    picked = set(argv[1:])
    dirs = [d for d in sorted(SKILLS_DIR.iterdir())
            if d.is_dir() and d.name.startswith("S") and (not picked or d.name.split("_")[0] in picked)]
    failed = 0
    for d in dirs:
        name = skill_name_of(d)
        short = d.name.split("_")[0]
        files = [f.relative_to(d).as_posix() for f in sorted(d.rglob("*"))
                 if f.is_file() and f.suffix.lower() == ".md"]
        files.sort(key=lambda p: (p != "SKILL.md", p))
        print(f"== {short} -> {name}")
        resp = upload(name, DIST_DIR / f"{short}.zip")
        print("  upload:", resp[:160])
        print("  db:", sync_db_content(name, d))
        if not verify(name, files):
            failed += 1
    print(f"\n完成，失败 {failed} 个")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
