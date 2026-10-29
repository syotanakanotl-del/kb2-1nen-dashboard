# -*- coding: utf-8 -*-
"""アポ禁 再構成(リスト再構成)のデータ収集＋対象グループ・マッピング。

再構成=投入済みOBリストのコール結果を「×アポ禁(trustingline)/アポ禁(wellmedia)」に変更し架電させない処理。
電番アポ禁登録(inject_apokin.py=休眠タブのみ)とは別。再構成は**全タブ**が対象(湊確定 2026-10-06)。

絞込キー: 電話番号。ただし **CS電話重複 と TC成約重複 は『注文ナンバー』**。
オムニ操作(リスト再構成画面 /Listreconstruction/index)の手順は docs/apokin_process_analysis.md §13-14 参照。
本モジュールは「どのタブの・どの商材の・どのキー(電話/注文ナンバー)を・どのテナントの・どのグループに対して
再構成するか」を確定し、--dry で件数検証する(オムニ非接触)。driver(UI操作)は別途・確認停止・本番はユーザー指示後。

使い方:
  python resaikousei.py --dry      # 収集＆対象グループ・件数の確認(オムニ非接触)
"""
import sys, os, argparse, collections, json
import socket; socket.setdefaulttimeout(300)
sys.stdout.reconfigure(encoding="utf-8")
HERE=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,HERE)
# データ置き場。OMNI_DATA_DIR があればそちらを使う（コードは共有リポジトリ、
# データ(CSV/pkl/フラグ)は OneDrive 側に残すため）。未設定なら隣の data/。
DATA_ROOT = os.environ.get("OMNI_DATA_DIR") or os.path.join(HERE, "data")
import inject_apokin as ia   # _sheets/APOKIN_SID/collect_colmajor/collect_listmajor/prod_from_listname/_is_tel/_normtel/PROD_ORDER/HDR2PROD

PROD_ORDER = ia.PROD_ORDER

# --- 対象グループ(タブ×テナント×商材→グループ種別) 湊回答 2026-10-06 docs§10/§13 ---
# group_type はグループ名の「種別」部分。実グループ名=【(商材表示名)】+種別(driverで実在グループに照合)。
# ※プレミアムは ペルル美容液/キラDROP のみ「プレミアムOB」、他商材は「プレミアム」表記。
TL="trustingline"; WM="wellmedia"
# ★オムニの電話番号検索は1回の投入件数が大きすぎる(目安1万件前後)と取りこぼす。
#   湊さんはタブごとに分けて検索(各〜数千件)するため問題にならないが、AIは複数ソースを
#   1グループ=1検索に合算していたため大商材(キラⅡ/キラDROP/ペ美=1万件超)で抽出が崩落していた(2026-10-21判明)。
#   対策: 各ユニットのキーを RECON_CHUNK 件ずつに分割して検索・再構成する(湊さんのタブ別処理と等価)。
RECON_CHUNK = int(os.environ.get("RECON_CHUNK", "5000"))
# 列メジャータブ(B〜I=商材別電話番号): 9:30 / 休眠 / 9:30架電前解約者 / 成約
COLMAJOR_SOURCES = {
  # ★電話重複はWM側オムニだけで処理(湊確認 2026-10-23)→TLの「電話重複CV1年OB」は対象外にした。
  "9:30":            [(WM, ["1年OB","電話重複CV"]),
                      (TL, ["1年OB","プレミアム","F3","プラチナOB"])],
  "休眠":            [(WM, ["1年OB","電話重複CV"]),
                      (TL, ["1年OB","プレミアム","F3","プラチナOB","1年架電前解約者OB","休眠OB"])],
  "9:30架電前解約者": [(TL, ["1年架電前解約者OB"])],
  "成約":            [(WM, ["1年OB"])],
}
# TC成約(リスト名→商材・電話番号): キー=電話番号。
TC_TEL_SOURCES = {
  "TC成約プレミアム": [(TL, ["プレミアム"])],
  "TC成約プラチナ":   [(TL, ["プラチナOB"])],
  "TC成約休眠":       [(TL, ["休眠OB"])],
  "TC成約かご落ち":   [(TL, ["かご落ちOB"])],
}
# ★電話重複(注文ナンバー)はWM側だけで処理する(湊確認 2026-10-23)。TC成約重複→TLは対象外=空に。
TC_ORDER_SOURCES = {}
# CS: 商材ごとに (1年列, 休眠列, 電話重複列or None)。1年=電話→WM1年OB / 休眠=電話→TL休眠OB / 電話重複=注文ナンバー→WM電話重複CV。
CS_COLS = {  # 0-indexed (docs §12)
  "ミカ":      (1, 2, None),
  "キラー":    (3, 5, 4),
  "キラⅡ":    (6, 8, 7),
  "キラDROP":  (9, 11, 10),
  "ペルル":    (12, 13, None),
  "ペルル美容液":(14, 16, 15),
  "テナル":    (17, 18, None),
  "メンディー":(19, 20, None),
}
CS_DATA_START = 3   # CSデータはr4(index3)から

