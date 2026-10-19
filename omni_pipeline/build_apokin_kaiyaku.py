# -*- coding: utf-8 -*-
"""アポ禁 元データ準備 P2: リピスト解約DL×2種を2シートへ反映(湊さん手動A-1/Bの自動化)。

出典: docs/apokin_data_prep.md。リピストDL=extract_repisuto流用。
A-1: ★(新)解約者リスト(解約日=前々営業日〜前日・解約済みのみ)→商品コードob始まり除去→
     OB架電不可【ウェル】の「【解約者】<account>データ入力用」A3:G 全更新。
B : ★永久架電不可更新用csv(解約日=前々営業日〜空白・解約済みのみ)→事由3種×商材フィルタ→
     架電不可・契約書再送付の「架電不可」C:E末尾追記(商品名B/貼付日A・(B,D)重複除外)。

使い方:
  python build_apokin_kaiyaku.py --dl-a1 mika        # A-1のDLのみ(列確認)
  python build_apokin_kaiyaku.py --scratch-a1 mika   # A-1を複製タブで書込検証→削除
  python build_apokin_kaiyaku.py --apply-a1          # A-1を全アカウント ライブ全更新
"""
import sys, os, io, csv, datetime, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding="utf-8")
import inject_apokin as ia
import extract_repisuto as E
from playwright.sync_api import sync_playwright

SHEET_A = "1_MpuAhM7C55YFQepPiJUJqocvJvd3qaaY6EvmXlYhtE"   # OB架電不可【ウェル】
SHEET_B = "1HOSGlgAqEVksb1YILorhGSoRLhrbKvChv8YpFuP9XaU"   # 架電不可・契約書再送付

# A-1: ★(新)解約者リスト のテンプレ値 と 貼付先タブ(アカウント別)
A1 = {
    "mika":        {"tmpl": "custom_csv200", "tab": "【解約者】ミカ  データ入力用"},
    "killerburner":{"tmpl": "custom_csv172", "tab": "【解約者】キラシリーズデータ入力用 "},
    "perle":       {"tmpl": "custom_csv122", "tab": "【解約者】ペルル/ペルル美容液 データ入力用"},
    "tenal":       {"tmpl": "custom_csv89",  "tab": "【解約者】テナル  データ入力用"},
    "mandy":       {"tmpl": "custom_csv80",  "tab": "【解約者】メンディー  データ入力用"},
}
# B: ★永久架電不可更新用csv のテンプレ値
B_TMPL = {"mika": "custom_csv254", "killerburner": "custom_csv228", "perle": "custom_csv169",
          "tenal": "custom_csv133", "mandy": "custom_csv136"}
B_REASONS = ["CS電話解約（架電不可）", "メール解約(架電不可)", "文書、消費者センターより解約"]

def _prev_bizday(d):
    x = d - datetime.timedelta(days=1)
    while x.weekday() >= 5:
        x -= datetime.timedelta(days=1)
    return x

def _period_a1(today=None):
    """A-1: 前々営業日〜前日。"""
    today = today or datetime.date.today()
    d_to = today - datetime.timedelta(days=1)          # 前日
    d_from = _prev_bizday(_prev_bizday(today))          # 前々営業日
    return d_from, d_to

