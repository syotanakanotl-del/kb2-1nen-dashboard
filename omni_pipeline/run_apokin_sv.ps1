# アポ禁 監督付き初回(10/21) 用ラッパー。Windowsタスクから apokin_sv.py を呼ぶ。
#   -Cmd prep     : prep実行→③preflightスクショをOB roomへ送付(湊さんへ『アポ禁OK』依頼)
#   -Cmd go-if-ok : 湊さんのOKを確認し、あれば③(オムニ本番)を実行。無ければ何もしない。
# apokin_sv.py 側に TARGET_DATE ガード/マーカー/締切があるため、二重実行や対象外日でも安全。
param([ValidateSet('prep','go-if-ok')][string]$Cmd = 'prep')
$ErrorActionPreference = "Continue"
$dir  = "C:\Users\syota\OneDrive\dashboard"
$pipe = "$dir\omni_pipeline"
$py   = "$dir\.venv\Scripts\python.exe"
Set-Location $dir
$env:PYTHONUTF8 = "1"; $env:REPISUTO_HEADLESS = "1"; $env:OMNI_HEADLESS = "1"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$logDir = Join-Path $pipe "logs"
if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir | Out-Null }
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$log = Join-Path $logDir "apokin_sv_task_${Cmd}_$stamp.log"

"$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))  === apokin_sv $Cmd 開始 ===" | Out-File -FilePath $log -Encoding utf8 -Append
& $py -u "$pipe\apokin_sv.py" $Cmd *>&1 | Out-File -FilePath $log -Encoding utf8 -Append
$rc = $LASTEXITCODE
"$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))  === 終了 exit=$rc ===" | Out-File -FilePath $log -Encoding utf8 -Append

# 30日より古いsvタスクログは掃除
Get-ChildItem $logDir -Filter "apokin_sv_task_*.log" |
    Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } |
    Remove-Item -Force -ErrorAction SilentlyContinue
exit $rc
