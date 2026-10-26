# -*- coding: utf-8 -*-
"""キラⅡ プレミアム(AI4件 vs 湊50件)の原因切り分け診断。read-only(指定完了押さず書込みなし)。
明日朝の湊さん処理前(7:15/7:50)にWindowsタスクで2回実行し、以下をログ:
  - 4チェック(未コール/再架電可/時間指定/×失注)で: full(9:30+休眠) / 9:30のみ / 休眠のみ の抽出件数
  - 全チェックで full の抽出(プール)
  - 全選択で選ばれたリスト数
→ 7:15と7:50の差=タイミング。full vs 9:30のみの差=休眠電話の影響(ダイリューション/件数上限)。
結果は logs/k2prem_diag_<ts>.log に保存。
"""
import sys, os, io, re, contextlib, datetime, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
import resaikousei as R, recon_groups as rg, extract_omni as eo
from playwright.sync_api import sync_playwright

TENANT="trustingline"; PROD="キラⅡ"; GT="プレミアム"
os.environ["OMNI_HOST"]=TENANT; os.environ.setdefault("OMNI_HEADLESS","1")
LOG=os.path.join(HERE,"logs",f"k2prem_diag_{datetime.datetime.now():%Y%m%d_%H%M%S}.log")
def log(m):
    print(m)
    with open(LOG,"a",encoding="utf-8") as f: f.write(m+"\n")

def collect():
    by=collections.defaultdict(list)
    for t in R.collect_tasks():
        if t["tenant"]==TENANT and t["prod"]==PROD and t["group_type"]==GT:
            by[t["source"]].extend(t["keys"])
    full=[]; seen=set()
    for s,ks in by.items():
        for v in ks:
            if v not in seen: seen.add(v); full.append(v)
    k930=[v for s,ks in by.items() if s.startswith("9:30") for v in ks]
    kdor=[v for s,ks in by.items() if s.startswith("休眠") for v in ks]
    return full, list(dict.fromkeys(k930)), list(dict.fromkeys(kdor)), {s:len(v) for s,v in by.items()}

def extract4(fr,page,gname,lay,keys,label):
    """4チェックで検索→抽出件数(=_reconstruct_unit preflight)"""
    buf=io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            R._reconstruct_unit(fr,page,TENANT,gname,lay,keys,"tel",submit=False,auto=False)
    except Exception as e:
        log(f"  [{label}] 例外 {str(e)[:50]}"); return
    out=buf.getvalue(); m=re.search(r"抽出([0-9,]+)件",out)
    nlists=0
    try:
        nlists=fr.evaluate("()=>{const s=document.querySelector('#listSelect');return s?[...s.options].filter(o=>o.selected).length:-1;}")
    except: pass
    log(f"  [{label}] keys={len(keys)} 抽出={m.group(1) if m else ('0' if '該当0件' in out else '?')} 選択リスト={nlists}")

def extract_allchk(fr,page,gname,keys,label):
    R._set_textarea(fr,"#txTels","\n".join(keys))
    fr.evaluate("""()=>{document.querySelectorAll('input[id^=\"checkboxCallResult_\"]').forEach(c=>{c.checked=true;c.dispatchEvent(new Event('change',{bubbles:true}));});}""")
    page.wait_for_timeout(300)
    fr.fill("#group_search",gname); page.wait_for_timeout(900)
    try: fr.locator("li.groupSelectList",has_text=gname).locator("a").first.click(timeout=15000)
    except Exception as e: log(f"  [{label}] group fail {str(e)[:40]}"); return
    page.wait_for_timeout(2000);
    try: fr.locator("#listSelectAll").click(timeout=15000)
    except: pass
    page.wait_for_timeout(800)
    try: fr.locator("#btnUpSearch").click(timeout=15000,no_wait_after=True)
    except Exception as e: log(f"  [{label}] search fail {str(e)[:40]}"); return
    page.wait_for_timeout(7000)
    r=fr.evaluate(r"""()=>{const b=document.body.innerText||'';const m=b.match(/抽出件数[:：]?\s*([0-9,]+)\s*件/);return m?m[1]:(/該当データが存在しません/.test(b)?'0':'?');}""")
    log(f"  [{label}] keys={len(keys)} 全チェック抽出={r}")

def main():
    log(f"=== キラⅡ プレミアム 診断 {datetime.datetime.now():%Y-%m-%d %H:%M:%S} ===")
    full,k930,kdor,bysrc=collect()
    log(f"ソース別: {bysrc}  full={len(full)} 9:30={len(k930)} 休眠={len(kdor)}")
    groups=rg.fetch_groups(TENANT); gname=rg.resolve(PROD,GT,groups)[0]
    lay=R.layout_label_for(TENANT,PROD,GT)
    log(f"group={gname} layout={lay!r}")
    with sync_playwright() as p:
        ctx,page=eo._new_context(p)
        try:
            for label,ks in [("4chk full",full),("4chk 9:30のみ",k930),("4chk 休眠のみ",kdor)]:
                if not ks: log(f"  [{label}] キー無"); continue
                fr=R._open_recon(page,TENANT); extract4(fr,page,gname,lay,ks,label)
            # 希釈検証(枯渇後でも有効): 全チェックで full vs 9:30のみ vs 休眠のみ。full<9:30のみ なら大量入力で切り捨て。
            for label,ks in [("allchk full",full),("allchk 9:30のみ",k930),("allchk 休眠のみ",kdor)]:
                if not ks: continue
                fr=R._open_recon(page,TENANT); extract_allchk(fr,page,gname,ks,label)
        finally: ctx.close()
    log(f"(ログ: {LOG})")
    # 結果を中野さんのマイチャットへ投稿(ノイズ回避・OB roomには出さない)
    try:
        root=os.path.abspath(os.path.join(HERE,".."))
        sys.path.insert(0,root)
        from lib.chatwork import Chatwork
        body=open(LOG,encoding="utf-8").read()
        Chatwork().post(362943983, "[info][title]キラⅡプレミアム診断[/title]"+body+"[/info]")
    except Exception as e:
        log(f"(Chatwork投稿失敗: {str(e)[:60]})")

if __name__=="__main__":
    main()
