# アポ禁 自動化 初回実行ランブック（監督付き）

## ★オーケストレーション（run_apokin_daily.py）2026-10-14
AI側の全工程を順に実行: A-1/B(解約者) → C(成約DL) → D(日付タブコピー) → ③再構成(TL/WM) → ③電番アポ禁(TL/WM)。
モード: `--mode dry`(全dry/preflight・書込みなし) / `--mode prep`(A-1/B/C/Dライブ＋③preflight＝③書込み前レビュー) / `--mode go`(③もsubmit)。
部分実行 `--steps a1,b,c,d,recon_tl,recon_wm,denban_tl,denban_wm`、`--notify`でOB roomへ完了/失敗通知。
A/B→休眠タブ(IMPORTRANGE)反映ラグのため D 前に待機(env APOKIN_IR_WAIT 既定90s)。

### 運用フロー（湊さんのCS手動を残す形・P3未自動化）
1. 湊さんが A-2/A-3(CS/エスカレ) を手動更新 → 中野へ連絡
2. `python run_apokin_daily.py --mode prep --notify`
   = AIが A-1/B(解約者)・C(成約)・D(日付タブ) をライブ反映 ＋ ③を preflight(オムニ書込みなし・recon_*.png生成)
3. ③の最終画面スクショ(data/recon_<tenant>_<group>_<key>.png)を湊さんへ送付 → OK確認
4. OK後: `python run_apokin_daily.py --mode go --steps recon_tl,recon_wm,denban_tl,denban_wm`
   = ③をsubmit(オムニへアポ禁書込み)。※初回は--autoを外し確認停止で1件ずつ承認推奨
★初回は各ステップを監督。特に③のオムニ書込みは湊さんのスクショOK後。A-1/B/C/Dも初回ライブなので結果確認。


対象: 朝のアポ禁処理 ③オムニ処理 ＝ **電番アポ禁登録（両テナント）＋ リスト再構成（両テナント）**。
本番＝オムニへの書込み（高stakes・取消手間あり）なので、**小さく始めて確認→拡大**。全て確認停止ゲート付き。
関連: docs/apokin_process_analysis.md §8-18、project_apokin_automation（メモリ）。

## 0. 前提チェック（当日朝）
- [ ] アポ禁履歴2610に当日の日次タブ（`9:30/MMDD` `休眠/MMDD` `9:30架電前解約者/MMDD`）が生成されている。
      ★**朝一は当日の `休眠/MMDD` はまだ無い**（毎日「休眠」タブをコピーして `休眠/MMDD` を作る運用＝湊 msg2159964097）。
      **当日 `休眠/MMDD`（例 休眠/10/09）が作成されてから実行すること**。未作成だと電番アポ禁/再構成が0件 or エラーになる。
      → 当日分を回すなら、タブができているか先に確認（inject_apokin --dry が0件でないこと等）。
- [ ] 当日（例 10/09）なら `RECON_MMDD` は**未設定**でよい（既定=当日JST）。前日分を回す場合のみ `RECON_MMDD=10/08` 等を設定。
- [ ] venv: `C:\Users\syota\OneDrive\dashboard\.venv\Scripts\python.exe`、cwd=`omni_pipeline`、`$env:PYTHONUTF8="1"`。
- [ ] **テナントは順次実行**（TLとWMを並行しない＝複数タブ検出でセッションが壊れる）。

## 1. まず全体を preflight（読み取りのみ・書込みなし）で確認
件数・グループ解決・フォーム設定が正しいか、スクショで確認する。

```
# 再構成（検証） ※指定完了は押さない
python resaikousei.py --preflight --tenant trustingline
python resaikousei.py --preflight --tenant wellmedia
# 電番アポ禁（検証） ※登録ボタンは押さない
python inject_apokin.py --preflight                 # trustingline
python inject_apokin.py --preflight --tenant wellmedia
```
- 期待: 再構成=各ユニット「検証OK / 該当0件スキップ / 未解決スキップ」。電番アポ禁=各商材「カテゴリ選択OK・電話件数OK」。
- data/ の `recon_<tenant>_<group>_<key>.png` / `apokin_preflight_<tenant>_<商材>.png` を目視。

