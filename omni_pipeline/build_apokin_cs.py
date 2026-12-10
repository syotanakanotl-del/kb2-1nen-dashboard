# -*- coding: utf-8 -*-
"""アポ禁 元データ準備 P3: CS/エスカレ(A-2/A-3)→「【CS情報シート成約】<商材>」タブへ(湊手動A-2/A-3の自動化)。

出典/確定: docs/apokin_data_prep.md(湊回答2026-10-16 msg2162754330418360320)。
A-2 コース変更希望OB: D=商材 & V∈成約2種 → AB(マスタID)/B=AE(既存成約商品)空ならAU(クロス商品コース)。
A-3 成約データ(商材別SID): 〜12/13=エスカレフォーム(AN='成約'&Q=商材→N) / 12/14〜=成約タブ(D=商材→F)。B='IBロイヤル'。湊さん2026-12-10。
重複除外: 既にCSタブA列(注文ID)にあるマスタIDは追加しない(色=重複)。
電話(C列): マスタID一括でリピスト検索して取得(未実装部分)。末尾追記。

使い方:
  python build_apokin_cs.py --collect       # A-2/A-3収集+重複除外(読取のみ・件数表示)
"""
import sys, os, argparse, collections, datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding="utf-8")
import inject_apokin as ia

SHEET_A = "1_MpuAhM7C55YFQepPiJUJqocvJvd3qaaY6EvmXlYhtE"       # OB架電不可【ウェル】(貼付先)
COURSE_SID = "1P1yUEZkJIhCvO5Wu8ZsiUVPM03Q5tEXxsWFDhlGgJXE"    # IB→OB コース変更希望
COURSE_TAB = "コース変更希望OB"
# エスカレフォーム 商材別SID(タブ名共通「エスカレフォーム」・ヘッダrow2)
ESC_SID = {
    "ミカ": "1ynB7tsgmbx24EB4k4KN7y3LjLxYyOvnliE_GnE6sXcY",
    "キラー": "1V4-YsQKCaGryU8kjKu0zgP2AdjPHx7ITovcuzDKtXTs",
    "キラⅡ": "1V4-YsQKCaGryU8kjKu0zgP2AdjPHx7ITovcuzDKtXTs",
    "キラDROP": "1V4-YsQKCaGryU8kjKu0zgP2AdjPHx7ITovcuzDKtXTs",
    "ペルル": "1QFu_k7RWgVrcfmytmXC4oRipYmjQF-6-b6_lPmG-8NI",
    "ペルル美容液": "1QFu_k7RWgVrcfmytmXC4oRipYmjQF-6-b6_lPmG-8NI",
    "テナル": "1H9y9l94SiQGIZf0e-iEv1UCt_QGJSEt110mnGbu_8JM",
    "メンディー": "1LInjrIWhDYKoXPffApqa4wEaneN7hQe53nVKu6w8vVw",
}
ESC_TAB = "エスカレフォーム"
# ★2026-12-14〜 A-3の取得元が「エスカレフォーム」タブ→「成約」タブへ変更(湊さん 2026-12-10 msg2182786707609755648)。
#   旧(〜12/13): エスカレフォーム(ヘッダrow2・データrow3+) AN(39)='成約' & Q(16)=商材 → N(13)=マスタID。
#   新(12/14〜): 成約(ヘッダrow1・データrow2+) D(3)=商材 → F(5)=マスタID。成約タブは全行が成約=ロイヤル可否フィルタ不要。
#   ★12/11は従来通り(湊さん明示)。日付ゲートで切替(12/12-13の土日も自動的に旧のまま)。
SEIYAKU_TAB = "成約"
SEIYAKU_SWITCH_DATE = datetime.date(2026, 12, 14)
# 商材 → 貼付先CSタブ名(label表記ゆれに注意: キラーⅡ/キラーDROP/メンディ)
CS_TAB = {
    "ミカ": "【CS情報シート成約】ミカ", "キラー": "【CS情報シート成約】キラー",
    "キラⅡ": "【CS情報シート成約】キラーⅡ", "キラDROP": "【CS情報シート成約】キラーDROP",
    "ペルル": "【CS情報シート成約】ペルル", "ペルル美容液": "【CS情報シート成約】ペルル美容液",
    "テナル": "【Cス情報シート成約】テナル".replace("ス","ス"), "メンディー": "【CS情報シート成約】メンディ",
}
CS_TAB["テナル"] = "【CS情報シート成約】テナル"
PROD_ORDER = ["ミカ", "キラー", "キラⅡ", "キラDROP", "ペルル", "ペルル美容液", "テナル", "メンディー"]
SEIYAKU_V = {"成約(クロス商品のみ)", "成約(既存商品のみ)", "成約(既存商品＆クロス)"}   # 湊確認済(2026-10-19 msg2163803550)

