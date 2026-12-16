"""Read the dated diary from regular Chrome; keep all private snapshots local."""
import argparse
from datetime import datetime
from html import escape
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from radar.diary_intake import markdown_links, import_blocks
from radar.fetch import canonical_url
from scripts.import_daily_intelligence import run as intake

TZ=ZoneInfo('Asia/Shanghai')
BASE=ROOT/'data/diary-intake'


def load(path):
    return json.loads(path.read_text())


def replace(path,text):
    tmp=path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(text)
    tmp.chmod(0o600)
    tmp.replace(path)


def audit_ai_cards(cards):
    """Cross-check the visible diary, keeping unverified leads separate from market totals."""
    labels={'清单或需求':'ai','仅品名':'names','关联待核':'pending','应用案例':'cases','相关参考':'related'}
    counts=dict.fromkeys(labels.values(),0)
    flags=[]
    for record in cards.get('records',[]):
        label=record.get('aiVerdict','')
        basis=record.get('aiBasis','').strip()
        kind=labels.get(label)
        reason=None
        if kind:
            counts[kind]+=1
            if not basis or not record.get('links'):
                reason='缺少判断依据或来源'
            elif kind=='ai' and re.search(r'未证AI|不能证明AI|不当成AI|无AI证据',basis.replace(' ',''),re.I):
                reason='核对否定句与对应分项'
        elif label or basis:
            reason='无法识别新标签'
        elif re.search(r'AI[＋+ ]?心理|心理(?:健康)?(?:大语言模型|大模型|智能体)',record['title'],re.I):
            reason='标题含相关词，回看正文后判断'
        if reason:
            flags.append(dict(title=record['title'],reason=reason))
    expected=cards.get('aiTotals',{})
    return dict(counts=counts,countsMatch=counts==expected,displayed=expected,flags=flags)


def index(snapshot):
    by_date={}
    day=None
    for b in snapshot['content']['blocks']:
        md=b.get('markdown','')
        date=re.fullmatch(r'#\s+(\d{4})年(\d{1,2})月(\d{1,2})日\s*',md)
        if date:
            day='-'.join(n.zfill(2) for n in date.groups())
            if day in by_date:raise ValueError('duplicate date')
            by_date[day]=[]
        elif day:
            by_date[day].append(md)
    if not by_date or any(not any(t.strip() and not t.startswith('#') for t in ts) for ts in by_date.values()):
        raise ValueError('empty issue')
    return by_date


def sources(issues):
    return {(day,canonical_url(row['url'])) for day,lines in issues.items()
            for md in lines for row in markdown_links(md)}


