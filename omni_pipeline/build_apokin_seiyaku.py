# -*- coding: utf-8 -*-
"""アポ禁履歴2610: オムニの「成約アポ禁」6テンプレをDLして2610の成約/TC成約タブへ反映(湊さん手動Cの自動化)。

出典/構造: docs/apokin_data_prep.md。
貼付先タブは A:H(or A:I/A:D)=商材集約FILTER数式(全列参照)、ヘルパー列=商材判定の行数式(事前充填)。
→ データ列(J:N / F:J)だけを値更新すれば、ヘルパー/集約は自動再計算。データ列以外は触らない。

テンプレ→貼付先(列はCSVのA〜E=リスト名/電話番号/コール結果/顧客ナンバー/注文ナンバー):
  成約アポ禁(1年)        wellmedia   → 「成約」J:K(リスト名/電話番号)全更新 … mode=seiyaku_1nen
  成約アポ禁(電話重複分)  trustingline→ 「成約」J:N の下に追記            … mode=seiyaku_dup
  成約アポ禁(かご落ち)    trustingline→ 「TC成約かご落ち」F:J 全更新        … mode=replace
  成約アポ禁(プレミアム)  trustingline→ 「TC成約プレミアム」J:N 全更新      … mode=replace
  成約アポ禁(プラチナ)    trustingline→ 「TC成約プラチナ」J:N 全更新        … mode=replace
  成約アポ禁(休眠)        trustingline→ 「TC成約休眠」J:N 全更新            … mode=replace

使い方:
  python build_apokin_seiyaku.py --dl-only            # DLのみ(data/に保存・書込みなし)
  python build_apokin_seiyaku.py --scratch プレミアム  # 貼付先の複製タブで書込み検証→削除
  python build_apokin_seiyaku.py --replace-only       # TC成約4タブ(全更新)のみライブ反映
  python build_apokin_seiyaku.py                       # 全6(成約の1年/重複含む)ライブ反映 ※要調整
"""
import sys, os, io, csv, datetime, argparse, importlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding="utf-8")
import inject_apokin as ia   # _sheets / APOKIN_SID

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

# 貼付先設定。start=データ開始列, ncol=書込む列数, fill=ヘルパー数式の事前充填下限(ここまでクリア)。全て全更新(replace)。
# ★成約タブ: テンプレ「成約アポ禁(1年)」を前営業日〜前日で抽出すると電話重複分も同梱される(湊2026-10-13)。
#   貼付はリスト名/電話番号(J:K 2列)のみでA〜H列に自動分配。別途の電話重複分DLは不要。
CONFIG = {
    "成約アポ禁(1年)":       {"tenant": "wellmedia",    "tab": "成約",            "start": "J", "ncol": 2, "fill": 2001},
    "成約アポ禁(かご落ち)":   {"tenant": "trustingline", "tab": "TC成約かご落ち",  "start": "F", "ncol": 5, "fill": 1000},
    "成約アポ禁(プレミアム)": {"tenant": "trustingline", "tab": "TC成約プレミアム","start": "J", "ncol": 5, "fill": 864},
    "成約アポ禁(プラチナ)":   {"tenant": "trustingline", "tab": "TC成約プラチナ",  "start": "J", "ncol": 5, "fill": 864},
    "成約アポ禁(休眠)":       {"tenant": "trustingline", "tab": "TC成約休眠",      "start": "J", "ncol": 5, "fill": 864},
}

def _prev_bizday(d):
    x = d - datetime.timedelta(days=1)
    while x.weekday() >= 5:
        x -= datetime.timedelta(days=1)
    return x

def _period(today=None):
    """期間=前営業日〜1日前(湊手順)。戻り(d_from,d_to)。"""
    today = today or datetime.date.today()
    return _prev_bizday(today), today - datetime.timedelta(days=1)

def _col(idx0):
    """0始まり列番号→A1列名(A..Z想定。本用途は最大O=14)。"""
    return chr(ord("A") + idx0)

def _end_col(start, ncol):
    return chr(ord(start) + ncol - 1)

def dl_template(template, d_from, d_to, headless=True):
    """指定テナント・テンプレでCSVをDLし、ヘッダ除くデータ行(list[list])を返す。extract_omni流用。"""
    cfg = CONFIG[template]
    os.environ["OMNI_HOST"] = cfg["tenant"]
    os.environ["OMNI_HEADLESS"] = "1" if headless else "0"
    os.environ["OMNI_TEMPLATE"] = template
    safe = template.replace("(", "_").replace(")", "").replace("（", "_").replace("）", "")
    os.environ["OMNI_OUT_PREFIX"] = "seiyaku_" + safe
    import extract_omni as eo
    importlib.reload(eo)   # OMNI_HOST/TEMPLATE を反映
    path = eo.do_download_range(d_from, d_to)
    raw = open(path, encoding="cp932", errors="replace").read()
    rows = list(csv.reader(io.StringIO(raw)))
    return rows[1:] if rows else [], path   # ヘッダ除く

def write_replace(sh, tab, start, ncol, data_rows, fill):
    """全更新: データ列(start〜start+ncol-1)をrow2..fillでクリアし、data_rows(各行ncol列)を書込。他列不変。"""
    end = _end_col(start, ncol)
    sh.values().clear(spreadsheetId=ia.APOKIN_SID, range=f"'{tab}'!{start}2:{end}{fill}", body={}).execute()
    body = [r[:ncol] + [""] * (ncol - len(r)) for r in data_rows]
    if body:
        sh.values().update(spreadsheetId=ia.APOKIN_SID, range=f"'{tab}'!{start}2",
                           valueInputOption="RAW", body={"values": body}).execute()
    return len(body)