def _valid_mid(s):
    s = (s or "").strip()
    return s.isdigit() and len(s) >= 6   # 注文ID(マスタID)は概ね7桁。"1"等の不正値を除外

def _prod_from_name(name):
    """商品名(フル) → 商材キー。"""
    n = name or ""; u = n.upper()
    if "美容液" in n: return "ペルル美容液"
    if "DROP" in u: return "キラDROP"
    if "Ⅱ" in n or "II" in u: return "キラⅡ"
    if "キラ" in n or "KILLER" in u: return "キラー"
    if "ミカ" in n or "MIKA" in u: return "ミカ"
    if "ペルル" in n or "セボン" in n: return "ペルル"
    if "テナル" in n: return "テナル"
    if "メンディ" in n or "オモイコ" in n: return "メンディー"
    return None

def collect_a2(sh):
    """コース変更希望OB → {商材: [(マスタID, B値)]}。"""
    out = collections.defaultdict(list)
    vals = sh.values().get(spreadsheetId=COURSE_SID, range=f"'{COURSE_TAB}'!A2:AU").execute().get("values", [])
    for r in vals:
        def g(i): return (r[i].strip() if len(r) > i and r[i] else "")
        d, v, mid, ae, au = g(3), g(21), g(27), g(30), g(46)
        if v not in SEIYAKU_V or not _valid_mid(mid):
            continue
        prod = _prod_from_name(d)
        if not prod:
            continue
        out[prod].append((mid, ae or au))
    return out

def collect_a3(sh, today=None):
    """成約データ(商材別SID) → {商材: [(マスタID, 'IBロイヤル')]}。
       〜2026/12/13: エスカレフォーム(ヘッダrow2・データrow3+) AN(39)='成約' & Q(16)=商材 → N(13)=マスタID。
       2026/12/14〜: 成約タブ(ヘッダrow1・データrow2+) D(3)=商材 → F(5)=マスタID(成約タブは全行成約=可否フィルタ不要)。
       切替は run 日付で判定(SEIYAKU_SWITCH_DATE)。湊さん 2026-12-10。"""
    today = today or datetime.date.today()
    use_new = today >= SEIYAKU_SWITCH_DATE
    out = collections.defaultdict(list)
    for prod, sid in ESC_SID.items():
        rng = f"'{SEIYAKU_TAB}'!A2:F" if use_new else f"'{ESC_TAB}'!A3:AN"
        try:
            vals = sh.values().get(spreadsheetId=sid, range=rng).execute().get("values", [])
        except Exception as e:
            print(f"    ⚠ {'成約' if use_new else 'エスカレ'} {prod} ({sid}) アクセス不可: {str(e)[:60]}")
            continue
        for r in vals:
            def g(i): return (r[i].strip() if len(r) > i and r[i] else "")
            if use_new:
                q, n = g(3), g(5)            # D=商品名 / F=マスタID(成約タブ=全行成約)
                if not _valid_mid(n):
                    continue
            else:
                n, q, an = g(13), g(16), g(39)   # N=マスタID / Q=商品名 / AN=ロイヤル可否
                if an != "成約" or not _valid_mid(n):
                    continue
            if _prod_from_name(q) != prod:
                continue
            out[prod].append((n, "IBロイヤル"))
    return out

def _existing_ids(sh, prod):
    tab = CS_TAB[prod]
    v = sh.values().get(spreadsheetId=SHEET_A, range=f"'{tab}'!A3:A").execute().get("values", [])
    return set(r[0].strip() for r in v if r and r[0].strip())

def collect_all(verbose=True):
    """A-2+A-3を収集し、CSタブ既存マスタIDを重複除外。戻り {商材:[(マスタID,B値)]}。"""
    sh = ia._sheets()
    a2 = collect_a2(sh); a3 = collect_a3(sh)
    result = {}
    for prod in PROD_ORDER:
        rows = a2.get(prod, []) + a3.get(prod, [])
        # マスタID単位で重複排除(バッチ内) + 既存除外
        existing = _existing_ids(sh, prod)
        seen = set(); dedup = []
        for mid, b in rows:
            if mid in existing or mid in seen:
                continue
            seen.add(mid); dedup.append((mid, b))
        result[prod] = dedup
        if verbose:
            print(f"  {prod:<12} A2={len(a2.get(prod,[]))} A3={len(a3.get(prod,[]))} 既存除外後={len(dedup)}")
    return result