def dl_kaiyaku(acct, tmpl, d_from, d_to=None, headless=True):
    """解約日[d_from,d_to]で定期マスタ管理を検索(解約済みのみ)→tmplでCSV DL。d_to=Noneは終了日空白。戻り(rows,path)。"""
    out = os.path.join(E.OUT_DIR, f"kaiyaku_{acct}_{tmpl}.csv")
    os.makedirs(E.OUT_DIR, exist_ok=True)
    with sync_playwright() as p:
        ctx, page = E._new_context(p, acct)
        try:
            url = E._cfg(acct)["download_url"]
            page.goto(url, wait_until="networkidle"); page.wait_for_timeout(600)
            if page.locator("#search_product_id_list").count() == 0:
                E._auto_login(page, acct); page.goto(url, wait_until="networkidle")
            page.locator("#search_product_id_list").wait_for(timeout=30000)
            page.locator("#search_product_id_list").fill("")
            for sel in ("#search_sorder", "#search_eorder"):
                if page.locator(sel).count():
                    page.locator(sel).fill("")
            # 解約済み受注のみを表示する
            cb = page.locator("#search_disp_stop_only")
            if cb.count() and not cb.is_checked():
                cb.check()
            # 解約日
            page.locator("#search_start_canceled_date").fill(d_from.strftime("%Y-%m-%d"))
            page.locator("#search_start_canceled_date").dispatch_event("change")
            ev = page.locator("#search_end_canceled_date")
            ev.fill(d_to.strftime("%Y-%m-%d") if d_to else "")
            ev.dispatch_event("change")
            page.get_by_role("button", name="この条件で検索する").click()
            page.wait_for_load_state("networkidle"); page.wait_for_timeout(2000)
            sel = page.locator('select[name="system_name"]')
            try:
                sel.wait_for(timeout=30000)
            except Exception:
                return [], None   # 0件
            sel.select_option(tmpl)
            with page.expect_download(timeout=300000) as dl:
                page.get_by_role("button", name="検索結果をCSVでダウンロード").click()
            dl.value.save_as(out)
        finally:
            ctx.close()
    raw = open(out, "rb").read()
    for enc in ("cp932", "utf-8-sig", "utf-8"):
        try:
            text = raw.decode(enc); break
        except Exception:
            continue
    rows = list(csv.reader(io.StringIO(text)))
    return rows, out

def _clean_a1(rows):
    """A-1: ヘッダ除き、E列(商品コード,idx4)がobから始まる行(成約特典)を除去。A:G(7列)に整える。"""
    out = []
    for r in rows[1:] if rows else []:
        if len(r) < 5:
            continue
        code = (r[4] or "").strip().lower()
        if code.startswith("ob"):
            continue
        out.append((r + [""] * 7)[:7])
    return out

def write_a1(sh, tab, rows, fill=1000):
    """A-1全更新: 貼付先タブのA3:G{fill}をクリアし、rows(各7列)をA3から書込。row1/2(タイトル/ヘッダ)は不変。"""
    sh.values().clear(spreadsheetId=SHEET_A, range=f"'{tab}'!A3:G{fill}", body={}).execute()
    body = [(r + [""] * 7)[:7] for r in rows]
    if body:
        sh.values().update(spreadsheetId=SHEET_A, range=f"'{tab}'!A3",
                           valueInputOption="RAW", body={"values": body}).execute()
    return len(body)

def scratch_a1(acct, headless=True):
    """A-1を貼付先の複製タブで検証(書込→件数確認→削除)。ライブ無影響。"""
    sh = ia._sheets()
    tab = A1[acct]["tab"]; test = (tab.strip() + "_AItest")[:90]
    meta = sh.get(spreadsheetId=SHEET_A, fields="sheets(properties(title,sheetId))").execute()
    tmap = {s["properties"]["title"]: s["properties"]["sheetId"] for s in meta["sheets"]}
    if test in tmap:
        sh.batchUpdate(spreadsheetId=SHEET_A, body={"requests": [{"deleteSheet": {"sheetId": tmap[test]}}]}).execute()
    dup = sh.batchUpdate(spreadsheetId=SHEET_A, body={"requests": [{"duplicateSheet": {"sourceSheetId": tmap[tab], "newSheetName": test}}]}).execute()
    new_id = dup["replies"][0]["duplicateSheet"]["properties"]["sheetId"]
    print(f"  複製: {test}")
    try:
        d_from, d_to = _period_a1()
        rows, path = dl_kaiyaku(acct, A1[acct]["tmpl"], d_from, d_to, headless=headless)
        cleaned = _clean_a1(rows)
        n = write_a1(sh, test, cleaned)
        back = sh.values().get(spreadsheetId=SHEET_A, range=f"'{test}'!A3:G").execute().get("values", [])
        back = [r for r in back if any(c.strip() for c in r)]
        ok = len(back) == len(cleaned)
        print(f"  DL{len(rows)-1 if rows else 0}行→ob除去{len(cleaned)}→書込{n}→読戻{len(back)}  一致={ok}")
        return ok
    finally:
        sh.batchUpdate(spreadsheetId=SHEET_A, body={"requests": [{"deleteSheet": {"sheetId": new_id}}]}).execute()
        print(f"  削除: {test}")

