"""Follow-up routes for unresolved cards. A query is not evidence of an award."""
import re
from collections import Counter
from .origin_lookup import token

def route(row):
    numbers=row.get('ids') or row.get('number') or []
    if any(re.fullmatch(r'620\d{14}',n) for n in numbers):
        return 'market'
    if numbers:
        return 'identifier'
    return 'multi_source' if len(row.get('links',[]))>1 else 'publisher'

def followup(row):
    region=row['region']
    subject=re.sub(r'[（(]第?[一二三四五六七八九十0-9]+次[）)]$','',row['core'])
    subject=re.sub(r'[“”「」《》]','',subject)
    if len(subject)<4:subject=row['core']
    ids=list(row['ids'])
    # Use separately observed identifiers for discovery only. A match on
    # another lot or a prior cancellation is never authority to merge it.
    variants=[]
    def add(purpose,*parts):
        query=' '.join(dict.fromkeys(v for v in parts if v)).strip()
        if len(query)>165 or len(query)<6 or re.search(r'https?:|site:|[\r\n<>]',query,re.I):return
        if query in (v['query']for v in variants):return
        variants.append(dict(id=token(row['key'],'external',query),case=row['key'],title=row['title'],
                             query=query,channel='public_index',route=route(row),purpose=purpose))
    if ids:
        for n in ids:
            add('按编号查结果与更正','"'+n+'"','公告 成交')
        for n in ids:
            if re.search(r'[【〖\[]\d{4}',n):
                add('年份括号变体',re.sub(r'[【〖\[]','(',re.sub(r'[】〗\]]',')',n)),region,subject)
        if re.fullmatch(r'[A-Za-z]+\d+\/[A-Za-z]+[-\w]+',ids[0]):
            for part in ids[0].split('/'):add('双编号补检','"'+part+'"',region,subject)
    add('查采购人和公告',region,subject,'采购 公告',(row.get('date') or '')[:4])
    if row.get('buyer'):add('查采购单位栏目',row['buyer'],subject,'采购')
    add('查结果与附件',region,subject,'中标 成交 结果')
    add('查重新采购',region,subject,'更正 终止 重新采购')
    return variants

def rotation(cases,history=()):
    counts=Counter(r['id'] for r in history if r.get('executed_at') and r.get('id'))
    by_card=Counter(r.get('case')for r in history if r.get('executed_at'))
    result=[]
    for c in cases:
        if (c.get('review') or {}).get('status')=='verified':continue
        queries=followup(c)
        if queries:
            task=min(queries,key=lambda x:counts[x['id']])
            result.append(task)
    return sorted(result,key=lambda q:by_card[q['case']])



def due(cases,now,days=7):
    """Keep the signed stage, but revisit nonfinal notices and partial reviews."""
    from datetime import datetime,timedelta
    selected=[]
    for c in cases:
        r=c.get('review') or {}
        scope=r.get('scope') or ''
        if r.get('status')=='verified':
            # Completed stages are reopened by fingerprint changes in build().
            if re.search('应用案例|合同已核|成交已核|中标已核',scope) and not re.search('待核|待查|撤销|未核|失效',scope):
                continue
            try:
                when=datetime.fromisoformat((r.get('checkedAt') or '').replace('Z','+00:00'))
                if now-when<timedelta(days=days):continue
            except (KeyError,TypeError,ValueError):
                pass
            c=dict(c,priorStage=scope,review=None)
        selected.append(c)
    return selected


def link_rounds(cases):
    """Suggest related rounds for review, without coalescing separate lots."""
    from collections import defaultdict
    groups=defaultdict(list)
    for c in cases:
        for i in c['ids']:
            if len(i)<8:continue
            group=(c['region'],i.upper())
            if c['key'] not in groups[group]:groups[group].append(c['key'])
    return [dict(region=region,number=i,cases=keys,action='review_round_and_lot',
                 merge=False) for (region,i),keys in groups.items() if len(keys)>1]


