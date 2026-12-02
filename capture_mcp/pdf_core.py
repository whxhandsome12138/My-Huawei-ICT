# -*- coding: utf-8 -*-
"""Markdown → HTML → PDF，用系统自带的 Edge/Chrome 无头打印。

为什么不用 reportlab / weasyprint：
    - 报告里有中文、表格、引用块，weasyprint 要装 GTK，reportlab 要手排版；
    - Edge 已经在本机，无头打印对中文断行、表格跨页的处理比手写排版可靠；
    - 不引入第三方依赖，capture_mcp 的 venv 不用改。

约束：
    - 只支持报告实际用到的 Markdown 子集：标题、表格、引用、无序/有序列表、
      加粗、行内代码、链接。
    - 每次调用用独立的 --user-data-dir，避免并发时抢同一个浏览器配置。
    - 找不到浏览器时抛 PdfUnavailable，调用方降级为只给 Markdown。
"""
from __future__ import annotations

import html as _html
import os
import re
import subprocess
import tempfile
import uuid
from pathlib import Path

__all__ = ["PdfUnavailable", "md_to_html", "html_to_pdf", "md_to_pdf", "find_browser"]

_BROWSERS = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "/usr/bin/microsoft-edge",
    "/usr/bin/google-chrome",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
)

_BASE_CSS = """
@page { size: A4; margin: 15mm 13mm 16mm 13mm; }
* { box-sizing: border-box; }
body {
  font-family: "Microsoft YaHei", "PingFang SC", "Segoe UI", "Noto Sans CJK SC", sans-serif;
  font-size: 10.2pt; line-height: 1.68; color: #1a1a1a; margin: 0;
  -webkit-print-color-adjust: exact; print-color-adjust: exact;
}
.doc-head { border-bottom: 2.5px solid #1a1a1a; padding-bottom: 8px; margin-bottom: 16px; }
.doc-head h1 { font-size: 17pt; margin: 0 0 4px 0; letter-spacing: .4px; }
.doc-head .sub { font-size: 10.5pt; color: #444; margin: 0 0 6px 0; }
.doc-head .meta { font-size: 8.6pt; color: #666; font-family: Consolas, monospace; }
h1 { font-size: 15pt; margin: 20px 0 8px; }
h2 {
  font-size: 13pt; margin: 20px 0 9px; padding-bottom: 4px;
  border-bottom: 1.5px solid #333; page-break-after: avoid;
}
h3 {
  font-size: 11.2pt; margin: 15px 0 6px; padding-left: 8px;
  border-left: 4px solid #333; page-break-after: avoid;
}
p { margin: 7px 0; }
ul, ol { margin: 7px 0; padding-left: 22px; }
li { margin: 4px 0; }
blockquote {
  margin: 9px 0; padding: 7px 12px; background: #f4f4f4;
  border-left: 3.5px solid #999; color: #333;
}
blockquote p { margin: 3px 0; }
table {
  border-collapse: collapse; width: 100%; margin: 9px 0;
  font-size: 8.9pt; page-break-inside: auto;
}
th, td {
  border: 1px solid #b0b0b0; padding: 4px 6px; vertical-align: top;
  word-break: break-word; overflow-wrap: anywhere;
}
th { background: #ececec; font-weight: 600; text-align: left; }
tr { page-break-inside: avoid; }
tbody tr:nth-child(even) { background: #fafafa; }
code {
  font-family: Consolas, "Courier New", monospace; font-size: 8.9pt;
  background: #f0f0f0; padding: 1px 3px; border-radius: 2px;
  word-break: break-all;
}
a { color: #0b57d0; text-decoration: none; }
hr { border: none; border-top: 1px solid #ccc; margin: 14px 0; }
.foot {
  margin-top: 22px; padding-top: 8px; border-top: 1px solid #ccc;
  font-size: 8.4pt; color: #777;
}
"""


class PdfUnavailable(RuntimeError):
    """本机没有可用的 Edge/Chrome，无法打印 PDF。"""


def find_browser() -> str | None:
    """返回可用的浏览器可执行文件路径；没有则返回 None。"""
    env = (os.environ.get("PDF_BROWSER") or "").strip()
    if env and Path(env).is_file():
        return env
    for p in _BROWSERS:
        if Path(p).is_file():
            return p
    return None


def _esc(text: str) -> str:
    return _html.escape(text, quote=False)


_BOLD = re.compile(r"\*\*(.+?)\*\*")
_CODE = re.compile(r"`([^`]+)`")
_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")


def _inline(text: str) -> str:
    """行内语法：先转义，再套标签，避免把用户内容当 HTML 执行。"""
    out = _esc(text)
    out = _CODE.sub(lambda m: f"<code>{m.group(1)}</code>", out)
    out = _BOLD.sub(lambda m: f"<strong>{m.group(1)}</strong>", out)
    out = _LINK.sub(lambda m: f'<a href="{m.group(2)}">{m.group(1)}</a>', out)
    return out


_SEP = re.compile(r"^\|[\s:\-\|]+\|$")
_UL = re.compile(r"^[-*]\s+(.*)$")
_OL = re.compile(r"^\d+[.)]\s+(.*)$")