## ★ 本番実行の共通ルール（ユーザー指示 2026-10-08）
**指定完了（最終書込み）を押す直前の最終画面スクショを湊さんに送り、OKをもらってから実行する。**
- preflight で各グループの最終フォーム画面を `data/recon_<tenant>_<group>_<key>.png` に保存済み。これを湊さんへ送付→確認。
- 承認後に `EXECUTE_OK_RECON_<tenant>` / `EXECUTE_OK_APOKIN_<商材>` を作成して実行。
- 送信先=OB【リスト＆成約処理】room384502294。チャットは絵文字なし。

## 2. 本番は「再構成を1グループだけ」から（最終書込みの初検証）
★再構成の「指定完了→最終確認OK」は**まだ一度も実行していない**。最初に件数の少ない1グループで書込み挙動を確認する。
★**指定完了の直前に最終画面スクショを湊さんへ送付→OK確認→実行**（上記共通ルール）。

```
# 例: TL ミカ 休眠OB だけを submit（確認停止つき）
python resaikousei.py --submit --tenant trustingline --only ミカ --group-type 休眠OB
# → "STATE=READY 実行するには作成: ...EXECUTE_OK_RECON_trustingline" と出て待機する。
#   画面(data/のスクショ)と抽出件数を確認し、問題なければ別ターミナルで:
#   New-Item -ItemType File "omni_pipeline\data\EXECUTE_OK_RECON_trustingline"
# → #dataInfoTrue(指定完了)→OK が押され "STATE=DONE"。
```
- 実行後、オムニのリスト再構成で該当顧客のコール結果が「×アポ禁」(TL)/「アポ禁」(WM)に変わったか確認。
- 問題なければ範囲を広げる（商材/グループ指定を外して全件）。

## 3. 本番 全体（1が成功したら）
```
# 再構成（TL→WMの順・確認停止つき。--auto で無停止=初回は使わない）
python resaikousei.py --submit --tenant trustingline
python resaikousei.py --submit --tenant wellmedia
# 電番アポ禁（登録・確認停止つき）
python inject_apokin.py --submit                 # trustingline
python inject_apokin.py --submit --tenant wellmedia
```
- 各ユニット/商材ごとに `EXECUTE_OK_RECON_<tenant>` / `EXECUTE_OK_APOKIN_<商材>` を作成して承認。

## 4. 未確定・要対応（本番前に解消）
- [x] **電番アポ禁のデータ元**: 湊確認済（msg2159964097）=当日『休眠/MMDD』＋生値。**inject_apokin.collect() 修正済**（collect_colmajor_raw・_mmdd）。--dry検証OK。
- [ ] 電番アポ禁の `--submit` も再構成同様、初回は1商材で挙動確認（確認ポップアップ/結果ログ）。
- [ ] 再構成の確認モーダル（指定完了後の「OK」）の実挙動は初回submitで要確認（コードは best-effort）。

## 5. 無人化（初回が安定した後）
- オーケストレーション（電番アポ禁×2＋再構成×2を順次・--auto・完了/失敗通知）→ run_apokin_daily.ps1（未作成）。
- 朝6時 ApokinDaily タスク（3トリガー・冪等・土日ガード・BOM付きps1）。前日コール結果が6時時点で揃うか（データ生成タイミング）も要確認。

## メモ
- 検索キーは**生値（ハイフン付き）**必須（正規化すると検索フィルタ無効→全件/エラー）。
- 大量件数は JS直接セット（fillは1万件超でtimeout）＝実装済。
- レイアウトは空白無視の正規化一致（WMの全角スペース等）＝実装済。
- 複数タブ検出・timeoutは再ログイン再試行＝実装済。並行実行しないこと。