def apply_a1(dry=False):
    """A-1を全5アカウント、ライブのOB架電不可【ウェル】へ全更新反映。"""
    sh = ia._sheets()
    d_from, d_to = _period_a1()
    print(f"=== A-1(解約者) 反映 期間{d_from}〜{d_to} {'(dry)' if dry else '(ライブ)'} ===")
    res = {}
    for acct, cfg in A1.items():
        rows, path = dl_kaiyaku(acct, cfg["tmpl"], d_from, d_to)
        cleaned = _clean_a1(rows)
        if dry:
            print(f"  [dry] {acct} -> {cfg['tab']} {len(cleaned)}行"); res[acct] = len(cleaned); continue
        n = write_a1(sh, cfg["tab"], cleaned)
        print(f"  ✓ {acct} -> {cfg['tab']} {n}行"); res[acct] = n
    print("結果:", res); return res

# ---------------- B: ★永久架電不可更新用csv → 「架電不可」タブ末尾追記 ----------------
ACCT_LABEL = {"mika": "ミカ", "tenal": "テナル", "mandy": "メンディー"}  # 単一商材アカウント

def _period_b(today=None):
    """B: 前々営業日〜(空白)。"""
    today = today or datetime.date.today()
    return _prev_bizday(_prev_bizday(today)), None

def _norm(s):
    return (s or "").replace("（", "(").replace("）", ")").replace("、", ",").replace("　", "").strip()

def _label_b(acct, code, name):
    """B: 架電不可タブのB列(商品名)ラベルを決定。ミカ/キラー/キラーⅡ/キラDROP/ペルル/ペルル美容液/テナル/メンディー。"""
    if acct in ACCT_LABEL:
        return ACCT_LABEL[acct]
    c = (code or "").lower(); u = (name or "").upper()
    if acct == "killerburner":
        if "DROP" in u or "drop" in c:
            return "キラDROP"
        if "second" in c or "Ⅱ" in (name or "") or "II" in u:
            return "キラーⅡ"
        return "キラー"
    if acct == "perle":
        # ペルル美容液=「Perle Savon serum」(code ps_serum) / 成約特典「ペルルセボンセラム」(code ob_gift_pss)。
        # ペルルセボン(素ペルル)=perle-savon(serum/セラム無し)。
        nm = (name or "")
        if "serum" in c or "pss" in c or "serum" in nm.lower() or "セラム" in nm or "美容液" in nm:
            return "ペルル美容液"
        return "ペルル"
    return None

def build_b_rows(acct, rows, today=None):
    """DL行→事由3種フィルタ→架電不可用行[貼付日,商品名,姓名,マスタID,電話,備考空]に整形。戻り list[list(6)]。"""
    today = today or datetime.date.today()
    ds = today.strftime("%Y/%m/%d")
    reasons = set(_norm(x) for x in B_REASONS)
    out = []
    for r in rows[1:] if rows else []:
        if len(r) < 6:
            continue
        if _norm(r[5]) not in reasons:
            continue
        label = _label_b(acct, r[3], r[4])
        if not label:
            continue
        out.append([ds, label, r[0].strip(), r[1].strip(), r[2].strip(), ""])
    return out

def _existing_pairs(sh):
    """架電不可タブの既存(B商品名, DマスタID)ペア集合。"""
    v = sh.values().get(spreadsheetId=SHEET_B, range="'架電不可'!B2:D").execute().get("values", [])
    return set(((r[0].strip() if len(r) > 0 else ""), (r[2].strip() if len(r) > 2 else "")) for r in v if any(c.strip() for c in r)), len(v)

