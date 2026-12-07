#!/usr/bin/env python3
"""康复师复核页（单文件、只依赖标准库）。

为什么有它
----------
评估报告是「一次性的」：算完、出 PDF、发出去。治疗师看完到底认不认，没人记。
进化闭环（`docs/EVOLUTION.md`）需要**坏例来源**，而治疗师的「驳回 + 理由」
是唯一能规模化获得、又带专业判断的坏例。所以这里只做一件事：

    把最近的双份报告摊到一屏，左边原文、右边两个按钮（采纳 / 驳回 + 理由）。

写出来的每条反馈落到 `evolution/therapist_feedback.jsonl`，一行一条，字段：

    {"ts": "...", "report": "Es2-xxx_clinician_20261207_203211.md",
     "sample_id": "Es2-xxx", "kind": "clinician", "verdict": "adopt|reject",
     "reason_code": "number_wrong|missing_section|wrong_tone|too_long|other",
     "reason": "自由文本", "reviewer": "therapist-a"}

用法
----
    python repo/tools/therapist_review.py                 # 0.0.0.0:9720
    python repo/tools/therapist_review.py --port 9720 --open
    python repo/tools/therapist_review.py --list          # 只列出待复核的报告

数据边界
--------
页面只读 `media_share/reports/` 下的 `.md`，不读 PDF、不连数据库、不发网络请求；
反馈只追加不修改，文件留在本机。样本编号本身是去标识的（`Es2-...`），报告里没有姓名。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
DEFAULT_REPORTS = Path(os.environ.get("REPORT_DIR") or (REPO / "media_share" / "reports"))
FEEDBACK = Path(os.environ.get("LYF_FEEDBACK") or (REPO / "evolution" / "therapist_feedback.jsonl"))

NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,120}\.md$")
PROFILE = REPO / "context_profile.json"
PROFILE_SKILLS = ("S1_intake", "S2_assess_explain", "S4_followup")
MAX_TABOOS = 12


REPORT_RE = re.compile(r"^(?P<sample>[A-Za-z0-9_-]+)_(?P<kind>clinician|layperson)_(?P<stamp>\d{8}_\d{6})\.md$")

REASON_CODES = [
    ("number_wrong", "数字或读数写错"),
    ("missing_section", "该说的没说（缺节）"),
    ("wrong_tone", "语气或措辞不合适"),
    ("too_long", "太长 / 太啰嗦"),
    ("unit_or_term", "单位或术语用错"),
    ("other", "其它（写在下面）"),
]


def report_dir() -> Path:
    return Path(os.environ.get("REPORT_DIR") or DEFAULT_REPORTS)


def feedback_path() -> Path:
    return Path(os.environ.get("LYF_FEEDBACK") or FEEDBACK)


def parse_name(name: str) -> dict | None:
    if not NAME_RE.match(name):
        return None
    m = REPORT_RE.match(name)
    if not m:
        return {"name": name, "sample_id": "", "kind": "unknown", "stamp": ""}
    return {
        "name": name,
        "sample_id": m.group("sample"),
        "kind": m.group("kind"),
        "stamp": m.group("stamp"),
    }


def list_reports(limit: int = 60) -> list[dict]:
    d = report_dir()
    if not d.is_dir():
        return []
    items = []
    for f in d.glob("*.md"):
        meta = parse_name(f.name)
        if not meta:
            continue
        meta["bytes"] = f.stat().st_size
        meta["mtime"] = datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="seconds")
        meta["reviewed"] = _reviewed(f.name)
        items.append(meta)
    items.sort(key=lambda x: (x["mtime"], x["name"]), reverse=True)
    return items[:limit]


_reviewed_cache: dict[str, str] = {}


def _reviewed(name: str) -> str:
    """返回该报告已有的裁决（最新的那条），没有则空串。"""
    if not _reviewed_cache:
        p = feedback_path()
        if p.is_file():
            for line in p.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                _reviewed_cache[row.get("report", "")] = row.get("verdict", "")
    return _reviewed_cache.get(name, "")


def read_report(name: str) -> dict:
    meta = parse_name(name)
    if not meta:
        raise ValueError("报告名不合法")
    p = report_dir() / name
    p = p.resolve()
    if p.parent != report_dir().resolve() or not p.is_file():
        raise ValueError("报告不存在")
    text = p.read_text(encoding="utf-8")
    meta["text"] = text
    meta["bytes"] = p.stat().st_size
    meta["has_red_flag"] = ("红旗信号" in text) or ("⚠" in text)
    meta["chars"] = len(text)
    return meta


def append_feedback(row: dict) -> dict:
    verdict = row.get("verdict")
    if verdict not in ("adopt", "reject"):
        raise ValueError("verdict 只能是 adopt 或 reject")
    name = row.get("report") or ""
    meta = parse_name(name)
    if not meta or not (report_dir() / name).is_file():
        raise ValueError("报告不存在")
    reason_code = row.get("reason_code") or ""
    reason = (row.get("reason") or "").strip()
    if verdict == "reject" and not reason_code and not reason:
        raise ValueError("驳回时必须给出理由（选一个原因或写一句）")
    rec = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "report": name,
        "sample_id": meta["sample_id"],
        "kind": meta["kind"],
        "verdict": verdict,
        "reason_code": reason_code,
        "reason": reason[:500],
        "reviewer": (row.get("reviewer") or "therapist").strip()[:40],
    }
    p = feedback_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    _reviewed_cache[name] = verdict
    return rec


def due_summary() -> dict:
    """读随访排期（tools/followup_scheduler.py --write 的产物）。

    复评排期是「谁该再录一次」的清单，与报告复核是两件事，这里只做提示，
    不在本页发起评估——复评要真人再录，机器不能替。
    """
    p = Path(__file__).resolve().parents[1] / "release" / "followup_due.json"
    if not p.is_file():
        return {"available": False, "needs_attention": 0, "items": [],
                "hint": "还没有排期文件；跑一次 tools/followup_scheduler.py --write。"}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"available": False, "needs_attention": 0, "items": [],
                "hint": f"排期文件读不了：{type(exc).__name__}"}
    items = [
        {
            "subject_id": r.get("subject_id"),
            "status": r.get("status"),
            "last_recorded_on": r.get("last_recorded_on"),
            "due_on": r.get("due_on"),
            "days_left": r.get("days_left"),
            "n_records": r.get("n_records"),
        }
        for r in (data.get("items") or [])
        if r.get("status") in ("overdue", "due_today", "due_soon")
    ]
    return {
        "available": True,
        "generated_on": data.get("generated_on"),
        "interval_days": (data.get("cadence") or {}).get("assess_interval_days"),
        "needs_attention": data.get("needs_attention", len(items)),
        "items": items,
    }


def recent_feedback(limit: int = 30) -> list[dict]:
    p = feedback_path()
    if not p.is_file():
        return []
    rows = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows[-limit:][::-1]


def profile_view() -> dict:
    p = PROFILE
    if not p.exists():
        return {"available": False, "hint": "找不到 context_profile.json"}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"available": False, "hint": "读不了 context_profile.json：{}".format(exc)}
    inst = data.get("institution", {}) or {}
    tone = data.get("tone", {}) or {}
    comp = data.get("compliance", {}) or {}
    return {
        "available": True,
        "version": data.get("profile_version"),
        "updated_at": data.get("updated_at"),
        "institution_name": inst.get("name", ""),
        "institution_type": inst.get("type", ""),
        "population_primary": (data.get("population", {}) or {}).get("primary", ""),
        "assess_interval_days": (data.get("cadence", {}) or {}).get("assess_interval_days"),
        "taboos": list(tone.get("taboo_phrases") or []),
        "red_flags": list(comp.get("red_flags") or []),
    }


def _clean(value, limit: int = 80) -> str:
    return " ".join(str(value or "").split())[:limit]


def save_profile(payload: dict) -> dict:
    if not PROFILE.exists():
        raise ValueError("找不到 context_profile.json")
    data = json.loads(PROFILE.read_text(encoding="utf-8"))

    itype = _clean(payload.get("institution_type"), 40)
    pop = _clean(payload.get("population_primary"), 80)
    if not itype:
        raise ValueError("机构类型不能为空")
    if not pop:
        raise ValueError("主要人群不能为空")

    try:
        interval = int(payload.get("assess_interval_days"))
    except (TypeError, ValueError):
        raise ValueError("复评间隔要填整数（天）")
    if not 7 <= interval <= 60:
        raise ValueError("复评间隔要在 7–60 天之间：太短会把正常波动当成变化，太长会漏掉退步")

    raw = payload.get("taboos")
    if isinstance(raw, str):
        items = [x.strip() for x in re.split(r"[\n、，,;；]", raw)]
    else:
        items = [str(x).strip() for x in (raw or [])]
    taboos = [x for x in items if x][:MAX_TABOOS]

    data.setdefault("institution", {})["type"] = itype
    pop_holder = data.setdefault("population", {})
    current = pop_holder.get("primary")
    pop_holder["primary"] = [pop] if isinstance(current, list) else pop
    data.setdefault("cadence", {})["assess_interval_days"] = interval
    data.setdefault("tone", {})["taboo_phrases"] = taboos
    data["updated_at"] = datetime.now().strftime("%Y-%m-%d")

    PROFILE.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    sys.path.insert(0, str(HERE))
    import context_profile  # noqa: WPS433

    written = []
    for skill in PROFILE_SKILLS:
        dest = REPO / "skills" / skill / "references" / "local-context.md"
        if not dest.parent.exists():
            continue
        dest.write_text(context_profile.render(data, skill), encoding="utf-8", newline="\n")
        written.append("skills/{}/references/local-context.md".format(skill))

    return {"ok": True, "updated_at": data["updated_at"], "taboos": taboos,
            "assess_interval_days": interval, "rendered": written}


PAGE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>康复师复核 · 聊愈有方</title>
<style>
:root { --ink:#1e1e1e; --muted:#8a8681; --line:#e6e2dc; --bg:#fafaf8; --warm:#b08968; --ok:#1a6b4f; --bad:#a33; }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--ink); font:15px/1.7 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif; }
header { padding:18px 24px 12px; border-bottom:1px solid var(--line); display:flex; gap:16px; align-items:baseline; }
header h1 { margin:0; font-size:18px; font-weight:600; letter-spacing:.02em; }
header .sub { color:var(--muted); font-size:13px; }
main { display:grid; grid-template-columns:300px 1fr 300px; gap:0; height:calc(100vh - 58px); }
nav { border-right:1px solid var(--line); overflow:auto; padding:10px 0; }
nav .item { padding:10px 16px; cursor:pointer; border-left:3px solid transparent; }
nav .item:hover { background:#f2efe9; }
nav .item.active { border-left-color:var(--warm); background:#f6f2ec; }
nav .item .n { font-size:13px; font-family:ui-monospace,Consolas,monospace; }
nav .item .m { font-size:12px; color:var(--muted); }
nav .tag { font-size:11px; padding:1px 6px; border-radius:9px; border:1px solid var(--line); color:var(--muted); margin-left:6px; }
nav .tag.adopt { color:var(--ok); border-color:#bfd8cc; }
nav .tag.reject { color:var(--bad); border-color:#e6c3c3; }
#doc { overflow:auto; padding:22px 28px; }
#doc pre { white-space:pre-wrap; font:14px/1.75 ui-monospace,Consolas,"Microsoft YaHei",monospace; margin:0; }
aside { border-left:1px solid var(--line); padding:18px; overflow:auto; }
aside h2 { font-size:14px; margin:0 0 10px; color:var(--muted); font-weight:600; }
button { font:inherit; padding:9px 14px; border-radius:8px; border:1px solid var(--line); background:#fff; cursor:pointer; }
button.adopt { border-color:#bfd8cc; color:var(--ok); }
button.reject { border-color:#e6c3c3; color:var(--bad); }
button:disabled { opacity:.45; cursor:default; }
select, input, textarea { width:100%; font:inherit; padding:7px 9px; border:1px solid var(--line); border-radius:8px; background:#fff; color:var(--ink); }
textarea { min-height:64px; resize:vertical; }
.field { margin-bottom:12px; }
#hint { font-size:12px; color:var(--muted); min-height:18px; margin-top:8px; }
.log { margin-top:18px; border-top:1px solid var(--line); padding-top:12px; font-size:13px; }
.log div { margin-bottom:6px; color:var(--muted); }
.empty { color:var(--muted); padding:24px; }
</style></head>
<body>
<header><h1>康复师复核</h1><span class="sub">左边原文 · 右边裁决 · 每条反馈都会进进化日志的坏例队列</span><span class="sub" id="dueLine" style="margin-left:auto"></span></header>
<main>
  <nav id="list"></nav>
  <section id="doc"><div class="empty">从左侧选一份报告</div></section>
  <aside>
    <h2>该复评的人</h2>
    <div id="due" class="field" style="font-size:13px"></div>
    <details id="profileBox" class="field" style="font-size:13px">
      <summary style="cursor:pointer;color:var(--muted)">本机构的环境画像</summary>
      <div style="margin-top:8px">
        <label style="font-size:12px;color:var(--muted)">机构类型</label>
        <input id="pInst" placeholder="社区康复中心 / 三甲医院康复科" />
        <label style="font-size:12px;color:var(--muted)">主要人群</label>
        <input id="pPop" placeholder="中老年腰痛患者" />
        <label style="font-size:12px;color:var(--muted)">复评间隔（天，7–60）</label>
        <input id="pInterval" type="number" min="7" max="60" step="1" />
        <label style="font-size:12px;color:var(--muted)">禁忌表述（每行一个，最多 12 个）</label>
        <textarea id="pTaboo" style="min-height:64px" placeholder="治愈&#10;根治&#10;包好"></textarea>
        <button id="btnProfile" style="margin-top:6px">保存并重渲染</button>
        <div id="profileHint" style="font-size:12px;color:var(--muted);margin-top:6px"></div>
      </div>
    </details>
    <h2>这一份</h2>
    <div id="meta" class="field" style="font-size:12px;color:var(--muted)"></div>
    <div class="field"><button class="adopt" id="btnAdopt" disabled>采纳这份报告</button></div>
    <div class="field">
      <select id="reasonCode" disabled>
        <option value="">驳回原因（可选）</option>
      </select>
    </div>
    <div class="field"><textarea id="reason" placeholder="驳回时写一句：哪句不对、应该怎么写" disabled></textarea></div>
    <div class="field"><input id="reviewer" placeholder="复核人（默认 therapist）"></div>
    <div class="field"><button class="reject" id="btnReject" disabled>驳回</button></div>
    <div id="hint"></div>
    <div class="log"><h2>最近裁决</h2><div id="log"></div></div>
  </aside>
</main>
<script>
let current = null;
const el = (id) => document.getElementById(id);

async function api(path, opts) {
  const r = await fetch(path, opts);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}

function tag(v) {
  if (v === "adopt") return '<span class="tag adopt">已采纳</span>';
  if (v === "reject") return '<span class="tag reject">已驳回</span>';
  return '<span class="tag">待复核</span>';
}

async function loadList() {
  const rows = await api("/api/reports");
  el("list").innerHTML = rows.length ? rows.map(r => `
    <div class="item" data-name="${r.name}">
      <div class="n">${r.sample_id || r.name}</div>
      <div class="m">${r.kind === "clinician" ? "康复师版" : r.kind === "layperson" ? "居家版" : "报告"} · ${r.mtime.replace("T", " ")} · ${r.bytes} B ${tag(r.reviewed)}</div>
    </div>`).join("") : '<div class="empty">还没有报告。先用 dual_report 生成一份。</div>';
  el("list").querySelectorAll(".item").forEach(n => n.onclick = () => open(n.dataset.name));
}

async function open(name) {
  current = name;
  el("list").querySelectorAll(".item").forEach(n => n.classList.toggle("active", n.dataset.name === name));
  const d = await api("/api/report?name=" + encodeURIComponent(name));
  el("doc").innerHTML = `<pre>${escapeHtml(d.text)}</pre>`;
  el("meta").textContent = `${d.name} · ${d.chars} 字${d.has_red_flag ? " · 含红旗段" : ""}`;
  for (const id of ["btnAdopt", "btnReject", "reasonCode", "reason"]) el(id).disabled = false;
  el("hint").textContent = "";
}

function escapeHtml(s) {
  return s.replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
}

async function submit(verdict) {
  if (!current) return;
  const body = {
    report: current, verdict,
    reason_code: el("reasonCode").value,
    reason: el("reason").value,
    reviewer: el("reviewer").value || "therapist",
  };
  try {
    const r = await api("/api/feedback", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
    el("hint").textContent = verdict === "adopt" ? "已记录：采纳" : "已记录：驳回（进了坏例队列）";
    el("reason").value = ""; el("reasonCode").value = "";
    await loadList(); await loadLog();
  } catch (e) {
    el("hint").textContent = "没记上：" + e.message;
  }
}

async function loadLog() {
  const rows = await api("/api/feedback?limit=20");
  el("log").innerHTML = rows.length ? rows.map(r => `
    <div>${r.ts.replace("T", " ")} · ${r.verdict === "adopt" ? "采纳" : "驳回"} · ${r.sample_id || r.report}
    ${r.reason ? "<br>" + escapeHtml(r.reason) : ""}</div>`).join("") : "<div>还没有裁决</div>";
}

async function loadProfile() {
  const d = await api("/api/profile");
  if (!d.available) { el("profileHint").textContent = d.hint || "没有画像"; return; }
  el("pInst").value = d.institution_type || "";
  el("pPop").value = d.population_primary || "";
  el("pInterval").value = d.assess_interval_days || 14;
  el("pTaboo").value = (d.taboos || []).join("\n");
  el("profileHint").textContent = `当前：${d.institution_name || ""} · 更新于 ${d.updated_at || "?"}`;
}

async function saveProfile() {
  el("profileHint").textContent = "保存中…";
  try {
    const r = await api("/api/profile", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        institution_type: el("pInst").value,
        population_primary: el("pPop").value,
        assess_interval_days: el("pInterval").value,
        taboos: el("pTaboo").value,
      }),
    });
    el("profileHint").textContent =
      `已保存：间隔 ${r.assess_interval_days} 天，禁忌 ${(r.taboos || []).length} 个；已重渲染 ${(r.rendered || []).length} 份技能参考文档`;
    await loadDue();
  } catch (e) {
    el("profileHint").textContent = "没保存：" + e.message;
  }
}

async function loadDue() {
  const d = await api("/api/due");
  if (!d.available) {
    el("dueLine").textContent = "";
    el("due").innerHTML = `<div style="color:var(--muted)">${escapeHtml(d.hint || "暂无排期")}</div>`;
    return;
  }
  el("dueLine").textContent = d.needs_attention
    ? `随访：${d.needs_attention} 人待复评（间隔 ${d.interval_days} 天）`
    : `随访：暂无到期（间隔 ${d.interval_days} 天）`;
  if (!d.items.length) {
    el("due").innerHTML = `<div style="color:var(--muted)">今天没有到期的人。</div>`;
    return;
  }
  const label = { overdue: "已过期", due_today: "今天", due_soon: "三天内" };
  el("due").innerHTML = d.items.map(r => `
    <div style="margin-bottom:8px;padding:8px 10px;border:1px solid var(--line);border-radius:8px;background:#fff">
      <div style="font-family:ui-monospace,Consolas,monospace">${escapeHtml(r.subject_id || "")}</div>
      <div style="color:var(--muted)">${label[r.status] || r.status} · 到期 ${escapeHtml(r.due_on || "—")}
        · 最后记录 ${escapeHtml(r.last_recorded_on || "—")} · ${r.n_records} 条</div>
    </div>`).join("") +
    `<div style="color:var(--muted);font-size:12px">复评要真人再录一次；本页不发起评估，也不判断该不该继续练。</div>`;
}

(async () => {
  const codes = await api("/api/reasons");
  el("reasonCode").innerHTML = '<option value="">驳回原因（可选）</option>' +
    codes.map(c => `<option value="${c[0]}">${c[1]}</option>`).join("");
  el("btnProfile").onclick = saveProfile;
  el("btnAdopt").onclick = () => submit("adopt");
  el("btnReject").onclick = () => submit("reject");
  await loadProfile(); await loadList(); await loadLog(); await loadDue();
})();
</script>
</body></html>
"""


