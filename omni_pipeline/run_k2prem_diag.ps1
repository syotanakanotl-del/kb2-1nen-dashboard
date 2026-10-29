# キラⅡプレミアム診断ラッパー(10/30朝 8:05/8:20・湊8:30直前・修正ID検証)。日付タブ作成→k2prem_diag.py(read-only)。
$ErrorActionPreference = "Continue"
$dir  = "C:\Users\syota\OneDrive\dashboard"
$pipe = "$dir\omni_pipeline"
$py   = "$dir\.venv\Scripts\python.exe"
Set-Location $dir
$env:PYTHONUTF8 = "1"; $env:OMNI_HEADLESS = "1"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
# 10/28のみ(安全)
if ((Get-Date -Format "yyyy-MM-dd") -ne "2026-10-30") { exit 0 }
$log = Join-Path $pipe "logs\k2prem_diag_task_$(Get-Date -Format yyyyMMdd_HHmmss).log"
# 日付タブが無いと collect_tasks が失敗するので先に作成(冪等スキップ)
& $py -u "$pipe\copy_apokin_dated_tabs.py" *>&1 | Out-File -FilePath $log -Encoding utf8 -Append
& $py -u "$pipe\k2prem_diag.py" *>&1 | Out-File -FilePath $log -Encoding utf8 -Append
exit 0
