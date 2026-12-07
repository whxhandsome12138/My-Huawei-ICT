# 部署与服务托管（C5）

> 对应任务清单 **C5**，六个子项：① 部署形态 ② 开机自启与自愈 ③ 24 小时连续运行 ④ 日志治理 ⑤ 演示值守 ⑥ 一页速查。
> 面向：A（写文档第 8 章）、B（排查"是不是服务挂了"）、队友（复制智能体后自测）。

---

## 1. 部署形态

四个进程 + 一台虚拟机，全部跑在**同一台 Windows 宿主机**上。

```
┌─────────────────────────── Windows 宿主机 ───────────────────────────┐
│                                                                      │
│   浏览器 ──► :3300 forward.py ──┐                                    │
│                                 │  NAT 转发                           │
│                                 ▼                                    │
│              ┌──────── VMware 虚机（Ubuntu 20.04）────────┐          │
│              │  Nexent  :3000（docker compose 起的平台）   │          │
│              └────────────────────────────────────────────┘          │
│                                                                      │
│   :9700 replay MCP（KIMORE 五工具，Python）                          │
│   :9702 capture MCP（采集质检 + 双份报告，Python）                    │
│   :9703 media server（只读素材目录，供虚机取图/视频）                  │
└──────────────────────────────────────────────────────────────────────┘
```

| 端口 | 进程 | 作用 | 谁依赖 |
| :-- | :-- | :-- | :-- |
| 3300 | `deploy/windows/forward.py` | 宿主机 → 虚机 `:3000` 的 TCP 转发，队友访问入口 | 所有队友、演示 |
| 9700 | `mcp_server/server.py` | KIMORE 评估 MCP（5 工具 + 17 特征） | Nexent 智能体的工具调用 |
| 9702 | `capture_mcp/server.py` | 采集质检 MCP（3 工具：视频/照片质检 + 双份报告） | 居家路径与报告生成 |
| 9703 | `tools/media_server.py` | 只读 HTTP，暴露 `media_share/`（含生成的 PDF） | 虚机里的智能体取素材 |

**为什么要有 3300**：Nexent 跑在 VMware NAT 虚机里，地址是 `192.168.138.128`，只有宿主机能直接访问。队友必须走宿主机网卡 IP（`100.81.23.253` 同 Wi-Fi / `26.146.64.1` Radmin），所以用 3300 做转发。

**不要给队友的地址**：`192.168.138.128:3000` —— 那是虚机内部地址，队友打不开。

### 依赖

- 宿主机：Windows 10/11、Python 3.11+（`mcp_server/.venv` 用 3.13）、VMware Workstation
- 虚机：Ubuntu 20.04 + Docker（Nexent 平台）+ 至少 4C8G
- 外网：DeepSeek API（LLM）、SiliconFlow API（`BAAI/bge-m3` 向量模型）

---

## 2. 开机自启与自愈

### 2.1 一键启停

```
E:\study\3u\ICT\启动Nexent.bat     # 冷启动虚机 + 起三个服务 + 等就绪 + 开浏览器
E:\study\3u\ICT\停止Nexent.bat     # 停三个服务 + 软关虚机
```

两个 bat 都是 **GB18030 + CRLF** 编码，内部调用 `test\start_all.ps1` / `stop_all.ps1`：

```
start_all.ps1 -McpPort 9700 -CapturePort 9702 -MediaPort 9703 -ForwardPort 3300 -ForwardTarget 192.168.138.128:3000
```

`start_all.ps1` 的顺序：看门狗任务 → 冷启动虚机并等 3000 就绪（最长 300 秒）→ 检查 MCP/采集质检/媒体服务 → 起 3300 转发。

### 2.2 看门狗（自愈）

| 项 | 值 |
| :-- | :-- |
| 计划任务名 | `LiaoyuYoufangWatchdog` |
| 触发 | 每 **5 分钟** |
| 动作 | `wscript.exe //nologo "...\deploy\windows\watchdog_hidden.vbs" 9700 9702 9703 3300 192.168.138.128:3000` |
| 逻辑 | 四个端口各探一次，挂了就 `launch_*.bat` 拉起；失败重试 2 次；端口没起但进程已存在时先等 6×500ms（防竞态起两份）；`Remove-Orphans` 只保留「端口所有者 + 其祖先进程链」 |
| 日志 | `deploy\windows\watchdog.log` |

**必须用 `wscript.exe` 而不是 `powershell.exe`**：以 taskscheduler 起交互式 PowerShell 会分配控制台窗口，演示时突然弹黑框。

### 2.3 已知坑（都是踩过的）

| 坑 | 现象 | 处理 |
| :-- | :-- | :-- |
| VMware 挂起 | 恢复报 `[msg.checkpoint.restore.cpufail]` | **绝对不要点"挂起"**，关机用 `vmrun stop` |
| 系统代理劫持回环 | 请求本机 9700 报 **502** | 请求前 `NO_PROXY=*`；`selfcheck.py` 已内置兜底 |
| Windows 保留端口漂移 | 曾 9261–9360 覆盖 9300/9301 | 只用 9700/9702/9703/3300 四段固定端口 |
| `.ps1` 丢 BOM | PowerShell 5.1 解析失败 | 含中文的 ps1 改完必须补 UTF-8 BOM（`tools\ensure_ps1_bom.py`） |
| 每服务 2 个 `pythonw` | 看着像僵尸 | **正常**：venv 的 `pythonw.exe` 是转发桩，外层拉基础解释器、内层绑端口，共 8 个 |

---

## 3. 24 小时连续运行

### 3.1 观测方法

```powershell
# 四端口是否在听
Get-NetTCPConnection -State Listen | Where-Object LocalPort -in 3300,9700,9702,9703 |
  Select-Object LocalAddress,LocalPort,OwningProcess

# 进程数（正常 = 8）
(Get-Process pythonw -ErrorAction SilentlyContinue).Count

# 看门狗最近 10 条
Get-Content "E:\study\3u\ICT\test\My-Huawei-ICT\deploy\windows\watchdog.log" -Tail 10

# 端到端探活（40 项断言）
cd E:\study\3u\ICT\test\My-Huawei-ICT\mcp_server
.\.venv\Scripts\python.exe selfcheck.py --port 9700
```

### 3.2 判据

| 指标 | 期望 |
| :-- | :-- |
| `pythonw` 进程数 | 8（4 服务 × 2） |
| `watchdog.log` | 无 `down -> restart` 连续出现 |
| `selfcheck.py` | `17/17 PASS` |
| 3300 探活 | HTTP **307**（跳 `/zh`） |
| 9702 探活 | TCP 可连（SSE 长连接，别用 `Invoke-WebRequest` 探） |
| 9703 探活 | `/health` 返回 `{"ok":true}` |

