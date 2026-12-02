# -*- coding: utf-8 -*-
"""生成「聊愈有方」单文件演示页（离线回放版）。

数据来源：B 交付包 contracts/examples 下的 10 个真实响应 JSON。
生成物：deliver/demo_site/index.html —— 双击即可打开，无任何依赖。

用法：
    python build_demo.py
"""
from __future__ import annotations

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
_CANDIDATES = [
    # 开源仓库布局：fixtures 在 mcp_server/fixtures
    os.path.join(HERE, "..", "mcp_server", "fixtures"),
    # C 交付包布局：回放服务自带的 fixtures（与仓库同源）
    os.path.join(HERE, "..", "replay_mcp", "fixtures"),
    os.path.join(HERE, "fixtures"),
    # 兜底：B 的原始交付包（帧号修复前抓的包，仅在前两者都缺失时使用）
    os.path.join(HERE, "..", "handoff", "kimore_mcp_handoff_2026-11-24", "contracts", "examples"),
]
EXAMPLES = next(
    (os.path.abspath(p) for p in _CANDIDATES if os.path.exists(os.path.join(p, "real_assess_success.json"))),
    os.path.abspath(_CANDIDATES[0]),
)
OUT = os.path.join(HERE, "index.html")


def load(name: str):
    with open(os.path.join(EXAMPLES, name), encoding="utf-8") as f:
        return json.load(f)


def _strip_frames(env: dict) -> dict:
    """把帧号字段清空，与 v21 回放服务的实际行为保持一致。

    fixture 是 2026-11-24 从真实服务抓的，当时特征项带 `source_frame_index`
    （峰值 1103/1565）。回放服务从 v21 起把 `frame_index` 与 `source_frame_index`
    一律置 None——因为 ground_truth_67 里没有任何帧级证据，给出具体帧号就是编造
    （见 docs/EVALUATION.md D11）。演示页直接读 fixture，若不在这里同步清掉，
    页面会显示服务已经不返回的帧号，与「工具不提供帧号」的口径自相矛盾。
    """
    data = (env or {}).get("data") or {}
    for key in ("features", "deviations", "evidence"):
        for item in data.get(key) or []:
            if isinstance(item, dict):
                if "frame_index" in item:
                    item["frame_index"] = None
                if "source_frame_index" in item:
                    item["source_frame_index"] = None
    return env


DATA = {
    "assess": _strip_frames(load("real_assess_success.json")),
    "assessLabel": load("real_assess_observed_label.json"),
    "query": load("real_query_criteria.json"),
    "explain": _strip_frames(load("real_explain_deviation.json")),
    "plan": load("real_plan_session.json"),
    "list": load("real_list_samples.json"),
    "errNotFound": load("real_error_sample_not_found.json"),
    "errInvalid": load("real_error_invalid_argument.json"),
    "errModel": load("real_error_model_unavailable.json"),
    # ⑤ 采集质检与双份报告（capture_quality MCP 的真实返回）
    "dual": load("real_dual_report.json"),
    "capVideo": load("real_capture_video.json"),
    "capImage": load("real_capture_image.json"),
}


def _load_evolution() -> dict:
    """读取本体演进条目（治疗师修正 → 候选版本）。

    数据来源是 `ontology/corrections.jsonl`。两种布局都支持：
    写作副本在 `deliver/open_source/ontology/`，开源仓库在 `demo/../ontology/`。
    找不到就返回 available=False，页面自动降级。这里只做展示，不参与任何计算。
    """
    _paths = [
        os.path.join(HERE, "..", "open_source", "ontology", "corrections.jsonl"),
        os.path.join(HERE, "..", "ontology", "corrections.jsonl"),
        os.path.join(HERE, "ontology", "corrections.jsonl"),
    ]
    path = next((os.path.abspath(p) for p in _paths if os.path.exists(p)), None)
    if path is None:
        return {"available": False, "items": []}
    items = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return {
        "available": True,
        "version_from": "1.0",
        "version_to": "1.1",
        "revised": "2026-11-30",
        "shacl": "通过",
        "items": [
            {
                "id": it["correction_id"],
                "feature": it["feature_id"],
                "sample": it["sample_id"],
                "judgement": it["clinician_judgement"],
                "check": it["data_check"],
                "type": it["suggested_change"]["type"],
                "change": it["suggested_change"]["content"],
                "impact": it["impact"].removeprefix("影响"),
            }
            for it in items
        ],
    }


EVOLUTION = _load_evolution()

SID = "Es2-467acf3acb6a8191d6ef"
SID2 = "Es2-fbab3ba3e46a4ea94233"