class Handler(BaseHTTPRequestHandler):
    server_version = "TherapistReview/1.0"

    def log_message(self, fmt: str, *args):  # noqa: A003
        sys.stderr.write("[review] " + (fmt % args) + "\n")

    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, code: int, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def do_GET(self):  # noqa: N802
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if u.path in ("/", "/index.html"):
                self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
            elif u.path == "/api/reports":
                self._json(200, list_reports())
            elif u.path == "/api/report":
                name = (q.get("name") or [""])[0]
                self._json(200, read_report(name))
            elif u.path == "/api/reasons":
                self._json(200, REASON_CODES)
            elif u.path == "/api/profile":
                self._json(200, profile_view())
            elif u.path == "/api/due":
                self._json(200, due_summary())
            elif u.path == "/api/feedback":
                limit = int((q.get("limit") or ["30"])[0])
                self._json(200, recent_feedback(max(1, min(limit, 200))))
            elif u.path == "/healthz":
                self._json(200, {"ok": True, "reports": len(list_reports(999)),
                                 "feedback": len(recent_feedback(1000))})
            else:
                self._json(404, {"error": "not found"})
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            self._json(500, {"error": f"{type(exc).__name__}: {exc}"})

    def do_POST(self):  # noqa: N802
        u = urlparse(self.path)
        if u.path == "/api/profile":
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                if not isinstance(body, dict):
                    raise ValueError("请求体要是 JSON 对象")
                self._json(200, save_profile(body))
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
            except OSError as exc:
                self._json(500, {"error": "写盘失败：{}".format(exc)})
            return
        if u.path != "/api/feedback":
            self._json(404, {"error": "not found"})
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            row = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
            rec = append_feedback(row)
            self._json(200, {"ok": True, "record": rec})
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            self._json(500, {"error": f"{type(exc).__name__}: {exc}"})


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="康复师复核页")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=9720)
    ap.add_argument("--list", action="store_true", help="只列出报告，不起服务")
    ap.add_argument("--open", action="store_true", help="启动后打开浏览器")
    args = ap.parse_args(argv)

    if args.list:
        rows = list_reports()
        if not rows:
            print(f"没有报告：{report_dir()}")
        for r in rows:
            print(f"{r['mtime']}  {r['sample_id'] or r['name']:<28} {r['kind']:<9} "
                  f"{r['bytes']:>7} B  {r['reviewed'] or '待复核'}")
        print(f"\n反馈文件：{feedback_path()}")
        return 0

    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"[review] {url}  报告目录 {report_dir()}  反馈 {feedback_path()}")
    if args.open:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[review] 退出")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))