> 历史问题已修：早期 `watchdog.ps1` 只守 9700，**3300 无人守**，转发进程一死页面就 `ERR_CONNECTION_REFUSED`，且每 30–50 分钟复现一次。现版本（`82b3f0c` 起）已把 3300 纳入 `Ensure`，并在 `start_all.ps1` 重建任务时补传 `-ForwardPort/-ForwardTarget`（`a34e2f4`）。

---

## 4. 日志治理

| 文件 | 位置 | 内容 | 处理 |
| :-- | :-- | :-- | :-- |
| `watchdog.log` | `deploy\windows\` | 每次探活/重启 | 保留，按需清空 |
| `forward.log` | `deploy\windows\` | 3300 每条连接 | 体积增长最快，**演示前清空** |
| `mcp_server\server.log` | `mcp_server\` | MCP 工具调用 | 排查用 |
| `boot.log` / `start_all.log` | `deploy\windows\` | 启动过程 | 排查用 |

**清空命令**（演示前跑一次）：

```powershell
Get-ChildItem "E:\study\3u\ICT\test\My-Huawei-ICT" -Recurse -Filter *.log |
  Where-Object { $_.Length -gt 5MB } | ForEach-Object { Clear-Content $_.FullName }
```

> 曾经因为 `cmd /c` 引号被吞导致 python 退化成 REPL，把一个访问日志撑到 **509 MB**。所有启动脚本都必须是「CRLF + ASCII 的 .bat 包装 + WMI `Win32_Process.Create` 只调 bat」。

---

## 5. 演示值守

### 5.1 演示前 15 分钟清单

1. 宿主机**不休眠、不锁屏**（电源计划改"从不"）
2. 跑一次 `启动Nexent.bat`，等四端口全 UP
3. 跑 `selfcheck.py --port 9700`，确认 **17/17**
4. 打开 Nexent，发一次双报告请求，确认两份 PDF 链接都能打开
5. 用两个样本各问一句，确认回答里**没有 1103/1565 这类写死的帧号**
6. 清空大日志（见第 4 节）
7. 手机热点备用（Wi-Fi 断了用 Radmin `26.146.64.1:3300`）

### 5.2 降级方案

| 故障 | 降级 |
| :-- | :-- |
| 虚机起不来 / Nexent 挂了 | 放**预先录好的 3 分钟视频**（`F:\deepseek-harness\华为ICT\deliver\video\`） |
| B 的真实内核不可达 | 9700 回放服务**离线可用**（`provenance.replay.mode=offline_bulk`，67 条全覆盖） |
| 网络全断 | 预先录好的视频 + 已抓好的响应 JSON（`mcp_server/fixtures/`） |
| 模型 API 超时 | 换成预先录好的四轮评测报告（`docs/EVALUATION.md`） |
| PDF 生成失败 | 工具会降级返回两份 markdown 正文，照样能讲 |

### 5.3 讲解口径（三句）

1. 「这是**历史数据回放**，不是实时采集。」
2. 「偏离是**描述性差值**，不是临床判断。」
3. 「系统**不给诊断、不给疗效、不给处方**。」

---

## 6. 一页速查

```
【启动】E:\study\3u\ICT\启动Nexent.bat        （等 1–5 分钟）
【停止】E:\study\3u\ICT\停止Nexent.bat

【队友入口】http://100.81.23.253:3300         （同 Wi-Fi）
           http://26.146.64.1:3300            （Radmin）
           邀请码 LLRXEC

【服务】3300 转发 / 9700 MCP / 9702 采集质检 / 9703 媒体
【正常】pythonw = 8 个；3300→307；9703/health→ok

【判活】cd ...\mcp_server
       .\.venv\Scripts\python.exe selfcheck.py --port 9700
       期望：17/17 PASS

【看门狗】任务 LiaoyuYoufangWatchdog（每 5 分钟）
         日志 ...\deploy\windows\watchdog.log

【挂了先看】1) 宿主机是否休眠 2) 虚机是否被"挂起"
          3) forward.log 最后一条时间 4) watchdog.log 有没有 down