def _sheets(): return ia._sheets()
import datetime as _dt
def _mmdd():
    # 環境変数 RECON_MMDD(例 10/07)で日付上書き可(テスト/前日分再実行用)。既定=当日JST。
    ov=os.environ.get("RECON_MMDD")
    if ov: return ov
    return _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=9))).strftime("%m/%d")
# 日次タブ(当日MMDD)を使うベース名。成約/CS/TCは単一タブ(日付なし)。
DATED_BASES = {"9:30","休眠","9:30架電前解約者"}
def _tabname(base):
    return f"{base}/{_mmdd()}" if base in DATED_BASES else base

# ★検索キーは生値(ハイフン付き電話/注文ナンバー)をそのまま使う。正規化すると検索の電話フィルタが無効化し全件→4万件(2026-10-07)。
def _is_phone_raw(s):
    s=(s or "").strip()
    if not s or any(c.isalpha() for c in s): return False
    return sum(c.isdigit() for c in s)>=10
def _is_order_raw(s):
    s=(s or "").strip()
    if not s or any(c.isalpha() for c in s): return False
    d=sum(c.isdigit() for c in s); return 4<=d<=9   # 注文ナンバーは7桁程度(電話10桁+と区別)

def _colmajor_raw(vals):
    """列メジャー(B〜I=商材・HDR2PROD)から商材別の電話番号(生値・重複除外・順序保持)。"""
    out=collections.defaultdict(list); seen=collections.defaultdict(set)
    if not vals: return out
    colprod={ci:ia.HDR2PROD[(h or '').strip()] for ci,h in enumerate(vals[0]) if ia.HDR2PROD.get((h or '').strip())}
    for r in vals[1:]:
        for ci,prod in colprod.items():
            if ci<len(r):
                v=(r[ci] or "").strip()
                if _is_phone_raw(v) and v not in seen[prod]: seen[prod].add(v); out[prod].append(v)
    return out
def _tc_tel_raw(vals):
    """TC成約: col9リスト名→商材, col10=電話(生値)。"""
    out=collections.defaultdict(list); seen=collections.defaultdict(set)
    for r in (vals[1:] if vals else []):
        if len(r)>10:
            prod=ia.prod_from_listname(r[9] if len(r)>9 else "")
            v=(r[10] or "").strip()
            if prod and _is_phone_raw(v) and v not in seen[prod]: seen[prod].add(v); out[prod].append(v)
    return out
def _tc_order_raw(vals):
    """TC成約重複: col9リスト名→商材, col13=注文ナンバー(生値)。"""
    out=collections.defaultdict(list); seen=collections.defaultdict(set)
    for r in (vals[1:] if vals else []):
        if len(r)>13:
            prod=ia.prod_from_listname(r[9] if len(r)>9 else "")
            v=(r[13] or "").strip()
            if prod and _is_order_raw(v) and v not in seen[prod]: seen[prod].add(v); out[prod].append(v)
    return out
