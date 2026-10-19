# -*- coding: utf-8 -*-
"""アポ禁処理 ③電番アポ禁登録(trustingline)。電話番号を商材別に集約→その商材の全OB(かご落ち以外)に電番アポ禁登録。

電話番号ソース(アポ禁履歴2610):
  - 9:30 / 休眠 / 9:30架電前解約者 / 成約: B〜I(成約はA〜H)列が商材・電話番号(列メジャー)。
  - TC成約×5(プレミアム/プラチナ/休眠/かご落ち/重複): K列=電話番号、商材=リスト名(J列)prefix判定(商材列A〜Hは注文ナンバーで不使用)。
フォーム: 管理メニュー→アポ禁→電番アポ禁登録→登録・編集画面へ → /Apokinupload/upload_list/add
  商材選択=select#product(bootstrap-select・値0001-0074)/電話番号=textarea[name='data[UploadForm][Textarea]']/送信=#upLoadFileBtn。
安全: 既定は --preflight(商材カテゴリ選択＋電話番号セットまで・登録ボタンは押さない・スクショ保存)。--submit で初めて本番登録(未実装ガード)。

使い方:
  python inject_apokin.py --dry                 # 電話番号抽出のみ(オムニ非接触)
  python inject_apokin.py --preflight [--only キラⅡ]  # フォームにセットして停止(本番書込みなし)
"""
import sys, os, re, argparse, collections, json, time
import socket; socket.setdefaulttimeout(300)
sys.stdout.reconfigure(encoding="utf-8")
HERE=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,HERE)
# データ置き場。OMNI_DATA_DIR があればそちらを使う（コードは共有リポジトリ、
# データ(CSV/pkl/フラグ)は OneDrive 側に残すため）。未設定なら隣の data/。
DATA_ROOT = os.environ.get("OMNI_DATA_DIR") or os.path.join(HERE, "data")
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build as gbuild
TOKEN=r"C:\Users\syota\AppData\Roaming\gcloud\application_default_credentials.json"
SCOPES=["https://www.googleapis.com/auth/cloud-platform","https://www.googleapis.com/auth/drive"]
APOKIN_SID="1ryt_PTfV-Yz3skgTn7kV9UZ_LCPD_9toWl7iE19y9Qw"   # アポ禁履歴2610
# テナント切替: 既定trustingline。wellmediaは `--tenant wellmedia`。
# ★extract_omni は import 時に OMNI_HOST を読む(プロファイル/認証/BASE_URL確定)。必ず eo import(関数内)より前に確定。
def _arg_tenant():
    av=sys.argv
    for i,x in enumerate(av):
        if x=="--tenant" and i+1<len(av): return av[i+1]
        if x.startswith("--tenant="): return x.split("=",1)[1]
    return "trustingline"
FORM_TENANT=_arg_tenant()
if FORM_TENANT not in ("trustingline","wellmedia"): raise SystemExit(f"✗ --tenant は trustingline/wellmedia: {FORM_TENANT}")
os.environ["OMNI_HOST"]=FORM_TENANT
os.environ.setdefault("OMNI_HEADLESS","1")
PROD_ORDER=["ミカ","キラー","キラⅡ","キラDROP","ペルル","ペルル美容液","テナル","メンディー"]
HDR2PROD={"ミカ":"ミカ","キラー":"キラー","キラ":"キラー","キラーⅡ":"キラⅡ","キラⅡ":"キラⅡ",
          "キラDROP":"キラDROP","キラーDROP":"キラDROP","ペルル":"ペルル","ペルル美容液":"ペルル美容液",
          "テナル":"テナル","メンディ":"メンディー","メンディー":"メンディー"}