def verify(snapshot,receipt,day):
    data=snapshot['content']
    sha=hashlib.sha256(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    issues=index(snapshot)
    if (not receipt.get('complete') or not receipt.get('cards') or sha!=receipt.get('contentSha256')
        or len(issues)!=receipt.get('editions') or not sources(issues)
        or datetime.fromisoformat(receipt['startedAt'].replace('Z','+00:00')).astimezone(TZ).date().isoformat()!=day
        or set(issues)!=set(snapshot['metadata']['dates'])):
        raise ValueError('stale or incomplete browser snapshot')
    return issues


def render(issues,when):
    """Local, self-contained reading copy. No remote scripts, images or HTML."""
    blocks=[]
    for day,lines in sorted(issues.items(),reverse=True):
        blocks.append('<article><h2>'+escape(day)+'</h2>')
        for md in lines:
            if md.startswith('#'):
                blocks.append('<h3>'+escape(md.lstrip('# '))+'</h3>')
                continue
            text=escape(re.sub(r'^-\s+','',md))
            for link in markdown_links(md):
                url=link['url']
                if not urlsplit(url).hostname:continue
                label=escape(link['title'])
                literal=escape('['+link['title']+']('+url+')')
                text=text.replace(literal,'<a target="_blank" rel="noopener noreferrer" href="'+escape(url)+'">'+label+' ↗</a>')
            blocks.append('<p>'+re.sub(r'\*\*([^<>*]+)\*\*',r'<strong>\1</strong>',text)+'</p>')
        blocks.append('</article>')
    return '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>大陆心理采购日报 · 本机留存</title>
<style>*{box-sizing:border-box}body{margin:auto;max-width:900px;padding:20px 5%;color:#18333b;background:#f6f7f3;font:16px/1.85 system-ui;overflow-wrap:anywhere}
h1,h2{font:600 clamp(26px,5vw,40px)/1.3 serif}h2{font-size:26px;border-top:1px solid #87a09b;padding-top:24px}h3,a{color:#056456}
header{color:#415f5a}nav{display:flex;flex-wrap:wrap;gap:10px;background:#f6f7f3;position:sticky;top:0;padding:12px 0}select,input{font:inherit;padding:7px;min-width:0;border:1px solid #afc5bf;background:white;border-radius:5px}input{flex:1 1 200px}small{display:block}</style>
<header>个人档案　/　本机离线副本<h1>大陆心理采购日报</h1>''' + escape(when) + f''' 北京时间留存，共 {len(issues)} 期。最新公告及截止时间请核对原发布页。</header>
<nav><select id="date" aria-label="日报日期"><option value="">全部日期</option>''' + ''.join('<option>'+escape(d)+'</option>' for d in sorted(issues,reverse=True)) + '''</select>
<input id="query" type="search" placeholder="搜索项目、地区或单位" aria-label="搜索项目"><output id="count"></output></nav>''' + ''.join(blocks) + '''
<script>
const dateBox=document.querySelector('#date'),searchBox=document.querySelector('#query');
function show(){
 let n=0;
 for (const item of document.querySelectorAll('article')){
  const ok=!dateBox.value||dateBox.value===item.querySelector('h2').textContent;
  let visible=0;
  for(const p of item.querySelectorAll('p')){
   p.hidden=!ok||!p.textContent.toLowerCase().includes(searchBox.value.trim().toLowerCase());
   if(!p.hidden)visible++;
  }
  for(const h of item.querySelectorAll('h3')){
   let v=h.nextElementSibling;while(v&&v.tagName==='P'&&v.hidden)v=v.nextElementSibling;
   h.hidden=!v||v.tagName!=='P';
  }
  item.hidden=!visible;n+=visible;
 }
 document.querySelector('output').textContent=n+' 段';
}
dateBox.onchange=show;searchBox.oninput=show;show();
</script></html>'''


def run(import_now=False, site=None):
    node=shutil.which('node') or next((str(p) for p in (Path('/usr/local/bin/node'),Path('/opt/homebrew/bin/node')) if p.is_file()),'node')
    cmd=[node,str(ROOT/'scripts/read_daily.cjs')]
    if site:cmd.append(site)
    # A failed process can leave yesterday's files on disk. Never select them.
    subprocess.run(cmd,check=True,cwd=ROOT,timeout=420)
    now=datetime.now(TZ)
    folder=BASE/now.strftime('%Y%m%d')
    receipt=load(folder/'browser-receipt.json')
    source=folder/'browser-snapshot.json'
    data=load(source)
    issues=verify(data,receipt,now.date().isoformat())
    cards=load(folder/'classified.json')
    if len(cards['records'])!=receipt['cards'] or cards['checkedAt']<receipt['startedAt']:
        raise ValueError('card snapshot mismatch')
    result=dict(readAt=receipt['finishedAt'],editions=len(issues),latest=max(issues),cards=len(cards['records']),
                publicLinks=len({u for _,u in sources(issues)}),imported=False)
    audit=audit_ai_cards(cards)
    result['aiReview']=dict(counts=audit['counts'],countsMatch=audit['countsMatch'],flagCount=len(audit['flags']))
    replace(folder/'ai-review.json',json.dumps(audit,ensure_ascii=False,indent=2))
    canonical=folder/'page-snapshot.json'
    if canonical.exists():
        page=index(load(canonical))
        result.update(pageOnly=len(sources(page)-sources(issues)),browserOnly=len(sources(issues)-sources(page)))
        if set(page)-set(issues) or result['pageOnly']:
            raise ValueError('browser missing dated links from reference, preserve prior snapshot and compare')
    filename=BASE/'大陆心理采购日报-离线.html'
    replace(filename,render(issues,now.strftime('%Y-%m-%d %H:%M')))
    watch=ROOT/'data/intelligence/watchlist.json'
    prior=load(watch) if watch.exists() else []
    existing={r['id']:r for r in prior}
    candidate=import_blocks(data['content']['blocks'],prior,now.isoformat())
    result.update(records=len(candidate),added=sum(r['id'] not in existing for r in candidate),
                  changed=sum(r['id'] in existing and r.get('importantUpdatedAt')!=existing[r['id']].get('importantUpdatedAt') for r in candidate))
    if import_now:
        if not prior:raise ValueError('first intake requires reviewed migration')
        if watch.exists():replace(folder/('watchlist-before-'+now.strftime('%H%M%S%f')+'.json'),watch.read_text())
        intake(source)
        result['imported']=True
    replace(folder/'browser-selection.json',json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--import-now',action='store_true')
    parser.add_argument('--site')
    args=parser.parse_args()
    run(args.import_now,args.site)
