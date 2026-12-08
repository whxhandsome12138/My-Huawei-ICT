# 最小 App：网页版 + 安卓壳（PWA / APK）

这一份是「聊愈有方」的第一版客户端。它不是把 Nexent 页面塞进 WebView，而是**自建一个薄后端 + 一套同一份前端代码**：后端拿北向 Key 去调智能体，前端只跟后端说话。前端有两种装法——手机浏览器直接开（PWA），或者装一个几乎空心的安卓壳（`app/android/`，见 §2.4）。

## 1. 为什么中间要有一层

```
手机 / 桌面浏览器（PWA，9740）
        │  同源 HTTP + SSE
        ▼
app/server.py（本机薄后端，9740）
        │  POST /nb/v1/chat/run   +  X-Api-Key
        ▼
Nexent 北向（3300 → guest 3000）
        │  MCP（SSE）
        ▼
kimore_eval MCP 9700 / capture_quality MCP 9702
```

- **Key 不进前端。** 北向 Key 一旦写进 `app.js`，任何人打开页面就能拿走，等于把整个租户的智能体额度交出去。后端持 Key，前端只认「我这个后端」。
- **同源就不需要 CORS，也不需要给浏览器装证书例外。** 前端与接口同一个 `origin`，SSE 直接 `fetch` 流式读。
- **报告与账本都在本机。** 后端直接读 `media_share/reports/` 与 `mcp_server/data/history.db`，不绕 MCP，快且不占智能体轮次。

## 2. 接口

| 方法 | 路径 | 作用 | 备注 |
| --- | --- | --- | --- |
| GET | `/api/health` | 自检 | 返回 agent 名、北向地址、Key 是否就位、报告数、账本条数、账号数、是否要求登录 |
| POST | `/api/login` | 邀请码登录 | 入参 `{code}`；成功 `Set-Cookie: app_session=…`（HttpOnly, SameSite=Lax, 12 h），回身份与可见编号；错码 401，连错 5 次锁 60 s 回 429 |
| POST | `/api/logout` | 退出 | 清 Cookie |
| GET | `/api/me` | 当前身份 | `{name, role, admin, subjects}`；未登录 401 |
| POST | `/api/chat` | 对话（SSE） | 入参 `{query, subject_id}`；出参流 `meta` / `tool` / `delta` / `reports` / `done` / `error` |
| POST | `/api/upload?name=` | 上传素材 | 原始字节直传；30 MB 上限；后缀白名单；落 `media_share/uploads/` |
| GET | `/api/reports?limit=` | 报告列表 | 只列这个账号能看的；`pdf` / `markdown`，带大小、时间与 `subject_id` |
| GET | `/api/report?name=` | 下载报告 | 只允许 `reports/` 下的 `pdf`/`md`；越界 404，非本账号名下 403 |
| GET | `/api/history?subject_id=&weeks=` | 随访时间线 | 复用 `mcp_server/history.py`；无权限的编号 403 |
| GET | `/api/due` | 到期清单 | 复用 `followup_scheduler.build`；按账号可见编号过滤 |
| GET | `/` `/app.js` `/styles.css` `/manifest.webmanifest` `/sw.js` `/icons/*` | 静态资源 | 含 PWA 安装所需 manifest 与 service worker |
| GET | `/download` | 安卓下载页 | 不用登录；按 `Host` 头拼出手机能点的绝对地址 |
| GET | `/apk/lyf.apk` | 安卓安装包 | `application/vnd.android.package-archive`，发的是 `app/dist/lyf.apk` |

**默认拒绝**：除静态资源与 `/api/health` 外，所有接口都先要会话；没会话一律 401，前端统一回登录卡。

SSE 事件约定（前端只依赖这五种）：

| event | data | 用途 |
| --- | --- | --- |
| `meta` | `{conversation_id, agent}` | 开流；`conversation_id` 来自 Nexent 的 `conversation_created`（见 §2.1），存下来做审计 |
| `tool` | `{name, n}` | 画工具调用轨迹；`n` 是第几次调用 |
| `delta` | 明文片段 | 追加正文 |
| `done` | `{elapsed_s, chars, tools[], conversation_id}` | 收流，`tools` 用于核对「有没有真调工具」 |
| `error` | `{message}` | 失败原因，前端原样显示，不吞 |

### 2.1 北向 SSE 的真实形状（踩过的坑）

Nexent 的 `/nb/v1/chat/run` **不发 `event:` 帧头**，事件类型在 JSON 的 `type` 字段里；而且
`conversation_created` 的 id 是嵌在 `content` 里的：