def _table(rows: list[str]) -> str:
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
    head = cells[0]
    body = cells[1:]
    out = ["<table><thead><tr>"]
    out += [f"<th>{_inline(c)}</th>" for c in head]
    out.append("</tr></thead><tbody>")
    for row in body:
        out.append("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in row) + "</tr>")
    out.append("</tbody></table>")
    return "".join(out)


def md_to_html(md: str, title: str = "", subtitle: str = "",
               meta: list[str] | None = None, footer: str = "",
               css_extra: str = "") -> str:
    """把报告用的 Markdown 子集转成完整 HTML 文档。"""
    lines = (md or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    body: list[str] = []
    i, n = 0, len(lines)
    para: list[str] = []

    def flush_para() -> None:
        if para:
            body.append("<p>" + _inline(" ".join(para).strip()) + "</p>")
            para.clear()

    while i < n:
        line = lines[i]
        s = line.strip()

        if not s:
            flush_para()
            i += 1
            continue

        # 表格：连续的 | 开头行，且第二行是分隔行
        if s.startswith("|") and i + 1 < n and _SEP.match(lines[i + 1].strip()):
            flush_para()
            block = [s]
            i += 2
            while i < n and lines[i].strip().startswith("|"):
                block.append(lines[i].strip())
                i += 1
            body.append(_table(block))
            continue

        # 引用块
        if s.startswith(">"):
            flush_para()
            quote: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip()[1:].lstrip())
                i += 1
            inner = "<br>".join(_inline(q) for q in quote if q.strip())
            body.append(f"<blockquote><p>{inner}</p></blockquote>" if inner else "")
            continue

        # 标题
        m = re.match(r"^(#{1,6})\s+(.*)$", s)
        if m:
            flush_para()
            lv = min(len(m.group(1)) + 1, 6)  # 文档内 h1 留给页头
            body.append(f"<h{lv}>{_inline(m.group(2))}</h{lv}>")
            i += 1
            continue

        if re.match(r"^(-{3,}|\*{3,})$", s):
            flush_para()
            body.append("<hr>")
            i += 1
            continue

        # 列表
        if _UL.match(s) or _OL.match(s):
            flush_para()
            ordered = bool(_OL.match(s))
            tag = "ol" if ordered else "ul"
            items: list[str] = []
            while i < n:
                cur = lines[i].strip()
                mm = (_OL if ordered else _UL).match(cur)
                if mm:
                    items.append(mm.group(1))
                    i += 1
                elif cur and items and not cur.startswith(("|", ">", "#")):
                    items[-1] += " " + cur   # 续行并入上一条
                    i += 1
                else:
                    break
            body.append(f"<{tag}>" + "".join(f"<li>{_inline(x)}</li>" for x in items) + f"</{tag}>")
            continue

        para.append(s)
        i += 1

    flush_para()

    head = ""
    if title:
        head = '<div class="doc-head">'
        head += f"<h1>{_inline(title)}</h1>"
        if subtitle:
            head += f'<p class="sub">{_inline(subtitle)}</p>'
        if meta:
            head += '<p class="meta">' + " ｜ ".join(_inline(x) for x in meta) + "</p>"
        head += "</div>"

    tail = f'<div class="foot">{_inline(footer)}</div>' if footer else ""
    return (
        "<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        f"<title>{_esc(title or '报告')}</title>"
        f"<style>{_BASE_CSS}{css_extra}</style></head><body>"
        f"{head}{''.join(body)}{tail}</body></html>"
    )


def html_to_pdf(html_text: str, out_pdf: str | os.PathLike, timeout: int = 120) -> dict:
    """把 HTML 打印成 PDF。返回 {pdf, bytes, browser, elapsed_ms}。"""
    exe = find_browser()
    if not exe:
        raise PdfUnavailable("未找到 Edge/Chrome，无法生成 PDF；可设环境变量 PDF_BROWSER 指定路径。")

    out = Path(out_pdf)
    out.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="pdfrender-") as tmp:
        tmpdir = Path(tmp)
        src = tmpdir / "doc.html"
        src.write_text(html_text, encoding="utf-8")
        profile = tmpdir / f"profile-{uuid.uuid4().hex[:8]}"
        cmd = [
            exe,
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-background-networking",
            "--virtual-time-budget=4000",
            f"--user-data-dir={profile}",
            "--no-pdf-header-footer",
            "--print-to-pdf-no-header",
            f"--print-to-pdf={out}",
            src.as_uri(),
        ]
        import time
        t0 = time.time()
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout)
        elapsed = int((time.time() - t0) * 1000)
        if not out.is_file() or out.stat().st_size == 0:
            err = (proc.stderr or b"").decode("utf-8", "replace")[:600]
            raise PdfUnavailable(f"浏览器没有生成 PDF（rc={proc.returncode}）：{err}")
        return {
            "pdf": str(out),
            "bytes": out.stat().st_size,
            "browser": Path(exe).name,
            "elapsed_ms": elapsed,
        }


def md_to_pdf(md: str, out_pdf: str | os.PathLike, title: str = "",
              subtitle: str = "", meta: list[str] | None = None,
              footer: str = "", css_extra: str = "", timeout: int = 120) -> dict:
    html_text = md_to_html(md, title=title, subtitle=subtitle, meta=meta,
                           footer=footer, css_extra=css_extra)
    return html_to_pdf(html_text, out_pdf, timeout=timeout)
