# アポ禁 朝バッチ 日次ラッパー (タスク ApokinDaily / 6:00 + ログオン/ロック解除の保険)
#   run_apokin_daily.py を呼ぶ。ステップ: a1/b(解約者)→cs(CS/エスカレ)→c(成約DL)→d(日付タブ)→③再構成(TL/WM)→③電番アポ禁(TL/WM)
#   -Auto 無し => --mode prep (Sheets系はライブ更新・③オムニはpreflight+スクショのみ=書込みなし。監督/検証用)
#   -Auto 有り => --mode go --auto (③オムニもライブ書込み。完全無人・本番)
#   当日ログに APOKIN_DONE_yyyyMMdd があれば同日内スキップ(冪等)。6:00が飛んでも保険トリガーで自己回復。
#   ★高stakes処理。無人化(-Auto)は監督付き検証後にのみ。土日は投入なし。
param([switch]$Auto)
$ErrorActionPreference = "Continue"
$dir  = "C:\Users\syota\OneDrive\dashboard"
$pipe = "$dir\omni_pipeline"
$py   = "$dir\.venv\Scripts\python.exe"
Set-Location $dir
$env:PYTHONUTF8 = "1"; $env:REPISUTO_HEADLESS = "1"; $env:OMNI_HEADLESS = "1"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

# 土日は処理しない(朝の架電が無い)
$now = Get-Date
if ($now.DayOfWeek -eq 'Saturday' -or $now.DayOfWeek -eq 'Sunday') { exit 0 }

$logDir = Join-Path $pipe "logs"
if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir | Out-Null }

# 冪等: 当日分が既に正常終了ならスキップ
$today = Get-Date -Format "yyyyMMdd"
$doneMark = "APOKIN_DONE_$today"
$existing = @(Get-ChildItem $logDir -Filter "apokin_daily_$today*.log" -ErrorAction SilentlyContinue)
foreach ($l in $existing) {
    if (Select-String -Path $l.FullName -Pattern $doneMark -SimpleMatch -Encoding UTF8 -Quiet) { exit 0 }
}

$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$log = Join-Path $logDir "apokin_daily_$stamp.log"
function Log($m) { "$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))  $m" | Out-File -FilePath $log -Encoding utf8 -Append }

$mode = if ($Auto) { "go" } else { "prep" }
Log "=== 開始 (Auto=$Auto mode=$mode) ==="
try {
    if ($Auto) {
        & $py -u "$pipe\run_apokin_daily.py" --mode go --notify *>&1 | Out-File -FilePath $log -Encoding utf8 -Append
    } else {
        & $py -u "$pipe\run_apokin_daily.py" --mode prep --notify *>&1 | Out-File -FilePath $log -Encoding utf8 -Append
    }
    $rc = $LASTEXITCODE; Log "run_apokin_daily.py exit=$rc"
    if ($rc -ne 0) { Log "!!! バッチ失敗 exit=$rc"; exit 1 }
    Log $doneMark; Log "=== 正常終了 ==="
    # 完了/一部失敗の通知は run_apokin_daily.py 側が --notify でChatwork(OB room)へ送信
}
catch {
    Log "!!! エラー: $_"; exit 1
}
finally {
    Get-ChildItem $logDir -Filter "apokin_daily_*.log" |
        Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } |
        Remove-Item -Force -ErrorAction SilentlyContinue
}
exit 0