```json
{"type":"conversation_created","content":{"conversation_id":486}}
{"type":"final_answer","content":"……","answer_phase":"delta"}
{"type":"final_answer","content":"","answer_phase":"complete"}
```

所以后端取 id 要读 `payload["content"]["conversation_id"]`（`server.py` 之前只读顶层，
`meta.conversation_id` 恒为 `null`，账本里的审计字段一直是空的——2026-12-08 修）。最后一帧
`answer_phase=complete` 的 `content` 是空串，拼正文时丢掉，不然会多出空分片。

### 2.2 账号与授权（2026-12-08 补）

**为什么是邀请码，不是账号密码。** 用的人是三到五个康复师，注册、找回密码、短信验证码都是纯负担；一个能撤销的码就够。码只在服务器上存哈希（`sha256(code.upper())`），库里被看到也拿不到码本身。

- 账号文件：`app/data/accounts.json`（不进 git，模板见 `app/accounts.example.json`）。用 `tools/make_invite.py` 生成：

  ```powershell
  python repo\tools\make_invite.py --name "康复师-王" --subjects sub-C03 sub-T09 --write
  python repo\tools\make_invite.py --name "研究者-廖" --role admin --write
  python repo\tools\make_invite.py --list
  ```

- 会话：`app_session` Cookie，值是 `b64(payload).b64(hmac_sha256(secret, b64))`，payload `{n 姓名, r 角色, s 可见编号, e 过期}`。密钥由 `LYF_APP_SECRET` 指定，否则落在 `app/data/app_secret.txt` 并自动生成。改密钥 = 全体下线。
- 授权规则：
  - 只有 `subjects` 里列出的编号能评估、能查时间线；不在名单里一律 403（默认拒绝）。
  - 报告没有编号字段（文件名只有时间戳），所以归属靠**事件认领**：一次带编号的对话结束后，把这段时间内新生成/变化的报告记到该编号名下（`app/data/report_owner.jsonl`）。历史那 600 多份孤儿报告只有 `role=admin` 能看。
  - 到期清单按可见编号过滤后再返回，`scope` 字段说明过滤了哪些。
- 限速：同一码连错 5 次锁 60 s（内存态，重启即清）。
- 自检：`python repo\tools\auth_smoke.py`（临时目录造账号与报告，独立端口起实例，19 条断言全过才返回 0）。

### 2.3 限流与配额（2026-12-08 补）

三个口子，全部按**账号**算，不是按 IP（一个人换浏览器、换手机都不该绕过）：

| 项 | 默认 | 说明 |
| --- | --- | --- |
| 对话 | 4 次/分钟 | 一次完整评估 40–70 秒，4 次已经比真人手速快 |
| 对话并发 | 1 | 同一个人开两个标签页同时评估 = 双倍烧额度，第二个直接 429 |
| 上传 | 6 次/分钟、40 次/小时 | 防脚本刷盘 |
| 上传配额 | 500 MB/天/账号 | 落 `app/data/usage.json`，重启不清零，跨日自动归零 |
| 磁盘水位 | 剩 3 GB 以下拒绝 | 大文件另外要求「不超过剩余空间的一半」 |

- 拒绝时返回 `429`（限流/配额）或 `507`（磁盘），带 `Retry-After` 与中文原因；前端把原因原样显示在卡片里。
- **实现细节（踩过）**：HTTP 服务端若不读请求体就关闭连接，浏览器只会报「网络错误」，用户看不到 429 的说明。所以拒绝前先把 `Content-Length` 声明的体读掉（`_drain`），已经用 `_json_body()` 读过体的路径要传 `body_read=True`，否则会去读一段永远不来的字节，把连接挂死。
- 内存态滑动窗口 + 单个 `usage.json`：单机够用。要上多实例，这层必须换掉（文件锁不跨进程）。
- 自检：`python repo\tools\limits_smoke.py`（假上游 + 临时目录，11 条断言：限流 429、配额 429、磁盘 507、并发闸门、释放后可再问）。
- 注意：配额统计的是「被接受的上传字节数」，删文件不会退回额度——目前没有删除接口，真要做回收再说。

### 2.4 安卓壳（APK，2026-12-08 补）

手机不该每次都开浏览器敲 IP。所以有一个最薄的壳：`app/android/` 里只有一个 `MainActivity`（全屏 WebView）和一个只读 `ReportProvider`。界面、登录、限流全在后端，壳只补浏览器给不了的三件事：

