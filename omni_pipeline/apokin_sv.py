# -*- coding: utf-8 -*-
"""アポ禁 監督付き初回ライブ(2026-10-20)用ヘルパー。

Bプラン(自動起動)の実体。2つの予約タスクから呼ばれる:
  TASK1 (6:15 one-shot)  : prep 実行後 → `python apokin_sv.py notify`
                           ③preflightスクショをzip化し、OB room(384502294)へサマリ＋zipを投稿。
                           湊さんに『アポ禁OK』返信を依頼。PREP_DONEマーカー(投稿msg_id/時刻)を書く。
  TASK2 (7:00-08:15 毎回) : `python apokin_sv.py go-if-ok`
                           PREP投稿以降の湊さん(aid7496714)の返信を見て、
                             『アポ禁OK』 → (now<=08:15 かつ未実行)なら run_apokin_daily --mode go を実行→完了投稿→GO_DONE
                             NG系        → ③実行せず停止ack→GO_DONE
                             それ以外    → WAIT(何もしない)
                           08:15超で未承認 → タイムアウト投稿(従来どおり手動依頼)→GO_DONE
                           ★9時架電開始前に③を終える必要があるため 08:15 を過ぎたら自動goはしない(安全側)。

安全装置:
  - TARGET_DATE(2026-10-20)以外の日は全サブコマンドが即no-op(予約が翌日以降に残っても無害)。
  - GO_DONE / GO_RUNNING マーカーで二重実行・多重起動を防止。
  - goは『湊さんの明示OK』が無い限り絶対に実行しない(デフォルト=何もしない)。
"""
import sys, os, json, glob, zipfile, datetime, subprocess, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, ROOT)
PY = sys.executable

JST = datetime.timezone(datetime.timedelta(hours=9))
TARGET_DATE = os.environ.get("APOKIN_SV_DATE", "2026-10-26")  # 件数検証の日。これ以外の日は no-op(env上書き可)。チェックボックス修正後の件数照合を10/23に実施
GO_CUTOFF = (8, 20)                  # この時刻(JST)を過ぎたら自動goはしない(9時架電前に終える安全側。湊さんには8:15目安で依頼し、ディスパッチ遅延ぶんの余裕として8:20)
ROOM = 384502294
MINATO = 7496714                     # 湊さん
NAKANO = 9445445                     # 中野さん
APPROVE = "アポ禁ok"                  # 承認トークン(小文字・空白除去で判定)
STOP_TOKENS = ["ng", "ストップ", "中止", "待", "違", "だめ", "ダメ", "やめ"]
LOGDIR = os.path.join(HERE, "logs")

def _now():
    return datetime.datetime.now(JST)

def _today():
    return _now().strftime("%Y-%m-%d")

def _datestamp():
    return _now().strftime("%Y%m%d")

def _mark(name):
    return os.path.join(LOGDIR, f"{name}_{_datestamp()}")

def _cw():
    from lib.chatwork import Chatwork
    return Chatwork()

def _guard_date():
    if _today() != TARGET_DATE:
        print(f"SKIP: 本日({_today()})は対象日({TARGET_DATE})でないため何もしません。")
        return False
    return True

# ---------------- notify (TASK1: prep後) ----------------
def _collect_screenshots():
    import inject_apokin as ia
    d = ia.DATA_ROOT
    shots = sorted(glob.glob(os.path.join(d, "recon_*.png")) +
                   glob.glob(os.path.join(d, "apokin_preflight_*.png")))
    return d, shots

