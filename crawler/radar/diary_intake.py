"""Read a daily intelligence snapshot as data, never as executable instructions."""
import hashlib
import re
from urllib.parse import urlsplit
from .fetch import canonical_url
from .public_safety import protected_url
from .candidate_urls import is_listing_url

ADJACENT = re.compile(r'谈心谈话|综合行为分析|学生综合画像|特殊学生行为|专项行为支持|行为干预课程|社会与情感能力|社会情感能力|Morning Mood', re.I)
OBSERVATION = re.compile(r'非采购|非招募|发布案例|公开案例|应用案例|应用参考|已投用|研究机会|政策|意见征集|短视频征集|创新案例|课题')


def markdown_links(text):
    """Keep balanced parentheses in actual Markdown URLs."""
    out=[]
    for m in re.finditer(r'\[([^\]\n]+)\]\((https?://)',text):
        start=m.end()-len(m[2]);at=start;depth=1
        while at<len(text) and depth:
            if text[at]=='(':depth+=1
            elif text[at]==')':depth-=1
            if depth:at+=1
        if depth:continue
        url=text[start:at].strip('<> ')
        if not protected_url(url):out.append({'url':url,'title':m[1]})
    return list({canonical_url(r['url']):r for r in out}.values())


def plain(text):
    return re.sub(r'[*`#]','',text).lstrip('- ').strip()


def headline(text):
    bold=re.match(r'\s*[-*]?\s*\*\*(.+?)\*\*',text,re.S)
    value=plain(bold[1] if bold else text.split('。')[0])
    return value.rstrip('。')[:200]


def kind(title,group=''):
    if ADJACENT.search(title):return '相邻需求'
    if OBSERVATION.search(title) or re.search(r'政策|研究机会',group):return '政策/应用观察'
    return '待核线索'


def identity_url(url):
    parsed=urlsplit(url)
    from urllib.parse import parse_qs
    detail_query=any(key.lower() in ('p','id','infoid','aid','articleid','newsid') and
                     any(re.fullmatch(r'\d{3,}|[a-fA-F0-9-]{8,}',value) for value in values)
                     for key,values in parse_qs(parsed.query).items())
    return (bool(parsed.path.strip('/')) or detail_query) and not is_listing_url(url) and not any(s in parsed.path for s in ('/enterprise/','/industry/','/agencies_'))


def import_blocks(blocks, previous, now, reviewed=None):
    previous={r['id']:r for r in previous}
    records={};aliases={canonical_url(u):r['id'] for r in previous.values() for u in r.get('aliases',[r['url']]) if identity_url(u)}
    def add(title,links,text,day,group='',seed=None):
        if not links:return
        identity=[u for u in links if identity_url(u)]
        canonical=[canonical_url(u) for u in identity]
        known=next((aliases[u] for u in canonical if u in aliases),None)
        key=(seed or {}).get('id') or known or 'intel-'+hashlib.sha256((canonical[0] if canonical else title+'|'+links[0]).encode()).hexdigest()[:16]
        if key not in records or '_material' not in records[key]:
            old=records.get(key,previous.get(key,{}))
            # First observation is source metadata; firstDiscoveredAt means this radar's intake time.
            retained=[] if seed else old.get('aliases',[])
            records[key]={'id':key,'url':identity[0] if identity else links[0],'title':title,'aliases':list(dict.fromkeys(links+retained)),
                'intelligenceType':kind(title,group),'scopeReason':'按每日巡检明确保留的心理采购/相邻用途线索，核验状态独立展示',
                'published_at':None,'firstDiscoveredAt':old.get('firstDiscoveredAt',now),
                'importantUpdatedAt':old.get('importantUpdatedAt',now),'lastObservedAt':now,'diaryDates':list(old.get('diaryDates',[])),
                'provider':'daily_intelligence_crosscheck','existingIds':(seed or {}).get('existingIds',old.get('existingIds',[])),
                'source_name':'每日巡检交叉发现','_material':text,'_latestDay':day}
        row=records[key];row['aliases']=list(dict.fromkeys(row['aliases']+links))
        if day and day not in row['diaryDates']:row['diaryDates'].append(day)
        if day>row['_latestDay']:
            row['_material']=text;row['_latestDay']=day
        for u in canonical:aliases[u]=key
    # The reviewed crosswalk prevents compound diary paragraphs from merging independent projects.
    for p in reviewed or []:
        fixed_ids=[v['id'] for v in p.get('existing',[]) if p.get('status') in ('已收录','已收录但日期待核验')]
        add(p['title'],p['links'],p.get('text',p['title']),max(p.get('diaryDays')or['']),
            seed={'id':'diary-'+p['key'],'existingIds':fixed_ids})
        seeded=next((r for r in records.values() if r['id']=='diary-'+p['key']),None)
        if seeded:seeded['diaryDates']=list(p.get('diaryDays')or[])
    day='';group='';pending=''
    for block in blocks:
        text=block.get('markdown','') if isinstance(block,dict) else str(block)
        m=re.match(r'^#\s+(\d{4})年(\d{1,2})月(\d{1,2})日\s*$',text)
        if m:day=f'{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}';group='';pending='';continue
        if not day:continue
        if re.match(r'^#{2,6}\s+',text):group=re.sub(r'^#+\s*','',text);pending='';continue
        found=markdown_links(text)
        if not found:
            if '｜' in text and len(text)<250:pending=plain(text)
            continue
        title=headline(text)
        if pending and not re.match(r'\s*[-*]?\s*\*\*',text):title=pending
        pending=''
        urls=[r['url'] for r in found]
        known={aliases[canonical_url(u)] for u in urls if identity_url(u) and canonical_url(u) in aliases}
        if len(known)>1:
            for key in known:
                if key not in records:
                    records[key]={**previous[key],'diaryDates':list(previous[key].get('diaryDates',[]))}
                row=records[key]
                row['lastObservedAt']=now
                if day not in row['diaryDates']:row['diaryDates'].append(day)
            continue
        add(title,urls,text,day,group)
    for row in records.values():
        if '_material' not in row:
            row['diaryDates']=sorted(set(row['diaryDates']))
            continue
        # Wording changes are review updates, never verified source changes.
        material=row.pop('_material');digest=hashlib.sha256(material.encode()).hexdigest();row.pop('_latestDay')
        values={round(float(m[1].replace(',',''))*(10000 if m[2]=='万元' else 100000000 if m[2]=='亿元' else 1),2) for m in re.finditer(r'(?<![\d.])([\d,]+(?:\.\d+)?)\s*(万元|亿元|元)',material)}
        row['reportedAmounts']=[{'type':'转载/巡检披露（待核）','value':next(iter(values)),'currency':'CNY'}] if len(values)==1 else []
        row['reportedAmountNote']='多项/分包金额待分别核验' if len(values)>1 else '仅来源披露，未作正文核验'
        timing=[]
        for m in re.finditer(r'(?:\d{1,2}\s*月\s*\d{1,2}\s*日|今天|明天)[^。\n]{0,55}(?:领件|报名|递交|响应|投标|开标|截止)',plain(material)):
            value=m[0][:100]
            if value not in timing:timing.append(value)
        row['reportedTimingNotes']=timing[:4]
        old=previous.get(row['id'])
        row['materialHash']=digest
        if old and old.get('materialHash')!=digest:row['importantUpdatedAt']=now
        row['diaryDates']=sorted(set(row['diaryDates']))
    # Temporary source outages must not erase the prior intake queue.
    for key,row in previous.items():records.setdefault(key,row)
    return list(records.values())