- **文件选择**：`onShowFileChooser` 把 `<input type=file>` 接到系统相册/文件管理器——素材上传没有它就废了。
- **报告落地**：点报告名时，壳用同一份 Cookie 自己把 PDF 下到 App 私有目录（`getExternalFilesDir()/reports`），再用 `content://com.lyf.app.files/…` 交给系统阅读器。WebView 自己下会丢进「下载」目录且打不开。
- **记住地址**：默认 `http://100.81.23.253:9740`；连不上就显示错误屏让人改地址，或者长按页面空白处 →「换服务器地址」，写进 `SharedPreferences`。

装法：手机浏览器打开 `http://<内网IP>:9740/download` →「下载 APK」→ 允许安装未知来源。**不需要域名，也不需要证书**（`usesCleartextTraffic="true"` 明文直连），代价是只能在同一个局域网里用；要跨网用，还是得走 §6 那条隧道/域名。

构建（不装 Gradle，直接用 SDK 自带的工具链）：

```powershell
python repo\tools\build_apk.py      # → app\dist\lyf.apk（约 28 KB）
python repo\tools\make_icon.py      # 换图标时跑一遍，顺带刷新网页版图标
```

- 流程：`aapt2 compile/link` → `javac -source 8 -target 8` → `d8` → `zipalign` → `apksigner`（v2/v3 签名）。
- **两个硬坑**：① aapt2 在 Windows 上打不开含中文的路径（本仓库是 `F:\deepseek-harness\华为ICT`），脚本先把源码暂存到 `C:\Android\build\lyf` 再编；② build-tools **34.0.0 的 d8（R8 8.2.2）**读我们的匿名内部类会崩（`NullPointerException: String.length() …`），**35.0.0** 正常，脚本按版本号取最高的那个。
- 签名：`C:\Android\keystore\lyf-debug.keystore`（首次自动生成，口令都是 `android`）。**换了 keystore，旧包就不能覆盖安装**，只能卸载重装——真发布前把它定下来、备份好。
- 壳里的分派逻辑：`shouldOverrideUrlLoading` 里 `/api/report` 拦成下载、`base` 之外的链接交给系统浏览器、`blob:`/`data:` 交回 WebView。`target="_blank"` 在 `setSupportMultipleWindows(false)` 下走的是同一个回调，不会漏。
- 环境：Android SDK 在 `C:\Android\sdk`（`build-tools;35.0.0`、`platforms;android-34`、`platform-tools`），JDK 用 `C:\Program Files\Java\jdk-22`。`sdkmanager --licenses` 在管道里喂 `y` 不生效，license 文件是手写进 `C:\Android\sdk\licenses\` 的。

## 3. 四个屏

| 屏 | 做什么 | 依赖接口 |
| --- | --- | --- |
| 对话 | 输入一句话 → 流式看回答 + 工具轨迹；可填受试者编号把这次评估记进账本 | `POST /api/chat` |
| 素材 | 选本地视频上传 → 「让智能体质检」 | `POST /api/upload` → `POST /api/chat`（把落盘路径原样写进提问） |
| 随访 | 按受试者编号查时间线；看谁到期 | `GET /api/history`、`GET /api/due` |
| 报告 | 列本机报告，点开下载 | `GET /api/reports`、`GET /api/report` |

上传后前端只拿到服务器本地路径（如 `E:\...\media_share\uploads\20261207_232521_0f43e2.mp4`）。质检时必须把这个路径写进提问——智能体的媒体工具读的是**服务器本地文件**，不是浏览器的文件对象。

## 4. 启动

```powershell
# 前台调试
C:\Python313\python.exe repo\app\server.py --port 9740

# 正式：与其它服务一起常驻（看门狗第 9 条）
E:\study\3u\ICT\启动Nexent.bat
```

- 端口：`9740`（可用 `--port` 或环境变量 `LYF_APP_PORT` 覆盖）。
- 北向：`NEXENT_BASE`（默认 `http://127.0.0.1:3300`）、`LYF_AGENT_NAME`（默认 `yaoheng_assess`）。
- Key：`NEXENT_API_KEY`，未设时读 `%TEMP%\nexent_api_key.txt`。
- 账本：`LYF_HISTORY_DB` 可指向另一份 `history.db`，默认 `mcp_server/data/history.db`。
- 对话留痕：每次 `/api/chat` 往 `app/data/chat_log.jsonl` 追加一行（问题摘要、工具名、耗时、字数、账号），**不落正文**。
- 账号与会话：`LYF_ACCOUNTS` 指向账号文件（默认 `app/data/accounts.json`）；`LYF_APP_SECRET` 固定会话密钥（默认自动生成并存 `app/data/app_secret.txt`）；`LYF_APP_DATA` 换个数据目录。
- 限流与配额：`LYF_CHAT_PER_MIN`（4）、`LYF_CHAT_CONCURRENT`（1）、`LYF_UPLOAD_PER_MIN`（6）、`LYF_UPLOAD_PER_HOUR`（40）、`LYF_UPLOAD_DAILY_MB`（500）、`LYF_MIN_FREE_GB`（3）；设 0 表示该条不限制。
- 安卓包：`python repo\tools\build_apk.py` 出 `app/dist/lyf.apk`（随 `mirror_to_deploy.py` 一起进部署目录，`/apk/lyf.apk` 就发它）。App 里的默认后端地址是 `MainActivity.DEFAULT_BASE`，换机器改这一行再重打。