def _cs_raw(vals):
    """CS: 商材→{'1年':[電話生値],'休眠':[電話生値],'重複':[注文ナンバー生値]}。"""
    out={}
    for prod,(c1,ckm,cdup) in CS_COLS.items():
        d={"1年":[],"休眠":[],"重複":[]}; seen={"1年":set(),"休眠":set(),"重複":set()}
        for r in vals[CS_DATA_START:] if vals else []:
            for keyname,col,pred in (("1年",c1,_is_phone_raw),("休眠",ckm,_is_phone_raw),("重複",cdup,_is_order_raw)):
                if col is not None and len(r)>col:
                    v=(r[col] or "").strip()
                    if pred(v) and v not in seen[keyname]: seen[keyname].add(v); d[keyname].append(v)
        out[prod]=d
    return out

def collect_tasks():
    """再構成タスク一覧。task={tenant,prod,group_type,key('tel'/'order'),keys:[生値],source}。
    日次タブは当日MMDD・検索キーは生値。"""
    sh=_sheets(); tasks=[]
    def add(tenant, prod, gtypes, keyt, keys, source):
        if not keys: return
        for gt in gtypes:
            tasks.append({"tenant":tenant,"prod":prod,"group_type":gt,"key":keyt,"keys":list(keys),"source":source})
    for base, targets in COLMAJOR_SOURCES.items():
        tab=_tabname(base)
        vals=sh.values().get(spreadsheetId=ia.APOKIN_SID,range=f"'{tab}'!A1:N").execute().get("values",[])
        g=_colmajor_raw(vals)
        for tenant,gtypes in targets:
            for prod in PROD_ORDER: add(tenant, prod, gtypes, "tel", g.get(prod,[]), tab)
    for tab, targets in TC_TEL_SOURCES.items():
        vals=sh.values().get(spreadsheetId=ia.APOKIN_SID,range=f"'{tab}'!A1:N").execute().get("values",[])
        g=_tc_tel_raw(vals)
        for tenant,gtypes in targets:
            for prod in PROD_ORDER: add(tenant, prod, gtypes, "tel", g.get(prod,[]), tab)
    for tab, targets in TC_ORDER_SOURCES.items():
        vals=sh.values().get(spreadsheetId=ia.APOKIN_SID,range=f"'{tab}'!A1:N").execute().get("values",[])
        g=_tc_order_raw(vals)
        for tenant,gtypes in targets:
            for prod in PROD_ORDER: add(tenant, prod, gtypes, "order", g.get(prod,[]), tab)
    vals=sh.values().get(spreadsheetId=ia.APOKIN_SID,range="'CS'!A1:AE").execute().get("values",[])
    cs=_cs_raw(vals)
    for prod,d in cs.items():
        add(WM, prod, ["1年OB"], "tel", d["1年"], "CS:1年")
        add(TL, prod, ["休眠OB"], "tel", d["休眠"], "CS:休眠")
        add(WM, prod, ["電話重複CV"], "order", d["重複"], "CS:電話重複")
    return tasks

# ===================== ドライバ(リスト再構成 UI操作) =====================
# レイアウト表示名 = 商材フル名 + 種別サフィックス(完全一致。docs §18)。
PROD_FULL = {"ミカ":"ミカホワイト","キラー":"キラーバーナー","キラⅡ":"キラーバーナーⅡ","キラDROP":"キラーDROP",
             "ペルル":"ペルルセボン","ペルル美容液":"ペルル美容液","テナル":"テナル","メンディー":"オモイコメンディー"}
# レイアウトの種別サフィックス。WMは電話重複CVグループのレイアウトも「電話重複CV1年OB」表記(docs §18)。
TYPE_SUFFIX = {"1年OB":"1年OB","F3":"F3","プレミアム":"プレミアムOB","プラチナOB":"プラチナOB","休眠OB":"休眠OB",
               "1年架電前解約者OB":"1年架電前解約者OB","電話重複CV1年OB":"電話重複CV1年OB","電話重複CV":"電話重複CV1年OB"}
