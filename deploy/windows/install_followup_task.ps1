# 注册「随访排期」每日任务（Windows 计划任务）
#
# 每天固定时间跑一次 followup_scheduler.py，把到期清单写到部署副本的
# docs/followup_due.md 与 release/followup_due.json，并往 media_share/reports/
# 落一份 followup_due_<日期>.md —— 这样康复师复核页（9720）顶部会显示
# 「随访：N 人待复评」，报告列表里也能翻到当天的清单。
#
# 用法（管理员 PowerShell 或普通用户均可，任务只在本用户下运行）：
#   powershell -ExecutionPolicy Bypass -File install_followup_task.ps1
#   powershell -ExecutionPolicy Bypass -File install_followup_task.ps1 -Time 07:30
#   powershell -ExecutionPolicy Bypass -File install_followup_task.ps1 -Remove
#
# 说明：
#   * 只读账本、只写清单，不发起评估、不给建议。
#   * 电脑关机/睡眠错过时点，StartWhenAvailable 会在下次开机补跑一次。
#   * 想改复评间隔，改 context_profile.json 的 cadence.assess_interval_days。

[CmdletBinding()]
param(
    [string]$TaskName = 'LiaoyuYoufangFollowup',
    [string]$Time = '08:00',
    [string]$Python = 'C:\Python313\pythonw.exe',
    [string]$InstallDir = 'E:\study\3u\ICT\test\My-Huawei-ICT',
    [switch]$Remove,
    [switch]$RunNow
)

$ErrorActionPreference = 'Stop'
$OutputEncoding = [System.Text.Encoding]::UTF8

function Write-Step([string]$Text) { Write-Host ("[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $Text) }

if ($Remove) {
    $existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -eq $existing) {
        Write-Step "任务 $TaskName 不存在，无需删除"
    }
    else {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Step "已删除任务 $TaskName"
    }
    return
}

$script = Join-Path $InstallDir 'tools\followup_scheduler.py'
$db = Join-Path $InstallDir 'mcp_server\data\history.db'
$reports = Join-Path $InstallDir 'media_share\reports'

if (-not (Test-Path $Python)) { throw "找不到 Python：$Python（用 -Python 指定 pythonw.exe 的路径）" }
if (-not (Test-Path $script)) { throw "找不到排期脚本：$script（先确认 -InstallDir 指向部署副本）" }

$argLine = @(
    ('"{0}"' -f $script),
    '--db', ('"{0}"' -f $db),
    '--out-dir', ('"{0}"' -f $InstallDir),
    '--write',
    '--stamp',
    '--report-dir', ('"{0}"' -f $reports)
) -join ' '

Write-Step "动作：$Python $argLine"
$action = New-ScheduledTaskAction -Execute $Python -Argument $argLine -WorkingDirectory (Join-Path $InstallDir 'tools')
$trigger = New-ScheduledTaskTrigger -Daily -At $Time
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -DontStopOnIdleEnd `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 10) `
    -MultipleInstances IgnoreNew

$existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($null -ne $existing) {
    Write-Step "任务已存在，覆盖注册"
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
}
else {
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings | Out-Null
}

$info = Get-ScheduledTask -TaskName $TaskName
Write-Step ("已注册：" + $info.TaskName + " / 状态 " + $info.State + " / 每日 " + $Time)

if ($RunNow) {
    Write-Step '立即试跑一次（约 1 秒）'
    Start-ScheduledTask -TaskName $TaskName
    Start-Sleep -Seconds 3
    $out = Join-Path $InstallDir 'docs\followup_due.md'
    if (Test-Path $out) {
        Write-Step ("已生成：" + $out + "（" + (Get-Item $out).Length + " B）")
        Get-Content $out -Encoding UTF8 -TotalCount 8 | ForEach-Object { '    ' + $_ }
    }
    else {
        Write-Step '没看到产物，检查任务历史或手动跑一次脚本'
    }
}

Write-Step '完成。想立刻核对：打开 http://127.0.0.1:9720/ 看右侧「该复评的人」'