def scratch_test(template, headless=True):
    """貼付先タブを複製(<tab>_AItest)→そこにDLデータを書込→集約数式が計算されるか確認→削除。ライブ無影響。"""
    cfg = CONFIG[template]
    sh = ia._sheets()
    src_tab = cfg["tab"]; test_tab = src_tab + "_AItest"
    # 既存のテスト残骸を掃除
    meta = sh.get(spreadsheetId=ia.APOKIN_SID, fields="sheets(properties(title,sheetId))").execute()
    tmap = {s["properties"]["title"]: s["properties"]["sheetId"] for s in meta["sheets"]}
    if test_tab in tmap:
        sh.batchUpdate(spreadsheetId=ia.APOKIN_SID, body={"requests": [{"deleteSheet": {"sheetId": tmap[test_tab]}}]}).execute()
    src_id = tmap[src_tab]
    # 複製→リネーム
    dup = sh.batchUpdate(spreadsheetId=ia.APOKIN_SID, body={"requests": [{"duplicateSheet": {"sourceSheetId": src_id, "newSheetName": test_tab}}]}).execute()
    new_id = dup["replies"][0]["duplicateSheet"]["properties"]["sheetId"]
    print(f"  複製作成: {test_tab}")
    try:
        d_from, d_to = _period()
        print(f"  DL {template} 期間 {d_from}〜{d_to}")
        rows, path = dl_template(template, d_from, d_to, headless=headless)
        print(f"  DL {len(rows)}行 ({os.path.basename(path)})")
        n = write_replace(sh, test_tab, cfg["start"], cfg["ncol"], rows, cfg["fill"])
        print(f"  書込 {n}行 → {test_tab}!{cfg['start']}2")
        # 集約(A:H)が計算されたか: 集約内の電話番号集合 == DLの電話番号集合(col B) を照合
        def _istel(s):
            s = str(s or "").strip(); d = "".join(c for c in s if c.isdigit()); return 10 <= len(d) <= 11
        # TCかご落ちはA:D集約。他はA:H(or A:I)。広めにA:Iを読む
        agg = sh.values().get(spreadsheetId=ia.APOKIN_SID, range=f"'{test_tab}'!A2:I").execute().get("values", [])
        agg_tel = set(str(c).strip() for r in agg for c in r if _istel(c))
        dl_tel = set(r[1].strip() for r in rows if len(r) > 1 and _istel(r[1]))
        ok = agg_tel == dl_tel
        print(f"  集約内電話={len(agg_tel)}  DL電話={len(dl_tel)}  一致={ok}")
        if not ok:
            print(f"    集約のみ:{list(agg_tel-dl_tel)[:3]}  DLのみ:{list(dl_tel-agg_tel)[:3]}")
        return ok
    finally:
        sh.batchUpdate(spreadsheetId=ia.APOKIN_SID, body={"requests": [{"deleteSheet": {"sheetId": new_id}}]}).execute()
        print(f"  テストタブ削除: {test_tab}")

def apply_all(dry=False, headless=True):
    """全5テンプレをDL→2610の各タブへ全更新で反映(ライブ)。dry=DLのみで件数表示(書込みなし)。戻り結果dict。"""
    sh = ia._sheets()
    d_from, d_to = _period()
    print(f"=== 成約アポ禁 反映 期間{d_from}〜{d_to} {'(dry)' if dry else '(ライブ書込)'} ===")
    # テナント毎にまとめて(wellmedia→trustingline)reload回数を抑える
    order = sorted(CONFIG, key=lambda k: CONFIG[k]["tenant"] != "wellmedia")
    results = {}
    for t in order:
        cfg = CONFIG[t]
        rows, path = dl_template(t, d_from, d_to, headless=headless)
        if dry:
            print(f"  [dry] {t} -> {cfg['tab']}!{cfg['start']}列 {len(rows)}行")
            results[t] = len(rows); continue
        n = write_replace(sh, cfg["tab"], cfg["start"], cfg["ncol"], rows, cfg["fill"])
        print(f"  ✓ {t} -> {cfg['tab']}!{cfg['start']}2 {n}行 反映")
        results[t] = n
    print("結果:", results)
    return results

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dl-only", action="store_true")
    ap.add_argument("--scratch", default=None, help="テンプレ短縮名(プレミアム/プラチナ/休眠/かご落ち/1年)")
    ap.add_argument("--apply-dry", action="store_true", help="全5タブDL→件数表示(書込みなし)")
    ap.add_argument("--apply", action="store_true", help="全5タブをライブ2610へ全更新反映")
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()
    if a.apply or a.apply_dry:
        apply_all(dry=a.apply_dry)
        return
    if a.scratch:
        key = next((k for k in CONFIG if a.scratch in k), None)
        if not key:
            print("該当テンプレ無し:", a.scratch, "候補:", list(CONFIG)); return
        ok = scratch_test(key)
        print("検証:", "OK" if ok else "★不一致")
        return
    if a.dl_only:
        d_from, d_to = _period()
        for t in CONFIG:
            rows, path = dl_template(t, d_from, d_to)
            print(f"{t}: {len(rows)}行 -> {os.path.basename(path)}")
        return
    print("用途を指定: --scratch <名> / --dl-only")

if __name__ == "__main__":
    main()