# trustingline: 各商材の全OBカテゴリから「【商材】かご落ち」を除外(湊ルールB)。
CATEGORIES_TL={
 "ミカ":      ["0001","0007","0013","0019","0025","0037","0044","0056"],
 "キラー":    ["0002","0008","0014","0020","0026","0038","0045","0052","0057"],
 "キラⅡ":    ["0003","0009","0015","0021","0027","0039","0046","0053","0058"],
 "キラDROP":  ["0063","0064","0065","0066","0067","0068"],
 "ペルル":    ["0004","0010","0016","0022","0028","0040","0047","0059"],
 "ペルル美容液":["0031","0032","0033","0034","0041","0048","0054","0060"],
 "テナル":    ["0005","0011","0017","0023","0029","0042","0049","0061"],
 "メンディー":["0006","0012","0018","0024","0030","0043","0050","0062"],
}
# wellmedia: 47カテゴリ体系(別物)。湊確認(2026-10-06 msg2159165794964353024)=下記で確定、
# ＋キラークロス0028はキラーに追加。休止/おまとめ含む。クーリングオフ0026/27・サイクル変更0046・管理者用0006・
# プレディクティブ0060は対象外。
CATEGORIES_WM={
 "ミカ":      ["0002","0016","0020","0032","0038"],
 "キラー":    ["0001","0017","0021","0028","0033","0039","0050"],   # 0028=キラークロス
 "キラⅡ":    ["0015","0025","0031","0034","0040","0048","0049","0051"],
 "キラDROP":  ["0053","0054","0059"],
 "ペルル":    ["0003","0018","0022","0035","0041"],
 "ペルル美容液":["0044","0045","0047","0052"],
 "テナル":    ["0004","0019","0023","0036","0042"],
 "メンディー":["0013","0024","0030","0037","0043"],
}
CATEGORIES = CATEGORIES_WM if FORM_TENANT=="wellmedia" else CATEGORIES_TL
def _sheets(): return gbuild("sheets","v4",credentials=Credentials.from_authorized_user_file(TOKEN,SCOPES)).spreadsheets()
def _is_tel(s):
    s=(s or "").strip()
    if any(c.isalpha() for c in s): return False
    d="".join(c for c in s if c.isdigit()); return 10<=len(d)<=11
def _normtel(s): return "".join(c for c in (s or "") if c.isdigit())
def prod_from_listname(n):
    n=n or ""
    if "ペルル美容液" in n or "ペ美" in n: return "ペルル美容液"
    if ("Ⅱ" in n or "II" in n) and "キラ" in n: return "キラⅡ"
    if "DROP" in n.upper() and "キラ" in n: return "キラDROP"
    if "ミカ" in n: return "ミカ"
    if "ペルル" in n: return "ペルル"
    if "テナル" in n: return "テナル"
    if "メンディ" in n: return "メンディー"
    if "キラ" in n: return "キラー"
    return None

def collect_colmajor(vals):
    out=collections.defaultdict(set)
    if not vals: return out
    colprod={ci:HDR2PROD[(h or '').strip()] for ci,h in enumerate(vals[0]) if HDR2PROD.get((h or '').strip())}
    for r in vals[1:]:
        for ci,prod in colprod.items():
            if ci<len(r) and _is_tel(r[ci]): out[prod].add(_normtel(r[ci]))
    return out
def collect_listmajor(vals):
    """TC成約: K列(idx10)=電話番号、J列(idx9)=リスト名→商材。"""
    out=collections.defaultdict(set)
    for r in vals[1:] if vals else []:
        if len(r)>10 and _is_tel(r[10]):
            prod=prod_from_listname(r[9] if len(r)>9 else "")
            if prod: out[prod].add(_normtel(r[10]))
    return out

def _mmdd():
    # 環境変数 RECON_MMDD(例 10/08)で日付上書き可。既定=当日JST。
    ov=os.environ.get("RECON_MMDD")
    if ov: return ov
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=9))).strftime("%m/%d")
def collect_colmajor_raw(vals):
    """商材列(B〜I)から生値(ハイフン付き)の電話番号を商材別に(重複除外・順序保持)。"""
    out=collections.defaultdict(list); seen=collections.defaultdict(set)
    if not vals: return out
    colprod={ci:HDR2PROD[(h or '').strip()] for ci,h in enumerate(vals[0]) if HDR2PROD.get((h or '').strip())}
    for r in vals[1:]:
        for ci,prod in colprod.items():
            if ci<len(r):
                v=(r[ci] or "").strip()
                if _is_tel(v) and v not in seen[prod]: seen[prod].add(v); out[prod].append(v)
    return out
def collect():
    """★電番アポ禁登録の対象=当日の『休眠/MMDD』タブのみ(湊確定 2026-10-08 msg2159964097490595840)。
    電話番号は生値(ハイフン付き)で使用(湊OK)。他タブ(9:30/9:30架電前解約者/成約/TC成約×5/CS電話重複)は
    『再構成』=投入済みOBリストのコール結果をアポ禁に変更する別処理(resaikousei)で扱う(電番アポ禁登録はしない)。
    ※朝一は当日休眠/MMDDが未作成(休眠タブをコピーして作る運用)なので、タブ作成後に実行すること。"""
    sh=_sheets(); total={}
    tab=f"休眠/{_mmdd()}"
    vals=sh.values().get(spreadsheetId=APOKIN_SID,range=f"'{tab}'!A1:N").execute().get("values",[])
    g=collect_colmajor_raw(vals)
    for p in PROD_ORDER: total[p]=g.get(p,[])
    return total