def layout_label(prod, group_type): return PROD_FULL[prod]+TYPE_SUFFIX.get(group_type, group_type)
# オムニの表記ゆれ対策: (tenant, prod, group_type) 単位の完全一致上書き。
# WMのキラDROP 1年OBレイアウトだけ「キラーバーナーDROP」表記(電話重複CVは「キラーDROP」のまま)。実機確認 2026-10-19。
LAYOUT_OVERRIDE = {("wellmedia","キラDROP","1年OB"):"キラーバーナーDROP　1年OB"}
def layout_label_for(tenant, prod, group_type):
    return LAYOUT_OVERRIDE.get((tenant, prod, group_type)) or layout_label(prod, group_type)
def _norm_layout(s):
    import re as _r; return _r.sub(r'[\s　]+','', s or '')
def _select_layout(fr, lay_label):
    """cbLayoutCodeを空白無視の正規化一致でvalue解決して選択。WMは全角スペース等の表記ゆれあり。選択されたoption textを返す(無ければNone)。"""
    return fr.evaluate(r"""(target)=>{const norm=s=>(s||'').replace(/[\s　]+/g,'');const t=norm(target);const sel=document.querySelector('#cbLayoutCode');const o=[...sel.options].find(o=>norm(o.text)===t);if(o){sel.value=o.value;sel.dispatchEvent(new Event('change',{bubbles:true}));return o.text.trim();}return null;}""", lay_label)
APOKIN_RESULT = {"trustingline":"×アポ禁","wellmedia":"アポ禁"}
# ★コール結果検索チェック(未コール/再架電可/時間指定/×失注)はテナント固有ID。実機ダンプで確定。
#   コール結果マスターのIDはテナントごとに別採番のため、同じ _N が別ラベルを指す。
#   WM(wellmedia)  : _0/_29/_2/_16  (2026-10-22ダンプ。WMでは _1/_12/_13=不在①②③)。1年OB/電話重複で湊と一致。
#   TL(trustingline): _0/_1/_12/_13  (2026-10-29ダンプ。TLでは _29/_2/_16=◎プラチナ/◎即配1年/×現アナ)。
#   ★WMのIDをTL全グループにも流用していたのがプレミアム/プラチナ(TL専用)終日0件＝全TLグループ取りこぼしの真因(2026-10-29判明)。
CHK_IDS_BY_TENANT = {
    "wellmedia":    ["checkboxCallResult_0","checkboxCallResult_29","checkboxCallResult_2","checkboxCallResult_16"],
    "trustingline": ["checkboxCallResult_0","checkboxCallResult_1","checkboxCallResult_12","checkboxCallResult_13"],
}
# 選択したチェックのラベルがこの期待に合致するか実行時検証(誤ID再発防止)。
CHK_EXPECT_LABELS = ["未コール","再架電可","時間指定","×失注"]
def chk_ids_for(tenant):
    ids = CHK_IDS_BY_TENANT.get(tenant)
    if not ids:
        raise ValueError(f"CHK_IDS未定義のテナント: {tenant}")
    return ids
# 後方互換(旧参照用・既定=WM)。実処理は chk_ids_for(tenant) を使う。
CHK_IDS = CHK_IDS_BY_TENANT["wellmedia"]

def _set_textarea(fr, selector, text):
    """textareaに値をJS直接セット(大量件数でもfillのようにタイムアウトしない。検索フィルタも効く=検証済 2026-10-08)。"""
    fr.evaluate(r"""(a)=>{const e=document.querySelector(a[0]);if(!e)return;e.value=a[1];['input','change','keyup','blur'].forEach(t=>e.dispatchEvent(new Event(t,{bubbles:true})));}""", [selector, text])

def _open_recon(page, tenant):
    import extract_omni as eo
    LM=f"https://{tenant}.omni-contact.net/Listmanage/index"
    eo._get_main_frame(page)
    page.goto(LM,wait_until="networkidle",timeout=40000); page.wait_for_timeout(1500)
    for fr in page.frames:
        try:
            if fr.query_selector('#lnkListReconstruction'):
                fr.evaluate("()=>document.querySelector('#lnkListReconstruction').click()"); break
        except: pass
    page.wait_for_timeout(3500)
    for fr in page.frames:
        if "Listreconstruction" in (fr.url or ""): return fr
    return page.main_frame