def _extract_summary():
    """直近の recon/denban ステップログから検証サマリを作る。
    ★再構成は5000件ずつ分割実行するためグループ別に抽出件数を合算して表示(湊さんの手動件数と比較しやすく)。"""
    import collections as _c
    lines = []
    # --- 再構成(TL/WM): グループ×キー種別で抽出件数を合算 ---
    rx = re.compile(r"(【[^】]*】[^\[]*)\[(tel|order)\]\s*抽出([0-9,]+)件.*?(検証OK|不一致)")
    rx0 = re.compile(r"(【[^】]*】[^\[]*)\[(tel|order)\]\s*該当0件")
    for step in ("recon_tl", "recon_wm"):
        fs = sorted(glob.glob(os.path.join(LOGDIR, f"apokin_{step}_*.log")))
        if not fs:
            continue
        txt = open(fs[-1], encoding="utf-8", errors="replace").read()
        agg = _c.OrderedDict()   # (group,key) -> [total, nbatch, ng]
        zero = []
        for ln in txt.splitlines():
            m = rx.search(ln)
            if m:
                g = m.group(1).strip(); k = m.group(2)
                n = int(m.group(3).replace(",", "")); ng = (m.group(4) != "検証OK")
                e = agg.setdefault((g, k), [0, 0, False])
                e[0] += n; e[1] += 1; e[2] = e[2] or ng
                continue
            m0 = rx0.search(ln)
            if m0:
                zero.append(f"{m0.group(1).strip()} [{m0.group(2)}]")
        mtot = re.search(r"=== 集計 ===\s*(\{.*\})", txt)
        lines.append(f"[{step}] {mtot.group(1) if mtot else ''}")
        for (g, k), (tot, nb, ng) in agg.items():
            bt = f" ({nb}バッチ合算)" if nb > 1 else ""
            lines.append(f"  {g} [{k}] 抽出計{tot}件{bt}{' ★検証不一致' if ng else ''}")
        if zero:
            lines.append(f"  (該当0件=スキップ: {len(zero)}グループ)")
    # --- 電番アポ禁(TL/WM): カテゴリ/件数行 ---
    for step in ("denban_tl", "denban_wm"):
        fs = sorted(glob.glob(os.path.join(LOGDIR, f"apokin_{step}_*.log")))
        if not fs:
            continue
        txt = open(fs[-1], encoding="utf-8", errors="replace").read()
        picked = [s.strip() for s in txt.splitlines()
                  if re.search(r"(カテゴリ|cat).*件|登録件数|新規\d|=== 集計", s)]
        if picked:
            lines.append(f"[{step}]")
            lines.extend("  " + p for p in picked[:40])
    return "\n".join(lines) if lines else "(サマリ抽出なし。zip内スクショをご確認ください)"

