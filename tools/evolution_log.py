"""进化日志：把每次改动变成可 diff、可裁决、可回滚的记录。

设计原则（见 docs/EVOLUTION.md）：
- 只追加，不覆盖历史；一条改动一行 JSON。
- 裁决只有三种：retain（留下）/ rollback（回退）/ inconclusive（无效轮次，不计入证据）。
- 有快照的条目才能 restore；没有快照的历史条目，回滚点是 Nexent 版本号 + git commit。
- `--check` 是 CI 闸门：schema、id 递增、快照哈希、回退条目必须有 rollback_to。

用法：
    python tools/evolution_log.py list [--limit 20] [--scope prompt] [--json]
    python tools/evolution_log.py show EV-0008
    python tools/evolution_log.py snapshot --scope prompt --target agent/system-prompt.md \
        --note "v72 候选：边界句" --files agent/system-prompt.md
    python tools/evolution_log.py verdict EV-0014 --verdict rollback --reason "全量 67 例 −0.09" \
        --evidence sum_before=2.6888 sum_after=2.5988 delta=-0.09
    python tools/evolution_log.py restore EV-0008            # 只预览
    python tools/evolution_log.py restore EV-0008 --apply    # 真覆盖文件
    python tools/evolution_log.py --check                    # CI
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "evolution" / "evolution_log.jsonl"
SNAPS = ROOT / "evolution" / "snapshots"

SCOPES = (
    "prompt",          # 系统提示词（全局，逐字放大，风险最高）
    "skill",           # SKILL.md 主流程
    "reference",       # references/*.md（按需读取，可单技能替换）
    "context_profile", # 疗愈师环境画像
    "thresholds",      # 阈值 / 判据
    "ontology",        # 本体与 SHACL
    "capabilities",    # 能力目录
    "mcp_tool",        # MCP 工具契约
    "eval_label",      # 评估标签（会改变判分口径）
    "eval_report",     # 评测报告与分层切片（不改判分，只改呈现）
    "deploy",          # 部署与运行时
    "baseline",        # 只用于建立基线快照
)
VERDICTS = ("pending", "retain", "rollback", "inconclusive")


def now_ts() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def sha(path: Path) -> str:
    """按 LF 归一后的字节算哈希。

    仓库里同一份文件在不同机器上可能是 CRLF（Windows autocrlf=true）或 LF（Linux 检出），
    直接对原始字节取 sha256 会让 CI 上的快照校验全红。这里把 CRLF 归一成 LF 再算，
    并处理跨 chunk 边界的 \\r。
    """
    h = hashlib.sha256()
    carry = b""
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            chunk = carry + chunk
            carry = b""
            if chunk.endswith(b"\r"):
                carry, chunk = b"\r", chunk[:-1]
            h.update(chunk.replace(b"\r\n", b"\n"))
    if carry:
        h.update(carry.replace(b"\r\n", b"\n"))
    return h.hexdigest()


def read_entries() -> list[dict]:
    if not LOG.is_file():
        return []
    out = []
    for line in LOG.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


def write_entries(entries: list[dict]) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    body = "\n".join(json.dumps(e, ensure_ascii=False) for e in entries) + "\n"
    LOG.write_text(body, encoding="utf-8", newline="\n")


def append_entry(entry: dict) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def next_seq(entries: list[dict]) -> int:
    seqs = [int(e["id"].split("-")[1]) for e in entries if e.get("id", "").startswith("EV-")]
    return (max(seqs) + 1) if seqs else 1


def expand(paths: list[str]) -> list[str]:
    out: list[str] = []
    for raw in paths:
        p = (ROOT / raw).resolve()
        if not str(p).startswith(str(ROOT)):
            raise SystemExit(f"路径越界：{raw}")
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and "__pycache__" not in f.parts:
                    out.append(f.relative_to(ROOT).as_posix())
        elif p.is_file():
            out.append(p.relative_to(ROOT).as_posix())
        else:
            raise SystemExit(f"找不到：{raw}")
    return sorted(set(out))


def coerce(value: str):
    low = value.lower()
    if low in ("true", "false"):
        return low == "true"
    try:
        return int(value) if str(int(value)) == value else float(value)
    except ValueError:
        return value


def cmd_snapshot(args) -> int:
    entries = read_entries()
    seq = next_seq(entries)
    eid = f"EV-{seq:04d}"
    files = expand(args.files)
    if not files:
        raise SystemExit("快照至少要一个文件")
    snap_dir = SNAPS / eid
    if snap_dir.exists():
        shutil.rmtree(snap_dir)
    meta_files = []
    for rel in files:
        src = ROOT / rel
        dst = snap_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        meta_files.append({"path": rel, "sha256": sha(src), "bytes": src.stat().st_size})
    snap_dir.mkdir(parents=True, exist_ok=True)
    meta = {
        "id": eid,
        "ts": now_ts(),
        "scope": args.scope,
        "target": args.target,
        "note": args.note,
        "version_no": args.version,
        "files": meta_files,
    }
    (snap_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    append_entry(
        {
            "id": eid,
            "ts": meta["ts"],
            "scope": args.scope,
            "target": args.target,
            "change": args.note,
            "evidence": {},
            "verdict": "pending",
            "reason": "",
            "rollback_to": None,
            "snapshot": snap_dir.relative_to(ROOT).as_posix(),
            "versions": {"nexent_agent_version": args.version, "commit": None},
        }
    )
    print(f"{eid} 已建立快照 {len(meta_files)} 个文件 -> {snap_dir.relative_to(ROOT)}")
    print("改完用 `verdict` 记录裁决；要撤销用 `restore`。")
    return 0


def cmd_log(args) -> int:
    entries = read_entries()
    eid = args.id or f"EV-{next_seq(entries):04d}"
    if any(e["id"] == eid for e in entries):
        raise SystemExit(f"{eid} 已存在")
    evidence = {}
    for item in args.evidence or []:
        k, _, v = item.partition("=")
        if not k:
            raise SystemExit(f"证据要写成 key=value：{item}")
        evidence[k.strip()] = coerce(v.strip())
    append_entry(
        {
            "id": eid,
            "ts": args.ts or now_ts(),
            "scope": args.scope,
            "target": args.target,
            "change": args.change,
            "evidence": evidence,
            "verdict": args.verdict,
            "reason": args.reason,
            "rollback_to": args.rollback_to,
            "snapshot": None,
            "versions": {"nexent_agent_version": args.version, "commit": args.commit},
        }
    )
    print(f"{eid} 已记录：{args.verdict} / {args.change}")
    return 0


def cmd_verdict(args) -> int:
    entries = read_entries()
    hit = next((e for e in entries if e["id"] == args.id), None)
    if not hit:
        raise SystemExit(f"没有 {args.id}")
    if hit["verdict"] != "pending":
        print(f"注意：{args.id} 原裁决是 {hit['verdict']}，将被覆盖（历史用过 retain 的不要重复裁决）")
    hit["verdict"] = args.verdict
    hit["reason"] = args.reason
    if args.rollback_to:
        hit["rollback_to"] = args.rollback_to
    for item in args.evidence or []:
        k, _, v = item.partition("=")
        hit.setdefault("evidence", {})[k.strip()] = coerce(v.strip())
    hit["verdict_ts"] = now_ts()
    write_entries(entries)
    print(f"{args.id} -> {args.verdict}")
    return 0


def cmd_list(args) -> int:
    entries = read_entries()
    if args.scope:
        entries = [e for e in entries if e["scope"] == args.scope]
    entries = entries[-args.limit:]
    if args.json:
        print(json.dumps(entries, ensure_ascii=False, indent=2))
        return 0
    print(f"{'id':8s} {'ts':16s} {'scope':13s} {'verdict':12s} change")
    for e in entries:
        ts = (e.get("ts") or "")[:16].replace("T", " ")
        print(f"{e['id']:8s} {ts:16s} {e['scope']:13s} {e['verdict']:12s} {(e.get('change') or '')[:60]}")
    return 0


def cmd_show(args) -> int:
    hit = next((e for e in read_entries() if e["id"] == args.id), None)
    if not hit:
        raise SystemExit(f"没有 {args.id}")
    print(json.dumps(hit, ensure_ascii=False, indent=2))
    return 0


def cmd_rehash(args) -> int:
    """把所有快照 meta.json 里的 sha256 重算成「LF 归一」口径。

    历史快照是在 Windows（autocrlf=true，工作区 CRLF）下记录的，记的是 CRLF 字节哈希；
    Linux 检出是 LF，直接对比会全红。这里以快照副本自身为准重算，预览后加 --apply 落盘。
    """
    changed = 0
    for meta_path in sorted(SNAPS.glob("EV-*/meta.json")):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        snap_dir = meta_path.parent
        dirty = False
        for f in meta.get("files", []):
            copy = snap_dir / f["path"]
            if not copy.is_file():
                print(f"  跳过（快照副本缺失）{meta['id']} {f['path']}")
                continue
            new = sha(copy)
            if new != f.get("sha256"):
                print(f"  {meta['id']} {f['path']}  {str(f.get('sha256'))[:12]} -> {new[:12]}")
                f["sha256"] = new
                dirty = True
        if dirty:
            changed += 1
            if args.apply:
                meta_path.write_text(
                    json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
                )
    verb = "已写回" if args.apply else "预览（加 --apply 落盘）"
    print(f"[rehash] {verb}：{changed} 个快照有差异")
    return 0


def cmd_restore(args) -> int:
    hit = next((e for e in read_entries() if e["id"] == args.id), None)
    if not hit:
        raise SystemExit(f"没有 {args.id}")
    if not hit.get("snapshot"):
        raise SystemExit(
            f"{args.id} 没有文件快照；它的回滚点是 versions={hit.get('versions')}。\n"
            "提示词回退：在 Nexent 里把该版本重新发布（或用 link_subagents.py --base-version 指向它）。"
        )
    snap_dir = ROOT / hit["snapshot"]
    meta = json.loads((snap_dir / "meta.json").read_text(encoding="utf-8"))
    print(f"{args.id} 快照 {meta['ts']} / scope={meta['scope']} / {meta['note']}")
    for f in meta["files"]:
        cur = ROOT / f["path"]
        state = "缺失" if not cur.is_file() else ("一致" if sha(cur) == f["sha256"] else "已改动")
        print(f"  {state:4s} {f['path']}")
    if not args.apply:
        print("这是预览。加 --apply 才会覆盖当前文件。")
        return 0
    for f in meta["files"]:
        dst = ROOT / f["path"]
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(snap_dir / f["path"], dst)
    print(f"已恢复 {len(meta['files'])} 个文件。提示词/技能的恢复还需要重新发布才会生效：")
    print("  python tools/run_as_admin.py -- python tools/link_subagents.py --base-version <当前> --apply")
    print("  python tools/upload_skills.py S1 S2 S4   # 仅当恢复的是 skills/")
    return 0


def check() -> int:
    errors: list[str] = []
    if not LOG.is_file():
        print("[evo] 缺少 evolution/evolution_log.jsonl")
        return 1
    entries = read_entries()
    if not entries:
        errors.append("日志为空")
    seen: set[str] = set()
    last_seq = 0
    for e in entries:
        eid = e.get("id", "")
        if not isinstance(eid, str) or not eid.startswith("EV-"):
            errors.append(f"非法 id：{eid}")
            continue
        try:
            seq = int(eid.split("-")[1])
        except (IndexError, ValueError):
            errors.append(f"id 序号不可解析：{eid}")
            continue
        if seq <= last_seq:
            errors.append(f"id 未递增：{eid}（上一条 {last_seq}）")
        last_seq = seq
        if eid in seen:
            errors.append(f"id 重复：{eid}")
        seen.add(eid)
        try:
            datetime.fromisoformat(e["ts"])
        except (KeyError, ValueError):
            errors.append(f"{eid} ts 不是 ISO 时间：{e.get('ts')}")
        if e.get("scope") not in SCOPES:
            errors.append(f"{eid} scope 非法：{e.get('scope')}")
        if e.get("verdict") not in VERDICTS:
            errors.append(f"{eid} verdict 非法：{e.get('verdict')}")
        if e.get("verdict") in ("retain", "rollback", "inconclusive") and not e.get("evidence"):
            errors.append(f"{eid} 已裁决但没有 evidence —— 裁决必须带数字或检查结果")
        if e.get("verdict") == "rollback" and not e.get("rollback_to"):
            errors.append(f"{eid} 是 rollback 但没写 rollback_to")
        snap = e.get("snapshot")
        if snap:
            sdir = ROOT / snap
            if not sdir.is_dir():
                errors.append(f"{eid} 快照目录不存在：{snap}")
                continue
            try:
                meta = json.loads((sdir / "meta.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                errors.append(f"{eid} meta.json 读数失败")
                continue
            for f in meta.get("files", []):
                p = sdir / f["path"]
                if not p.is_file():
                    errors.append(f"{eid} 快照缺文件：{f['path']}")
                elif sha(p) != f["sha256"]:
                    errors.append(f"{eid} 快照哈希不符：{f['path']}")
                if not (ROOT / f["path"]).is_file():
                    errors.append(f"{eid} 目标文件已不存在：{f['path']}")
    if errors:
        print("[evo] FAIL")
        for err in errors:
            print("  -", err)
        return 1
    pend = sum(1 for e in entries if e.get("verdict") == "pending")
    print(f"[evo] OK  {len(entries)} 条记录  pending={pend}  retain/rollback/inconclusive="
          + "/".join(str(sum(1 for e in entries if e["verdict"] == v)) for v in ("retain", "rollback", "inconclusive")))
    return 0


def main(argv: list[str]) -> int:
    if "--check" in argv:
        return check()
    parser = argparse.ArgumentParser(description="进化日志与回滚点")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("list", help="列出记录")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--scope", choices=SCOPES)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("show", help="看一条")
    p.add_argument("id")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("snapshot", help="建回滚点（改动前跑）")
    p.add_argument("--scope", required=True, choices=SCOPES)
    p.add_argument("--target", required=True, help="改动对象，如 agent/system-prompt.md")
    p.add_argument("--note", required=True, help="准备改什么")
    p.add_argument("--files", required=True, nargs="+", help="要快照的文件或目录（相对仓库根）")
    p.add_argument("--version", type=int, help="当前线上 Nexent 版本号")
    p.set_defaults(func=cmd_snapshot)

    p = sub.add_parser("log", help="补一条历史记录或非文件类改动")
    p.add_argument("--id")
    p.add_argument("--ts")
    p.add_argument("--scope", required=True, choices=SCOPES)
    p.add_argument("--target", required=True)
    p.add_argument("--change", required=True)
    p.add_argument("--verdict", required=True, choices=VERDICTS)
    p.add_argument("--reason", default="")
    p.add_argument("--rollback-to")
    p.add_argument("--evidence", nargs="*", metavar="key=value")
    p.add_argument("--version", type=int)
    p.add_argument("--commit")
    p.set_defaults(func=cmd_log)

    p = sub.add_parser("verdict", help="给 pending 条目写裁决")
    p.add_argument("id")
    p.add_argument("--verdict", required=True, choices=[v for v in VERDICTS if v != "pending"])
    p.add_argument("--reason", required=True)
    p.add_argument("--rollback-to")
    p.add_argument("--evidence", nargs="*", metavar="key=value")
    p.set_defaults(func=cmd_verdict)

    p = sub.add_parser("restore", help="从快照恢复文件")
    p.add_argument("id")
    p.add_argument("--apply", action="store_true")
    p.set_defaults(func=cmd_restore)

    p = sub.add_parser("rehash", help="按 LF 归一重算所有快照的 sha256（跨平台迁移用）")
    p.add_argument("--apply", action="store_true", help="不加只预览差异")
    p.set_defaults(func=cmd_rehash)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))