def _reconstruct_unit(fr, page, tenant, group_name, lay_label, keys, key_type, submit, auto, tag=""):
    """1グループ×1キー種別の再構成。preflight=検索＋フォーム設定＋状態検証で停止。submit=指定完了(確認停止ゲート後)。"""
    import os as _os, time as _time, re as _re
    # ★入力順(湊確定 2026-10-08 msg2159663599): 電話番号＋4チェックを先にセット→その後グループ選択→全選択→検索。
    #   (グループ選択→全選択を先にすると、その時点で『4万件』判定が走り大グループで弾かれる。電話フィルタを先に入れておく)
    # ★注文ナンバー欄は #txcustomize_28(WM実機ダンプで確認 2026-10-23)。
    #   旧 #txcustomize_25 は存在せず→注文ナンバーが入力されずフィルタ無しで全件取得していた(電話重複order過多の真因)。
    #   (#txcustomize_27=顧客ナンバー)。電話重複orderはWMのみ(TC側は廃止済)。
    field = "#txTels" if key_type=="tel" else "#txcustomize_28"
    chk_ids = chk_ids_for(tenant)   # ★テナント固有のコール結果ID
    _set_textarea(fr, field, "\n".join(keys))
    for cid in chk_ids:
        try: fr.locator(f"#{cid}").first.check(timeout=4000)
        except: pass
    page.wait_for_timeout(400)
    # ★安全確認: 選択したチェックのラベルが期待(未コール/再架電可/時間指定/×失注)に合致するか。
    #   テナント別ID誤用の再発防止。不一致なら誤った状態をアポ禁化しないよう中断。
    labs = fr.evaluate(r"""(ids)=>ids.map(id=>{const c=document.getElementById(id);if(!c)return null;
        const l=document.querySelector('label[for="'+id+'"]');
        if(l)return (l.textContent||'').trim();
        const pl=c.closest('label');return pl?(pl.textContent||'').trim():'';})""", chk_ids)
    bad=[(i,l) for i,l in zip(chk_ids,labs) if not any(exp in (l or "") for exp in CHK_EXPECT_LABELS)]
    if bad:
        print(f"    ✗ チェックラベル不一致 {tenant}: {bad} → 中断(誤ID防止)"); return "chk-label-mismatch"
    # グループ選択→全選択
    fr.fill("#group_search", group_name); page.wait_for_timeout(900)
    try:
        fr.locator("li.groupSelectList", has_text=group_name).locator("a").first.click(timeout=15000)
    except Exception as e:
        print(f"    ✗ グループ選択失敗 {group_name}: {str(e)[:50]}"); return "group-fail"
    page.wait_for_timeout(2000)
    fr.locator("#listSelectAll").click(timeout=15000); page.wait_for_timeout(1000)
    # 電話番号/チェックが群選択で消えていないか再確認(消えていたら入れ直す)
    cur=fr.evaluate(r"""(a)=>{const f=a[0], ids=a[1];return {tel:(document.querySelector(f)||{value:''}).value.split('\n').filter(x=>x.trim()).length, chk:ids.filter(id=>{const c=document.getElementById(id);return c&&c.checked;}).length};}""", [field, chk_ids])
    if cur["tel"]==0 or cur["chk"]<4:
        _set_textarea(fr, field, "\n".join(keys))
        for cid in chk_ids:
            try: fr.locator(f"#{cid}").first.check(timeout=4000)
            except: pass
        page.wait_for_timeout(300)
    fr.locator("#btnUpSearch").click(timeout=15000, no_wait_after=True); page.wait_for_timeout(7000)
    # 判定: searchresult(リストは変更しない フォーム有)=実行へ / 「該当データが存在しません」=0件スキップ /
    #       それ以外(複数タブ検出等のセッション不調)=再ログインして1回再試行。
    def _state():
        return fr.evaluate(r"""()=>({hasform:/リストは変更しない/.test(document.body.innerText||''),
            nomatch:/該当データが存在しません/.test(document.body.innerText||''),
            over:/一度に移行できる件数|4万件以下になるように/.test(document.body.innerText||'')&&!/リストは変更しない/.test(document.body.innerText||''),
            url:location.href})""")
    st0=_state()
    if st0["nomatch"] and not st0["hasform"]:
        print(f"    - {group_name} [{key_type}] 該当0件 → スキップ"); return "no-match"
    if not st0["hasform"]:
        # セッション不調(複数タブ検出→/index/error 等)。再ログインして同ユニットを1回だけ再試行。
        import extract_omni as _eo
        print(f"    ↻ 検索後フォーム無し({st0['url'][-30:]}) → 再ログインして再試行")
        try: _eo._get_main_frame(page)
        except Exception: pass
        fr2=_open_recon(page, tenant)
        _set_textarea(fr2, field, "\n".join(keys))
        for cid in chk_ids:
            try: fr2.locator(f"#{cid}").first.check(timeout=4000)
            except: pass
        fr2.fill("#group_search", group_name); page.wait_for_timeout(900)
        try: fr2.locator("li.groupSelectList", has_text=group_name).locator("a").first.click(timeout=15000)
        except Exception: pass
        page.wait_for_timeout(2000); fr2.locator("#listSelectAll").click(timeout=15000); page.wait_for_timeout(1000)
        fr2.locator("#btnUpSearch").click(timeout=15000, no_wait_after=True); page.wait_for_timeout(7000)
        fr=fr2; st0=_state()
        if st0["nomatch"] and not st0["hasform"]:
            print(f"    - {group_name} [{key_type}] 該当0件 → スキップ"); return "no-match"
        if not st0["hasform"]:
            print(f"    ✗ 検索失敗(再試行後も) {group_name} url={st0['url'][-30:]}"); return "search-error"
    # 検索後フォーム設定
    fr.locator("#not_change_list").check(timeout=5000); page.wait_for_timeout(400)
    matched=_select_layout(fr, lay_label)   # 空白無視の正規化一致でレイアウトを解決・選択
    if not matched:
        # 診断用: 近い候補(商材名の先頭2文字を含むオプション)を出す。次回のマッピング修正を容易に。
        try:
            # 種別サフィックス(例「1年OB」)を含む全候補を出す→正しい商材接頭辞を特定しやすくする
            suf=_norm_layout(TYPE_SUFFIX.get(key_type, key_type))
            cands=fr.evaluate("(s)=>[...document.querySelectorAll('#cbLayoutCode option')].map(o=>o.text.trim()).filter(t=>t&&t.replace(/[\\s\\u3000]+/g,'').includes(s)).slice(0,40)", suf)
        except Exception: cands=[]
        print(f"    ✗ レイアウト未解決 '{lay_label}' 近い候補:{cands}"); return "layout-fail"
    fr.locator("#callResult3").check(timeout=5000)
    try: fr.select_option("#list_recontruction_callresult", label=APOKIN_RESULT[tenant])
    except Exception as e:
        print(f"    ✗ コール結果'{APOKIN_RESULT[tenant]}'不一致: {str(e)[:40]}"); return "result-fail"
    fr.locator("#changeLatestCallTime").check(timeout=4000)
    fr.locator("#changeLatestCallUser").check(timeout=4000)
    page.wait_for_timeout(500)
    st=fr.evaluate(r"""()=>({layout:document.getElementById('cbLayoutCode').value,
        callResult:[...document.querySelectorAll('input[name="data[SearchForm][callResult]"]:checked')].map(r=>r.value),
        reconType:[...document.querySelectorAll('input[name="data[reconstruction_type]"]:checked')].map(r=>r.value),
        shitei:document.getElementById('list_recontruction_callresult').value,
        shiteiText:(document.getElementById('list_recontruction_callresult').selectedOptions[0]||{}).text||'',
        layoutText:(document.getElementById('cbLayoutCode').selectedOptions[0]||{}).text||'',
        ct:document.getElementById('changeLatestCallTime').checked, cu:document.getElementById('changeLatestCallUser').checked})""")
    ok = (st["reconType"]==["not_change_list"] and st["callResult"]==["3"] and st["ct"] and st["cu"]
          and _norm_layout(st["layoutText"])==_norm_layout(lay_label) and st["shiteiText"]==APOKIN_RESULT[tenant])
    cnt=fr.evaluate(r"""()=>{const m=(document.body.innerText||'').match(/抽出件数[:：]?\s*([0-9,]+)\s*件/)||(document.body.innerText||'').match(/([0-9,]+)\s*件/);return m?m[1]:'?';}""")
    print(f"    {group_name} [{key_type}] 抽出{cnt}件 layout='{st['layoutText']}' 指定='{st['shiteiText']}' 検証{'OK' if ok else '★不一致:'+json.dumps(st,ensure_ascii=False)}")
    if not ok: return "verify-fail"
    shot=_os.path.join(ia.DATA_ROOT, f"recon_{tenant}_{_re.sub(r'[^0-9A-Za-zぁ-んァ-ヶ一-龠]','_',group_name)}_{key_type}{tag}.png")
    try: page.screenshot(path=shot)
    except: pass
    if not submit:
        print(f"      スクショ:{shot} (★指定完了は押していません)"); return "preflight-ok"
    # ===== 本番(確認停止ゲート) =====
    SENT=_os.path.join(ia.DATA_ROOT, f"EXECUTE_OK_RECON_{tenant}")
    if not auto:
        print(f"      STATE=READY 実行するには作成: {SENT}"); w=0
        while not _os.path.exists(SENT) and w<1800: _time.sleep(3); w+=3
        if not _os.path.exists(SENT): print("      STATE=TIMEOUT 実行せず"); return "timeout"
    # 指定完了→最終確認OK。★クリックで画面が遷移し context が壊れることがあるため全て best-effort。
    try: fr.evaluate("()=>{const b=document.querySelector('#dataInfoTrue');if(b)b.click();}")
    except Exception: pass
    page.wait_for_timeout(2500)
    try: fr.evaluate("""()=>{const b=[...document.querySelectorAll('button,input,a,div.btn')].filter(e=>e.offsetParent&&/^(OK|はい|確定)$/.test((e.innerText||e.value||'').trim()));if(b.length)b[0].click();}""")
    except Exception: pass
    try: page.wait_for_load_state("networkidle", timeout=15000)
    except Exception: pass
    page.wait_for_timeout(3000)
    print(f"      STATE=DONE 再構成実行 {group_name} [{key_type}]"); return "done"

