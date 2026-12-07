# 聊愈有方 · 一键启动（本机部分）
#   - 确保看门狗计划任务处于启用状态（每 5 分钟保活 9700/9702/9703/3300）
#   - 起虚拟机并等 Nexent(3000) 就绪
#   - 起 MCP 服务(9700) + 采集质检(9702) + 媒体服务(9703)
#   - 起 3300 转发（Nexent 的 3000 映射到宿主 3300，方便别人访问）
#
# 用 启动Nexent.bat 调它就行，一般不用直接跑。
# 参数：-SkipVm 只起本机服务（虚拟机自己开）；-NoBrowser 不自动开浏览器。

param(
    [switch]$SkipVm,
    [switch]$NoBrowser,
    [int]$McpPort = 9700,
    [int]$CapturePort = 9702,
    [int]$MediaPort = 9703,
    [int]$ForwardPort = 3300,
    [string]$ForwardTarget = '192.168.138.128:3000',
    [int]$Forward6Port = 3301,
    [int]$TlsPort = 3443,
    [int]$RelayPort = 9710,
    [int]$ReviewPort = 9720,
    [int]$AppPort = 9740
)

$ErrorActionPreference = 'Continue'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

$Here    = $PSScriptRoot
# 兼容两种放法：放在 <test>\ 下（仓库在子目录 My-Huawei-ICT），或直接放在 <repo>\deploy\windows\ 里。
function Resolve-Repo([string]$start) {
    $cands = @(
        (Join-Path $start 'My-Huawei-ICT'),
        (Split-Path (Split-Path $start -Parent) -Parent),
        $start
    )
    foreach ($c in $cands) {
        if ($c -and (Test-Path (Join-Path $c 'mcp_server'))) { return $c }
    }
    return $start
}
$Repo    = Resolve-Repo $Here
$WinDir  = Join-Path $Repo 'deploy\windows'
$LogFile = Join-Path $Here 'start_all.log'
$Vmrun   = 'F:\VMware\vmrun.exe'
$Vmx     = 'F:\ubuntu20\ubuntu20\ubuntu20\itop-rk3588.vmx'
$Guest   = '192.168.138.128'
$GuestPort = 3000
$TaskName = 'LiaoyuYoufangWatchdog'

function Log([string]$msg, [string]$color = 'Gray') {
    $line = '{0}  {1}' -f (Get-Date).ToString('HH:mm:ss'), $msg
    Write-Host $line -ForegroundColor $color
    Add-Content -Path $LogFile -Value $line -Encoding UTF8
}

function Test-Port([string]$host_, [int]$port) {
    try {
        # TcpClient() defaults to the IPv4 address family and then refuses to
        # connect to an IPv6 literal ("address family mismatch"), so pick the
        # family from the host string: '::1' keeps a fresh check working.
        $fam = if ($host_ -match ':') { [System.Net.Sockets.AddressFamily]::InterNetworkV6 } else { [System.Net.Sockets.AddressFamily]::InterNetwork }
        $c = New-Object Net.Sockets.TcpClient($fam)
        $t = $c.ConnectAsync($host_, $port)
        if ($t.Wait(1500) -and $c.Connected) { $c.Close(); return $true }
        $c.Close()
    } catch {}
    return $false
}

function Wait-Port([string]$host_, [int]$port, [int]$seconds, [string]$label) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-Port $host_ $port) { return $true }
        Start-Sleep -Seconds 3
    }
    return $false
}

function Stop-Listener([int]$port) {
    $conns = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    foreach ($c in $conns) {
        try { Stop-Process -Id $c.OwningProcess -Force -ErrorAction Stop; Log ("  stopped pid {0} on {1}" -f $c.OwningProcess, $port) } catch {}
    }
}

Log '================ 聊愈有方 一键启动 ================' 'Cyan'

# ---------- 0. 前置检查 ----------
foreach ($p in @($Vmrun, $Vmx, $WinDir)) {
    if (-not (Test-Path $p)) { Log "[错误] 找不到：$p" 'Red'; exit 1 }
}

# ---------- 1. 看门狗任务 ----------
$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if (-not $task) {
    Log '[1/4] 注册看门狗任务…'
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $WinDir 'install_watchdog.ps1') `
        -ScriptPath (Join-Path $WinDir 'watchdog.ps1') -McpPort $McpPort -CapturePort $CapturePort -ReviewPort $ReviewPort `
        -MediaPort $MediaPort -ForwardPort $ForwardPort -ForwardTarget $ForwardTarget | Out-Null
} else {
    if ($task.State -eq 'Disabled') {
        Enable-ScheduledTask -TaskName $TaskName | Out-Null
        Log '[1/4] 看门狗任务已重新启用'
    } else {
        Log '[1/4] 看门狗任务已存在且启用'
    }
}

