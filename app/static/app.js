/* 聊愈有方 · 最小 App 壳
 * 只依赖浏览器原生能力：fetch 流式读取、FormData、localStorage。
 * 不做任何数字计算——数字必须来自后端/智能体返回。
 */
(function () {
  "use strict";

  var $ = function (id) { return document.getElementById(id); };
  var state = {
    subject: localStorage.getItem("lyf.subject") || "",
    uploading: null,
    controller: null,
    tools: [],
    account: null,
  };

  // ------------------------------------------------------------ 小工具

  function toast(msg) {
    var el = $("toast");
    el.textContent = msg;
    el.classList.add("on");
    clearTimeout(el._t);
    el._t = setTimeout(function () { el.classList.remove("on"); }, 2200);
  }

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // 任何接口回 401 都说明会话没了，直接退回登录屏，不显示半截数据。
  function needLogin() {
    state.account = null;
    document.body.classList.add("locked");
    $("gate").hidden = false;
    $("who").textContent = "";
    $("logout").hidden = true;
  }

  function api(url, opts) {
    return fetch(url, opts).then(function (r) {
      if (r.status === 401) { needLogin(); throw new Error("需要登录"); }
      return r;
    });
  }

  function unlock(me) {
    state.account = me;
    document.body.classList.remove("locked");
    $("gate").hidden = true;
    $("logout").hidden = false;
    $("who").textContent = me.admin
      ? me.name + " · 管理员"
      : me.name + " · " + (me.subjects.length ? me.subjects.length + " 个编号" : "无编号");
    // 只有一个编号的账号，直接把编号填好，省一次输入。
    if (!state.subject && me.subjects.length === 1) {
      state.subject = me.subjects[0];
      $("subject").value = state.subject;
    }
    $("loginHint").textContent = me.admin
      ? "管理员：可看全部编号与无归属报告。"
      : "可看：" + (me.subjects.join("、") || "（尚未分配编号）");
    loadDue();
    loadReports();
  }

  function boot() {
    api("/api/me").then(function (r) { return r.json(); })
      .then(unlock)
      .catch(function () { needLogin(); });
  }

  function doLogin() {
    var code = ($("code").value || "").trim();
    if (!code) { toast("先填邀请码"); return; }
    $("login").disabled = true;
    fetch("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: code }),
    }).then(function (r) {
      return r.json().then(function (d) { return { ok: r.ok, d: d }; });
    }).then(function (res) {
      if (!res.ok) { toast(res.d.message || "登录失败"); return; }
      $("code").value = "";
      unlock(res.d);
      toast("已登录 · " + res.d.name);
    }).catch(function () {
      toast("登录失败：连不上后端");
    }).then(function () {
      $("login").disabled = false;
    });
  }

  function doLogout() {
    fetch("/api/logout", { method: "POST" }).then(function () { needLogin(); });
  }

  function mdToHtml(text) {
    // 极简渲染：标题、列表、粗体、换行；不做 HTML 透传。
    var lines = esc(text).split("\n");
    var out = [];
    var inUl = false;
    function closeList() { if (inUl) { out.push("</ul>"); inUl = false; } }
    lines.forEach(function (line) {
      var t = line.trim();
      if (!t) { closeList(); return; }
      var h = t.match(/^(#{1,4})\s+(.*)$/);
      if (h) {
        closeList();
        out.push("<p><strong>" + h[2] + "</strong></p>");
        return;
      }
      var li = t.match(/^[-*]\s+(.*)$/);
      if (li) {
        if (!inUl) { out.push("<ul>"); inUl = true; }
        out.push("<li>" + li[1].replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>") + "</li>");
        return;
      }
      closeList();
      out.push("<p>" + t.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>") + "</p>");
    });
    closeList();
    return out.join("");
  }

  function collapseRepeat(text) {
    // 兜底：答案被整段重复时只留一份。
    // 1) 最长「前缀=后缀」若超过全长的 45%，说明整段是同一个短片段重复，取一个周期；
    // 2) 否则在段落边界上找「后半段以完整前半段开头」的位置，保留后半段（含结尾那份）。
    var n = text.length;
    if (n < 400) return text;

    var pi = new Array(n), k = 0;
    pi[0] = 0;
    for (var i = 1; i < n; i++) {
      while (k && text.charCodeAt(i) !== text.charCodeAt(k)) k = pi[k - 1];
      if (text.charCodeAt(i) === text.charCodeAt(k)) k++;
      pi[i] = k;
    }
    var border = pi[n - 1];
    if (border >= n * 0.45) {
      return text.slice(0, n - border).replace(/\s+$/, "");
    }

    for (var cut = Math.floor(n * 0.8); cut >= Math.floor(n * 0.3); cut--) {
      var probe = Math.min(240, n - cut);
      if (probe >= 120 && text.slice(0, probe) === text.slice(cut, cut + probe)) {
        return text.slice(0, cut).replace(/\s+$/, "");
      }
    }
    return text;
  }

  function setTab(name) {
    document.querySelectorAll("nav button").forEach(function (b) {
      b.classList.toggle("on", b.dataset.tab === name);
    });
    document.querySelectorAll("section").forEach(function (s) {
      s.classList.toggle("on", s.id === "tab-" + name);
    });
    if (name === "reports") loadReports();
    if (name === "followup") { loadDue(); }
  }

  // ------------------------------------------------------------ 健康与受试者

  function loadHealth() {
    fetch("/api/health").then(function (r) { return r.json(); }).then(function (d) {
      var full = (d.key_present ? "已连上" : "缺 API Key") +
        " · 报告 " + d.reports + " 份 · 账本 " + d.ledger_records + " 条";
      // 头部空间有限：只显示「已连上」，完整信息放 title，长按/悬停可看
      $("health").textContent = d.key_present ? "已连上" : "缺 API Key";
      $("health").title = full;
    }).catch(function () { $("health").textContent = "后端未启动"; });
  }

  function initSubject() {
    var s = $("subject");
    s.value = state.subject;
    s.addEventListener("change", function () {
      state.subject = s.value.trim();
      localStorage.setItem("lyf.subject", state.subject);
      if (state.subject) $("histSubject").value = state.subject;
    });
    if (state.subject) $("histSubject").value = state.subject;
  }

  // ------------------------------------------------------------ 对话（SSE）

  function parseEvent(raw) {
    var ev = "message", data = "";
    raw.split("\n").forEach(function (line) {
      if (line.indexOf("event:") === 0) ev = line.slice(6).trim();
      else if (line.indexOf("data:") === 0) data += line.slice(5).trim();
    });
    if (!data) return null;
    try { return { event: ev, data: JSON.parse(data) }; } catch (e) { return null; }
  }

  function renderTools() {
    var box = $("tools");
    if (!state.tools.length) {
      box.innerHTML = '<span class="hint">还没有调用工具</span>';
      return;
    }
    box.innerHTML = state.tools.map(function (t) {
      return '<span class="pill">' + esc(t) + "</span>";
    }).join("");
  }

  function send() {
    var q = $("query").value.trim();
    if (!q) { toast("先写一句要问的"); return; }
    if (state.controller) { toast("上一次还没结束"); return; }

    state.tools = [];
    renderTools();
    $("answer").innerHTML = '<span class="empty">思考中…</span>';
    $("send").disabled = true;
    $("stop").disabled = false;
    var ctrl = new AbortController();
    state.controller = ctrl;
    var answer = "";

    api("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: q, subject_id: state.subject || null }),
      signal: ctrl.signal,
    }).then(function (resp) {
      if (!resp.ok) {
        return resp.json().then(function (d) { throw new Error(d.message || resp.status); });
      }
      var reader = resp.body.getReader();
      var decoder = new TextDecoder("utf-8");
      var buf = "";
      function pump() {
        return reader.read().then(function (r) {
          if (r.done) return;
          buf += decoder.decode(r.value, { stream: true });
          var idx;
          while ((idx = buf.indexOf("\n\n")) >= 0) {
            var raw = buf.slice(0, idx);
            buf = buf.slice(idx + 2);
            var msg = parseEvent(raw);
            if (!msg) continue;
            if (msg.event === "tool") {
              state.tools.push(msg.data.name);
              renderTools();
            } else if (msg.event === "delta") {
              // 服务端已把「完整快照」压成增量；这里再挡一层：若这段文字是整份答案
              // 又发了一遍（以当前累积内容开头且更长），直接替换而不是追加。
              var piece = msg.data.text || "";
              if (answer && piece.length > answer.length && piece.indexOf(answer) === 0) {
                answer = piece;
              } else {
                answer += piece;
              }
              $("answer").innerHTML = mdToHtml(answer);
            } else if (msg.event === "done") {
              var tidy = collapseRepeat(answer);
              if (tidy !== answer) {
                answer = tidy;
                $("answer").innerHTML = mdToHtml(answer);
              }
              $("chat-hint").textContent = "完成 · " + (msg.data.elapsed_s || "?") + " 秒 · " +
                (msg.data.chars || 0) + " 字 · 工具 " + ((msg.data.tools || []).length) + " 次";
              if (!(msg.data.tools || []).length) {
                $("chat-hint").textContent += "（没调工具，数字不可信）";
              }
            } else if (msg.event === "error") {
              $("answer").innerHTML = '<p style="color:#b91c1c">出错：' + esc(msg.data.message) + "</p>";
            }
          }
          return pump();
        });
      }
      return pump();
    }).catch(function (err) {
      if (err.name === "AbortError") {
        $("answer").innerHTML += '<p class="hint">已中断。</p>';
      } else {
        $("answer").innerHTML = '<p style="color:#b91c1c">出错：' + esc(err.message) + "</p>";
      }
    }).finally(function () {
      state.controller = null;
      $("send").disabled = false;
      $("stop").disabled = true;
    });
  }

  // ------------------------------------------------------------ 上传

  function upload() {
    var f = $("file").files[0];
    if (!f) { toast("先选一个文件"); return; }
    if (f.size > 30 * 1024 * 1024) { toast("超过 30 MB，先压一下"); return; }
    $("upload").disabled = true;
    api("/api/upload?name=" + encodeURIComponent(f.name), {
      method: "POST",
      body: f,
    }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
      .then(function (res) {
        if (!res.ok) throw new Error(res.d.message || "上传失败");
        state.uploading = res.d;
        var pre = $("uploaded");
        pre.style.display = "block";
        pre.textContent = res.d.path + "\n" + res.d.bytes + " 字节 · " + res.d.kind +
          (res.d.quota_mb ? "\n今日已用 " + res.d.today_mb + " / " + res.d.quota_mb + " MB" : "");
        $("check").disabled = false;
        toast("已上传，可以质检了");
      })
      .catch(function (e) { toast(e.message); })
      .finally(function () { $("upload").disabled = false; });
  }

  function checkMedia() {
    if (!state.uploading) { toast("先上传"); return; }
    state.uploading.kind === "video";
    $("query").value = "请对这段素材做采集质检：" + state.uploading.path +
      "\n如果提出重拍建议，要说清具体哪一项不达标、阈值是多少。";
    setTab("chat");
    send();
  }

  // ------------------------------------------------------------ 随访

  function loadDue() {
    api("/api/due").then(function (r) { return r.json(); }).then(function (d) {
      var box = $("due");
      if (!d.available) { box.innerHTML = '<span class="empty">' + esc(d.hint || "暂无") + "</span>"; return; }
      if (!d.items.length) {
        box.innerHTML = '<span class="empty">没有需要复评的人（间隔 ' + esc(d.interval_days) + " 天）。</span>";
        return;
      }
      var rows = d.items.map(function (it) {
        return "<tr><td>" + esc(it.subject_id) + "</td><td class=\"status-" + esc(it.status) + "\">" +
          esc(labelOf(it.status)) + "</td><td>" + esc(it.due_on || "—") + "</td><td>" +
          esc(it.days_left == null ? "—" : it.days_left + " 天") + "</td><td>" +
          esc(it.n_records) + "</td></tr>";
      }).join("");
      box.innerHTML = '<div class="hint">' + esc(d.needs_attention) + " 人待复评</div>" +
        "<table><thead><tr><th>编号</th><th>状态</th><th>到期日</th><th>剩余</th><th>记录</th></tr></thead><tbody>" +
        rows + "</tbody></table>";
    }).catch(function () { $("due").innerHTML = '<span class="empty">读取失败</span>'; });
  }

  function labelOf(s) {
    return { overdue: "已过期", due_today: "今天到期", due_soon: "三天内", ok: "未到期" }[s] || s;
  }

  function loadHistory() {
    var subject = $("histSubject").value.trim();
    if (!subject) { toast("先填编号"); return; }
    var weeks = $("histWeeks").value;
    api("/api/history?subject_id=" + encodeURIComponent(subject) + "&weeks=" + weeks)
      .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
      .then(function (res) {
        var box = $("history");
        if (!res.ok) { box.innerHTML = '<span class="empty">' + esc(res.d.message) + "</span>"; return; }
        var d = res.d;
        if (!d.records || !d.records.length) {
          box.innerHTML = '<span class="empty">这个编号在账本里没有记录。</span>';
          return;
        }
        var rows = d.records.map(function (r) {
          return "<tr><td>" + esc(r.recorded_on || "—") + "</td><td>" + esc(r.exercise_id || "—") +
            "</td><td>" + esc((r.deviations || []).map(function (x) { return x.feature_id; }).join("、") || "—") +
            "</td><td>" + esc(r.n_frames == null ? "—" : r.n_frames) + "</td></tr>";
        }).join("");
        var changes = (d.changes || []).map(function (c) {
          return "<tr><td>" + esc(c.feature_id) + "</td><td>" + esc(fmt(c.before)) + "</td><td>" +
            esc(fmt(c.after)) + "</td><td>" + esc(fmt(c.delta)) + "</td></tr>";
        }).join("");
        var warn = (d.warnings || []).map(function (w) { return '<div class="hint">· ' + esc(w) + "</div>"; }).join("");
        box.innerHTML = scrollWrap(warn +
          "<table><thead><tr><th>日期</th><th>动作</th><th>偏离项</th><th>帧数</th></tr></thead><tbody>" +
          rows + "</tbody></table>" +
          (changes ? "<h2 style=\"margin-top:14px\">相邻两次的变化</h2><table><thead><tr><th>特征</th><th>前</th><th>后</th><th>差值</th></tr></thead><tbody>" +
            changes + "</tbody></table>" : '<div class="hint">只有一次记录，暂时没有可比的两点。</div>') +
          '<div class="hint">只列数值差，不判断好转或恶化。</div>');
      })
      .catch(function () { $("history").innerHTML = '<span class="empty">读取失败</span>'; });
  }

  // 4 列以上的表格在 390 px 屏上会溢出，套一层横向滚动。
  function scrollWrap(html) {
    return html.replace(/<table>/g, '<div class="scroll"><table>').replace(/<\/table>/g, "</table></div>");
  }

  function fmt(v) {
    if (v == null) return "—";
    return typeof v === "number" ? (Math.round(v * 1000) / 1000).toString() : String(v);
  }

  // ------------------------------------------------------------ 报告

  function loadReports() {
    api("/api/reports?limit=60").then(function (r) { return r.json(); }).then(function (d) {
      var box = $("reports");
      if (!d.items.length) { box.innerHTML = '<span class="empty">还没有报告。</span>'; return; }
      // 手机上不做 4 列表格：文件名太长会把类型/大小/时间挤成空列，
      // 改成「文件名一行 + 元信息一行」的列表。
      box.innerHTML = '<div class="file-list">' +
        d.items.map(function (it) {
          return '<div class="item"><a href="/api/report?name=' + encodeURIComponent(it.name) +
            '" target="_blank" rel="noopener">' + esc(it.name) + "</a>" +
            '<div class="meta">' + esc(it.kind) + " · " + Math.round(it.bytes / 1024) +
            " KB · " + esc(it.mtime) + "</div></div>";
        }).join("") + "</div>";
    }).catch(function () { $("reports").innerHTML = '<span class="empty">读取失败</span>'; });
  }

  // ------------------------------------------------------------ 语音

  // 安卓壳（app/android 的 MainActivity）会注入 window.LYF：它自己开麦克风录音、
  // 自己 POST /api/stt，再把文字回灌到 window.__lyfVoice。
  // 浏览器里拿不到麦克风（http 不是安全上下文，navigator.mediaDevices 根本没有），
  // 所以退化成「挑一个 WAV 文件 → 识别」。
  var voiceBusy = false;

  function voiceFill(text) {
    var cur = $("query").value.trim();
    $("query").value = cur ? cur + "\n" + text : text;
  }

  function voiceUI(on) {
    voiceBusy = on;
    var b = $("mic");
    b.disabled = on;
    b.textContent = on ? "识别中…" : "🎤 语音";
  }

  window.__lyfVoice = function (text, err) {
    voiceUI(false);
    if (err) { toast(String(err)); return; }
    if (!text) { toast("没听清，再说一遍"); return; }
    voiceFill(text);
    toast("已转成文字，确认一下再发");
  };

  // 壳在「刚停止录音、正在上传识别」这一刻把按钮置灰，免得连点。
  window.__lyfVoiceBusy = function (on) { voiceUI(!!on); };

  function voice() {
    if (voiceBusy) return;
    if (window.LYF && window.LYF.record) {
      toast("正在录音，说完再点一次");
      try { window.LYF.record(); } catch (e) { toast("开不了麦克风：" + e.message); }
      return;
    }
    $("voiceFile").click();
  }

  function voiceUpload(file) {
    if (!file) return;
    if (!/\.wav$/i.test(file.name) && !/audio\/(wav|x-wav|wave)/i.test(file.type)) {
      toast("只认 WAV。安卓 App 里点麦克风最省事；电脑上先用录音软件另存为 WAV");
      return;
    }
    voiceUI(true);
    api("/api/stt", { method: "POST", headers: { "Content-Type": "audio/wav" }, body: file })
      .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, status: r.status, d: d }; }); })
      .then(function (res) {
        if (!res.ok) { throw new Error(res.d.message || ("HTTP " + res.status)); }
        voiceFill(res.d.text);
        toast("音频 " + res.d.seconds + " 秒，识别 " + res.d.ms + " ms");
      })
      .catch(function (e) { toast("没转成：" + e.message); })
      .finally(function () { voiceUI(false); });
  }

  // ------------------------------------------------------------ 启动

  document.querySelectorAll("nav button").forEach(function (b) {
    b.addEventListener("click", function () { setTab(b.dataset.tab); });
  });
  document.querySelectorAll(".pill.quick").forEach(function (p) {
    p.addEventListener("click", function () { $("query").value = p.textContent.trim(); });
  });

  $("send").addEventListener("click", send);
  $("stop").addEventListener("click", function () {
    if (state.controller) state.controller.abort();
  });
  $("upload").addEventListener("click", upload);
  $("check").addEventListener("click", checkMedia);
  $("loadHist").addEventListener("click", loadHistory);
  $("reloadReports").addEventListener("click", loadReports);
  $("mic").addEventListener("click", voice);
  $("voiceFile").addEventListener("change", function () {
    var f = this.files && this.files[0];
    this.value = "";
    voiceUpload(f);
  });

  $("login").addEventListener("click", doLogin);
  $("code").addEventListener("keydown", function (e) { if (e.key === "Enter") doLogin(); });
  $("logout").addEventListener("click", doLogout);

  initSubject();
  loadHealth();
  boot();

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(function () { /* 壳离线缓存失败不阻塞 */ });
  }
})();