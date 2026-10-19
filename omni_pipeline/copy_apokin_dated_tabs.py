# -*- coding: utf-8 -*-
"""アポ禁履歴2610: 「休眠」「9:30」「9:30架電前解約者」タブを当日「<base>/MMDD」に値コピー(スナップショット)。

湊さんの手動作業Dの自動化(docs/apokin_data_prep.md)。
★「休眠」「9:30架電前解約者」はIMPORTRANGEでライブに他シートから電話番号を取得しているため、
  単純なシート複製では数式が生きたままになる。→FORMATTED_VALUE(表示値=解決済み)で読み、値として新タブに書く。
冪等: 当日の「<base>/MMDD」が既にあればスキップ。

使い方:
  python copy_apokin_dated_tabs.py --dry
  python copy_apokin_dated_tabs.py                 # 当日分を作成
  python copy_apokin_dated_tabs.py --mmdd 10/13    # 日付指定
"""
import sys, os, argparse, datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding="utf-8")
import inject_apokin as ia   # _sheets / APOKIN_SID を共用

BASES = ["休眠", "9:30", "9:30架電前解約者"]

def _mmdd(ov=None):
    if ov: return ov
    env = os.environ.get("RECON_MMDD")
    if env: return env
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).strftime("%m/%d")

def _existing_titles(sh):
    meta = sh.get(spreadsheetId=ia.APOKIN_SID, fields="sheets(properties(title))").execute()
    return [s["properties"]["title"] for s in meta["sheets"]]

def copy_dated_tabs(mmdd=None, dry=False, bases=None):
    """各baseタブを<base>/MMDDに値コピー。戻り値=結果dict{dst: 'created'|'skip(exists)'|'empty'}。"""
    sh = ia._sheets()
    mmdd = _mmdd(mmdd)
    titles = _existing_titles(sh)
    results = {}
    for base in (bases or BASES):
        dst = f"{base}/{mmdd}"
        if base not in titles:
            print(f"  ✗ 元タブ無し: '{base}'"); results[dst] = "no-src"; continue
        if dst in titles:
            print(f"  - 既存スキップ: '{dst}'"); results[dst] = "skip(exists)"; continue
        # 表示値(IMPORTRANGE解決済み)で全グリッド読み取り
        vals = sh.values().get(spreadsheetId=ia.APOKIN_SID, range=f"'{base}'",
                               valueRenderOption="FORMATTED_VALUE").execute().get("values", [])
        nrow = len(vals); ncol = max((len(r) for r in vals), default=0)
        if nrow == 0:
            print(f"  ✗ 空タブ: '{base}'"); results[dst] = "empty"; continue
        if dry:
            print(f"  [dry] 作成予定 '{dst}' <- '{base}' ({nrow}行×最大{ncol}列, 値コピー)")
            results[dst] = "dry"; continue
        # 新タブ作成
        sh.batchUpdate(spreadsheetId=ia.APOKIN_SID,
                       body={"requests": [{"addSheet": {"properties": {"title": dst}}}]}).execute()
        # 値書込(RAW=表示文字列をそのまま。電話はハイフン付き文字列で保持)
        sh.values().update(spreadsheetId=ia.APOKIN_SID, range=f"'{dst}'!A1",
                           valueInputOption="RAW", body={"values": vals}).execute()
        print(f"  ✓ 作成 '{dst}' <- '{base}' ({nrow}行×最大{ncol}列)")
        results[dst] = "created"
    return results

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--mmdd", default=None, help="例 10/13。既定=当日JST(env RECON_MMDD可)")
    a = ap.parse_args()
    print(f"=== アポ禁 日付別タブ作成 mmdd={_mmdd(a.mmdd)} {'(dry)' if a.dry else ''} ===")
    res = copy_dated_tabs(mmdd=a.mmdd, dry=a.dry)
    print("結果:", res)

if __name__ == "__main__":
    main()
