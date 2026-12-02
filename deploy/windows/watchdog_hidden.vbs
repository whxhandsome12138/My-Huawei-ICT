' Launch watchdog.ps1 with NO console window (task scheduler friendly).
' Usage: wscript.exe //nologo watchdog_hidden.vbs [McpPort] [CapturePort] [MediaPort] [ForwardPort] [ForwardTarget]
' Why: a scheduled task that runs powershell.exe directly flashes a console
' window every time it fires. WScript.Shell.Run with window style 0 avoids it.
Option Explicit

Dim sh, fso, here, ps, mcp, cap, media, fwd, target
Set sh  = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

here   = fso.GetParentFolderName(WScript.ScriptFullName)
mcp    = "9700"
cap    = "9702"
media  = "9703"
fwd    = "3300"
target = "192.168.138.128:3000"
If WScript.Arguments.Count >= 1 Then mcp    = WScript.Arguments(0)
If WScript.Arguments.Count >= 2 Then cap    = WScript.Arguments(1)
If WScript.Arguments.Count >= 3 Then media  = WScript.Arguments(2)
If WScript.Arguments.Count >= 4 Then fwd    = WScript.Arguments(3)
If WScript.Arguments.Count >= 5 Then target = WScript.Arguments(4)

ps = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File """ & here & "\watchdog.ps1""" & _
     " -McpPort " & mcp & " -CapturePort " & cap & _
     " -MediaPort " & media & " -ForwardPort " & fwd & " -ForwardTarget " & target

' 0 = hidden, False = do not wait
sh.Run ps, 0, False