def append_b(sh, new_rows, existing_pairs, existing_len):
    """既存(B,D)と重複しない行だけ 架電不可 末尾(A{existing_len+2})に追記。戻り(追記数,重複除外数)。"""
    seen = set(existing_pairs)
    dedup = []
    for row in new_rows:
        key = (row[1], row[3])  # (商品名, マスタID)
        if key in seen:
            continue
        seen.add(key); dedup.append(row)
    if dedup:
        start = existing_len + 2  # ヘッダ1行+データexisting_len → 次の行
        sh.values().update(spreadsheetId=SHEET_B, range=f"'架電不可'!A{start}",
                           valueInputOption="RAW", body={"values": dedup}).execute()
    return len(dedup), len(new_rows) - len(dedup)

def apply_b(dry=False):
    """B: 全5アカウントDL→事由フィルタ→架電不可タブ末尾に重複除外して追記(ライブ)。"""
    sh = ia._sheets()
    d_from, _ = _period_b()
    print(f"=== B(永久架電不可) 反映 期間{d_from}〜(空白) {'(dry)' if dry else '(ライブ)'} ===")
    existing_pairs, existing_len = _existing_pairs(sh)
    print(f"  既存架電不可 {existing_len}行")
    total_add = 0
    for acct in A1:  # 5アカウント
        rows, path = dl_kaiyaku(acct, B_TMPL[acct], d_from, None)
        built = build_b_rows(acct, rows)
        if dry:
            # dry時は重複除外数だけ計算
            seen = set(existing_pairs); add = sum(1 for r in built if (r[1], r[3]) not in seen and not seen.add((r[1], r[3])))
            print(f"  [dry] {acct}: DL{max(0,len(rows)-1)}→事由/商材{len(built)}→新規{add}"); continue
        add, dup = append_b(sh, built, existing_pairs, existing_len)
        existing_len += add
        existing_pairs |= set((r[1], r[3]) for r in built)
        total_add += add
        print(f"  ✓ {acct}: DL{max(0,len(rows)-1)}→事由/商材{len(built)}→追記{add}(重複除外{dup})")
    print(f"結果: 追記合計{total_add}行")
    return total_add

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dl-a1", default=None, help="アカウント名でA-1 DLのみ(列確認)")
    ap.add_argument("--apply-b", action="store_true")
    ap.add_argument("--apply-b-dry", action="store_true")
    ap.add_argument("--scratch-a1", default=None, help="アカウント名でA-1を複製タブ検証")
    ap.add_argument("--apply-a1", action="store_true")
    ap.add_argument("--apply-a1-dry", action="store_true")
    a = ap.parse_args()
    if a.scratch_a1:
        print("検証:", "OK" if scratch_a1(a.scratch_a1) else "★不一致"); return
    if a.apply_a1 or a.apply_a1_dry:
        apply_a1(dry=a.apply_a1_dry); return
    if a.apply_b or a.apply_b_dry:
        apply_b(dry=a.apply_b_dry); return
    if a.dl_a1:
        acct = a.dl_a1
        d_from, d_to = _period_a1()
        rows, path = dl_kaiyaku(acct, A1[acct]["tmpl"], d_from, d_to)
        print(f"{acct} A-1 期間{d_from}〜{d_to}: {len(rows)}行(ヘッダ込) -> {path}")
        if rows:
            print("ヘッダ:", rows[0])
            for r in rows[1:4]:
                print("  ", r)
            cleaned = _clean_a1(rows)
            print(f"ob除去後: {len(cleaned)}行  先頭:", cleaned[0] if cleaned else None)
        return
    print("用途: --dl-a1 <account>")

if __name__ == "__main__":
    main()

def _dl_b_sample(acct="mika"):
    import datetime as dt
    d_from=_prev_bizday(_prev_bizday(dt.date.today()))
    rows,path=dl_kaiyaku(acct, B_TMPL[acct], d_from, None)  # 終了日空白
    print(f"{acct} B 期間{d_from}〜(空白): {len(rows)}行(込ヘッダ) -> {path}")
    if rows:
        print("ヘッダ:", rows[0])
        for r in rows[1:4]: print("  ", r)