def cmd_notify():
    if not _guard_date():
        return 0
    cw = _cw()
    d, shots = _collect_screenshots()
    zip_path = os.path.join(LOGDIR, f"apokin_sv_shots_{_datestamp()}.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for s in shots:
            z.write(s, os.path.basename(s))
    summary = _extract_summary()
    body = (
        f"[To:{MINATO}]湊 裕矢さん\n"
        f"[info][title]アポ禁 件数検証(AI・コール結果チェック修正後) {_today()}[/title]"
        f"AIが本日分のprep(解約者/CS/成約/日付タブ)と③再構成のpreflightまで完了しました(オムニへの書込みはしていません)。\n"
        f"先日のチェックボックス修正(未コール/再架電可/時間指定/×失注)後の再構成件数が、湊さんの手動件数と一致するかの『件数確認』です。\n\n"
        f"{summary}\n\n"
        f"お願い: 本日は湊さんは通常どおり手動でアポ禁処理をお願いします。そのうえで、上記AIの再構成件数が湊さんの手動件数とおおむね一致しているか教えてください。"
        f"(★本日AIはオムニへの③本番実行(go)はしません＝件数照合のみ。添付zipに③確認画面スクショ)\n"
        f"ズレている商材があれば商材名と件数を教えていただけると助かります。[/info]"
    )
    rid = ROOM
    with open(zip_path, "rb") as fp:
        files = {"file": (os.path.basename(zip_path), fp, "application/zip")}
        data = {"message": body, "self_unread": 0}
        r = cw._session.post(f"https://api.chatwork.com/v2/rooms/{rid}/files",
                             files=files, data=data, timeout=120)
    if not r.ok:
        # 添付失敗時はテキストだけでも送る
        print(f"  添付失敗 {r.status_code}: {r.text[:200]} → テキストのみ投稿")
        res = cw.post(rid, body + f"\n(スクショzip添付に失敗: {zip_path})")
        msg_id = res.get("message_id")
    else:
        fid = (r.json() or {}).get("file_id")
        print(f"  添付投稿OK file_id={fid}")
        # file_id では message_id が返らないため、直後に目印の軽いテキストは打たず、
        # 投稿時刻を基準に go-if-ok 側で以降の返信を見る。
        msg_id = None
    marker = _mark("APOKIN_SV_PREP_DONE")
    with open(marker, "w", encoding="utf-8") as f:
        json.dump({"post_epoch": int(_now().timestamp()), "post_message_id": msg_id,
                   "zip": zip_path, "shots": len(shots)}, f, ensure_ascii=False)
    print(f"PREP_DONE: スクショ{len(shots)}枚zip={zip_path} 投稿済 marker={marker}")
    # 中野さんへも一報
    try:
        cw.post(rid, f"[To:{NAKANO}]中野翔太さん\n(AI)アポ禁prep完了・③スクショを湊さんへ送付しました。湊さんの『アポ禁OK』待ちです。")
    except Exception:
        pass
    return 0

# ---------------- go-if-ok (TASK2) ----------------
def _prep_marker():
    fs = sorted(glob.glob(os.path.join(LOGDIR, "APOKIN_SV_PREP_DONE_*")))
    if not fs:
        return None
    try:
        return json.load(open(fs[-1], encoding="utf-8"))
    except Exception:
        return {"post_epoch": 0}

def _minato_decision(post_epoch):
    """PREP投稿以降の湊さんメッセージを見て approve/stop/wait を返す。"""
    cw = _cw()
    msgs = cw.messages(ROOM, force=True) or []
    approve = False
    stop = False
    for m in msgs:
        if str(m.get("account", {}).get("account_id")) != str(MINATO):
            continue
        if int(m.get("send_time", 0)) < int(post_epoch):
            continue
        body = (m.get("body") or "").lower().replace(" ", "").replace("　", "")
        if APPROVE in body:
            approve = True
        if any(t in body for t in STOP_TOKENS):
            stop = True
    if stop:
        return "stop"
    if approve:
        return "approve"
    return "wait"

def cmd_go_if_ok():
    if not _guard_date():
        return 0
    if os.path.exists(_mark("APOKIN_SV_GO_DONE")):
        print("DONE: 既に③判断済み(GO_DONE)。no-op。")
        return 0
    if os.path.exists(_mark("APOKIN_SV_GO_RUNNING")):
        print("RUNNING: ③実行中の別プロセスあり。no-op。")
        return 0
    pm = _prep_marker()
    if not pm:
        print("WAIT: PREP_DONE未検出(prep未完)。")
        return 0
    cw = _cw()
    decision = _minato_decision(pm.get("post_epoch", 0))
    now = _now()
    cutoff = now.replace(hour=GO_CUTOFF[0], minute=GO_CUTOFF[1], second=0, microsecond=0)
    if decision == "stop":
        with open(_mark("APOKIN_SV_GO_DONE"), "w", encoding="utf-8") as f:
            f.write("stop")
        cw.post(ROOM, f"[To:{MINATO}]湊 裕矢さん\n(AI)承知しました。③は実行せず、手動対応にお任せします。オムニは空いていますので操作いただけます。ご指摘ありがとうございます。")
        print("STOP: 湊さんから停止指示。③未実行。")
        return 0
    if decision == "approve":
        if now > cutoff:
            with open(_mark("APOKIN_SV_GO_DONE"), "w", encoding="utf-8") as f:
                f.write("approve-too-late")
            cw.post(ROOM, f"[To:{MINATO}]湊 裕矢さん\n(AI)OKをいただきましたが、9時の架電開始前に③を終えるための締切を過ぎたため、安全のため自動実行は見送ります。オムニは空いていますので、本日は従来どおり手動でお願いできますか。")
            print("TOO_LATE: 承認あるが締切超過。③未実行。")
            return 0
        # === ③ 本番実行 ===
        open(_mark("APOKIN_SV_GO_RUNNING"), "w").close()
        try:
            cw.post(ROOM, f"[To:{MINATO}]湊 裕矢さん\n(AI)OKありがとうございます。これからオムニへ③(再構成・電番アポ禁)を本番実行します。完了まで数十分、オムニを触らずお待ちください。")
            cmd = [PY, os.path.join(HERE, "run_apokin_daily.py"), "--mode", "go",
                   "--steps", "recon_tl,recon_wm,denban_tl,denban_wm", "--notify"]
            r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
            ts = now.strftime("%Y%m%d_%H%M%S")
            logf = os.path.join(LOGDIR, f"apokin_sv_go_{ts}.log")
            with open(logf, "w", encoding="utf-8") as f:
                f.write((r.stdout or "") + "\n--- STDERR ---\n" + (r.stderr or ""))
            ok = (r.returncode == 0)
            with open(_mark("APOKIN_SV_GO_DONE"), "w", encoding="utf-8") as f:
                f.write("go-ok" if ok else f"go-fail-{r.returncode}")
            if ok:
                cw.post(ROOM, f"[To:{MINATO}]湊 裕矢さん\n(AI)③本番実行が完了しました。本日のアポ禁処理はAIで一通り完了です。\n★オムニの処理は終わりましたので、オムニを操作いただいて大丈夫です。念のため最終確認をお願いします。(ログ:{logf})")
                print(f"GO_OK: ③完了 log={logf}")
            else:
                cw.post(ROOM, f"[To:{MINATO}]湊 裕矢さん\n[To:{NAKANO}]中野翔太さん\n(AI)③本番実行でエラーが発生しました(code={r.returncode})。AIはオムニから抜けましたので、オムニは操作いただけます。お手数ですが残りは手動でご対応をお願いします。(ログ:{logf})")
                print(f"GO_FAIL: code={r.returncode} log={logf}")
        finally:
            try: os.remove(_mark("APOKIN_SV_GO_RUNNING"))
            except Exception: pass
        return 0
    # wait
    if now > cutoff:
        with open(_mark("APOKIN_SV_GO_DONE"), "w", encoding="utf-8") as f:
            f.write("timeout-no-ok")
        cw.post(ROOM, f"[To:{MINATO}]湊 裕矢さん\n(AI)締切(9時架電前)までにOK確認が取れなかったため、③の自動実行は見送りました。オムニは空いていますので、本日は従来どおり手動でお願いできますでしょうか。明日以降の運用はまた相談させてください。")
        print("TIMEOUT: 締切まで承認なし。③未実行。")
        return 0
    print("WAIT: 湊さんのOK待ち(まだ締切前)。")
    return 0

# ---------------- prep (TASK1: prep実行→notify) ----------------
def cmd_prep():
    if not _guard_date():
        return 0
    if os.path.exists(_mark("APOKIN_SV_PREP_DONE")) or os.path.exists(_mark("APOKIN_SV_PREP_RUNNING")):
        print("SKIP: prep済 or 実行中。no-op(二重起動防止)。")
        return 0
    open(_mark("APOKIN_SV_PREP_RUNNING"), "w").close()
    try:
        cmd = [PY, os.path.join(HERE, "run_apokin_daily.py"), "--mode", "prep"]
        r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        ts = _now().strftime("%Y%m%d_%H%M%S")
        logf = os.path.join(LOGDIR, f"apokin_sv_prep_{ts}.log")
        with open(logf, "w", encoding="utf-8") as f:
            f.write((r.stdout or "") + "\n--- STDERR ---\n" + (r.stderr or ""))
        if r.returncode != 0:
            with open(_mark("APOKIN_SV_PREP_FAIL"), "w", encoding="utf-8") as f:
                f.write(str(r.returncode))
            try:
                cw = _cw()
                cw.post(ROOM, f"[To:{MINATO}]湊 裕矢さん\n[To:{NAKANO}]中野翔太さん\n(AI)アポ禁prepでエラーが発生しました(code={r.returncode})。本日は従来どおり手動でお願いできますか。(ログ:{logf})")
            except Exception:
                pass
            print(f"PREP_FAIL: code={r.returncode} log={logf} → ③は起動しません(PREP_DONE未作成)。")
            return 0
        print(f"PREP_OK: log={logf} → notify へ")
    finally:
        try: os.remove(_mark("APOKIN_SV_PREP_RUNNING"))
        except Exception: pass
    return cmd_notify()

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "prep":
        sys.exit(cmd_prep())
    elif cmd == "notify":
        sys.exit(cmd_notify())
    elif cmd == "go-if-ok":
        sys.exit(cmd_go_if_ok())
    else:
        print("usage: apokin_sv.py [prep|notify|go-if-ok]")
        sys.exit(2)