# 商材 → (リピスト店舗, (新)OB架電/解約者リスト テンプレ)。電話番号取得用(注文ID+電話を含むCSV)。
ACCT_TMPL = {
    "ミカ": ("mika", "custom_csv196"),
    "キラー": ("killerburner", "custom_csv169"), "キラⅡ": ("killerburner", "custom_csv169"),
    "キラDROP": ("killerburner", "custom_csv169"),
    "ペルル": ("perle", "custom_csv119"), "ペルル美容液": ("perle", "custom_csv119"),
    "テナル": ("tenal", "custom_csv86"), "メンディー": ("mandy", "custom_csv75"),
}

def _dl_cs_phones(page, ex, store, ids, tmpl):
    """受付番号(マスタID)でリピスト検索→CSV DL。★状態フィルタ(解約済み/停止)は掛けない
    (解約・停止した顧客の電話も取得したいため。build_platinum版と違う点)。"""
    url = ex._cfg(store)["download_url"]
    page.goto(url, wait_until="networkidle"); page.wait_for_timeout(600)
    if page.locator("#search_order_id_list").count() == 0:
        ex._auto_login(page, store); page.goto(url, wait_until="networkidle"); page.wait_for_timeout(600)
    page.locator("#search_order_id_list_flg").click()
    page.locator("#search_order_id_list").wait_for(state="attached", timeout=30000)
    page.evaluate("""(v)=>{const t=document.querySelector('#search_order_id_list');t.value=v;t.dispatchEvent(new Event('change',{bubbles:true}));}""", "\n".join(ids))
    # ★解約済み/停止のフィルタは掛けない(全状態の受注を返す)
    page.locator("#btn_kensaku").click(no_wait_after=True, force=True, timeout=10000)
    sel = page.locator('select[name="system_name"]')
    try: sel.wait_for(state="attached", timeout=60000)
    except Exception: return None
    page.wait_for_timeout(1000)
    ok = page.evaluate("""(p)=>{const s=document.querySelector("select[name='system_name']");if(!s||![...s.options].some(o=>o.value===p))return false;s.value=p;s.dispatchEvent(new Event('change',{bubbles:true}));return true;}""", tmpl)
    if not ok: return None
    with page.expect_download(timeout=300000) as dl:
        page.get_by_role("button", name="検索結果をCSVでダウンロード").click()
    return dl.value

def lookup_phones(ids_by_prod, headless=True):
    """{商材:[マスタID...]} → {マスタID: 電話番号}。店舗ごとにリピスト受付番号検索しCSVから取得。"""
    import io, csv as _csv, importlib
    import extract_repisuto as ex
    import build_platinum_src as plat
    from playwright.sync_api import sync_playwright
    # 店舗ごとにIDを集約
    by_store = collections.defaultdict(lambda: {"ids": set(), "tmpl": None})
    for prod, ids in ids_by_prod.items():
        if prod not in ACCT_TMPL or not ids: continue
        store, tmpl = ACCT_TMPL[prod]
        by_store[store]["ids"].update(ids); by_store[store]["tmpl"] = tmpl
    phones = {}
    for store, info in by_store.items():
        ids = sorted(info["ids"])
        if not ids: continue
        with sync_playwright() as p:
            ctx, page = ex._new_context(p, store)
            try:
                dl = _dl_cs_phones(page, ex, store, ids, info["tmpl"])
                if dl is None:
                    print(f"    ⚠ {store} 電話検索0件"); continue
                raw = open(dl.path(), "rb").read() if False else None
                path = os.path.join(ex.OUT_DIR, f"cs_phones_{store}.csv"); dl.save_as(path)
                data = open(path, "rb").read()
                for enc in ("cp932", "utf-8-sig", "utf-8"):
                    try: text = data.decode(enc); break
                    except Exception: continue
                rows = list(_csv.reader(io.StringIO(text)))
                # (新)OB架電/解約者リスト: col1=電話, col3=注文ID
                for r in rows[1:]:
                    if len(r) > 3 and r[3].strip():
                        phones[r[3].strip()] = r[1].strip() if len(r) > 1 else ""
                print(f"    {store}: ID{len(ids)}件検索 → 電話取得{sum(1 for i in ids if phones.get(i))}件")
            finally:
                ctx.close()
    return phones

def _cs_append_row(sh, tab):
    """CSタブA列の既存データの次の行番号(追記開始行)。row1タイトル/row2ヘッダ/row3+データ。"""
    v = sh.values().get(spreadsheetId=SHEET_A, range=f"'{tab}'!A3:A").execute().get("values", [])
    return 3 + len(v)