# ---------- 2. 虚拟机 + Nexent ----------
if ($SkipVm) {
    Log '[2/4] 跳过虚拟机（-SkipVm）' 'Yellow'
} else {
    $running = (& $Vmrun -T ws list 2>&1) -join "`n"
    if ($running -match [regex]::Escape((Split-Path $Vmx -Leaf))) {
        Log '[2/4] 虚拟机已在运行'
    } else {
        Log '[2/4] 冷启动虚拟机（不要用「挂起」，恢复会报 cpufail）…'
        & $Vmrun -T ws start $Vmx nogui | Out-Null
    }
    Log ("      等待 Nexent {0}:{1} 就绪（最长 300 秒）…" -f $Guest, $GuestPort)
    if (Wait-Port $Guest $GuestPort 300 'nexent') {
        Log '      Nexent 已就绪' 'Green'
    } else {
        Log '      [警告] 300 秒内没起来，进虚拟机看 docker ps' 'Yellow'
    }
}

# ---------- 3. MCP + 采集质检 + 媒体服务 + 3300 转发 ----------
Log '[3/4] 检查 MCP / 采集质检 / 媒体服务 / 转发…'
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $WinDir 'watchdog.ps1') `
    -McpPort $McpPort -CapturePort $CapturePort -MediaPort $MediaPort -ForwardPort $ForwardPort -Forward6Port $Forward6Port -RelayPort $RelayPort -TlsPort $TlsPort -ReviewPort $ReviewPort -AppPort $AppPort | Out-Null
Start-Sleep -Seconds 3
$mcpOk  = Test-Port '127.0.0.1' $McpPort
$capOk  = Test-Port '127.0.0.1' $CapturePort
$mediaOk = Test-Port '127.0.0.1' $MediaPort
Log ("      MCP {0}: {1}" -f $McpPort, $(if ($mcpOk) { 'OK' } else { '未起来' })) $(if ($mcpOk) { 'Green' } else { 'Red' })
Log ("      采集质检 {0}: {1}" -f $CapturePort, $(if ($capOk) { 'OK' } else { '未起来' })) $(if ($capOk) { 'Green' } else { 'Red' })
Log ("      媒体服务 {0}: {1}" -f $MediaPort, $(if ($mediaOk) { 'OK' } else { '未起来' })) $(if ($mediaOk) { 'Green' } else { 'Red' })
$fwdOk = Test-Port '127.0.0.1' $ForwardPort
Log ("      转发 {0}: {1}" -f $ForwardPort, $(if ($fwdOk) { 'OK' } else { '未起来（虚拟机没开时属正常）' })) $(if ($fwdOk) { 'Green' } else { 'Yellow' })

# ---------- 4. 3300 转发 ----------
Log '[4/4] 检查 3300 转发…'
if (Test-Port '127.0.0.1' $ForwardPort) {
    Log ("      转发 {0} 已在监听" -f $ForwardPort) 'Green'
} else {
    $bat = Join-Path $WinDir 'launch_forward.bat'
    if (Test-Path $bat) {
        Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = "cmd.exe /c `"$bat`"" } | Out-Null
        if (Wait-Port '127.0.0.1' $ForwardPort 20 'forward') {
            Log ("      转发 {0} 已启动" -f $ForwardPort) 'Green'
        } else {
            Log ("      [警告] 转发 {0} 没起来（虚拟机没开时属正常）" -f $ForwardPort) 'Yellow'
        }
    } else {
        Log "      [警告] 缺少 $bat" 'Yellow'
    }
}

# ---------- 4b. IPv6 转发（校园网同 /64 才能直连） ----------
# 4c. HTTPS 入口（3443）：TLS 在本机终止，供浏览器使用麦克风
$tlsOk = Test-Port '127.0.0.1' $TlsPort
if ($tlsOk) {
    Log ("      HTTPS 入口 {0} 已在监听" -f $TlsPort) 'Green'
} else {
    $batTls = Join-Path $WinDir 'launch_tls.bat'
    if (Test-Path $batTls) {
        Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
            CommandLine = "cmd.exe /c `"$batTls`" --listen-port $TlsPort"
        } | Out-Null
        if (Wait-Port '127.0.0.1' $TlsPort 20 'tls') {
            Log ("      HTTPS 入口 {0} 已启动" -f $TlsPort) 'Green'
        } else {
            Log ("      [警告] HTTPS 入口 {0} 没起来" -f $TlsPort) 'Yellow'
        }
    } else {
        Log "      [跳过] launch_tls.bat 不存在" 'Yellow'
    }
}

# 4d 康复师复核页（9720）：一屏看报告、一键采纳/驳回，反馈直接进进化日志
if (Test-Port '127.0.0.1' $ReviewPort) {
    Log ("      复核页 {0} 已在监听" -f $ReviewPort) 'Green'
} else {
    $batReview = Join-Path $WinDir 'launch_review.bat'
    if (Test-Path $batReview) {
        Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
            CommandLine = "cmd.exe /c `"$batReview`" --port $ReviewPort"
        } | Out-Null
        if (Wait-Port '127.0.0.1' $ReviewPort 20 'review') {
            Log ("      复核页 {0} 已启动" -f $ReviewPort) 'Green'
        } else {
            Log ("      [警告] 复核页 {0} 没起来" -f $ReviewPort) 'Yellow'
        }
    } else {
        Log '      [跳过] launch_review.bat 不存在' 'Yellow'
    }
}

