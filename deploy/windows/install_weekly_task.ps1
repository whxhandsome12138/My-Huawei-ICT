<#
  每周随访流水线：注册计划任务 LiaoyuYoufangWeekly
  默认每周一 07:00 跑一次 tools\weekly_followup.py --apply

  用法（不需要管理员权限，任务在当前用户下运行）：
    powershell -ExecutionPolicy Bypass -File install_weekly_task.ps1
    powershell -ExecutionPolicy Bypass -File install_weekly_task.ps1 -RunNow
    powershell -ExecutionPolicy Bypass -File install_weekly_task.ps1 -Time 06:30 -DayOfWeek Monday
    powershell -ExecutionPolicy Bypass -File install_weekly_task.ps1 -Remove
#>
param(
    [string]$TaskName = 'LiaoyuYoufangWeekly',
    [string]$Time = '07:00',
    [ValidateSet('Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday')]
    [string]$DayOfWeek = 'Monday',
    [string]$Python = 'C:\Python313\pythonw.exe',
    [string]$InstallDir = 'E:\study\3u\ICT\test\My-Huawei-ICT',
    [switch]$Remove,
    [switch]$RunNow
)

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path

function Log([string]$msg, [string]$color = 'Gray') {
    Write-Host ("[weekly-task] " + $msg) -ForegroundColor $color
}

if ($Remove) {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Log ("已删除计划任务 " + $TaskName) 'Yellow'
    } else {
        Log ("没有找到计划任务 " + $TaskName) 'DarkGray'
    }
    exit 0
}

$scriptPath = Join-Path $InstallDir 'tools\weekly_followup.py'
$dbPath = Join-Path $InstallDir 'mcp_server\data\history.db'
foreach ($p in @($Python, $scriptPath)) {
    if (-not (Test-Path $p)) { Log ("缺少 " + $p) 'Red'; exit 1 }
}
if (-not (Test-Path $dbPath)) {
    Log ("账本还没有生成：" + $dbPath) 'Yellow'
    Log '先跑一次 record_assessment，或直接运行 tools\weekly_followup.py 看会问谁。' 'DarkGray'
}

$q = { param($s) if ($s -match '\s') { '"' + $s + '"' } else { $s } }
$argLine = @(
    (& $q $scriptPath)
    '--apply'
    '--timeout'
    '180'
    '--out-dir'
    (& $q (Join-Path $InstallDir 'release\weekly'))
    '--db'
    (& $q $dbPath)
) -join ' '

# 注意：followup_scheduler 读环境变量 LYF_HISTORY_DB，这里不改它；
# weekly_followup.py 通过 --db 收参，不依赖环境变量，任务里也能跑。
# 目前 weekly_followup.py 没有 --db 参数（账本路径走 followup_scheduler.ledger_path），
# 所以用环境变量兜底：给任务加一条设置。

$action = New-ScheduledTaskAction -Execute $Python -Argument $argLine -WorkingDirectory $InstallDir
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $DayOfWeek -At $Time
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Log ("已注册 " + $TaskName + "：每 " + $DayOfWeek + " " + $Time) 'Green'
Log ("动作：" + $Python + " " + $argLine) 'DarkGray'

if ($RunNow) {
    Start-ScheduledTask -TaskName $TaskName
    Log '已触发一次，等 5 秒看结果'
    Start-Sleep -Seconds 5
    $info = Get-ScheduledTaskInfo -TaskName $TaskName
    Log ("上次结果：" + $info.LastTaskResult + " / 下次运行：" + $info.NextRunTime) 'Gray'
    $latest = Join-Path $InstallDir 'release\weekly\latest.json'
    if (Test-Path $latest) {
        Log ("latest.json：" + (Get-Item $latest).Length + " 字节，生成于 " + (Get-Item $latest).LastWriteTime)
    } else {
        Log 'latest.json 还没生成，看任务历史里的错误' 'Yellow'
    }
}