def run_channels(root,batch,*,timeout=600):
    """A blocked public source must not prevent another source from running."""
    import json,os,sys,subprocess,shutil
    from pathlib import Path
    from datetime import datetime
    path=batch/'followup-cases.json'
    env=os.environ.copy()
    node=shutil.which('node') or 'node'
    bundled=Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright'
    if bundled.exists():env.setdefault('PLAYWRIGHT_MODULE',str(bundled))
    jobs=[
        ('trace',[sys.executable,'scripts/trace_public_sources.py','--cases',path,'--output',batch/'trace'],'summary.json'),
        ('market',[node,'scripts/marketplace_lookup.cjs',path,batch/'market'],'market-log.json'),
        ('agency',[sys.executable,'scripts/agency_origin_lookup.py','--input',path,'--output',batch/'agency','--max-pages','16','--workers','3'],'summary.json')]
    log={}
    for name,cmd,receipt in jobs:
        row=dict(started=datetime.now().astimezone().isoformat(),receipt=name+'/'+receipt)
        with (batch/(name+'.log')).open('w') as stream:
            try:
                p=subprocess.run(cmd,env=env,cwd=root,stdout=stream,stderr=subprocess.STDOUT,timeout=timeout)
                row['exit']=p.returncode
                row['status']='receipt_saved' if not p.returncode and (batch/name/receipt).is_file() else 'incomplete'
            except subprocess.TimeoutExpired:row['status']='timeout'
            except OSError as exc:row.update(status='not_started',error=type(exc).__name__)
        row['ended']=datetime.now().astimezone().isoformat()
        log[name]=row
        (batch/'channels.json').write_text(json.dumps(log,ensure_ascii=False,indent=2))
    return log


def run_index(plan, batch, limit):
    """Unrestricted by site for discovery. Never accept hits as primary evidence."""
    import json
    from datetime import datetime
    from .discovery import discover
    from .origin_links import public_target
    from .fetch import Fetcher, FetchError
    fetch=Fetcher(timeout=10,retries=0,interval=1)
    counts=Counter()
    consecutive_errors=0
    for q in plan[:limit]:
        if consecutive_errors>=3:break
        try:
            got=discover(q['query'],fetch,max_pages=1)
            hits=[dict(url=v['url'],title=v.get('text') or v.get('title',''),publishedAt=None)
                  for v in got.get('links',[]) if public_target(v.get('url'))]
            status=got['status']
            if status=='ok':status='candidates' if hits else 'no_detail_url'
            if not hits and any(a.get('status')=='blocked' for a in got.get('attempts',[])):status='blocked'
            row=dict(status=status,hits=hits,provider=got.get('provider'),pages=got.get('pagination') or {})
        except (OSError,TypeError,ValueError,KeyError,FetchError) as error:
            row=dict(status='failed',error=type(error).__name__,hits=[],pages={})
        counts[row['status']]+=1
        with (batch/'external-search.jsonl').open('a',encoding='utf-8') as f:
            f.write(json.dumps({**q,**row,'executed_at':datetime.now().astimezone().isoformat()},ensure_ascii=False)+'\n')
        consecutive_errors=0 if row['status'] in ('empty','candidates','no_detail_url') else consecutive_errors+1
    return dict(planned=len(plan),attempted=sum(counts.values()),outcomes=dict(counts))


def retrieve_targets(batch, limit, fetch):
    """One bounded public hop only. Keep attachment receipts out of notice ingestion."""
    import json
    from urllib.parse import quote
    from .origin_links import public_target
    path=batch/'trace'/'links.json'
    if not path.is_file():return dict(status='trace_unavailable',attempted=0)
    links=json.loads(path.read_text())
    rows={}
    for rel in links:
        u=rel['to_url']
        if not public_target(u) or rel.get('status')=='downloaded_pending_parse':continue
        url=quote(u,safe=":/%?&=+;,()[]@!$'*-._~")
        kind='attachment' if rel['kind']=='public_attachment' else 'document'
        rows.setdefault(url,dict(url=url,kind=kind))
    out=[]
    for row in list(rows.values())[:limit]:
        sub=batch/('linked-attachments' if row['kind']=='attachment' else 'linked-notices')
        sub.mkdir(exist_ok=True)
        result=fetch(row,sub)
        out.append({**result,'kind':row['kind'],'requested':row['url']})
        (sub/'manifest.json').write_text(json.dumps([x for x in out if x['kind']==row['kind']],ensure_ascii=False))
    return dict(status='pending_review',planned=len(rows),attempted=len(out),
                outcomes=dict(Counter(x['status'] for x in out)))