def drive(tenant, only_prod=None, submit=False, auto=False, only_group_type=None):
    """再構成driver。tenant内のタスクをグループ解決→(group_name,key)で集約→1件ずつ再構成。"""
    from playwright.sync_api import sync_playwright
    import extract_omni as eo, recon_groups as rg
    _os=os
    os.environ["OMNI_HOST"]=tenant; os.environ.setdefault("OMNI_HEADLESS","1")
    tasks=[t for t in collect_tasks() if t["tenant"]==tenant]
    if only_prod: tasks=[t for t in tasks if t["prod"]==only_prod]
    if only_group_type: tasks=[t for t in tasks if t["group_type"]==only_group_type]
    if not tasks: print(f"{tenant}: 対象タスク無し"); return
    groups=rg.fetch_groups(tenant)
    # 集約: (group_name, lay_label, key) -> union keys(順序保持)
    units={}; skipped=[]
    for t in tasks:
        cands=rg.resolve(t["prod"], t["group_type"], groups)
        if len(cands)!=1: skipped.append((t["prod"],t["group_type"],len(cands))); continue
        gname=cands[0]; lay=layout_label_for(tenant, t["prod"], t["group_type"])
        k=(gname, lay, t["key"])
        u=units.setdefault(k, {"seen":set(),"keys":[]})
        for v in t["keys"]:
            if v not in u["seen"]: u["seen"].add(v); u["keys"].append(v)
    print(f"=== 再構成 {tenant}: {len(units)}ユニット(グループ×キー種別)  スキップ{len(skipped)} ===")
    for (g,l,k),u in sorted(units.items()): print(f"  {g} [{k}] layout='{l}' {len(u['keys'])}件")
    if skipped: print("  スキップ(未解決グループ):", skipped[:20])
    with sync_playwright() as p:
        ctx,page=eo._new_context(p)
        try:
            results=collections.Counter()
            for (g,l,k),u in sorted(units.items()):
                if not u["keys"]: continue
                keys_all=u["keys"]
                # ★RECON_CHUNK件ずつに分割(オムニ検索の件数上限による取りこぼし対策)。
                chunks=[keys_all[i:i+RECON_CHUNK] for i in range(0,len(keys_all),RECON_CHUNK)]
                nchunk=len(chunks)
                print(f"\n--- {g} [{k}] {len(keys_all)}件 ({nchunk}バッチ×最大{RECON_CHUNK}) ---")
                for ci,chunk in enumerate(chunks,1):
                    if nchunk>1: print(f"  -- バッチ {ci}/{nchunk} ({len(chunk)}件) --")
                    tag=f"_b{ci}" if nchunk>1 else ""
                    r=None
                    for attempt in range(2):   # 複数タブ検出等でページが壊れたら再ログインして1回再試行
                        try:
                            fr=_open_recon(page, tenant)   # 毎回フォーム初期化のため開き直す
                            r=_reconstruct_unit(fr, page, tenant, g, l, chunk, k, submit, auto, tag=tag)
                            break
                        except Exception as e:
                            print(f"    ⚠ 例外({attempt+1}): {str(e)[:70]}")
                            try: eo._get_main_frame(page)   # 再ログイン
                            except Exception: pass
                            page.wait_for_timeout(1500); r="exception"
                    results[r]+=1
            print("\n=== 集計 ===", dict(results))
        finally: ctx.close()

