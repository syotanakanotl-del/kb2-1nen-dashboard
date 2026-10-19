# アポ禁 監督付き初回(10/21)用 Windowsタスク登録。
#   ApokinSvPrep : 10/21 06:15 (1回) → run_apokin_sv.ps1 -Cmd prep
#   ApokinSvGo   : 10/21 08:00〜08:55 の5分おき → run_apokin_sv.ps1 -Cmd go-if-ok
# どちらも1回限り(10/21当日のみ)。apokin_sv.py 側の TARGET_DATE ガードでも二重に保護。
# 通常PowerShellから実行OK: 管理者でなければ自動でUAC昇格して再実行します。
# 実行: powershell -ExecutionPolicy Bypass -File "C:\Users\syota\OneDrive\dashboard\omni_pipeline\register_apokin_sv.ps1"
param([string]$Date = '2026-10-21')

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    Write-Host "管理者権限が必要です。UACダイアログで「はい」を選んでください..."
    Start-Process powershell.exe -Verb RunAs -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File',"`"$PSCommandPath`"",'-Date',$Date)
    exit
}

$ErrorActionPreference = 'Stop'
$wrapper = 'C:\Users\syota\OneDrive\dashboard\omni_pipeline\run_apokin_sv.ps1'
$principal = New-ScheduledTaskPrincipal -UserId 'syota' -LogonType Interactive -RunLevel Limited

try {
    # --- prep: 06:15 1回 ---
    $tPrep = New-ScheduledTaskTrigger -Once -At "${Date}T06:15:00"
    $aPrep = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$wrapper`" -Cmd prep"
    $sPrep = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2) -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName 'ApokinSvPrep' -Action $aPrep -Trigger $tPrep -Principal $principal -Settings $sPrep -Description "アポ禁監督付き初回 prep＋スクショ送付 ($Date 06:15 1回)" -Force | Out-Null
    Write-Host "★ ApokinSvPrep 登録成功 ($Date 06:15)" -ForegroundColor Green

    # --- go-if-ok: 08:00〜08:55 5分おき(1回限り/当日) ---
    $tGo = New-ScheduledTaskTrigger -Once -At "${Date}T08:00:00" `
            -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Minutes 55)
    $aGo = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$wrapper`" -Cmd go-if-ok"
    $sGo = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2) -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName 'ApokinSvGo' -Action $aGo -Trigger $tGo -Principal $principal -Settings $sGo -Description "アポ禁監督付き初回 ③go湊OK確認後 ($Date 08:00-08:55 5分毎)" -Force | Out-Null
    Write-Host "★ ApokinSvGo 登録成功 ($Date 08:00-08:55 5分毎)" -ForegroundColor Green

    Write-Host ""
    Get-ScheduledTask -TaskName 'ApokinSvPrep','ApokinSvGo' | Select-Object TaskName,State | Format-Table
} catch {
    Write-Host "✗ 登録失敗: $($_.Exception.Message)" -ForegroundColor Red
}
Write-Host "このウィンドウは何かキーを押すと閉じます..."
$null = $Host.UI.RawUI.ReadKey('NoEcho,IncludeKeyDown')