def apply_cs(dry=False, test_tabs=None, only=None):
    """収集→重複除外→電話検索→各CSタブへ[マスタID,商品名/IBロイヤル,電話]を末尾追記。
    test_tabs: {商材:タブ名} を渡すとそのタブ(複製)に書く(scratch検証用)。only: 指定商材のみ処理。"""
    sh = ia._sheets()
    res = collect_all(verbose=True)
    if only:
        res = {only: res.get(only, [])}
    ids_by_prod = {p: [mid for mid, _ in rows] for p, rows in res.items()}
    phones = lookup_phones(ids_by_prod)
    total = 0
    for prod in ([only] if only else PROD_ORDER):
        rows = res.get(prod, [])
        if not rows: continue
        tab = (test_tabs or {}).get(prod, CS_TAB[prod])
        body = [[mid, b, phones.get(mid, "")] for mid, b in rows]
        if dry:
            print(f"  [dry] {prod} → {tab} {len(body)}行追記予定"); total += len(body); continue
        start = _cs_append_row(sh, tab)
        sh.values().update(spreadsheetId=SHEET_A, range=f"'{tab}'!A{start}",
                           valueInputOption="RAW", body={"values": body}).execute()
        print(f"  ✓ {prod} → {tab} {len(body)}行追記(row{start}〜)")
        total += len(body)
    print(f"合計{total}行")
    return total

def scratch_cs(prod):
    """1商材のCSタブを複製して追記検証→削除。ライブ無影響。"""
    sh = ia._sheets()
    tab = CS_TAB[prod]; test = (tab + "_AItest")[:95]
    meta = sh.get(spreadsheetId=SHEET_A, fields="sheets(properties(title,sheetId))").execute()
    tmap = {s["properties"]["title"]: s["properties"]["sheetId"] for s in meta["sheets"]}
    if test in tmap:
        sh.batchUpdate(spreadsheetId=SHEET_A, body={"requests": [{"deleteSheet": {"sheetId": tmap[test]}}]}).execute()
    dup = sh.batchUpdate(spreadsheetId=SHEET_A, body={"requests": [{"duplicateSheet": {"sourceSheetId": tmap[tab], "newSheetName": test}}]}).execute()
    nid = dup["replies"][0]["duplicateSheet"]["properties"]["sheetId"]
    print(f"  複製: {test}")
    try:
        before = _cs_append_row(sh, test)
        apply_cs(dry=False, test_tabs={prod: test}, only=prod)
        after = _cs_append_row(sh, test)
        back = sh.values().get(spreadsheetId=SHEET_A, range=f"'{test}'!A{before}:C{after-1}").execute().get("values", [])
        print(f"  追記行(row{before}〜{after-1}): {len(back)}行")
        for r in back[:5]: print("    ", r)
    finally:
        sh.batchUpdate(spreadsheetId=SHEET_A, body={"requests": [{"deleteSheet": {"sheetId": nid}}]}).execute()
        print(f"  削除: {test}")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--collect", action="store_true")
    ap.add_argument("--phones", action="store_true", help="収集+電話検索(読取のみ)")
    ap.add_argument("--scratch", default=None, help="商材名で貼付をscratch検証")
    ap.add_argument("--apply-dry", action="store_true")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    if a.collect:
        print("=== CS/エスカレ 収集+重複除外(読取のみ) ===")
        res = collect_all()
        tot = sum(len(v) for v in res.values())
        print(f"新規マスタID合計: {tot}")
        for prod, rows in res.items():
            if rows: print(f"  {prod} 先頭:", rows[:2])
        return
    if a.phones:
        print("=== 収集+重複除外→電話一括検索(読取のみ) ===")
        res = collect_all()
        ids_by_prod = {p: [mid for mid, _ in rows] for p, rows in res.items()}
        phones = lookup_phones(ids_by_prod)
        print(f"電話取得: {len(phones)}件")
        for prod, rows in res.items():
            for mid, b in rows[:3]:
                print(f"  {prod} {mid} / B={b} / 電話={phones.get(mid,'(未取得)')}")
        return
    if a.scratch:
        scratch_cs(a.scratch); return
    if a.apply or a.apply_dry:
        print(f"=== CS/エスカレ 貼付 {'(dry)' if a.apply_dry else '(ライブ)'} ===")
        apply_cs(dry=a.apply_dry); return
    print("用途: --collect / --phones / --scratch <商材> / --apply-dry / --apply")

if __name__ == "__main__":
    main()