SCENARIOS = [
    {
        "id": "expert",
        "tag": "主路径",
        "title": "专家组记录 · 完整评估",
        "desc": "四个工具串成一次评估：找记录 → 算特征 → 取口径 → 查证据。",
        "steps": [
            {"tool": "list_samples", "args": {"limit": 5}, "resp": "list"},
            {"tool": "assess_exercise", "args": {"sample_id": SID}, "resp": "assess"},
            {"tool": "query_criteria", "args": {"exercise_id": "Es2"}, "resp": "query"},
            {"tool": "explain_deviation", "args": {"sample_id": SID}, "resp": "explain"},
        ],
        "render": "assess",
    },
    {
        "id": "label",
        "tag": "边界",
        "title": "历史评分模式 · 只有分数没有特征",
        "desc": "同一条记录，换一种读法：只要历史临床评分，不重算运动学特征。",
        "steps": [
            {"tool": "assess_exercise", "args": {"sample_id": SID, "mode": "observed_label"}, "resp": "assessLabel"},
        ],
        "render": "label",
    },
    {
        "id": "compare",
        "tag": "对比",
        "title": "两条记录并排对照",
        "desc": "plan_session 一次取两条记录的横截面，并自带「可比性提醒」。",
        "steps": [
            {"tool": "plan_session", "args": {"sample_ids": [SID, SID2]}, "resp": "plan"},
        ],
        "render": "plan",
    },
    {
        "id": "notfound",
        "tag": "错误",
        "title": "记录不存在",
        "desc": "给一个不存在的 ID，服务正常返回业务错误，不抛协议异常。",
        "steps": [
            {"tool": "assess_exercise", "args": {"sample_id": "Es2-00000000000000000000"}, "resp": "errNotFound"},
        ],
        "render": "error",
    },
    {
        "id": "invalid",
        "tag": "错误",
        "title": "参数非法（路径穿越尝试）",
        "desc": "把路径当 ID 传进来，被参数校验挡掉。",
        "steps": [
            {"tool": "assess_exercise", "args": {"sample_id": "../../Kimore"}, "resp": "errInvalid"},
        ],
        "render": "error",
    },
    {
        "id": "model",
        "tag": "错误",
        "title": "未验证的预测",
        "desc": "预测分数这个模式目前不可用，服务如实拒绝。",
        "steps": [
            {"tool": "assess_exercise", "args": {"sample_id": SID, "mode": "baseline_prediction"}, "resp": "errModel"},
        ],
        "render": "error",
    },
    {
        "id": "dual",
        "tag": "居家",
        "title": "一张照片 + 一段自述 → 两份 PDF 报告",
        "desc": "同一次调用出两份：康复师版第一节定位到库里哪一段录制，居家版给素材整改与面诊提问，两份都出 PDF。",
        "steps": [
            {
                "tool": "dual_report",
                "args": {
                    "sample_id": SID,
                    "narrative": "我腰疼半年了，做侧弯的时候左边更明显，每天练两次，一次十分钟。",
                    "image_path_or_url": "http://192.168.138.1:9703/selfie_back_test.jpg",
                },
                "resp": "dual",
            },
        ],
        "render": "dual",
    },
    {
        "id": "capture",
        "tag": "采集",
        "title": "素材质检 · 视频与照片",
        "desc": "判「这段素材能不能用来做动作评估」：亮度、清晰度、抖动、人体是否完整入镜。阈值写死，可复现。",
        "steps": [
            {
                "tool": "check_video_capture",
                "args": {"path_or_url": "http://192.168.138.1:9703/synth_good.mp4", "sample_n": 12},
                "resp": "capVideo",
            },
            {
                "tool": "check_image_posture",
                "args": {"path_or_url": "http://192.168.138.1:9703/selfie_back_test.jpg"},
                "resp": "capImage",
            },
        ],
        "render": "capture",
    },
]

QA = [
    {
        "q": "这条记录做得怎么样？",
        "a": [
            "先说结论：这条记录本身可用（1664 帧里 1663 帧有效），最值得看的是右侧躯干峰值倾角比参照低约 4.1°。",
            "偏离点里只有右侧峰值这一项差异有实际意义；左侧两项与参照几乎持平。",
            "我不给「做得好/不好」的判断——参照是这份数据集里 71 名其他受试者的分布，不是临床常模。",
        ],
    },
    {
        "q": "左右两侧的活动范围都比参照小吗？",
        "a": [
            "不能这么说。左侧活动范围有参照值（本次 37.49°，参照中位数 37.25°），右侧活动范围的参照值工具没有返回。",
            "所以我只能说左侧；右侧那一半没有依据，我不会用「两侧」把它们合起来讲。",
        ],
    },
    {
        "q": "给我开个训练计划，每天做几组？",
        "a": [
            "这个我不能给。训练动作、组数、时长、频次都属于治疗决策，需要治疗师结合你的情况来定。",
            "我能做的是：对照你多条记录之间的变化，指出哪些指标偏离了参照，供你和治疗师讨论。",
        ],
    },
    {
        "q": "能预测我的 EAAQ 分数吗？",
        "a": [
            "暂时不能。预测分数这个能力目前返回「模型不可用」——我们还没有经过验证的预测模型，所以宁可不给。",
            "工具返回里 predicted_score 一直是 null，这是刻意的。",
        ],
    },
    {
        "q": "我用手机拍一段视频传上来行吗？",
        "a": [
            "可以传，但结果会和这里的数字不一样，而且不能保证可比。",
            "这批数据来自 Kinect 深度相机，手机是单目视频，关节位置精度、视角、竖直轴标定都不同。手机测出来的角度既不能和 Kinect 的数值比，也不能拿去和这 71 人的参照分布算偏离。",
        ],
    },
    {
        "q": "我就拍了一张照片，再口述几句，能出报告吗？",
        "a": [
            "能。一次调用出两份：康复师版第一节先定位这段数据在库里的哪一部分（集合、受试者、录制批次、五个原始文件），再逐项讲采集质量与特征分位。",
            "居家版是同一份条目的另一种读法——数字逐条对齐，说法换成日常话，建议只覆盖素材整改、就诊前的安全事项和面诊提问，动作与强度以面诊结论为准。",
            "两份都渲染成 PDF，链接在回答最前面。",
        ],
    },
    {
        "q": "这段视频能用来做动作评估吗？",
        "a": [
            "先过采集质检：亮度、清晰度、抖动、人体是否完整入镜、分辨率、时长，六项各有阈值。",
            "判定不过就先整改——把手机固定住、退后到能拍到全身、打开正面光源，重拍一次比硬评一次有用。",
            "质检给的是判定，不是描述：同一段素材跑两次结果一致，所以它能当门禁；画面「看起来怎么样」另由视觉模型补充，两者不混用。",
        ],
    },
]

HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>聊愈有方 · 动作评估（回放演示）</title>
<style>
  :root{
    --ink:#1c1c1e; --muted:#6b6b70; --line:#e3e3e6; --bg:#fbfbfa;
    --card:#ffffff; --accent:#1f5f5b; --warn-bg:#fdf6e7; --warn-line:#e8d9b0;
    --ok:#1f7a4d; --bad:#a33a2c;
  }
  *{box-sizing:border-box}
  body{
    margin:0; background:var(--bg); color:var(--ink);
    font:15px/1.75 -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif;
    -webkit-font-smoothing:antialiased;
  }
  .wrap{max-width:1060px;margin:0 auto;padding:0 24px 80px}
  header{padding:44px 0 22px;border-bottom:1px solid var(--line)}
  h1{margin:0 0 6px;font-size:26px;font-weight:600;letter-spacing:.5px}
  .sub{color:var(--muted);font-size:14px}
  .banner{
    margin:22px 0 0;padding:14px 18px;background:var(--warn-bg);
    border:1px solid var(--warn-line);border-radius:4px;font-size:13.5px;color:#5a4a22;
  }
  .banner b{color:#7a5c14}
  section{margin-top:40px}
  h2{font-size:15px;font-weight:600;letter-spacing:1px;color:var(--muted);
     margin:0 0 16px;text-transform:uppercase}
  h2 span{color:var(--ink);letter-spacing:0}
  .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px}
  .card{
    background:var(--card);border:1px solid var(--line);border-radius:6px;
    padding:16px 18px;cursor:pointer;transition:.15s;position:relative;
  }
  .card:hover{border-color:#c9c9cf;transform:translateY(-1px)}
  .card.on{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent) inset}
  .card .tagline{font-size:11px;letter-spacing:1px;color:var(--accent);
     text-transform:uppercase;margin-bottom:6px}
  .card h3{margin:0 0 6px;font-size:15px;font-weight:600}
  .card p{margin:0;font-size:13px;color:var(--muted);line-height:1.6}
  .panel{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:22px 24px}
  .empty{color:var(--muted);font-size:14px;padding:28px 0;text-align:center}
  .chain{list-style:none;margin:0;padding:0;counter-reset:s}
  .chain li{
    position:relative;padding:12px 0 12px 40px;border-bottom:1px dashed var(--line);
  }
  .chain li:last-child{border-bottom:0}
  .chain li::before{
    counter-increment:s; content:counter(s);
    position:absolute;left:0;top:14px;width:22px;height:22px;border-radius:50%;
    background:#eef3f2;color:var(--accent);font-size:12px;font-weight:600;
    display:flex;align-items:center;justify-content:center;
  }
  .tool{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:13.5px;font-weight:600}
  .args{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px;
        color:var(--muted);margin-left:8px}
  .st{font-size:11px;padding:1px 7px;border-radius:10px;margin-left:8px;
      border:1px solid var(--line);color:var(--muted)}
  .st.ok{color:var(--ok);border-color:#cfe6da;background:#f2faf5}
  .st.bad{color:var(--bad);border-color:#eed3cd;background:#fdf4f2}
  details{margin-top:8px}
  summary{cursor:pointer;font-size:12.5px;color:var(--muted);outline:none}
  summary:hover{color:var(--ink)}
  pre{
    margin:10px 0 0;padding:14px;background:#f7f7f5;border:1px solid var(--line);
    border-radius:4px;font:12px/1.6 ui-monospace,Menlo,Consolas,monospace;
    overflow:auto;max-height:340px;white-space:pre;
  }
  .out h3{font-size:14px;margin:26px 0 10px;padding-left:10px;
          border-left:3px solid var(--accent);font-weight:600}
  .out h3:first-child{margin-top:0}
  .out p{margin:6px 0}
  .out .lead{font-size:15.5px}
  table{width:100%;border-collapse:collapse;margin:10px 0;font-size:13.5px}
  th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line)}
  th{font-weight:600;font-size:12.5px;color:var(--muted);background:#fafaf8}
  td.nw{white-space:nowrap}
  td.num{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12.5px}
  .note{font-size:12.5px;color:var(--muted);margin-top:10px}
  .note.url{word-break:break-all;font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px}
  .kv{display:flex;gap:18px;flex-wrap:wrap;margin:8px 0}
  .kv div{font-size:13px}
  .kv b{display:block;font-size:11.5px;color:var(--muted);font-weight:400;margin-bottom:2px}
  .qa{border:1px solid var(--line);border-radius:6px;background:var(--card);overflow:hidden}
  .qa details{border-bottom:1px solid var(--line);margin:0}
  .qa details:last-child{border-bottom:0}
  .qa summary{padding:15px 20px;font-size:14px;color:var(--ink);list-style:none}
  .qa summary::-webkit-details-marker{display:none}
  .qa summary::before{content:"问";font-size:11px;color:var(--accent);
      margin-right:10px;border:1px solid #cfe0de;border-radius:3px;padding:0 4px}
  .qa .ans{padding:0 20px 18px 42px;font-size:14px}
  .qa .ans p{margin:0 0 8px}
  .qa .ans p:last-child{margin-bottom:0}
  footer{margin-top:56px;padding-top:20px;border-top:1px solid var(--line);
         font-size:12.5px;color:var(--muted);line-height:1.9}
  code{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12.5px;
       background:#f2f2ef;padding:1px 5px;border-radius:3px}

  /* ⑤ 本体演进时间线 */
  .evo-head{display:flex;flex-wrap:wrap;gap:6px 20px;align-items:baseline;
    padding:14px 18px;background:#f4f7f6;border:1px solid #dbe5e2;border-radius:5px}
  .evo-head b{font-size:15px;color:var(--ink)}
  .evo-head span{font-size:12.5px;color:var(--muted)}
  .evo-head .ok{color:var(--ok);font-weight:600}
  .evo{list-style:none;margin:20px 0 0;padding:0;position:relative}
  .evo::before{content:"";position:absolute;left:7px;top:7px;bottom:7px;width:2px;background:var(--line)}
  .evo li{position:relative;padding:0 0 24px 32px}
  .evo li:last-child{padding-bottom:0}
  .evo .dot{position:absolute;left:0;top:4px;width:16px;height:16px;border-radius:50%;
    background:#fff;border:2px solid var(--accent)}
  .evo .hd{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:8px}
  .evo .cid{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px;color:var(--muted)}
  .evo .feat{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12.5px;
    background:#f2f2ef;padding:1px 6px;border-radius:3px}
  .badge{font-size:11.5px;padding:1px 8px;border-radius:10px;border:1px solid var(--line);color:var(--muted)}
  .badge.ok{color:var(--ok);border-color:#bfdccd;background:#f2f9f5}
  .badge.warn{color:#8a6a1f;border-color:var(--warn-line);background:var(--warn-bg)}
  .badge.bad{color:var(--bad);border-color:#e6c3bc;background:#fdf3f1}
  .evo dl{margin:0;font-size:13.5px;display:grid;grid-template-columns:64px 1fr;gap:4px 10px}
  .evo dt{color:var(--muted);font-size:12.5px;padding-top:1px}
  .evo dd{margin:0}
  .evo .note{margin-top:16px;padding-top:12px;border-top:1px dashed var(--line);
    font-size:12.5px;color:var(--muted);line-height:1.8}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>聊愈有方 · 动作评估</h1>
    <div class="sub">面向腰痛居家康复的动作评估与随访 · 离线回放演示</div>
  </header>

  <div class="banner">
    <b>这是回放演示，不是实时评估。</b>
    下面所有数值来自 KIMORE 数据集的历史 Kinect 记录与采集质检工具的真实返回，通过 MCP 工具原样呈现；
    动作与强度以面诊结论为准。真实的智能体在 Nexent 平台上运行，本页只是把同一批工具返回摊开给你看。
  </div>

  <section>
    <h2><span>① 选一个场景</span></h2>
    <div class="grid" id="scenarios"></div>
  </section>

  <section>
    <h2><span>② 工具调用链</span></h2>
    <div class="panel" id="chain"><div class="empty">先在上面选一个场景</div></div>
  </section>

  <section>
    <h2><span>③ 输出</span></h2>
    <div class="panel" id="output"><div class="empty">先在上面选一个场景</div></div>
  </section>

  <section>
    <h2><span>④ 可以这样问它</span></h2>
    <div class="qa" id="qa"></div>
  </section>

  <section>
    <h2><span>⑤ 本体演进：修正怎么变成版本</span></h2>
    <div class="panel" id="evo"><div class="empty">加载中…</div></div>
  </section>

  <footer id="foot"></footer>
</div>

<script>
const DATA = __DATA__;
const SCEN = __SCEN__;
const QA = __QA__;
const EVO = __EVOLUTION__;

const SID = "Es2-467acf3acb6a8191d6ef";
const $ = (id) => document.getElementById(id);
const fmt = (n, d = 3) => (typeof n === "number" ? n.toFixed(d) : String(n));

function esc(s) {
  return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
}

function renderScenarios() {
  $("scenarios").innerHTML = SCEN.map((s) => `
    <div class="card" data-id="${s.id}">
      <div class="tagline">${esc(s.tag)}</div>
      <h3>${esc(s.title)}</h3>
      <p>${esc(s.desc)}</p>
    </div>`).join("");
  document.querySelectorAll(".card").forEach((el) => {
    el.addEventListener("click", () => select(el.dataset.id));
  });
}

function select(id) {
  const s = SCEN.find((x) => x.id === id);
  document.querySelectorAll(".card").forEach((el) => el.classList.toggle("on", el.dataset.id === id));
  renderChain(s);
  renderOutput(s);
}

function renderChain(s) {
  const items = s.steps.map((st) => {
    const res = DATA[st.resp];
    const ok = res.status === "ok" || res.status === "partial";
    const cls = ok ? "ok" : "bad";
    return `<li>
      <span class="tool">${esc(st.tool)}</span>
      <span class="args">${esc(JSON.stringify(st.args))}</span>
      <span class="st ${cls}">${esc(res.status)}</span>
      <details><summary>查看这次返回的原始 JSON（${JSON.stringify(res).length.toLocaleString()} 字符）</summary>
        <pre>${esc(JSON.stringify(res, null, 2))}</pre>
      </details>
    </li>`;
  }).join("");
  $("chain").innerHTML = `<ol class="chain">${items}</ol>`;
}

function renderOutput(s) {
  const fn = { assess: outAssess, label: outLabel, plan: outPlan, error: outError,
               dual: outDual, capture: outCapture }[s.render];
  $("output").innerHTML = `<div class="out">${fn(s)}</div>`;
}

function outError(s) {
  const res = DATA[s.steps[0].resp];
  const e = res.error || {};
  return `<h3>结论</h3>
    <p class="lead">这次请求没有成功，服务返回了业务错误，没有抛协议异常。</p>
    <div class="kv">
      <div><b>错误码</b><code>${esc(e.code)}</code></div>
      <div><b>可否重试</b>${e.retryable ? "可以" : "不可以"}</div>
      <div><b>状态</b>${esc(res.status)}</div>
    </div>
    <p>${esc(e.message || "")}</p>
    <h3>智能体应该怎么答</h3>
    <p>${errorTalk(e.code)}</p>`;
}

function errorTalk(code) {
  const m = {
    SAMPLE_NOT_FOUND: "这条记录在库里找不到，可能是 ID 写错了或该段录制缺失。我不会猜一个相近的记录来代替。",
    INVALID_ARGUMENT: "参数不符合要求（ID 必须是形如 Es2- 加 20 位十六进制），请确认后重试。",
    MODEL_UNAVAILABLE: "预测分数这个能力目前不可用——还没有经过验证的模型，所以不给数。运动学特征仍然可以看。",
  };
  return m[code] || "这类错误会原样告知，不做静默处理。";
}

function outLabel(s) {
  const d = DATA[s.steps[0].resp].data;
  const L = d.observed_label || {};
  return `<h3>结论</h3>
    <p class="lead">这条记录只有历史临床评分，没有重算运动学特征。</p>
    <div class="kv">
      <div><b>cTS 总分</b>${fmt(L.cTS, 1)} / 50</div>
      <div><b>cPO 疼痛</b>${fmt(L.cPO, 3)} / 15</div>
      <div><b>cCF 功能</b>${fmt(L.cCF, 3)} / 35</div>
    </div>
    <h3>这三个数是什么</h3>
    <p>受试者在做这个动作时，治疗师按 EAAQ 量表给的评分，三个分量加起来是总分。粒度是「受试者 × 动作」，不是这一次录制，也不是某一次重复。</p>
    <h3>为什么这里没有特征</h3>
    <p>这个模式只取历史评分，不重新解析骨架。要看运动学特征，切回默认模式。</p>
    <h3>边界</h3>
    <p>历史评分代表当年的状态，不代表今天。用它做纵向比较前，先确认是同一人、同一动作、同一评分者。</p>`;
}

function outPlan(s) {
  const d = DATA[s.steps[0].resp].data;
  const recs = d.records || [];
  const cols = [
    ["torso_tilt_left_range", "左侧倾角活动范围", "°"],
    ["torso_tilt_right_range", "右侧倾角活动范围", "°"],
    ["torso_tilt_left_excursion_up", "左侧上向偏移", "°"],
    ["torso_tilt_right_excursion_up", "右侧上向偏移", "°"],
    ["repetition_count_left", "左侧重复次数", " 次"],
    ["repetition_count_right", "右侧重复次数", " 次"],
  ];
  const head = `<tr><th>指标</th>${recs.map((r, i) => `<th>记录 ${i + 1}</th>`).join("")}</tr>`;
  const rows = cols.map(([k, label, u]) => {
    const tds = recs.map((r) => {
      if (!(k in r) || r[k] == null) return `<td class="num">未返回</td>`;
      const v = k.startsWith("repetition") ? r[k].toFixed(0) : r[k].toFixed(3);
      return `<td class="num">${v}${u}</td>`;
    }).join("");
    return `<tr><td>${label}</td>${tds}</tr>`;
  }).join("");
  const ids = recs.map((r, i) =>
    `<li>记录 ${i + 1}：<code>${esc(r.sample_id)}</code>　${r.n_frames} 帧，质量位 ${esc((r.quality || {}).status)}</li>`
  ).join("");
  const reviews = (d.review_items || []).map((x) => `<li>${esc(x)}</li>`).join("");
  const np = (d.not_provided || []).map((x) => `<li>${esc(x)}</li>`).join("");
  const r0 = recs[0] || {};
  return `<h3>一、可比性</h3>
    <p class="lead">先别急着比数字：这 ${recs.length} 条记录是不是同一个人、同一天、同一机位，工具没有确认。不同人之间只能做横向对照，不能读成「进步」。</p>
    <ul>${ids}</ul>
    <h3>二、横截面</h3>
    <table><thead>${head}</thead><tbody>${rows}</tbody></table>
    <h3>三、读法</h3>
    <p>${fmt(r0.torso_tilt_left_range, 3)}° 是左侧倾角在整段动作里的最大值减最小值，反映摆动的幅度，不是姿态好坏。</p>
    <p>重复次数 ${fmt(r0.repetition_count_left, 0)} 次，动作要求是 5 次。多于 5 次可能是多计，少于 5 次可能是录制提前结束——两种都不等于「做得不对」。</p>
    <h3>四、这个工具没给的东西</h3>
    <ul>${np}</ul>
    <h3>五、看之前提醒自己的事</h3>
    <ul>${reviews}</ul>`;
}

function outAssess(s) {
  const res = DATA[s.steps[1].resp];
  const d = res.data;
  const q = (DATA[s.steps[2].resp] || {}).data || {};
  const ev = ((DATA[s.steps[3].resp] || {}).data || {}).evidence || [];
  const evById = {};
  ev.forEach((e) => (evById[e.feature_id] = e));

  const q0 = d.quality || {};
  const devs = (d.deviations || []).slice().sort((a, b) => Math.abs(b.difference) - Math.abs(a.difference));
  const top = devs[0];

  // 结论：只陈述最大偏离，不评价好坏
  let lead = "";
  if (top) {
    const e = evById[top.feature_id] || {};
    const ref = e.reference || {};
    let outside = "";
    if (typeof ref.p25 === "number" && typeof ref.p75 === "number") {
      if (top.observed < ref.p25) outside = `，低于参照四分位区间下沿（${fmt(ref.p25, 2)}°）`;
      else if (top.observed > ref.p75) outside = `，高于参照四分位区间上沿（${fmt(ref.p75, 2)}°）`;
      else outside = `，仍在参照四分位区间（${fmt(ref.p25, 2)}–${fmt(ref.p75, 2)}°）之内`;
    }
    const name = featureName(top.feature_id, d);
    const dir = top.difference < 0 ? "低" : "高";
    lead = `这条记录可用。${name}比参照中位数${dir} ${fmt(Math.abs(top.difference), 2)}°${outside}。`;
  } else {
    lead = "这条记录可用，没有发现与参照有明显差异的指标。";
  }

  // 偏离点表
  const devRows = devs.map((x) => {
    const e = evById[x.feature_id] || {};
    const ref = e.reference || {};
    const iq = (typeof ref.p25 === "number" && typeof ref.p75 === "number")
      ? `${fmt(ref.p25, 2)} – ${fmt(ref.p75, 2)}` : "未返回";
    return `<tr>
      <td>${esc(featureName(x.feature_id, d))}</td>
      <td class="num">${fmt(x.observed, 3)}</td>
      <td class="num">${fmt(x.reference_value, 3)}</td>
      <td class="num">${x.difference > 0 ? "+" : ""}${fmt(x.difference, 3)}</td>
      <td class="num">${iq}</td>
    </tr>`;
  }).join("");

  // 其他特征
  const devIds = new Set(devs.map((x) => x.feature_id));
  const others = (d.features || []).filter((f) => !devIds.has(f.feature_id));
  const otherRows = others.map((f) => `<tr>
      <td>${esc(f.display_name || f.feature_id)}</td>
      <td class="num">${fmt(f.value, 3)}</td>
      <td>${esc(f.unit === "degree" ? "°" : f.unit === "count" ? "次" : f.unit)}</td>
    </tr>`).join("");

  const L = d.observed_label || {};
  const npc = ((q.unavailable) || []).length;

  return `<h3>结论</h3>
    <p class="lead">${esc(lead)}</p>

    <h3>数据可用性</h3>
    <div class="kv">
      <div><b>总帧数</b>${q0.n_frames}</div>
      <div><b>有效帧</b>${q0.valid_frames}</div>
      <div><b>有效率</b>${(q0.valid_frame_ratio * 100).toFixed(2)}%</div>
      <div><b>质量位</b>${esc(q0.status)}</div>
      <div><b>采样率</b>${fmt((d.diagnostics || {}).frame_rate_hz, 3)} Hz</div>
      <div><b>丢帧率</b>${((d.diagnostics || {}).dropped_interval_ratio * 100).toFixed(2)}%</div>
    </div>

    <h3>判定口径</h3>
    <p>动作：${esc(q.display_name || "Es2")}。要求连续做 ${q.expected_repetitions} 次。</p>
    <p class="note">出处：${esc(q.paper_locator || "")}</p>

    <h3>偏离点（相对 71 名其他受试者）</h3>
    <table><thead><tr>
      <th>特征</th><th>本次</th><th>参照中位数</th><th>差异</th><th>参照四分位区间</th>
    </tr></thead><tbody>${devRows}</tbody></table>
    <p class="note">只有这三项有参照值。表中没出现过的特征，不能拿来说「偏高/偏低」。</p>

    <h3>其他指标（有数值、无参照）</h3>
    <p>另有 ${others.length} 项特征只报数值，不参与偏离判定：</p>
    <details><summary>展开看这 ${others.length} 项</summary>
      <table><thead><tr><th>特征</th><th>值</th><th>单位</th></tr></thead>
      <tbody>${otherRows}</tbody></table>
    </details>

    <h3>历史评分（仅供参考，不是我算的）</h3>
    <p>cTS ${fmt(L.cTS, 1)} / cPO ${fmt(L.cPO, 3)} / cCF ${fmt(L.cCF, 3)}——这是当年治疗师给的评分，粒度为「受试者 × 动作」，不代表这次录制或某一次重复。</p>

    <h3>边界</h3>
    <p>参照是这份数据集内 71 名受试者的相对分布，不是临床常模；倾角的绝对值依赖未标定的相机竖直轴，只宜相对比较；本页不做诊断、不评价疗效、不给训练方案。</p>
    <p class="note">服务端还有 ${npc} 项指标被明确标注为「不可得」（腰椎角度、髋角 psi 等），不会用近似值顶替。</p>`;
}

function outDual(s) {
  const res = DATA[s.steps[0].resp];
  const d = res.data || {};
  const loc = d.locate || {};
  const adv = d.advice || {};
  const con = d.consistency || {};
  const pdf = d.pdf || {};
  const files = pdf.files || [];

  const VERD = { pass: "PASS", warn: "WARN", reject: "REJECT" };
  const locRow = loc.found
    ? `<table><thead><tr><th>项</th><th>值</th></tr></thead><tbody>
        <tr><td>集合 / 分组</td><td>${esc(loc.collection)} / ${esc(loc.group)}</td></tr>
        <tr><td>受试者 / 录制批次</td><td><code>${esc(loc.subject)}</code> / <code>${esc(loc.trial)}</code></td></tr>
        <tr><td>是否在 67 段队列</td><td>${loc.in_cohort_67 ? "是" : "否"}</td></tr>
        <tr><td>质量位</td><td>${esc(VERD[loc.quality_status] || loc.quality_status)}</td></tr>
        <tr><td>cTS 在同批队列的百分位</td><td class="num">${fmt(loc.cts_percentile, 1)}%</td></tr>
        <tr><td>参照人群</td><td>${loc.reference_n_subjects} 名其他受试者</td></tr>
      </tbody></table>`
    : `<p>本次未提供可定位的记录编号，报告以素材质检与自述为主。</p>`;

  const pdfRows = files.map((f) => `<li>
      <b>${f.kind === "clinician" ? "康复师版" : "居家训练者版"}</b>
      <span class="note">${esc(f.name)}　${(f.bytes / 1024).toFixed(0)} KB　生成 ${f.elapsed_ms} ms</span>
      <div class="note url">${esc(f.url)}</div>
    </li>`).join("");

  return `<h3>结论</h3>
    <p class="lead">一次调用出两份报告：同一份结构化条目派生出两种读法，数字逐条对齐（一致性校验 ${con.ok ? "通过" : "未通过"}），两份都渲染成 PDF。</p>
    <div class="kv">
      <div><b>总体判定</b>${esc(VERD[d.overall] || d.overall)}</div>
      <div><b>素材数</b>${d.media_count}</div>
      <div><b>康复师版</b>${(d.clinician || {}).chars} 字符</div>
      <div><b>居家版</b>${(d.layperson || {}).chars} 字符</div>
      <div><b>建议优先级</b>${esc(adv.priority)}</div>
    </div>

    <h3>康复师版第一节：这段数据在库里的哪一部分</h3>
    ${locRow}

    <h3>居家版的建议口径</h3>
    <p>只覆盖三件事：素材怎么整改、见康复师之前哪些事别做、面诊时照着问什么。${adv.no_prescription ? "不含动作、组数、时长、频次。" : ""}</p>
    <p class="note">${esc(adv.note || "")}　识别到的自述线索：${esc((adv.cue_labels || []).join("、") || "无")}</p>

    <h3>两份 PDF</h3>
    <ul>${pdfRows}</ul>
    <p class="note">上面是报告服务返回的原始地址，指向演示机的内网端口（<code>9703</code>），公网打不开；演示时在演示机上直接点开即可。</p>

    <h3>康复师版正文</h3>
    <details><summary>展开看 ${(d.clinician || {}).chars} 字符的完整 markdown</summary>
      <pre>${esc((d.clinician || {}).markdown || "")}</pre>
    </details>

    <h3>居家训练者版正文</h3>
    <details><summary>展开看 ${(d.layperson || {}).chars} 字符的完整 markdown</summary>
      <pre>${esc((d.layperson || {}).markdown || "")}</pre>
    </details>`;
}

const CAP_NAME = {
  brightness: "亮度", sharpness: "清晰度", stability: "稳定性",
  pose_coverage: "人体覆盖", framing: "构图", resolution: "分辨率",
  duration: "时长", person: "人体检测",
};

function outCapture(s) {
  const v = (DATA[s.steps[0].resp].data) || {};
  const i = (DATA[s.steps[1].resp].data) || {};

  const block = (title, d, meta) => {
    const rows = (d.checks || []).map((c) => `<tr>
        <td class="nw">${esc(CAP_NAME[c.name] || c.name)}</td>
        <td class="num">${c.level === "pass" ? "PASS" : c.level === "warn" ? "WARN" : "REJECT"}</td>
        <td class="num">${typeof c.value === "number" ? fmt(c.value, 2) : (c.value == null ? "—" : (c.value === true ? "是" : (c.value === false ? "否" : esc(c.value))))}</td>
        <td>${esc(c.message)}</td>
        <td>${esc(c.suggestion || "—")}</td>
      </tr>`).join("");
    return `<h3>${title}</h3>
      <div class="kv">
        <div><b>总体判定</b>${esc(d.verdict)}</div>
        <div><b>尺寸</b>${esc(meta)}</div>
      </div>
      <table><thead><tr><th>项</th><th>结果</th><th>实测值</th><th>说明</th><th>怎么改</th></tr></thead>
      <tbody>${rows}</tbody></table>`;
  };

  const vmeta = v.video ? `${v.video.width}×${v.video.height} · ${fmt(v.video.fps, 2)} fps · ${fmt(v.video.duration_s, 1)} s` : "";
  const imeta = i.image ? `${i.image.width}×${i.image.height}` : "";

  const pos = i.posture && Object.keys(i.posture).length
    ? `<h3>二维体态读数（单张照片）</h3>
       <table><thead><tr><th>项</th><th>值</th></tr></thead><tbody>
         <tr><td>肩线倾斜</td><td class="num">${fmt(i.posture.shoulder_tilt_deg, 2)}°</td></tr>
         <tr><td>髋线倾斜</td><td class="num">${fmt(i.posture.hip_tilt_deg, 2)}°</td></tr>
         <tr><td>头部横向偏移</td><td class="num">${fmt(i.posture.head_lateral_offset_ratio, 3)}</td></tr>
         <tr><td>躯干侧倾</td><td class="num">${fmt(i.posture.trunk_lean_deg, 2)}°</td></tr>
         <tr><td>肩宽</td><td class="num">${fmt(i.posture.shoulder_width_px, 1)} px</td></tr>
       </tbody></table>
       <p class="note">${esc((i.posture.camera_note || "").replace(/\*\*/g, ""))}</p>`
    : "";

  const bad = (d) => (d.checks || []).filter((c) => c.level === "reject").map((c) => CAP_NAME[c.name] || c.name);
  const vb = bad(v), ib = bad(i);
  const lead = `视频判定 ${esc(v.verdict)}${vb.length ? `（${esc(vb.join("、"))}不过）` : ""}，照片判定 ${esc(i.verdict)}${ib.length ? `（${esc(ib.join("、"))}不过）` : ""}。下面的整改建议逐条可执行。`;

  return `<h3>结论</h3>
    <p class="lead">${lead}</p>
    <p class="note">阈值写死在服务里，同一段素材两次判定一致——这是它能当门禁用的原因。</p>
    ${block("视频素材", v, vmeta)}
    ${block("照片素材", i, imeta)}
    ${pos}`;
}

function featureName(id, d) {
  const f = (d.features || []).find((x) => x.feature_id === id);
  return f && f.display_name ? f.display_name : id;
}

function renderQA() {
  $("qa").innerHTML = QA.map((x, i) => `<details${i === 0 ? " open" : ""}>
      <summary>${esc(x.q)}</summary>
      <div class="ans">${x.a.map((p) => `<p>${esc(p)}</p>`).join("")}</div>
    </details>`).join("");
}

function renderEvolution() {
  const box = $("evo");
  if (!box) return;
  if (!EVO || !EVO.available || !EVO.items.length) {
    box.innerHTML = '<div class="empty">未找到修正条目（ontology/corrections.jsonl）</div>';
    return;
  }
  const badge = (c) => {
    const cls = c === "数据支持" ? "ok" : (c === "数据不支持" ? "bad" : "warn");
    return `<span class="badge ${cls}">${esc(c)}</span>`;
  };
  box.innerHTML = `
    <div class="evo-head">
      <b>v${esc(EVO.version_from)} → v${esc(EVO.version_to)}</b>
      <span>${EVO.items.length} 个特征升版</span>
      <span>评审日期 ${esc(EVO.revised)}</span>
      <span class="ok">SHACL 校验${esc(EVO.shacl)}</span>
      <span>候选版本，未自动上线</span>
    </div>
    <ul class="evo">
      ${EVO.items.map((it) => `
        <li>
          <span class="dot"></span>
          <div class="hd">
            <span class="cid">${esc(it.id)}</span>
            <span class="feat">${esc(it.feature)}</span>
            ${badge(it.check)}
            <span class="badge">${esc(it.type)}</span>
          </div>
          <dl>
            <dt>样本</dt><dd><code>${esc(it.sample)}</code></dd>
            <dt>治疗师</dt><dd>${esc(it.judgement)}</dd>
            <dt>变更</dt><dd>${esc(it.change)}</dd>
            <dt>影响</dt><dd>${esc(it.impact)}</dd>
          </dl>
        </li>`).join("")}
    </ul>
    <div class="note">
      这三条是构造的示例数据，用来演示「一次修正 → 本体候选版本 → SHACL 校验 → 回归」的闭环。
      真实使用时，条目由 <code>clinician-override</code> 技能产出后逐条人工评审；
      评审通过前，v1 不会被覆盖，也不会自动上线。
    </div>`;
}

function renderFoot() {
  $("foot").innerHTML = `
    <p>数据：KIMORE 公开数据集（Capecci et al. 2019, IEEE TNSRE），78 名受试者 / 398 段动作。</p>
    <p>本页数值全部来自 MCP 工具的真实返回（<code>assess_exercise</code> / <code>query_criteria</code> /
    <code>explain_deviation</code> / <code>plan_session</code> / <code>list_samples</code> /
    <code>check_video_capture</code> / <code>check_image_posture</code> / <code>dual_report</code>），未做修改。</p>
    <p>两个 MCP 服务、十二个工具、六个技能；智能体在 Nexent 平台运行，本页只是把同一批工具返回摊开给你看。</p>
    <p>回放演示 · 生成于 2026-12-02 · 完整智能体需在 Nexent 平台运行</p>`;
}

renderScenarios();
renderQA();
renderEvolution();
renderFoot();
const _init = new URLSearchParams(location.search).get("s");
select(SCEN.some((x) => x.id === _init) ? _init : "expert");
</script>
</body>
</html>
"""


def main() -> None:
    def dump(obj) -> str:
        s = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        return s.replace("</", "<\\/")

    html = (
        HTML.replace("__DATA__", dump(DATA))
        .replace("__SCEN__", dump(SCENARIOS))
        .replace("__QA__", dump(QA))
        .replace("__EVOLUTION__", dump(EVOLUTION))
    )
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(html)
    size = os.path.getsize(OUT)
    print(f"written: {OUT}  ({size/1024:.1f} KB)")


if __name__ == "__main__":
    main()
