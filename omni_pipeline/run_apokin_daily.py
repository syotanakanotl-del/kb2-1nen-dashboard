# -*- coding: utf-8 -*-
"""アポ禁 朝バッチ オーケストレーション（骨組み）。

湊さんの手動A-2/A-3(CS/エスカレ)完了後に、AI側を順に実行する:
  A-1/B(解約者) → C(成約DL) → D(日付タブコピー) → ③再構成(TL/WM) → ③電番アポ禁(TL/WM)
※A-1/B→休眠タブ(IMPORTRANGE)の反映にラグがあるため D 前に待機を入れる。

モード:
  --mode dry  : 全ステップ dry/preflight（書込みなし・動作確認）
  --mode prep : A-1/B/C/D をライブ反映、③は preflight のみ（オムニ書込みなし＝最終画面レビュー用）
  --mode go   : A-1/B/C/D ライブ ＋ ③ submit（オムニ書込み）。--auto で無停止

部分実行: --steps a1,b,c,d,recon,denban（既定=全部）
通知: --notify で完了/失敗をChatwork(OB room)へ
"""
import sys, os, subprocess, argparse, datetime, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
OB_ROOM = 384502294
IMPORTRANGE_WAIT = int(os.environ.get("APOKIN_IR_WAIT", "90"))  # A/B→休眠反映待ち(秒)

# 完全自動化(湊の手動分もAI化)用: a1/b(解約者)・cs(CS/エスカレ)→c(成約)・d(日付タブ)→③(再構成・電番)
# ※湊が手動prepを続ける運用では a1/b/cs は --steps から外す(C/D/③のみ)。
ALL_STEPS = ["a1", "b", "cs", "c", "d", "recon_tl", "recon_wm", "denban_tl", "denban_wm"]

def _cmd(step, mode):
    """(step, mode)→実行コマンド(list)。None=そのモードでは実行しない。"""
    dry = (mode == "dry")
    prep = (mode == "prep")
    go = (mode == "go")
    K = os.path.join(HERE, "build_apokin_kaiyaku.py")
    CS = os.path.join(HERE, "build_apokin_cs.py")
    S = os.path.join(HERE, "build_apokin_seiyaku.py")
    D = os.path.join(HERE, "copy_apokin_dated_tabs.py")
    R = os.path.join(HERE, "resaikousei.py")
    I = os.path.join(HERE, "inject_apokin.py")
    if step == "a1":
        return [PY, K, "--apply-a1-dry" if dry else "--apply-a1"]
    if step == "b":
        return [PY, K, "--apply-b-dry" if dry else "--apply-b"]
    if step == "cs":
        return [PY, CS, "--apply-dry" if dry else "--apply"]
    if step == "c":
        return [PY, S, "--apply-dry" if dry else "--apply"]
    if step == "d":
        return [PY, D] + (["--dry"] if dry else [])
    # ③ 再構成 / 電番アポ禁: dry/prep=preflight, go=submit(--auto)
    recon_flag = "--preflight" if (dry or prep) else "--submit"
    auto = [] if (dry or prep) else ["--auto"]
    if step == "recon_tl":
        return [PY, R, recon_flag, "--tenant", "trustingline"] + auto
    if step == "recon_wm":
        return [PY, R, recon_flag, "--tenant", "wellmedia"] + auto
    if step == "denban_tl":
        return [PY, I, recon_flag, "--tenant", "trustingline"] + auto
    if step == "denban_wm":
        return [PY, I, recon_flag, "--tenant", "wellmedia"] + auto
    return None

def _notify(msg):
    try:
        root = os.path.abspath(os.path.join(HERE, ".."))
        sys.path.insert(0, root)
        from lib.chatwork import Chatwork
        Chatwork().post(OB_ROOM, msg)
    except Exception as e:
        print("  (通知失敗:", str(e)[:60], ")")