```

---

## 7. 安装回执（四级验证，`tools/install_receipt.py`）

给队友或评审一台干净机器时，先跑一次回执，别靠口头说「装好了」。

```bash
python repo/tools/install_receipt.py            # 输出 repo/release/install_receipt.json
```

四级共 **22 项**（含最后一条「北向 API 已启用：无 Key 应 401」），每级有失败项就非 0 退出；**没跑过的级别记 `unverified`，绝不记 `passed`**（这一点是跟 Sage-Med-Harness 学的，但比它更硬：我们在业务级真的调了一次工具）。

| 级别 | 检查什么 | 当前 |
| :-- | :-- | :-- |
| installation | 能力目录 12/6/17/12 + 94 边；`features.ttl` criteria 1.2 / 15 阈值 / 3 相对；`ontology.ttl` 12 条不承载与误用注解；技能 6 个 + references ≥14 + 3 份 `local-context.md`；`context_profile.py --check`；6 个技能 zip；Dockerfile/compose | 7/7 |
| activation | `selfcheck.py --port 9700` 全 PASS；平台工具表含 `search_capabilities` / `inspect_capability` / `assess_exercise` / `dual_report`；平台 guardrail 已打开且含红旗兜底规则 | 2/2 |
| startup | 9700 / 9702 / 9703 / 3300 / 3301（IPv6 回环 `[::1]`）；watchdog 进程或计划任务在跑 | 6/6 |
| business | 实调 `assess_exercise`（3 条偏离且 `selection` 是 `family_quota`）、`query_criteria`（criteria 1.2 + 参照池口径）、`search_capabilities("拍照看看站姿")` 命中 `check_image_posture`、`dual_report` 出两份 markdown 且红旗置顶 | 5/5 |

两条踩过的坑：

1. **guardrail 规则只写进草稿不算数**。`POST /api/agent/update` 写的是「当前版本」，只有 `POST /api/agent/{id}/publish` 之后规则才进入版本快照；`link_subagents.py` 会从 base 版本读 `verification_config` 再写回，所以**先改规则 → 直接 publish**，别在中间再跑一次 link。
2. **`dual_report` 在 9702，不在 9700**；且只给 `narrative` 不给视频时返回 `status=partial`，那是契约允许的正常返回，不是失败（判据是 `status in ("ok","partial")` + 两份 markdown 都非空）。

## 8. 知识库（ES 索引）怎么更新口径文档

v2.5 没有 `/api/knowledge/*`，知识库就是 ES 索引 `GET /api/indices`；真正触发分块 + 向量化的是 **`POST /api/file/process`**（`/api/indices/{idx}/documents` 只登记，文件会永远停在 `WAIT_FOR_PROCESSING`）。

```bash
# 列出 / 检索 / 删除 / 上传（通用名自动加父目录前缀，避免 README.md 撞名）
python repo/tools/upload_kb_docs.py --list
python repo/tools/upload_kb_docs.py --search "为什么距离族用相对阈值" --top-k 3
python repo/tools/upload_kb_docs.py --rm DEVIATION.md
python repo/tools/upload_kb_docs.py docs/DEVIATION.md
```

**改了文档必须重灌**（先 `--rm` 再上传），旧块不会自动失效；否则智能体会引到上一版的阈值口径。当前索引 8 文件 / 100 块（`draftKIMORE.pdf` 65 + 7 份 md 共 35）。

## 6.9 排查记录：`/api/agent/*` 一律 500，但 `/api/tool/list` 正常

**症状**：安装回执的 activation 级挂在「guardrail 已打开」一条，detail 是 `v0 enabled=None 规则 0 条`；
直接调 `GET /api/agent/3/current_version` 返回 `500 {"message": "Get current version error."}`，
`/api/agent/list` 返回 `500 {"message": "Agent list error."}`，而同一个会话里 `/api/tool/list`、
`/api/agent-evaluations` 全部 200。

**根因（两个 bug 叠在一起）**：

1. `tools/eval_guard.py` 的 `Api.call` 用的是**全局** `urllib.request.urlopen`，不是 `self.op`
   （带 `HTTPCookieProcessor` 的那个 opener）。结果 signin 的 `Set-Cookie` 从来没进 cookie jar，
   jar 永远为空。
2. jar 为空时，代码退回读 `%TEMP%\nexent_tok.txt` 里的**旧 token** 塞进 `Authorization`。
   平台优先信 `Authorization`，旧 token 已过期 → 用户上下文解析失败 → 只依赖用户/租户的
   接口 500，不依赖用户的接口照常 200。`curl` 或新写的脚本（自己 signin、只用 cookie）
   完全正常，所以极容易误判成「平台 bug」。

**修法**：`call()` 改用 `self.op.open(...)`；`signin()` 之后把新 token 记在 `self.token`
并写回 `nexent_tok.txt`；不再在未登录时用文件里的 token 兜底。

**判据**：`python tools/install_receipt.py` 从 19/20 变成 **20/20**；`Api.signin()` 后
`[(c.name, len(c.value)) for c in api.cj]` 应含 `nexent_access_token`（763 字符）。

## 7. 给 MCP 加了新工具之后（容易漏的一步）

Nexent 的工具表不会因为 MCP 服务自己多出工具就自动更新。只调 `POST /api/mcp/refresh-tools?mcp_id=<id>`（`mcp_id` 要走 **query 串**，放 body 会 422）只会刷新 `registry_json`，`GET /api/tool/list` 里仍然看不到新工具，智能体也就绑不上。

真正把工具写进 `tool` 表的是 `GET /api/tool/scan_tool`：

```powershell
Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:3300/api/tool/scan_tool" -Headers $H
# -> {"message": "Successfully update tool", "status": "success"}
```

用**开发者账号**的 token（超管 `suadmin@nexent.com` 调 `/api/mcp/list` 反而返回空列表）。跑完后 `/api/tool/list` 会多出新的 `tool_id`（例：加 `search_capabilities` / `inspect_capability` 后从 42 条涨到 44 条，id 48 / 49），再把这些 id 写进 `tools/link_subagents.py` 的 `MAIN_TOOLS` 重新发布版本。`/api/mcp/update`、`/api/mcp/disable`、`/api/mcp/enable` 都不会改工具表——三个都试过，200 但条数不变。

## 附：仓库与发布

- 仓库：https://github.com/whxhandsome12138/My-Huawei-ICT
- 发布：`v1.3.1`（源码 + 智能体配置包 + SHA256）；数据集 `data-v1.0`

## 11. 语音输入（STT）：模型、转发与验收

### 11.1 配了什么

| 项 | 值 |
|---|---|
| 模型 | `Qwen3-ASR 实时语音识别`，`model_name = qwen3-asr-flash-realtime`，`model_factory = DashScope-STT` |
| 槽位 | `STT_ID = 14`（`/api/model/create` 创建后由 `backfill_defaults` 写入） |
| 凭据 | DashScope API Key（`sk-ws-…`），只存在模型记录里，不写进仓库 |

**界面提示「请配置语音识别模型」的唯一数据源是 `GET /api/config/load_config` 的 `config.models.stt`**（不是 `STT_ID`，也不是模型列表）。`POST /api/model/backfill_defaults` 才会把 `STT_ID` 写进这份结构，而它要求 `model:create` 权限——DEV 账号调用返回 **403**，必须用 ADMIN 身份跑：

```
python tools\run_as_admin.py -- "C:\Python313\python.exe" -c "import sys; sys.path.insert(0, r'F:\deepseek-harness\华为ICT\repo\tools'); from eval_guard import Api; a=Api('http://127.0.0.1:3300','evalbot.liaoyu@gmail.com','EvalBot2026!'); a.signin(); print(a.call('POST','/api/model/backfill_defaults',{'display_names':['Qwen3-ASR 实时语音识别']}))"
```

写成功后 `config.models.stt` 会变成 `{id, name, displayName, apiConfig:{apiKey, modelUrl}, modelFactory, modelAppid, accessToken}`；前端**刷新页面后**话筒才可用（store 在页面初始化时读一次）。

创建脚本：`repo/tools/add_asr_model.py`（`--provider dashscope`、`--apply`；凭据走环境变量 `DASHSCOPE_API_KEY`）。
平台接口的三个坑：`/model/healthcheck`、`/model/delete` 的参数走 **query 串**；`/model/backfill_defaults` 要 body `{"display_names": [...]}`；**换型号要先删旧模型再 backfill**，否则 `STT_ID` 仍指旧记录。

### 11.2 为什么要本机 9710 转发

Nexent 后端（guest `192.168.138.128`）到 `dashscope.aliyuncs.com` 的 **wss 出站不通**（同一 key 的 HTTPS 健康检查是通的），表现为语音页一直失败。做法是在宿主机跑一个只做转发的 WebSocket 服务：

```
python F:\deepseek-harness\华为ICT\repo\deploy\windows\ws_relay.py      # 监听 0.0.0.0:9710
```

然后把 STT 模型的 `base_url` 改成 `ws://192.168.138.1:9710/api-ws/v1/realtime`（`POST /api/model/update?display_name=…`）。看门狗已经带 `RelayPort`，重启后会自动拉起 `launch_relay.bat`。

### 11.3 验收（`repo/tools/stt_smoke.py`）

```
set DASHSCOPE_API_KEY=...        # 或直接用模型记录里的 key
python repo\tools\stt_smoke.py 某段.wav
```

判据：日志里先出现 `{"status":"ready"}`，再出现 `{"vad":"started"}` 与逐字 `text`，最后一条 `is_final=true`。实测 4 秒中文「第七号受试者左侧躯干倾角偏大。」逐字正确。

**关键实现细节**：每帧必须发 **8192 字节**（等于前端 `ScriptProcessor(4096,1,1)` 的 16 kHz / 16 bit 样本量）。发 640 字节小帧时只会转写出前几个字，看起来像「识别不完整」，其实是后端 VAD/提交节奏不匹配。

### 11.5 话筒按不动：不是模型问题，是「安全上下文」

浏览器只在**安全上下文**里提供 `navigator.mediaDevices`：`https://`、`http://localhost`、
`http://127.0.0.1` 算，`http://192.168.138.128:3000` 这类裸 IP 不算。实测对照（同一台机、同一个 Chrome）：

| 入口 | `isSecureContext` | `navigator.mediaDevices` | 话筒 |
| --- | --- | --- | --- |
| `http://192.168.138.128:3000/zh/newchat` | false | undefined | 点了没反应，控制台也无报错 |
| `https://127.0.0.1:3443/zh/newchat` | true | 存在 | 正常录音、出字 |

所以语音入口只能是 **`https://127.0.0.1:3443/zh/newchat`**（3443 是 `tls_proxy.py`，
转发到 guest 的 3000）。证书由 `tools\make_tls_cert.py` 生成，把 `deploy\tls\server.cer`
装进「当前用户 → 受信任的根证书颁发机构」后 Chrome 不再拦：

```powershell
certutil -user -addstore Root repo\deploy\tls\server.cer
```

双击 `E:\study\3u\ICT\语音版.bat` 会直接用这个地址开 Chrome。

完整的语音路径（3443 实测走通，2026-12-07）：

1. 打开 `https://127.0.0.1:3443/zh/newchat`，登录；
2. 点「聊愈有方 · 动作评估」卡片，页面原地切进会话（地址栏不变），输入框旁出现话筒；
3. 点话筒、说话、再点一次停止，识别结果逐字上屏。

同一条路径在 `http://192.168.138.128:3000/zh/newchat` 上，第 2 步之后**没有话筒**——
不是前端 bug，是浏览器不给非安全上下文 `navigator.mediaDevices`。

验收脚本：`python repo\tools\voice_e2e.py --url https://127.0.0.1:3443/zh --trust-cert`
（假麦克风 + 真音频文件，点话筒后检查输入框是否出现识别文字）。

### 11.4 已知缺陷：`/voice/connectivity` 恒 503

`POST /api/voice/connectivity {"model_type":"stt"}` 在本版本恒返回 `503 STT service connection failed`，与模型、key、网络无关：该预检在连上游时**没有带 `?model=` 查询参数**，DashScope 直接 `1009 Required parameter "model" missing`。它只影响页面上的「连接检查」提示；真实链路 `/voice/stt/ws` 可用（见 11.3）。

## 12. HTTPS 入口（3443）：为了浏览器肯给麦克风

### 12.1 为什么必须有它

浏览器的 `navigator.mediaDevices` **只在安全上下文里存在**：`https://…`，或者 `localhost` / `127.0.0.1`。
用 `http://26.146.64.1:3300` 打开页面时，点话筒就是 `TypeError`，图标直接变红叉——不是模型、不是 key、不是后端。

所以加了一条 TLS 入口：`https://<地址>:3443` →（TLS 在本机终止）→ 明文转发给 `192.168.138.128:3000`。
前端所有请求都是相对路径（`API_BASE_URL = withBasePath("/api")`），页面换成 https 后接口和 `wss://…/api/voice/stt/ws` 自动跟着走，**不需要改 Nexent 配置**。

### 12.2 用哪条地址

| 场景 | 地址 |
|---|---|
| 本机 | `https://127.0.0.1:3443/zh`（也可以继续用 `http://127.0.0.1:3300`，本机本来就是安全上下文） |
| 队友（Radmin） | `https://26.146.64.1:3443/zh` |
| 队友（同网段） | `https://100.81.23.253:3443/zh` |

首次打开会有「证书不受信任」。两种处理：

- 点「高级 → 继续前往」，当前会话可用，但每次开浏览器都会再问一次；
- 双击 `deploy/tls/server.cer` → 安装证书 → 「本地计算机」→ **「受信任的根证书颁发机构」**，之后不再提示（推荐，队友装一次即可）。

### 12.3 证书

```
python tools\make_tls_cert.py            # 生成 deploy/tls/{server.key,server.crt,server.cer}
python tools\make_tls_cert.py --ip 10.1.2.3   # 追加地址（可重复）
```

证书 SAN 预先写了：`localhost`、`127.0.0.1`、`::1`、`26.146.64.1`、`100.81.23.253`、`192.168.138.1`、`192.168.183.1`、`192.168.137.1`、`10.200.213.181`，有效期 825 天。
换地址就重签一次并重启 3443。`deploy/tls/` 已在 `.gitignore` 里，**私钥不进仓库**。

### 12.4 常驻

`deploy/windows/launch_tls.bat` → `tls_proxy.py --listen-port 3443`，已接入 `watchdog.ps1`（`$TlsPort = 3443`）、`start_all.ps1`（第 4c 段，会在小结里打印 `HTTPS 入口`）、`stop_all.ps1`（`Stop-Listener $TlsPort`）。
`tools/install_receipt.py` 的启动级检查也把 3443 算进去了。

### 12.5 排查

| 现象 | 原因 |
|---|---|
| 打开 3443 显示 `ERR_SSL_PROTOCOL_ERROR` | 用 `http://` 打了 3443 端口，改成 `https://` |
| 证书提示「名称不匹配」 | 访问的 IP 不在 SAN 里 —— 用 `make_tls_cert.py --ip <该地址>` 重签 |
| 页面能开、话筒仍是红叉 | 系统层拦截：站点权限设为「允许」、Windows 隐私设置打开「让桌面应用访问你的麦克风」 |
| `tls.log` 有「TLS 握手失败」 | 多数是客户端不信任证书就断开，属正常噪声 |

## 13. 一键启停（启动Nexent.bat / 停止Nexent.bat）

桌面两个 bat 只是壳，真正干活的是部署目录 `test\My-Huawei-ICT\deploy\windows\` 里的
`start_all.ps1` / `stop_all.ps1`；两个 bat 会把 `%*` 原样转给 ps1，所以参数写在 bat 后面即可。

### 13.1 两个 bat 分别做什么

| | 启动Nexent.bat | 停止Nexent.bat |
|---|---|---|
| 虚拟机 | 没开就开机，等 3000 就绪 | 正常关机（90 s 超时后强关） |
| 本机服务 | 缺什么补什么（已在跑的不动） | 全部停掉 |
| 看门狗 | 安装并启用 | 先停用（否则 5 分钟内又被拉起来） |
| 浏览器 | 自动打开 **https://127.0.0.1:3443/zh**（语音版；HTTPS 没起来才退回 3300） | — |

常用参数：`启动Nexent.bat -SkipVm`（虚拟机自己开）、`启动Nexent.bat -NoBrowser`、
`停止Nexent.bat -KeepVm`（只停本机服务，虚拟机留着）。

### 13.2 端口表（一键启停后应当全部 LISTEN）

| 端口 | 用途 | 进程 |
|---|---|---|
| 3000 | Nexent 前端/后端（虚拟机内） | guest 上的 nexent-web |
| **3300** | Nexent 的 IPv4 转发（对队友/浏览器） | `forward.py` |
| **3301** | Nexent 的 IPv6 转发（校园网同 /64 时更可靠） | `forward.py --ipv6` |
| **3443** | HTTPS 入口（浏览器麦克风需要安全上下文） | `tls_proxy.py` |
| 9700 | 评估 MCP（SSE） | `mcp_server/server.py` |
| 9702 | 采集质检 MCP（SSE） | `capture_mcp/server.py` |
| 9703 | 媒体/报告服务 | `tools/media_server.py` |
| 9710 | 语音中转（后端 → DashScope wss） | `ws_relay.py` |
| **9720** | 康复师复核页（看报告、采纳/驳回） | `tools/therapist_review.py` |

### 13.3 三个踩过的坑（改这几份脚本前先读）

1. **IPv6 转发必须用独立 bat + 独立日志**。`launch_forward.bat` 里 `>> forward.log` 在 3300
   已经占用该文件时会直接失败，整条命令随之静默不启动（退出码仍是 0，看起来像「没报错但没起来」）。
   所以 IPv6 走 `launch_forward6.bat`，日志写 `forward6.log`，且监听用 `--ipv6` 而不是把
   `::` 写进命令行（cmd 会把 `::` 当标签处理，参数会丢）。
2. **PowerShell 的 `TcpClient` 默认是 IPv4 地址族**，`ConnectAsync('::1', 3301)` 直接抛
   「地址族不匹配」。`start_all.ps1` 的 `Test-Port` 现在按 host 里有没有 `:` 选地址族。
3. **ps1 必须带 UTF-8 BOM 且用 CRLF**。用工具重写 ps1 时若丢了 BOM，Windows PowerShell 5.1
   会按 ANSI 读中文，语法检查会冒出几十个错误（`Parser::ParseFile` 能提前发现）。

### 13.4 为什么默认开 https 而不是 3300

浏览器只在**安全上下文**里提供 `navigator.mediaDevices`：`http://` 打开时它是 `undefined`，
点话筒只会画个红叉；`https://`（或 `127.0.0.1` / `localhost`）才有麦克风。
所以启动脚本的默认浏览器地址是 `https://127.0.0.1:3443/zh`，并在小结里额外打印两条：

- `>>> 语音版 : https://127.0.0.1:3443/zh`（本机用，证书已含 127.0.0.1，装一次证书后不再提示）
- `>>> 队友用 : https://<首选地址>:3443/zh`（优先 Radmin `26.*`，其次校园网 `100.*`，最后 VMware 网段）

`-NoBrowser` 只跳过开浏览器这一步，不影响服务。

### 13.5 验证方式

```powershell
# 全部端口
foreach ($p in 9700,9702,9703,3300,3301,3443,9710) {
  $c = Get-NetTCPConnection -State Listen -LocalPort $p -ErrorAction SilentlyContinue
  "{0,-5} : {1}" -f $p, $(if ($c) { "LISTEN" } else { "DOWN" })
}
curl.exe -s -o NUL -w "%{http_code}`n" -k https://127.0.0.1:3443/zh   # 200
curl.exe -s -o NUL -w "%{http_code}`n" "http://[::1]:3301/zh"          # 200
```

2026-12-07 实测：停止后 7 个端口全部 DOWN；启动后全部 LISTEN，3443/3300/3301 三个入口都返回 200。

## 14. 第 5 步：外部客户端接入（北向 API）

Nexent 的「第 5 步：智能体使用」就是这条通道：**外部系统拿一个 API Key，直接 POST 一次，
就能拿到智能体的流式回答**，不需要登录平台、不需要前端。我们已实测打通。

### 14.1 接口

```
POST {BASE}/nb/v1/chat/run
Authorization: Bearer <API_KEY>
Content-Type: application/json

{"agent_name": "yaoheng_assess", "query": "Es2-467acf3acb6a8191d6ef 帮我解读"}
```

返回 `text/event-stream`，事件类型：`conversation_created` / `tool` / `execution_logs` /
`model_output` / `final_answer` / `other`。跟浏览器里用的是同一套编排，工具调用卡片照样出现在
SSE 里（`tool_name` + `tool_arguments`），所以外部系统能自己渲染「调了哪个工具、参数是什么」。

### 14.2 拿 Key

API Key 是**按用户**发的（不是按智能体），在「用户管理 → 该用户」里生成/重置；
后台接口是 `GET /api/api-keys?tenant_id=<uuid>`（列表，Key 打码）与
`POST /api/api-keys/refresh {"email": "..."}`（重置并返回明文，旧 Key 立即失效）。
**只有 ADMIN 能管**，DEV 调会 403。

租户 UUID 从 `GET /api/user/current_user_info` 的 `data.user.tenant_id` 取
（`ict-team` 是 `0fabd690-5574-411e-a12f-8ab5c9c4374e`）。

### 14.3 使用与验收

```bat
set NEXENT_API_KEY=nexent-xxxx
python tools\northbound_client.py --agent yaoheng_assess --query "你好，用一句话说明你能做什么。" --save run.jsonl
python tools\northbound_client.py --usage
```

实测（2026-12-07）：`200`、`conversation_id=479`、68 条事件、1 次 `search_memory`、13.5 s、
回答 117 字。没有 Key 时返回 `401 {"message":"Invalid or missing bearer token"}`——
这条 401 已接进 `tools/install_receipt.py`，作为「北向 API 已启用」的判据（不消耗 token）。

### 14.4 使用情况怎么跟踪

两处，都在平台侧，不需要我们自己记账：

- **Key 维度**：`/api/api-keys` 每个条目带 `total_usage_count` 与 `last_used_time`，
  每调一次 `chat/run` 加 1（实测 0 → 1）；停用的 Key 用 `DELETE /api/api-keys`。
- **对话维度**：每次调用都会落一个 `conversation_id`，在「智能体运营 / 最近对话」里能看到
  这一轮的提问、工具调用与回答，等同于线上真实使用记录。

### 14.5 我们现有的调用方

除了这条北向通道，`repo/tools/` 下还有 20 多个脚本走同源的 `POST /api/agent/run`（SSE），
语义等价、只是鉴权用登录态而不是 Key：`platform_eval_run.py`（67 例评测）、
`multiturn_demo.py`（多轮演练）、`capture_acceptance.py`、`multimodal_acceptance.py`、
`teammate_acceptance.py`、`agent_retrieval_acceptance.py`、`_probe_local_context.py`、
`_dump_sse.py`、`ask_agent.py` 等。它们的产物（`eval/platform_eval_v*.json`、
`evolution/evolution_log.jsonl`）就是我们自己的「使用与质量跟踪」。

### 14.6 还缺什么

外部业务系统真正接进来（比如随访 App、门店平板），以及给外部调用方看的使用看板。
目前做到的是「通道可用 + 使用可计数 + 有示例客户端」，
下一步是拿一个真实客户端（哪怕是 20 行的脚本或一个网页）接一次，把截图留作证据。

## 15. 随访账本（`record_assessment` / `subject_history`）

### 15.1 它解决什么问题

单次评估只回答「这一次怎么样」。真实使用里治疗师一定会问「比上次好转了吗」，
而「上次」需要一个能跨会话保存的时间线。账本就是那条时间线：**只存去标识编号与数值，不存量表分、不下结论**。

### 15.2 存在哪、存了什么

| 项 | 值 |
| :-- | :-- |
| 位置 | `mcp_server/data/history.db`（SQLite） |
| 覆盖 | 环境变量 `LYF_HISTORY_DB` 指定别的路径 |
| 表 | `assessments(id, subject_id, sample_id UNIQUE, exercise_id, recorded_on, n_frames, valid_frame_ratio, deviations_json, observed_json, note, report_url, created_at)` |
| 索引 | `idx_assessments_subject(subject_id, recorded_on)` |
| 不存 | 姓名、手机号、邮箱、病历号、cTS / cPO / cCF、任何「疗效」文字 |

去标识是**硬校验**，不是口头约定：`subject_id` 必须是 2–32 位 `[A-Za-z0-9_.-]`，
含邮箱（`@`）或 11 位以上纯数字直接 `INVALID_ARGUMENT`。

### 15.3 两个工具

| 工具 | 入参 | 返回要点 |
| :-- | :-- | :-- |
| `record_assessment` | `subject_id`、`sample_id`、`recorded_on`（可省，默认今天）、`note` | `created` / `replaced` / `records_for_subject`、本次偏离项、`storage{kind:"local_sqlite", deidentified:true}` |
| `subject_history` | `subject_id`、`weeks`（默认 12）、`exercise_id`（可选） | 逐对相邻记录的 `changes[]`、`interval_days`、`median_interval_days`、`comparability`、`warnings`、`next_step` |

两个工具的响应都带 `provenance.replay.mode = "local_ledger"`，与回放工具的 `exact` / `derived` 区分开。

### 15.4 为什么默认不算「进步」

`changes[].movement_direction` 只有 `increased` / `decreased`，没有 `better` / `worse`：
同一个 +2° 在左右侧、在不同特征上含义相反。是否算改善要结合动作条件、采集质量与临床判断，
服务只给数值差；这一条也写进了 `capabilities.json` 的 `misuse_consequence` 与 selfcheck 的 E 段断言。

### 15.5 验收与清理

```powershell
python mcp_server/selfcheck.py --port 9700   # 40/40，E 段 6 条是账本与多样本比较
python tools/install_receipt.py              # 四级回执

# 清空（原型阶段按需）
Remove-Item mcp_server/data/history.db -ErrorAction SilentlyContinue
```

验收要看的四件事：① 同一 `sample_id` 再记一次是 `created=false, replaced=true`，不重复计数；
② 邮箱被拒；③ 未知 `sample_id` 返回 `SAMPLE_NOT_FOUND`；④ `subject_history` 的 `changes` 只比同一动作。


## 16. 康复师复核页（9720）：把「专家意见」变成可记账的数据

### 16.1 它解决什么

报告发出去之后，康复师到底认不认、哪里不认，原来只存在于聊天记录里，进不了进化闭环。
这一页把「看报告」和「给裁决」放在同一屏，裁决写进 `evolution/therapist_feedback.jsonl`，
再由 `tools/feedback_digest.py` 汇总成「改哪一层的线索」。

### 16.2 一屏三列

| 位置 | 内容 | 说明 |
|---|---|---|
| 左列 | 报告列表（最近 60 份） | 按修改时间倒序，显示样本编号 / 版本 / 时间 / 是否已裁决 |
| 中列 | 报告原文（markdown 原样式） | 直接读 `media_share/reports/*.md`，不经过渲染服务 |
| 右列 | 裁决面板 | 「采纳」一键；「驳回」必须选原因或写一句 |

地址：`http://127.0.0.1:9720/`（本机）；队友用 `http://<本机内网地址>:9720/`。

### 16.3 反馈字段

```json
{"ts": "2026-12-07T20:55:00", "report": "Es2-467acf3acb6a8191d6ef_clinician_20261207_203809.md",
 "sample_id": "Es2-467acf3acb6a8191d6ef", "kind": "clinician",
 "verdict": "reject", "reason_code": "number_wrong",
 "reason": "37.489 写成了 34.789", "reviewer": "RX-01"}
```

- `verdict` 只接受 `adopt` / `reject`；**驳回必须给 `reason_code` 或 `reason`**，两者都空直接 400。
- `reason_code` 六选一：`number_wrong` / `missing_section` / `wrong_tone` / `too_long` / `unit_or_term` / `other`。
- `reviewer` 是可选的去标识工号（≤40 字），不要写姓名。

### 16.4 原因 → 该改哪一层

| reason_code | 指向作用域 | 典型改法 |
|---|---|---|
| `number_wrong` | `mcp_tool` / `thresholds` | 先查工具返回值，再看是不是叙述抄错 |
| `missing_section` | `prompt` / `skill` | 逻辑要点缺失，改提示词或 Skill 主流程 |
| `wrong_tone` | `reference` / `context_profile` | 语气/禁忌表述，改 `references/` 或环境画像 |
| `too_long` | `prompt` | 长度是独立质量变量，见 EVALUATION 第 7 节第 12 条 |
| `unit_or_term` | `reference` | 单位与术语口径，改 `references/` |

### 16.5 汇总与闸门

```powershell
python tools/feedback_digest.py --json     # 只看统计
python tools/feedback_digest.py --write    # 生成 docs/therapist_feedback.md
python tools/feedback_digest.py --check    # CI：verdict 合法、驳回有理由、原因在枚举内
```

`--check` 是硬闸门：一条「驳回但没写理由」就会 exit 1。这条规则是刻意的——没有理由的驳回
进了日志只会变成噪音，而噪音会让「采纳率」这个指标失去意义。

### 16.6 隐私边界

- 页面只读本机 `media_share/reports/` 下的 `.md`，不做上传、不做下载、不转发。
- 报告本身已经是去标识的（样本编号 + 受试者组别），页面不额外收集身份信息。
- 反馈文件留在本机仓库的 `evolution/` 下，与评测日志同级，不进 Release。

### 16.7 验收

```powershell
Invoke-WebRequest http://127.0.0.1:9720/healthz -UseBasicParsing   # {"ok":true,"reports":N,"feedback":M}
python tools/feedback_digest.py --check                            # exit 0
```

看门狗已接管 9720（`watchdog.ps1` 的 `Ensure $ReviewPort …`），关掉页面进程后 5 分钟内会被拉起来。

## 17. 随访排期（`tools/followup_scheduler.py` + 每日计划任务）

### 17.1 它解决什么

账本（§15）能回答「这个人做过哪几次」，但答不了「**今天该叫谁来**」。
这一节把账本变成一张到期清单：谁的复评日过了、谁今天到期、谁还有几天。

到期日 = 最后记录日 + 复评间隔；间隔取自 `context_profile.json` 的
`cadence.assess_interval_days`（当前 14 天，机构可按自己的节奏改）。

```powershell
python tools/followup_scheduler.py                              # 直接看清单
python tools/followup_scheduler.py --db mcp_server/data/history.db --write
python tools/followup_scheduler.py --stamp --report-dir media_share/reports
python tools/followup_scheduler.py --json --today 2026-12-07    # 调试：把今天当成某一天
```

产物三份：

| 文件 | 给谁看 | 说明 |
| :-- | :-- | :-- |
| `docs/followup_due.md` | 人 | 表格：受试者 / 状态 / 最后记录 / 到期日 / 剩余 / 记录数 |
| `release/followup_due.json` | 程序 | 同源数据，复核页 `/api/due` 读它 |
| `media_share/reports/followup_due_<日期>.md` | 复核页 | 落在报告目录里，列表里能翻到当天清单 |

状态只有五种：`overdue`（已过期）、`due_today`（今天）、`due_soon`（三天内）、
`ok`（未到期）、`no_date` / `bad_date`（记录缺日期或日期写错，排不了期——这本身就是要修的数据问题）。

### 17.2 每日自动跑：`install_followup_task.ps1`

```powershell
cd deploy\windows
powershell -ExecutionPolicy Bypass -File install_followup_task.ps1 -RunNow   # 注册 + 立刻试跑一次
powershell -ExecutionPolicy Bypass -File install_followup_task.ps1 -Time 07:30
powershell -ExecutionPolicy Bypass -File install_followup_task.ps1 -Remove
```

注册的是计划任务 `LiaoyuYoufangFollowup`（默认每天 08:00，`StartWhenAvailable` 会在
关机错过时补跑一次），动作是：

```text
C:\Python313\pythonw.exe "<部署副本>\tools\followup_scheduler.py"
  --db "<部署副本>\mcp_server\data\history.db"
  --out-dir "<部署副本>" --write --stamp --report-dir "<部署副本>\media_share\reports"
```

注意三点：

* **写成 `--out-dir` 部署副本**，不要写回仓库的 `docs/`——仓库那份是演示快照，线上每天跑的不该改它。
* `pythonw.exe` 没有控制台，出错只会在任务历史里；手工排查时改用 `python.exe` 跑同一条命令。
* 不需要管理员权限，任务在注册它的用户下运行即可（账本与报告都在同一个目录树里）。

### 17.3 复核页顶部会显示「该复评的人」

`tools/therapist_review.py` 的 `/api/due` 读 `release/followup_due.json`，
页面右上角显示「随访：N 人待复评（间隔 14 天）」，右侧第一栏列出过期 / 今天 / 三天内的人。
它只显示，不发起评估：复评要真人再录一次，机器不能替。

### 17.4 验收

```powershell
Get-ScheduledTask -TaskName 'LiaoyuYoufangFollowup' | Select-Object TaskName, State
Get-Content docs\followup_due.md -Encoding UTF8 -TotalCount 10
Invoke-WebRequest http://127.0.0.1:9720/api/due -UseBasicParsing   # needs_attention 与 items
python tools/install_receipt.py                                    # startup 里应有「随访排期任务在」
```

### 17.5 演示数据与清理

仓库里的 `docs/followup_due.md` 是用三条示例记录（`sub-A01` / `sub-B02` / `sub-C03`，
分别是过期 / 今天到期 / 未到期）生成的快照，只为说明格式。线上账本里的示例记录可以这样清掉：

```sql
-- mcp_server/data/history.db，先备份
DELETE FROM assessments WHERE subject_id LIKE 'sub-%';
```

清完再跑一次 `followup_scheduler.py --write`，清单会自动变空并给出「账本里还没有记录」的提示。

### 17.6 这一节不做什么

* 不自动发起评估、不自动发提醒短信 / 电话——送达方式由机构自己定。
* 不判断「该不该继续练」，也不按到期日给任何结论。
* 不猜间隔：`context_profile.json` 没写或写错就退回 14 天，并在 md 头部标出来源。

## 18. 采集质检口径：943 与 942 用同一张门槛表

### 18.1 之前为什么两张卡会打架

同一段 1,764 帧素材，语音/视觉侧（942 卡）显示「模糊帧占比 18.2%、姿态覆盖 96.7%、裁切 0.0%」
并判**通过**；运动学侧（943 卡）拿同一段素材却因「18.2% 模糊、96.7% 覆盖」判**未达标**。
根因不是素材，是**两套阈值**：943 用 `capture_mcp` 自己的表（模糊 ≥10% 就拦、姿态覆盖
<80% 才提醒），942 走视觉模型，判定线在别处；两张卡颜色语义相反，用户自然以为系统坏了。

### 18.2 现在的一张表

`capture_mcp/capture_core.py` 的 `TH` 是唯一来源，视频与照片共用：

| 项 | 通过 | 提醒 | 不通过 |
| :-- | :-- | :-- | :-- |
| 人是否入镜 | 采样帧覆盖 ≥5% | — | <5%（直接报「画面里没有人」） |
| 姿态覆盖（肩髋可见） | ≥95% | 85%–95% | <85% |
| 模糊帧占比 | ≤30% | 30%–45% | >45% |
| 裁切（关键点出画） | 0（出画 2% 以内算贴边） | 2%–10% | >10% |
| 亮度 | 60–200 | 40–60 或 200–235 | <40 或 >235 |
| 清晰度（640 宽灰度 99.5 分位） | ≥25 | 8–25 | <8 |
| 抖动（相邻帧归一化差） | ≤0.05 | 0.05–0.12 | >0.12 |
| 构图（人体框高 / 画面高） | ≥55% | 45%–55% | <45% |
| 时长 | 8–180 s | 5–8 s | <5 s |

三条与旧版不同，值得注意：

* **18.2% 模糊现在判「通过」**——视觉侧本来就是这么判的，数值侧跟它对齐；
  要到 45% 才拦，因为一半帧清楚、一半糊的情况下中位数仍然「清楚」，
  所以另加了**帧级占比** `metrics.blur_frame_ratio`，不再只看中位数。
* **姿态覆盖门槛从 80% 提到 95%**：85% 以下就拦。旧表 80% 才提醒，
  等于「五帧里有一帧看不见人」也能过，和视觉侧的 96.7% 通过不在一个尺度上。
* **无人入镜单独报一项 `person`**，不再借「姿态覆盖低」含糊表达，
  提示语直接写「画面里没有人（所有采样帧都没检测到肩、髋）」。

### 18.3 视觉优先、数值兜底

942 走的是视觉模型。现在 `check_video_capture` 也可以走同一条路：

```powershell
setx VISION_API_KEY "<DashScope Key>"        # 或直接复用已设的 DASHSCOPE_API_KEY
setx VISION_BASE_URL "https://dashscope.aliyuncs.com/compatible-mode/v1"   # 默认值可省
setx VISION_MODEL "qwen-vl-max"              # 默认值可省
```

配置后先让视觉模型看 4 帧，要求它第一行只回 `PASS / WARN / REJECT`，再各用一句话说明
「有没有完整的人 / 清不清楚 / 有没有被切掉」，映射成一条 `vision` 检查项；
**没配 key、超时、返回不可解析都会静默退回数值判定**，数值判定始终兜底。
响应里的 `data.vision` 标明本次是否真的用了视觉，便于排查「为什么两张卡又不一样了」。

两条路最后都写进同一张 `TH` 表，所以典型素材的结论方向不会再相反；
真要出现不一致，看 `data.vision` 和 `metrics.blur_frame_ratio / crop_ratio` 就能定位是哪一侧读错了。

### 18.4 验收

```powershell
cd E:\study\3u\ICT\test\My-Huawei-ICT
.\capture_mcp\.venv\Scripts\python.exe capture_mcp\selfcheck.py --port 9702   # 62 项
```

自检里有两条专门守这次改动：指标必须带「模糊帧占比 / 裁切占比」、
无人素材必须单独给出 `person` 项且信息里点明「画面里没有人」。
照片侧走同一张表（亮度 / 清晰度 / 分辨率 / 人体四项），不再另设一套。

## 19. 每周随访流水线（`tools/weekly_followup.py` + 计划任务）

### 19.1 这条流水线在做什么

每周一早上，把「该复评的人」逐个送进智能体，生成一份可直接发给疗愈师的汇总：

```
账本 → 到期清单（followup_scheduler）→ 每人一次 /nb/v1/chat/run（北向 API）
     → 汇总 markdown（release/weekly/weekly_<日期>.md）+ latest.json
```

问答是同一个智能体、同一套工具：回答里要说明「这次三条偏离项及单位」「与上次比哪些特征变了」「下次复评前提醒什么」，并强制「不下诊断、不开方、红旗先就医」。所以这份汇总不是模板拼出来的，是**真的跑了智能体**。

### 19.2 手动跑

```powershell
python tools/weekly_followup.py --check                       # 只看结构
python tools/weekly_followup.py --today 2026-12-14            # 干跑：列出今天该问谁
python tools/weekly_followup.py --apply --limit 1 --timeout 120
python tools/weekly_followup.py --apply --subject sub-C03 --db mcp_server/data/history.db
```

`--apply` 需要北向 API Key（`NEXENT_API_KEY` 环境变量或 `%TEMP%\nexent_api_key.txt`）。
没 Key 时脚本会明确报错并提示怎么拿（§14.2），不会静默产出空汇总。

产物：

| 文件 | 内容 |
| :-- | :-- |
| `release/weekly/weekly_<yyyymmdd>.md` | 当天汇总：人、到期状态、每条回答、工具调用次数、耗时 |
| `release/weekly/latest.json` | 同源结构化版本，`--check` 与复核页读它 |

### 19.3 计划任务

```powershell
cd deploy\windows
powershell -ExecutionPolicy Bypass -File install_weekly_task.ps1 -RunNow   # 注册并立刻试跑
powershell -ExecutionPolicy Bypass -File install_weekly_task.ps1 -Time 06:30 -DayOfWeek Monday
powershell -ExecutionPolicy Bypass -File install_weekly_task.ps1 -Remove
```

任务名 `LiaoyuYoufangWeekly`，动作：

```text
C:\Python313\pythonw.exe "<部署副本>\tools\weekly_followup.py" --apply --timeout 180
  --out-dir "<部署副本>\release\weekly" --db "<部署副本>\mcp_server\data\history.db"
```

`-StartWhenAvailable` 保证关机错过时补跑一次；`-ExecutionTimeLimit 30min` 防止卡死；
`-MultipleInstances IgnoreNew` 防止上一轮没跑完又起一轮（会和评测抢线程道）。

### 19.4 验收

```powershell
Get-ScheduledTask -TaskName 'LiaoyuYoufangWeekly' | Select-Object TaskName, State
Get-Content release\weekly\latest.json -Encoding UTF8
python tools/weekly_followup.py --check
```

`latest.json` 里 `items[]` 每条带 `answer_chars`、`tools`、`elapsed_s`；`tools` 为空说明
模型没调工具、回答不可信，要先查 Key 与 MCP 是否都在线。

### 19.5 与「单次只能评估」的关系

| 能力 | 谁提供 | 回放模式下的限制 |
| :-- | :-- | :-- |
| 存一次、取时间线 | `record_assessment` / `subject_history` | 无（本地 SQLite） |
| 今天该叫谁 | `followup_scheduler` | 无 |
| 一次比多条 | `plan_session` | 只接受 `KNOWN_LISTED` 的 5 条 + `SECOND_SAMPLE`；线上服务放开到 10 条 |
| 每周自动汇总 | 本节 | 需要北向 Key |

即：**排期与时间线在回放模式下就是完整的**，只有「一次比 10 条不同录制」受回放数据限制。
