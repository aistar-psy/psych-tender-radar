"""Read-only validation of public procurement and agency notice directories.

--input accepts origin_lookup cases, a reviewed pending archive, or classified cards.
--plans accepts JSON list of trusted entry points, each with entry, title_pattern
(regex over the card title), terms (all must occur in a listing's visible title).
Optional ids limit a match to named identifiers in its body. Never publish hits
automatically. A directory match is a candidate even if the same number is found.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import time
import unicodedata
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
import requests
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from radar.public_safety import protected_url

PLANS = [
    ('东莞.*促进青少年身心健康','https://www.zdbidding.com/ch/purchase/6.html',['促进青少年身心健康']),
    ('周集学校','https://www.hubeigpa.com/list_31.html',['周集学校','心理']),
    ('周集学校','https://www.hubeigpa.com/list_32.html',['周集学校','心理']),
    ('周集学校','https://www.hubeigpa.com/list_33.html',['周集学校','心理']),
    ('荆州.*困境儿童','https://www.hubeigpa.com/list_31.html',['困境儿童','心理']),
    ('南昌健康职业','https://www.nchvc.edu.cn/tzgg.htm',['心理健康教育']),
    ('天津大学出版社','https://www.tjupress.com.cn/newslist/hydt',['心理','视频']),
    ('天津大学出版社','https://www.tjupress.com.cn/newslist/gsyw',['心理','视频']),
    ('西安交大二附院|西安交通大学第二附属医院','https://www.xjefy.cn/defsyy/zbc.htm',['PEM','心理健康管理服务']),
    ('洛阳理工学院','https://www.lit.edu.cn/xcwc/zbgl/cggg.htm',['心理健康','工作平台']),
    ('陕西师大|陕西师范大学','https://www.snnu.edu.cn/cgzb.htm',['脑事件']),
    ('光明区教育科学研究院','http://www.zgszmd.com/index.php?c=news&a=index&pid=4',['心理健康辅导站']),
    ('光明区教育科学研究院','http://www.zgszmd.com/index.php?c=news&a=index&pid=26',['心理健康辅导站']),
    ('莆田学院附属医院心理','https://www.ptxyfsyy.com.cn/lists-345-1.html',['心理测评']),
    ('莆田学院附属医院儿童','https://www.ptxyfsyy.com.cn/lists-345-1.html',['五健']),
    ('福南小学','http://www.yctszzb.com/',['福南小学','心理健康']),
    ('荔园小学.*百花','https://www.zhzbsz.cn/m/list.php?tid=15',['荔园小学','百花','心理']),
    ('福州监狱','http://www.shunxinzb.com/',['心理健康社会化']),
    ('清远.*中医院','https://www.gdqyszyy.cn/ywxx/tzgg1',['信息化建设项目方案征集']),
    ('郑州.*第六高级中学','https://news.zzedu.net.cn/ztb/gbgg/',['数智化心理情绪']),
]
BLOCKED = re.compile(r'人机验证|请输入验证码|请完成验证|WAF拦截|js_challenge_cnt|请先登录后查看|访问受限|安全验证中',re.I)
NEXT = re.compile(r'^(?:下一页|下页|下一頁|next|›|»|>)[>›»]?$|^下一页\s*»$',re.I)
LIMIT=8*1024*1024


def folded(s):
    return re.sub('[^a-z0-9一-龥]', '',unicodedata.normalize('NFKC',s).lower())


def matches_id(value,text):
    # A prefix could be a truncated code, a different lot or an earlier round.
    code=unicodedata.normalize('NFKC',str(value)).strip()
    text=unicodedata.normalize('NFKC',text)
    pattern=r'(?<![0-9a-z])'+re.escape(code)+r'(?![a-z0-9]|[-_/][a-z0-9])'
    return len(folded(code))>=7 and bool(re.search(pattern,text,re.I))


def allowed(u,domain):
    try:
        parsed=urlsplit(u)
        return bool(domain and parsed.scheme in ('http','https') and parsed.hostname==domain
                    and re.fullmatch(r'[a-z0-9][a-z0-9.-]*\.(?:cn|com|org|net|edu)',domain)
                    and not protected_url(u) and parsed.port in (None,80,443)
                    and not re.search(r'login|register|logout|/pay[?/]|\.zip(?:$|\?)',u,re.I))
    except (ValueError,TypeError):
        return False


def anchors(soup,base,domain):
    seen=set()
    for a in soup.select('a[href]'):
        href=a['href'].strip()
        if not href or href.startswith('#'):continue
        url=urljoin(base,href).split('#')[0]
        if not allowed(url,domain):continue
        text=a.get_text(' ',strip=True)
        title=max(text,a.get('title',''),key=len).strip()
        rel=a.get('rel',[])
        key=(title,url)
        if key in seen:continue
        seen.add(key)
        yield title,url,bool('next' in rel or NEXT.fullmatch(text) or NEXT.fullmatch(title))


def targets(plans,cards):
    tasks={}
    for plan in plans:
        entry=plan['entry']
        terms=[folded(q)for q in plan['terms']]
        if not terms or not all(terms) or not allowed(entry,urlsplit(entry).hostname):raise ValueError('invalid plan')
        for row in cards:
            if (row.get('review') or {}).get('status')=='verified' or row.get('status') in ('原件已核','案例报道'):continue
            if not re.search(plan['title_pattern'],row['title']):continue
            ids=plan.get('ids') or row.get('ids') or row.get('number') or []
            if isinstance(ids,str):ids=[ids]
            tasks.setdefault(entry,[]).append(dict(title=row['title'],terms=terms,ids=ids))
    return tasks


def stamp():
    return datetime.now().astimezone().isoformat()


def fetch(session,url,host,delay=.55):
    for hop in range(4):
        if not allowed(url,host):raise ValueError('outside_public_scope')
        time.sleep(delay)
        with session.get(url,timeout=(6,10),allow_redirects=False,stream=True) as response:
            if response.is_redirect:
                url=urljoin(url,response.headers['Location'])
                continue
            if response.status_code!=200:raise ValueError('http_'+str(response.status_code))
            if 'html' not in response.headers.get('Content-Type','text/html').lower():
                raise ValueError('not_html')
            content=bytearray()
            for part in response.iter_content(chunk_size=65536):
                content.extend(part)
                if len(content)>LIMIT:raise ValueError('over_size_limit')
            doc=BeautifulSoup(bytes(content),'html.parser')
            text=doc.get_text(' ',strip=True)
            if BLOCKED.search(text) or b'js_challenge_cnt' in content:raise ValueError('access_gate')
            if len(text)<50:raise ValueError('empty_or_dynamic')
            return url,doc,bytes(content)
    raise ValueError('redirect_limit')


def crawl(entry,rows,folder,pages,max_details,session,events,download=fetch):
    host=urlsplit(entry).hostname
    result=[];seen=set();bodies=set();seen_urls=set();current=entry
    def log(state,**kw):
        events.append(dict(at=stamp(),entry=entry,query=[x['title']for x in rows],status=state,**kw))
    def fail(exc):
        return str(exc)[:62] if type(exc)==ValueError else type(exc).__name__
    for page in range(1,pages+1):
        if current in seen_urls:
            log('repeated_page',page=page,url=current);break
        seen_urls.add(current)
        try:base,soup,_=download(session,current,host)
        except Exception as exc:
            log(fail(exc),page=page,url=current);break
        links=list(anchors(soup,base,host))
        digest=sha256(json.dumps([(x,url)for x,url,_ in links if len(folded(x))>6]).encode()).hexdigest()
        if digest in seen:
            log('repeated_content',page=page,url=base);break
        seen.add(digest)
        following=next((url for _,url,isnext in links if isnext and url!=base),None)
        log('directory_read',url=base,page=page,next_page=following,anchor_count=len(links),sha256=digest)
        for label,url,isnext in links:
            if isnext or url in bodies or url==base:continue
            hits=[q for q in rows if all(term in folded(label) for term in q['terms'])]
            if not hits:continue
            if len(bodies)>=max_details:
                log('detail_limit',url=url,page=page);return result
            bodies.add(url)
            try:final,body,raw=download(session,url,host)
            except Exception as exc:
                state=fail(exc)
                log(state,url=url,page=page,label=label)
                if state in ('access_gate','http_401','http_403','http_429'):return result
                continue
            sha=sha256(raw).hexdigest();path=folder/(sha+'.html');path.write_bytes(raw)
            raw_text=body.get_text(' ',strip=True)
            text=folded(raw_text)
            for q in hits:
                ids=[n for n in q['ids']if matches_id(n,raw_text)]
                title_ok=all(x in text for x in q['terms'])
                result.append(dict(title=q['title'],source=final,path=str(path),sha256=sha,read_at=stamp(),
                    entry=entry,page=page,label=label,matching_ids=ids,topic_match=title_ok,
                    status='manual_review' if title_ok and (ids or not q['ids']) else 'unconfirmed'))
                log(result[-1]['status'],page=page,label=label,url=final,sha256=sha)
        if not following:
            log('no_visible_next_link',url=base,page=page);break
        current=following
    else:log('page_limit',page=pages,next_page=current)
    return result


def run(args):
    folder=Path(args.output);folder.mkdir(parents=True,mode=0o700,exist_ok=True)
    items=json.loads(Path(args.input).read_text())
    if isinstance(items,dict):items=items['records']
    plans=json.loads(Path(args.plans).read_text()) if args.plans else [
        dict(title_pattern=r,entry=u,terms=terms)for r,u,terms in PLANS]
    groups={}
    for entry,rows in targets(plans,items).items():
        groups.setdefault(urlsplit(entry).hostname,[]).append((entry,rows))
    def batch(entries):
        events=[];results=[]
        with requests.Session()as session:
            session.trust_env=False
            for i,(entry,rows) in enumerate(entries):
                results.extend(crawl(entry,rows,folder,args.max_pages,args.max_details,session,events))
                if events[-1]['status'] in ('access_gate','http_401','http_403','http_429'):
                    for pending,queries in entries[i+1:]:
                        events.append(dict(at=stamp(),entry=pending,status='not_run_host_blocked',
                                           query=[x['title'] for x in queries]))
                    break
        return events,results
    history=[];all_rows=[]
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for events,rows in pool.map(batch,groups.values()):
            history.extend(events);all_rows.extend(rows)
    summary={'hosts':len(groups),'directories_read':sum(e['status']=='directory_read'for e in history),
        'candidates':len(all_rows),'verified':0,'executed':len(set(t for e in history if e['status']!='not_run_host_blocked' for t in e['query']))}
    for filename,data in [('events.jsonl',''.join(json.dumps(e,ensure_ascii=False)+'\n'for e in history)),
                          ('candidates.json',json.dumps(all_rows,ensure_ascii=False,indent=2)),
                          ('summary.json',json.dumps(summary,ensure_ascii=False))]:
        temp=folder/(filename+'.tmp');temp.write_text(data);temp.replace(folder/filename)
    print(json.dumps(summary))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('input','output'):parser.add_argument('--'+key,required=True)
    parser.add_argument('--plans')
    parser.add_argument('--max-pages',type=int,default=12)
    parser.add_argument('--max-details',type=int,default=10)
    parser.add_argument('--workers',type=int,default=3)
    args=parser.parse_args()
    if not(1<=args.max_pages<=80 and 1<=args.max_details<=50 and 1<=args.workers<=4):parser.error('invalid bounds')
    run(args)