def run(mode, steps, notify=False):
    ts = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9)))
    print(f"=== アポ禁 朝バッチ mode={mode} steps={steps} {ts:%Y-%m-%d %H:%M} ===")
    results = []
    warnings = []   # (step, [失敗メッセージ...]) : サブプロセスがexit0でも中の一部グループが失敗したもの
    for step in steps:
        cmd = _cmd(step, mode)
        if cmd is None:
            continue
        # A/B の後、D の前に IMPORTRANGE 反映待ち
        if step == "d" and mode != "dry" and any(s in steps for s in ("a1", "b")):
            print(f"  [wait] 休眠タブ反映待ち {IMPORTRANGE_WAIT}s")
            time.sleep(IMPORTRANGE_WAIT)
        print(f"\n--- STEP {step}: {' '.join(os.path.basename(c) if c.endswith('.py') else c for c in cmd)} ---")
        r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True, encoding="utf-8", errors="replace")
        # フル出力をログ保存(失敗グループの特定など診断用)。末尾のみ標準出力へ。
        logf = os.path.join(HERE, "logs", f"apokin_{step}_{datetime.datetime.now():%Y%m%d_%H%M%S}.log")
        try:
            os.makedirs(os.path.dirname(logf), exist_ok=True)
            with open(logf, "w", encoding="utf-8") as _fp:
                _fp.write((r.stdout or "") + ("\n--- STDERR ---\n" + r.stderr if r.stderr else ""))
        except Exception:
            logf = "(保存失敗)"
        tail = "\n".join((r.stdout or "").splitlines()[-12:])
        print(tail)
        print(f"  (フル出力: {logf})")
        # ★サブプロセスが exit0 でも、中で一部グループが失敗していないか集計/マーカーで検出
        step_fail = []
        for ln in (r.stdout or "").splitlines():
            if ("集計" in ln and "{" in ln and any(k in ln for k in ("exception", "layout-fail", "verify-fail", "search-error", "result-fail", "group-fail"))):
                step_fail.append(ln.strip()[:120])
            elif ("✗ レイアウト未解決" in ln) or ("✗ 中止" in ln) or ("フォーム再到達失敗" in ln):
                step_fail.append(ln.strip()[:120])
        if step_fail:
            warnings.append((step, step_fail[:8]))
            print(f"  ⚠ STEP {step} に一部失敗あり: {len(step_fail)}件")
        ok = (r.returncode == 0)
        results.append((step, ok))
        if not ok:
            err = "\n".join((r.stderr or "").splitlines()[-6:])
            print(f"  ✗ STEP {step} 失敗(code={r.returncode})\n{err}")
            if notify:
                _notify(f"[info][title]アポ禁朝バッチ 失敗[/title]mode={mode} step={step} で停止しました。確認お願いします。[/info]")
            print("\n=== 中断（失敗ステップで停止） ===")
            return results
    print("\n=== 完了 ===", results, "warnings:", warnings)
    if notify:
        done = ", ".join(s for s, ok in results if ok)
        if warnings:
            wmsg = "\n".join(f"・{st}: " + " / ".join(fs) for st, fs in warnings)
            _notify(f"[info][title]アポ禁朝バッチ 完了(一部要対応)[/title]mode={mode}\n実行: {done}\n★一部グループが未処理です。手動確認をお願いします:\n{wmsg}[/info]")
        else:
            _notify(f"[info][title]アポ禁朝バッチ 完了[/title]mode={mode}\n実行: {done}[/info]")
    return results

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["dry", "prep", "go"], default="dry")
    ap.add_argument("--steps", default=None, help="カンマ区切り(既定=全部)。例 a1,b,c,d")
    ap.add_argument("--notify", action="store_true")
    a = ap.parse_args()
    steps = [s.strip() for s in a.steps.split(",")] if a.steps else ALL_STEPS
    run(a.mode, steps, notify=a.notify)

if __name__ == "__main__":
    main()
