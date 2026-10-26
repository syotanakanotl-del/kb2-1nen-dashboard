# キラⅡプレミアム診断ラッパー(10/27朝7:15/7:50)。k2prem_diag.py をread-onlyで実行。
$ErrorActionPreference = "Continue"
$dir  = "C:\Users\syota\OneDrive\dashboard"
$pipe = "$dir\omni_pipeline"
$py   = "$dir\.venv\Scripts\python.exe"
Set-Location $dir
$env:PYTHONUTF8 = "1"; $env:OMNI_HEADLESS = "1"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
# 10/27のみ(安全)
if ((Get-Date -Format "yyyy-MM-dd") -ne "2026-10-27") { exit 0 }
$log = Join-Path $pipe "logs\k2prem_diag_task_$(Get-Date -Format yyyyMMdd_HHmmss).log"
& $py -u "$pipe\k2prem_diag.py" *>&1 | Out-File -FilePath $log -Encoding utf8 -Append
exit 0