# ---------------- フォーム操作 ----------------
def _clickcard(page,label):
    for f in page.frames:
        try:
            h=f.evaluate_handle(r"""(l)=>{const els=[...document.querySelectorAll('*')];let e=els.find(x=>x.children.length===0&&(x.innerText||'').trim()===l);if(!e)e=els.find(x=>{const t=(x.innerText||'').trim();return t&&t.includes(l)&&t.length<24;});if(!e)return null;let c=e;for(let i=0;i<7;i++){if(!c)break;if(c.tagName==='A'||(c.getAttribute&&c.getAttribute('onclick'))||/card|menu|box|panel|tile|col-|list-group|clickable/i.test(c.className||''))return c;c=c.parentElement;}return e;}""",label)
            if h and h.as_element():
                try: h.as_element().scroll_into_view_if_needed(timeout=1500)
                except: pass
                h.as_element().click(timeout=3000); return True
        except: continue
    return False
TOP_URL=f"https://{FORM_TENANT}.omni-contact.net/Top/base/index"
WARM_URL=f"https://{FORM_TENANT}.omni-contact.net/Listupload/index/"   # セッション温め(診断で必須と判明)
FORM_URL=f"https://{FORM_TENANT}.omni-contact.net/Apokinupload/upload_list/add"
def _find_product_frame(page):
    for f in page.frames:
        try:
            if f.query_selector('select#product'): return f
        except: pass
    return None
def _open_form(page):
    """電番アポ禁登録フォームへ到達し、select#productを持つフレームを返す。最大3回リトライ。
    ★このフォームは 'main' iframe の中身ではなくトップレベルのフルページ。診断で確定した到達手順:
      /Top/base/index(遷移トークン設定) → /Listupload/index(セッション温め) → /Apokinupload/upload_list/add
      をいずれもトップレベルで開く(iframe内遷移/root経由/Listupload省略だと /Login/index/timeout に飛ぶ。
      2026-10-06 診断で確定)。セッション切れ時のみ _get_main_frame で再ログインしTOPから踏み直す。"""
    import extract_omni as eo
    for attempt in range(3):
        try:
            page.goto(TOP_URL,wait_until="networkidle",timeout=40000); page.wait_for_timeout(800)
        except Exception as e:
            print(f"  Top遷移失敗({attempt+1}):{str(e)[:50]}"); page.wait_for_timeout(1500); continue
        if "login" in (page.url or "").lower():   # セッション切れ→root経由の確実な再ログイン→TOPから再取得
            print(f"  セッション切れ({attempt+1})→再ログイン")
            try: eo._get_main_frame(page)
            except Exception as e: print("  再ログイン失敗:",str(e)[:50])
            try:
                page.goto(TOP_URL,wait_until="networkidle",timeout=40000); page.wait_for_timeout(800)
            except Exception: pass
            if "login" in (page.url or "").lower(): page.wait_for_timeout(1500); continue
        try:
            page.goto(WARM_URL,wait_until="networkidle",timeout=40000); page.wait_for_timeout(700)
            page.goto(FORM_URL,wait_until="networkidle",timeout=40000); page.wait_for_timeout(2000)
        except Exception as e:
            print(f"  フォーム遷移失敗({attempt+1}):{str(e)[:50]}"); page.wait_for_timeout(1500); continue
        fr=_find_product_frame(page)
        if fr: return fr
        print(f"  到達試行{attempt+1}: page={(page.url or '')[-50:]}")
        page.wait_for_timeout(1500)
    return None
def _set_form(frame, values, phones):
    """#productに値セット＋textareaに電話番号。bootstrap-select対応でrefresh。"""
    frame.evaluate(r"""(vals)=>{const s=document.querySelector('#product');[...s.options].forEach(o=>o.selected=vals.includes(o.value));s.dispatchEvent(new Event('change',{bubbles:true}));try{if(window.jQuery&&jQuery('#product').selectpicker)jQuery('#product').selectpicker('refresh');}catch(e){}}""", values)
    frame.evaluate(r"""(txt)=>{const t=document.querySelector("textarea[name='data[UploadForm][Textarea]']")||document.querySelector('textarea');t.value=txt;t.dispatchEvent(new Event('input',{bubbles:true}));t.dispatchEvent(new Event('change',{bubbles:true}));}""", "\n".join(phones))