def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--dry",action="store_true")
    ap.add_argument("--preflight",action="store_true"); ap.add_argument("--submit",action="store_true")
    ap.add_argument("--auto",action="store_true")
    ap.add_argument("--tenant",default="trustingline",choices=["trustingline","wellmedia"])
    ap.add_argument("--only",default=None,help="商材で絞る(例 ミカ)")
    ap.add_argument("--group-type",default=None,help="グループ種別で絞る(例 休眠OB)")
    ap.add_argument("--by",default="tenant",choices=["tenant","source"]); a=ap.parse_args()
    if a.preflight or a.submit:
        drive(a.tenant, only_prod=a.only, submit=a.submit, auto=a.auto, only_group_type=a.group_type); return
    tasks=collect_tasks()
    print(f"=== 再構成タスク {len(tasks)}件 (タブ×テナント×商材×グループ種別) ===\n")
    # テナント×グループ種別×商材で集計表示
    if a.by=="tenant":
        agg=collections.defaultdict(lambda:collections.defaultdict(int))  # (tenant,gtype,key) -> prod -> count
        for t in tasks:
            agg[(t["tenant"],t["group_type"],t["key"])][t["prod"]]+=len(t["keys"])
        for (tenant,gt,keyt) in sorted(agg):
            tot=sum(agg[(tenant,gt,keyt)].values())
            print(f"[{tenant}] 【(商材)】{gt}  ({keyt})  計{tot}")
            for prod in PROD_ORDER:
                n=agg[(tenant,gt,keyt)].get(prod,0)
                if n: print(f"      {prod:<10} {n}")
    else:
        agg=collections.defaultdict(int)
        for t in tasks: agg[(t["source"],t["tenant"],t["group_type"],t["key"])]+=len(t["keys"])
        for k in sorted(agg): print(f"  {k} -> {agg[k]}")
    # 注文ナンバーキーのタスク件数
    no=sum(len(t["keys"]) for t in tasks if t["key"]=="order")
    tel=sum(len(t["keys"]) for t in tasks if t["key"]=="tel")
    print(f"\n電話番号キー計 {tel} / 注文ナンバーキー計 {no}")

if __name__=="__main__": main()
