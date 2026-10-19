# ApokinDaily タスク登録。アポ禁 朝バッチ・6:00・土日除く・3トリガー(定時+ログオン+ロック解除)。
# -Mode prep (既定) => 監督/検証モード(③オムニ書込みなし)。 -Mode go => 完全無人本番(③ライブ書込み・-Auto)。
# 通常PowerShellから実行OK: 管理者でなければ自動でUAC昇格して再実行します。
# 実行例(検証モードで登録): powershell -ExecutionPolicy Bypass -File "C:\Users\syota\OneDrive\dashboard\omni_pipeline\register_apokin_task.ps1"
#       (本番無人で登録)    : powershell -ExecutionPolicy Bypass -File "...\register_apokin_task.ps1" -Mode go
param([ValidateSet('prep','go')][string]$Mode = 'prep')

# --- 管理者でなければ自己昇格(UACダイアログ) ---
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    Write-Host "管理者権限が必要です。UACダイアログで「はい」を選んでください..."
    Start-Process powershell.exe -Verb RunAs -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File',"`"$PSCommandPath`"",'-Mode',$Mode)
    exit
}

$ErrorActionPreference = 'Stop'
try {
    $src = Get-ScheduledTask -TaskName 'PreplaDaily'   # 既存のトリガー構成(定時+ログオン+ロック解除)を流用
    $triggers = $src.Triggers
    foreach($tr in $triggers){ if($tr.CimClass.CimClassName -eq 'MSFT_TaskDailyTrigger'){ $tr.StartBoundary = '2026-10-20T06:00:00+09:00' } }
    $autoArg = if ($Mode -eq 'go') { ' -Auto' } else { '' }
    $action    = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "C:\Users\syota\OneDrive\dashboard\omni_pipeline\run_apokin_daily.ps1"' + $autoArg)
    $principal = New-ScheduledTaskPrincipal -UserId 'syota' -LogonType Interactive -RunLevel Limited
    $settings  = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 3)
    $desc = if ($Mode -eq 'go') { 'アポ禁 朝バッチ 完全無人本番(6:00開始・土日除く・-Auto)' } else { 'アポ禁 朝バッチ 監督/検証モード(6:00開始・土日除く・③書込みなし)' }
    Register-ScheduledTask -TaskName 'ApokinDaily' -Action $action -Trigger $triggers -Principal $principal -Settings $settings -Description $desc -Force | Out-Null
    Write-Host ""
    Write-Host "★ 登録成功: ApokinDaily (6:00 + ログオン/ロック解除, 土日はps1側でスキップ) Mode=$Mode" -ForegroundColor Green
    Get-ScheduledTask -TaskName 'ApokinDaily' | Select-Object TaskName,State | Format-List
} catch {
    Write-Host ""
    Write-Host "✗ 登録失敗: $($_.Exception.Message)" -ForegroundColor Red
}
Write-Host "このウィンドウは何かキーを押すと閉じます..."
$null = $Host.UI.RawUI.ReadKey('NoEcho,IncludeKeyDown')
