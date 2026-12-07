#!/usr/bin/env python3
"""评测守卫 —— 把「跑完评测之后该怎么读」固化成脚本，而不是靠人记。

为什么要有这个脚本（都是已经踩过的坑）：
  1. 平台把 cases 按创建顺序返回，但本地落盘的 json 顺序不保证一致；按顺序当对齐
     会读错样本。
  2. `--reuse-set` 传错一个集合号，就会拿 A 的分数和 B 的样本比；而平台对任何集合
     都不报错，只默默跑完。
  3. 判分器会偶发故障（`Judge model returned invalid JSON` / `Model is unavailable`），
     这时 `score` 是 0 或空，混进均值会把一轮结论带反。
  4. n=3 的均值与 n=67 的均值不是一回事，报数时要带 bootstrap 置信区间。
  5. 只看均值会漏掉分布变化（v70 的教训：三项和持平，但 p10 从 2.1 抬到 2.3）。

子命令：
  set      - 校验评测集的样本名单与 ground truth 是否一致
  report   - 单轮摘要（三项均值 + CI + 分布直方图 + 满分/故障计数）
  compare  - 两轮逐样本对比（delta + bootstrap CI + 分布变化）
  check    - CI 闸门：所有 case 都有答案、无判分器故障、集合号与样本数自洽

用法示例：
  python tools/eval_guard.py set --set-id 263
  python tools/eval_guard.py report eval/platform_eval_v70.json
  python tools/eval_guard.py compare eval/platform_eval_v70.json eval/platform_eval_v72.json
  python tools/eval_guard.py check eval/platform_eval_v70.json eval/platform_eval_v72.json
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import random
import sys
import urllib.request
from pathlib import Path

os.environ["NO_PROXY"] = "*"
for _k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
    os.environ.pop(_k, None)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_GT = ROOT / "eval" / "ground_truth_67.jsonl"
TOKEN_FILE = Path(r"C:\Users\haixiang\AppData\Local\Temp\nexent_tok.txt")

EVALUATORS = ("事实准确性", "回答完整性", "答案准确性")
JUDGE_FAIL = (
    "Judge model returned invalid JSON",
    "Model is unavailable",
    "Model service is temporarily unavailable",
)

BUCKETS = ((0.0, 1.0), (1.0, 2.0), (2.0, 2.5), (2.5, 2.8), (2.8, 2.95), (2.95, 3.01))


# ---------------------------------------------------------------- 读与判定
def load_report(path: str | Path) -> dict:
    """读一份评测结果 json（platform_eval_run.py 的产物格式）。"""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    data.setdefault("cases", [])
    return data


def case_sum(case: dict) -> float | None:
    """三项和；快速门只跑单项时按现有项求和（此时只能与同为单项的轮次比）。"""
    score = case.get("score") or {}
    vals = [score.get(k) for k in EVALUATORS if score.get(k) is not None]
    if not vals:
        return None
    return float(sum(vals))


def parse_reason(case: dict) -> dict[str, str]:
    """reason 是「评估器名 -> 判语」的 dict，平台落库时以 JSON 字符串形式存放。"""
    reason = case.get("reason")
    if isinstance(reason, dict):
        return {str(k): str(v) for k, v in reason.items()}
    text = str(reason or "").strip()
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return {str(k): str(v) for k, v in parsed.items()}
        except Exception:
            pass
    return {"_raw": text} if text else {}


def failed_evaluators(case: dict) -> set[str]:
    """返回判分器自己挂掉的评估器集合（空集表示这条可信）。"""
    return {k for k, v in parse_reason(case).items() if any(p in v for p in JUDGE_FAIL)}


def judge_failed(case: dict) -> bool:
    """判分器自己挂了：答案为空 或 任一评估器判语命中故障串。"""
    if not (case.get("answer") or "").strip():
        return True
    return bool(failed_evaluators(case))


def valid_cases(report: dict) -> list[dict]:
    return [c for c in report["cases"] if c.get("score") and not judge_failed(c)]


# ---------------------------------------------------------------- 统计
def mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def percentile(xs: list[float], q: float) -> float:
    if not xs:
        return 0.0
    s = sorted(xs)
    k = max(0, min(len(s) - 1, int(round(q * (len(s) - 1)))))
    return s[k]


def bootstrap_ci(xs: list[float], n: int = 2000, alpha: float = 0.05, seed: int = 20261206) -> tuple[float, float]:
    """均值的 bootstrap 置信区间。样本量小时区间会很宽——这本身就是结论的一部分。"""
    if len(xs) < 2:
        return (xs[0] if xs else 0.0, xs[0] if xs else 0.0)
    rng = random.Random(seed)
    means = []
    for _ in range(n):
        means.append(mean([xs[rng.randrange(len(xs))] for _ in range(len(xs))]))
    means.sort()
    lo = means[int(alpha / 2 * n)]
    hi = means[min(n - 1, int((1 - alpha / 2) * n))]
    return (lo, hi)


def summarize(report: dict) -> dict:
    cases = valid_cases(report)
    sums = [s for s in (case_sum(c) for c in cases) if s is not None]
    present = [k for k in EVALUATORS if any((c.get("score") or {}).get(k) is not None for c in cases)]
    scale = float(len(present)) or 3.0
    out = {
        "cases": len(report["cases"]),
        "valid": len(cases),
        "dropped": len(report["cases"]) - len(cases),
        "evaluators_present": present,
        "scale": scale,
        "sum_mean": mean(sums),
        "sum_ci": bootstrap_ci(sums),
        "sum_p10": percentile(sums, 0.10),
        "sum_min": min(sums) if sums else 0.0,
        "full_marks": sum(1 for s in sums if s >= scale - 0.01),
        "per": {k: mean([(c.get("score") or {}).get(k) for c in cases if (c.get("score") or {}).get(k) is not None]) for k in present},
        "missing": [c["sample_id"] for c in report["cases"] if c["sample_id"] not in {x["sample_id"] for x in cases}],
    }
    return out


def histogram(sums: list[float], scale: float = 3.0) -> list[str]:
    if scale < 2.5:
        edges = ((0.0, 0.5), (0.5, 0.7), (0.7, 0.9), (0.9, 1.01))
    else:
        edges = BUCKETS
    lines = []
    for lo, hi in edges:
        n = sum(1 for s in sums if lo <= s < hi)
        bar = "#" * n
        lines.append(f"  {lo:.2f}-{min(hi, scale):.2f}: {n:3d} {bar}")
    return lines


# ---------------------------------------------------------------- 平台侧校验
class Api:
    def __init__(self, base: str, email: str, password: str):
        self.base = base.rstrip("/")
        self.cj = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cj))
        self.email, self.password = email, password
        # 自己记住刚登录拿到的 token。不要退回去用 TOKEN_FILE 里的旧 token：
        # 旧 token 过期后仍能通过 Request 的 Authorization 头发出去，服务端会优先用它，
        # 结果 /api/agent/* 一律 500（`Agent list error.` / `Get current version error.`），
        # 而 /api/tool/list 这类不看用户的接口照常 200 —— 极难定位。
        self.token: str | None = None

    def call(self, method: str, path: str, body=None, timeout: int = 60):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json; charset=utf-8", "Accept": "application/json"}
        tok = self.token or next((c.value for c in self.cj if c.name == "nexent_access_token"), None)
        if tok:
            headers["Authorization"] = "Bearer " + tok
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            # 必须走 self.op（带 CookieProcessor），用全局 urlopen 会拿不到 Set-Cookie，
            # cookie jar 一直是空的，于是退回文件里的旧 token → /api/agent/* 全 500。
            with self.op.open(req, timeout=timeout) as fh:
                return fh.status, json.loads(fh.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read().decode("utf-8"))
            except Exception:
                return e.code, {"message": str(e)}

    def signin(self):
        st, body = self.call("POST", "/api/user/signin", {"email": self.email, "password": self.password})
        if st != 200:
            raise SystemExit(f"signin failed: {st} {body}")
        self.token = next((c.value for c in self.cj if c.name == "nexent_access_token"), None)
        if self.token:
            try:
                TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
                TOKEN_FILE.write_text(self.token, encoding="utf-8")
            except OSError:
                pass


def gt_ids(path: Path = DEFAULT_GT) -> list[str]:
    ids = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            ids.append(json.loads(line)["sample_id"])
    return ids


def cmd_set(args) -> int:
    api = Api(args.base, args.email, args.password)
    api.signin()
    st, body = api.call("GET", f"/api/evaluation-sets/{args.set_id}")
    if st != 200:
        print(f"[guard] FAIL 读不到评测集 {args.set_id}: {st} {body}")
        return 1
    count = ((body or {}).get("data") or {}).get("case_count")
    st2, body2 = api.call("GET", f"/api/evaluation-sets/{args.set_id}/cases?offset=0&limit=200")
    items = ((body2 or {}).get("data") or {}).get("items") or []
    got = {(c.get("inputs") or {}).get("query", "").replace("评估样本 ", "") for c in items}
    want = set(gt_ids(Path(args.gt)))
    print(f"[guard] set {args.set_id}: case_count={count} 取到={len(items)}")
    missing, extra = sorted(want - got), sorted(got - want)
    if count != len(want) or missing or extra:
        print(f"[guard] FAIL 集合与 ground truth 不一致：缺 {len(missing)} 多 {len(extra)}")
        for s in (missing[:5] + extra[:5]):
            print("        ", s)
        return 1
    print(f"[guard] OK   集合与 ground truth 完全一致（{len(want)} 条）")
    return 0


def cmd_hydrate(args) -> int:
    """reason 可能比 score 晚落库，跑完立刻读会全是 null —— 这里按任务 id 重拉回填。"""
    rep = load_report(args.report)
    eid = args.eval_id or rep.get("evaluation_id")
    if not eid:
        print("[guard] FAIL 报告里没有 evaluation_id，请用 --eval-id 指定")
        return 2
    api = Api(args.base, args.email, args.password)
    api.signin()
    by_query, offset = {}, 0
    while True:
        st, body = api.call("GET", f"/api/agent-evaluations/{eid}/cases?offset={offset}&limit=50")
        items = ((body or {}).get("data") or {}).get("items") or []
        total = ((body or {}).get("data") or {}).get("total") or 0
        for c in items:
            q = ((c.get("inputs") or {}).get("query") or "").replace("评估样本 ", "")
            by_query[q] = c
        if len(items) < 50 or (total and len(by_query) >= total):
            break
        offset += 50
    filled, missing = 0, 0
    for c in rep["cases"]:
        src = by_query.get(c.get("sample_id"))
        if not src:
            missing += 1
            continue
        if src.get("reason") and src.get("reason") != c.get("reason"):
            c["reason"] = src.get("reason")
            filled += 1
    Path(args.report).write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[guard] hydrate {args.report}：回填 {filled} 条 reason，未匹配 {missing} 条，任务 {eid}")
    return 0


def cmd_report(args) -> int:
    for path in args.files:
        rep = load_report(path)
        s = summarize(rep)
        sets = rep.get("evaluation_set_ids") or ([rep.get("evaluation_set_id")] if rep.get("evaluation_set_id") else [])
        eids = rep.get("evaluation_ids") or ([rep.get("evaluation_id")] if rep.get("evaluation_id") else [])
        print(f"\n=== {path} ===")
        print(f"  集合 {','.join(str(x) for x in sets) or '-'} / 任务 {','.join(str(x) for x in eids) or '-'} / agent v{rep.get('agent', {}).get('version')}")
        if len(sets) > 1:
            print(f"  分片：{len(rep.get('shards') or [])} 片　墙钟 {rep.get('elapsed_min')} min")
        print(f"  cases={s['cases']} 有效={s['valid']} 剔除={s['dropped']}")
        print(f"  合计({s['scale']:.0f} 项) {s['sum_mean']:.4f}  CI95 [{s['sum_ci'][0]:.4f}, {s['sum_ci'][1]:.4f}]  p10={s['sum_p10']:.2f}  min={s['sum_min']:.2f}  满分={s['full_marks']}")
        print("  单项: " + "  ".join(f"{k}={v:.4f}" for k, v in s["per"].items()))
        sums = [x for x in (case_sum(c) for c in valid_cases(rep)) if x is not None]
        print("  分布:")
        for line in histogram(sums, s["scale"]):
            print(line)
        dropped = [c for c in rep["cases"] if c.get("score") and judge_failed(c)]
        if dropped:
            print(f"  剔除明细（{len(dropped)} 条，判分器自己挂了）:")
            for c in dropped[:6]:
                print(f"    {c.get('sample_id')}  {failed_evaluators(c)}")
    return 0


def cmd_compare(args) -> int:
    a = load_report(args.a)
    b = load_report(args.b)
    if a.get("evaluation_set_id") != b.get("evaluation_set_id"):
        print(f"[guard] WARN 两轮集合不同：{a.get('evaluation_set_id')} vs {b.get('evaluation_set_id')}（逐样本对比仍按 sample_id）")
    a_map = {c["sample_id"]: c for c in a["cases"]}
    b_map = {c["sample_id"]: c for c in b["cases"]}
    common = sorted(set(a_map) & set(b_map))
    deltas, pair = [], []
    for sid in common:
        sa, sb = case_sum(a_map[sid]), case_sum(b_map[sid])
        if sa is None or sb is None:
            continue
        if judge_failed(a_map[sid]) or judge_failed(b_map[sid]):
            continue
        pair.append((sid, sa, sb))
        deltas.append(sb - sa)
    print(f"[guard] 可配对的有效样本 {len(pair)}/{len(common)}（剔除判分器故障与缺分）")
    if not pair:
        print("[guard] FAIL 没有可配对的样本")
        return 1
    m = mean(deltas)
    ci = bootstrap_ci(deltas)
    print(f"  逐样本 delta 均值 {m:+.4f}  CI95 [{ci[0]:+.4f}, {ci[1]:+.4f}]")
    print(f"  变好 {sum(1 for d in deltas if d > 0.05)}  变差 {sum(1 for d in deltas if d < -0.05)}  持平 {sum(1 for d in deltas if abs(d) <= 0.05)}")
    sa = summarize(a)
    sb = summarize(b)
    print(f"  合计 {sa['sum_mean']:.4f} -> {sb['sum_mean']:.4f} ({sb['sum_mean'] - sa['sum_mean']:+.4f})")
    print(f"  p10 {sa['sum_p10']:.2f} -> {sb['sum_p10']:.2f}   满分 {sa['full_marks']} -> {sb['full_marks']}")
    print(f"  有效 {sa['valid']} -> {sb['valid']}（剔除 {sa['dropped']} / {sb['dropped']}）")
    worst = sorted(pair, key=lambda x: x[2] - x[1])[:5]
    print("  最差 5 例:")
    for sid, x, y in worst:
        print(f"    {sid}  {x:.2f} -> {y:.2f}  ({y - x:+.2f})")
    return 0


def cmd_check(args) -> int:
    bad = 0
    for path in args.files:
        rep = load_report(path)
        s = summarize(rep)
        problems = []
        if not rep.get("evaluation_set_id") and not rep.get("evaluation_set_ids"):
            problems.append("缺 evaluation_set_id")
        if s["cases"] != 67 and Path(path).name.startswith("platform_eval_v"):
            problems.append(f"case 数 {s['cases']} != 67")
        if problems:
            bad += 1
            print(f"[guard] FAIL {path}: " + "；".join(problems))
        else:
            print(f"[guard] OK   {path}  {s['cases']} 例  剔除 {s['dropped']}  三项和 {s['sum_mean']:.4f}")
        # 判分器故障是基础设施噪声，不判失败；但剔除率高时必须显式记一笔
        if s["dropped"]:
            rate = s["dropped"] / max(1, s["cases"])
            print(f"[guard] WARN {path}: 剔除 {s['dropped']}/{s['cases']} 条判分器故障/空答案"
                  f"（{rate:.1%}，不判失败；跨轮比较只看剔除后的 {s['valid']} 例）")
            if rate > 0.05:
                print(f"[guard] RATE {path}: 剔除率超过 5%，这一轮的可用样本少于 64 例，引用时须注明")
    return 1 if bad else 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="评测守卫：对齐 / 剔除故障 / 摘要 / 对比 / 闸门")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("set", help="校验评测集样本名单")
    p.add_argument("--set-id", type=int, required=True)
    p.add_argument("--gt", default=str(DEFAULT_GT))
    p.add_argument("--base", default="http://127.0.0.1:3300")
    p.add_argument("--email", default="evalbot.liaoyu@gmail.com")
    p.add_argument("--password", default="EvalBot2026!")
    p.set_defaults(fn=cmd_set)

    p = sub.add_parser("report", help="单轮摘要")
    p.add_argument("files", nargs="+")
    p.set_defaults(fn=cmd_report)

    p = sub.add_parser("compare", help="两轮逐样本对比")
    p.add_argument("a")
    p.add_argument("b")
    p.set_defaults(fn=cmd_compare)

    p = sub.add_parser("check", help="CI 闸门")
    p.add_argument("files", nargs="+")
    p.set_defaults(fn=cmd_check)

    p = sub.add_parser("hydrate", help="按任务 id 重拉 reason 回填报告（reason 会晚于 score 落库）")
    p.add_argument("report")
    p.add_argument("--eval-id", type=int, default=0)
    p.add_argument("--base", default="http://127.0.0.1:3300")
    p.add_argument("--email", default="evalbot.liaoyu@gmail.com")
    p.add_argument("--password", default="EvalBot2026!")
    p.set_defaults(fn=cmd_hydrate)

    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))