def _read_state(frame):
    return frame.evaluate(r"""()=>{const s=document.querySelector('#product');const sel=[...s.selectedOptions].map(o=>o.value);const t=document.querySelector("textarea[name='data[UploadForm][Textarea]']")||document.querySelector('textarea');const lines=(t.value||'').split('\n').filter(x=>x.trim()).length;return {selected:sel, lines};}""")
def _set_overwrite(frame, on=False):
    """上書きチェック(#isUpdateCheckbox)を指定状態に。既定OFF=既存アポ禁は上書きせず新規のみ追加(安全)。"""
    return frame.evaluate(r"""(on)=>{const c=document.querySelector('#isUpdateCheckbox');if(!c)return null;if(c.checked!==on){c.checked=on;c.dispatchEvent(new Event('change',{bubbles:true}));}return c.checked;}""", on)
def _read_result(frame):
    """送信後の結果ログ(読み込んだ全レコード数/電番アポ禁マスタ実績件数/既に登録済み 等)を可視テキストから回収。"""
    return frame.evaluate(r"""()=>{const t=document.body.innerText||'';const lines=t.split('\n').map(x=>x.trim()).filter(x=>/レコード|アポ禁マスタ|実績|登録済|件/.test(x));return lines.slice(0,12).join(' / ');}""")

def preflight(total, only=None):
    from playwright.sync_api import sync_playwright
    import extract_omni as eo   # OMNI_HOSTはモジュール先頭で設定済み(trustingline)
    prods=[only] if only else [p for p in PROD_ORDER if total.get(p)]
    with sync_playwright() as p:
        ctx,page=eo._new_context(p)
        try:
            frame=_open_form(page)
            if not frame: print("✗ フォーム到達失敗"); return
            print("フォーム到達:",frame.url)
            for prod in prods:
                phones=sorted(total.get(prod,set()))
                if not phones: print(f"  {prod}: 0件 skip"); continue
                cats=CATEGORIES[prod]
                _set_form(frame, cats, phones)
                page.wait_for_timeout(800)
                st=_read_state(frame)
                okc=set(st["selected"])==set(cats); okl=st["lines"]==len(phones)
                print(f"  {prod:<12} カテゴリ選択{len(st['selected'])}/{len(cats)}{'OK' if okc else '★不一致'} 電話{st['lines']}/{len(phones)}{'OK' if okl else '★不一致'}")
                shot=os.path.join(DATA_ROOT, f"apokin_preflight_{FORM_TENANT}_{prod}.png")
                try: page.screenshot(path=shot)
                except: pass
                print(f"    スクショ: {shot}  (★登録ボタンは押していません)")
                # 次の商材のためリセット
                _set_form(frame, [], [])
                page.wait_for_timeout(300)
            print("\n=== preflight完了(本番書込みなし) ===")
        finally: ctx.close()