if (Test-Port '::1' $Forward6Port) {
    Log ("      IPv6 转发 {0} 已在监听" -f $Forward6Port) 'Green'
} else {
    $bat6 = Join-Path $WinDir 'launch_forward6.bat'
    if (Test-Path $bat6) {
        Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
            CommandLine = "cmd.exe /c `"$bat6`" $Forward6Port $ForwardTarget"
        } | Out-Null
        if (Wait-Port '::1' $Forward6Port 20 'forward6') {
            Log ("      IPv6 转发 {0} 已启动" -f $Forward6Port) 'Green'
        } else {
            Log ("      [警告] IPv6 转发 {0} 没起来" -f $Forward6Port) 'Yellow'
        }
    }
}

# ---------- 小结 ----------
$ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
       Where-Object { $_.IPAddress -notmatch '^(127\.|169\.254\.)' } |
       Select-Object -ExpandProperty IPAddress
Log '------------------------------------------------' 'Cyan'
Log ("  Nexent      : http://{0}:{1}" -f $Guest, $GuestPort) 'White'
Log ("  Nexent 转发 : http://127.0.0.1:{0}" -f $ForwardPort) 'White'
$v6 = Get-NetIPAddress -AddressFamily IPv6 -ErrorAction SilentlyContinue |
      Where-Object { $_.IPAddress -notmatch '^(fe80|::1|fdfd|fec0|fd[0-9a-f]{2}:)' -and $_.SuffixOrigin -ne 'Random' } |
      Sort-Object @{ Expression = { if ($_.IPAddress -match '^(2001|240[0-9a-f]):') { 0 } else { 1 } } } |
      Select-Object -ExpandProperty IPAddress -First 1
if ($v6) {
    Log ("  Nexent IPv6 : http://[{0}]:{1}" -f $v6, $Forward6Port) 'White'
}
Log ("  MCP (SSE)   : http://127.0.0.1:{0}/sse" -f $McpPort) 'White'
Log ("  采集质检SSE : http://127.0.0.1:{0}/sse" -f $CapturePort) 'White'
Log ("  媒体服务    : http://127.0.0.1:{0}/" -f $MediaPort) 'White'
# 4e 最小 App（9740）：PWA 壳 + 北向转发 + 上传 + 账本 + 报告
$batApp = Join-Path $Here 'launch_app.bat'
if (Test-Port '127.0.0.1' $AppPort) {
    Log ("      App {0} 已在监听" -f $AppPort) 'Green'
} elseif (Test-Path $batApp) {
    Log ("      启动 App {0} ..." -f $AppPort) 'Gray'
    $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine = "cmd.exe /c `"$batApp`" --port $AppPort"
    }
    if (Wait-Port '127.0.0.1' $AppPort 20 'app') {
        Log ("      App {0} 已启动" -f $AppPort) 'Green'
    } else {
        Log ("      [警告] App {0} 没起来（看 app\data\app.log）" -f $AppPort) 'Yellow'
    }
} else {
    Log '      [跳过] 没有 launch_app.bat' 'Yellow'
}

Log ("  复核页      : http://127.0.0.1:{0}/" -f $ReviewPort) 'White'
Log ("  App         : http://127.0.0.1:{0}/" -f $AppPort) 'White'
if (Test-Port '127.0.0.1' $TlsPort) {
    Log ("  >>> 语音版  : https://127.0.0.1:{0}/zh" -f $TlsPort) 'Green'
    # 队友用哪条：Radmin(26.*) > 校园网(100.*) > 其它内网 > VMware 网段
    $lan4 = $ips | Where-Object { $_ -notmatch '^127\.' } |
            Sort-Object @{ Expression = {
                if ($_ -like '26.*') { 0 } elseif ($_ -like '100.*') { 1 }
                elseif ($_ -like '192.168.*') { 9 } else { 5 } } } |
            Select-Object -First 1
    if ($lan4) { Log ("  >>> 队友用  : https://{0}:{1}/zh" -f $lan4, $TlsPort) 'Green' }
} else {
    Log '  [提示] HTTPS 入口没起来，浏览器将打开 HTTP 版（麦克风不可用）' 'Yellow'
}
Log ("  本机地址    : {0}" -f ($ips -join '  ')) 'DarkGray'
Log '  停止全部：运行「停止Nexent.bat」' 'DarkGray'
Log '================================================' 'Cyan'

if (-not $NoBrowser) {
    # 语音输入（麦克风）只在安全上下文里可用，所以优先开 HTTPS 入口；
    # HTTPS 没起来时才退回 HTTP 转发，最后才用虚拟机直连地址。
    $open = if (Test-Port '127.0.0.1' $TlsPort) {
        "https://127.0.0.1:{0}/zh" -f $TlsPort
    } elseif (Test-Port '127.0.0.1' $ForwardPort) {
        "http://127.0.0.1:{0}/zh" -f $ForwardPort
    } else {
        "http://{0}:{1}" -f $Guest, $GuestPort
    }
    Log ("  打开浏览器  : {0}" -f $open) 'White'
    Start-Process $open
}