## 5. 验收记录（2026-12-07，本机）

| 项 | 结果 |
| --- | --- |
| `/api/health`（部署副本） | `reports 609`、`ledger_records 3`、`key_present true` |
| `/api/chat` 流式 | 200，54.5 s，237 个事件，工具轨迹 `search_memory → assess_exercise → query_criteria` |
| `/api/upload` | 201，落盘并返回 `kind: video` |
| `/api/history?subject_id=sc-probe` | 2 条记录，17 项差值，`median_interval_days 1` |
| `/api/due` | `interval_days 14`，`counts.total 2`，`ok 2` |
| `/api/report?name=...pdf` | 200，`application/pdf`，148,718 B |
| `/api/chat` 再验（2026-12-08） | 200，38.9 s，239 事件，10 次工具（`assess_exercise` ×3），1,726 字，`conversation_id = 486` |
| 越界路径 | `../mcp_server/server.py` → 404 |
| 静态资源 | `/`、`/app.js`、`/manifest.webmanifest`、`/sw.js`、`/icons/icon-192.png` 全 200 |
| 未登录访问 `/api/reports` | 401，提示用邀请码登录 |
| 错码 / 5 次连错 | 401 / 429（2026-12-08，`auth_smoke.py` 19 条断言全过） |
| 康复师码登录 | 200，`subjects ["sub-C03","sub-T09"]`；别人编号查时间线 403 |
| 报告越权 | 非名下报告 403，无归属报告仅 admin 可取 |
| 上传第 7 次（2026-12-08 实机） | 429，`Retry-After: 60`，文案「上传太频繁（每分钟最多 6 个）」 |
| 限流与配额 | `limits_smoke.py` 11/11：429×3、507、并发闸门、释放后可再问 |
| APK 构建（2026-12-08） | `build_apk.py` 成功：28.5 KB，`minSdk 24` / `targetSdk 34`，v2 + v3 签名，label「聊愈有方」 |
| `/download`、`/apk/lyf.apk` | 200；下载到手 29,139 B，sha256 与 `app/dist/lyf.apk` 一致；下载页按 `Host` 拼出 `http://100.81.23.253:9740/apk/lyf.apk` |
| 真机安装与首启 | **未验**（宿主机没有连着手机，也没装模拟器）：壳在真机上的首次启动、文件选择、PDF 打开都要人工过一遍 |

## 6. 上线前还剩的一件事

1. **语音替代方案。** 浏览器自带的语音输入依赖安全上下文；在纯 HTTP 下要换成「先录音上传 → 服务端调 STT（9710 ws 中转 → `qwen-audio-3.1-realtime-plus`）」。安卓壳可以给 `RECORD_AUDIO` 与 `getUserMedia`，没证书也能录，所以这条比走浏览器更顺。

（「真域名 + 受信任证书」只在**手机走浏览器**时才必须——PWA 的 service worker、麦克风都要求安全上下文。现在装 APK 壳，明文 HTTP 直连内网 IP 就够用；哪天要跨网/给别人用，再按下面的老办法补：域名 + DNS-01 证书（lego + Caddy `reverse_proxy 127.0.0.1:9740`），或 Cloudflare Tunnel / Tailscale Funnel 做出站隧道。）

（报告鉴权 2026-12-08 补上，见 §2.2，`auth_smoke.py` 19 条断言；上传限流与配额同日补上，见 §2.3，`limits_smoke.py` 11 条断言；安卓壳同日补上，见 §2.4。）

## 7. 不做什么

- 不做注册/找回密码/短信：只用邀请码，管理员在 `accounts.json` 里发与撤（见 §2.2）。
- 不上应用商店、不做自动更新：APK 从 `/download` 下，改版就重下；换服务器地址靠长按菜单，不重装。
- 不做离线评估：service worker 只缓存壳（`/`、`/app.js`、`/styles.css`），对话与报告必须联网——缓存一份旧报告比没有报告更危险。
- 不在前端算任何指标：所有数值都来自工具返回，前端只负责显示。