def submit(total, only=None, auto=False):
    """★本番登録(電番アポ禁マスタへ書込み)。各商材ごとに: カテゴリ＋電話をセット→状態検証→上書きOFF
       →確認停止(data/EXECUTE_OK_APOKIN_<商材> を作成するまで待機。--autoで無停止)→#upLoadFileBtnクリック
       →結果ログ回収。本番架電の除外元を増やす処理(安全方向)だが取消手間があるため確認停止を既定とする。"""
    from playwright.sync_api import sync_playwright
    import extract_omni as eo   # OMNI_HOSTはモジュール先頭で設定済み(trustingline)
    prods=[only] if only else [p for p in PROD_ORDER if total.get(p)]
    results={}
    with sync_playwright() as p:
        ctx,page=eo._new_context(p)   # dialog自動accept登録済み(送信後のconfirmを承認)
        try:
            frame=_open_form(page)
            if not frame: print("✗ フォーム到達失敗"); return
            print("フォーム到達:",frame.url)
            LIMIT=40000   # オムニ: 選択商材×登録件数 の上限
            for prod in prods:
                phones=sorted(total.get(prod,set()))
                if not phones: print(f"  {prod}: 0件 skip"); continue
                cats=CATEGORIES[prod]
                # 「選択商材×登録件数」が上限を超えないよう、同一カテゴリで電話を分割登録
                maxph=max(1, LIMIT//max(1,len(cats)))
                chunks=[phones[i:i+maxph] for i in range(0,len(phones),maxph)]
                print(f"  {prod:<12} カテゴリ{len(cats)} 電話{len(phones)} → {len(chunks)}バッチ(各≤{maxph}件)")
                SENT=os.path.join(DATA_ROOT, f"EXECUTE_OK_APOKIN_{re.sub(r'[^0-9A-Za-z]','_',prod)}")
                if os.path.exists(SENT): os.remove(SENT)
                if not auto:
                    _set_form(frame, cats, chunks[0]); page.wait_for_timeout(600); _set_overwrite(frame, False)
                    print(f"    STATE=READY 実行するには作成: {SENT}")
                    w=0
                    while not os.path.exists(SENT) and w<1800: time.sleep(3); w+=3
                    if not os.path.exists(SENT):
                        print(f"    STATE=TIMEOUT {prod} 実行せずスキップ"); _set_form(frame, [], []); continue
                    os.remove(SENT)
                prod_res=[]; aborted=False
                for ci,chunk in enumerate(chunks,1):
                    _set_form(frame, cats, chunk); page.wait_for_timeout(700)
                    st=_read_state(frame)
                    if set(st["selected"])!=set(cats) or st["lines"]!=len(chunk):
                        print(f"    ✗ 中止({prod} batch{ci}): 状態不一致 選択{len(st['selected'])}/{len(cats)} 電話{st['lines']}/{len(chunk)}"); aborted=True; break
                    _set_overwrite(frame, False)
                    # ★本番登録クリック → 送信でページ遷移。遷移で frame context が壊れるため全て best-effort。
                    try: frame.evaluate("""()=>{const b=document.querySelector('#upLoadFileBtn');if(b)b.click();}""")
                    except Exception: pass
                    page.wait_for_timeout(2500)
                    try: frame.evaluate("""()=>{const b=[...document.querySelectorAll('button,input,a')].filter(e=>e.offsetParent&&/^(確認|OK|はい|実行)$/.test((e.innerText||e.value||'').trim()));if(b.length)b[0].click();}""")
                    except Exception: pass
                    try: page.wait_for_load_state("networkidle", timeout=20000)
                    except Exception: pass
                    page.wait_for_timeout(2500)
                    res="(結果取得不可)"
                    for _fr in (page.main_frame, frame):
                        try: res=_read_result(_fr); break
                        except Exception: continue
                    prod_res.append(f"b{ci}({len(chunk)}):{res[:90]}")
                    print(f"    batch{ci}/{len(chunks)} ({len(chunk)}件) 登録 結果: {res[:140]}")
                    frame=_open_form(page)   # 遷移で frame 無効化 → 次バッチ/商材のため開き直し
                    if not frame:
                        print(f"  ✗ {prod} batch{ci}後のフォーム再到達失敗 → 中断"); aborted=True; break
                results[prod]=" | ".join(prod_res) if prod_res else "(未登録)"
                if not aborted: print(f"    STATE=DONE {prod} 全{len(chunks)}バッチ登録完了")
            print("\n=== submit完了 ===")
            for k,v in results.items(): print(f"  {k}: {v[:120]}")
        finally: ctx.close()
    return results

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--dry",action="store_true"); ap.add_argument("--preflight",action="store_true")
    ap.add_argument("--submit",action="store_true",help="★本番登録(電番アポ禁マスタ書込み)。既定は商材ごと確認停止")
    ap.add_argument("--auto",action="store_true",help="確認停止せず連続実行(スケジュール用。承認後のみ)")
    ap.add_argument("--tenant",default="trustingline",choices=["trustingline","wellmedia"],help="投入先オムニテナント(既定trustingline)")
    ap.add_argument("--only",default=None)
    a=ap.parse_args()
    total=collect()
    print(f"=== 商材別 電話番号(重複除外) テナント={FORM_TENANT} ===")
    for prod in PROD_ORDER: print(f"  {prod:<12} {len(total[prod]):>6}件  カテゴリ{CATEGORIES[prod]}")
    if a.submit: print(); submit(total, only=a.only, auto=a.auto)
    elif a.preflight: print(); preflight(total, only=a.only)

if __name__=="__main__": main()
