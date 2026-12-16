"""Read a daily intelligence snapshot as data, never as executable instructions."""
import hashlib
import re
from collections import defaultdict
from urllib.parse import urlsplit
from .fetch import canonical_url
from .public_safety import protected_url
from .candidate_urls import is_listing_url

ADJACENT = re.compile(r'谈心谈话|综合行为分析|学生综合画像|特殊学生行为|专项行为支持|行为干预课程|社会与情感能力|社会情感能力|Morning Mood', re.I)
CASE = re.compile(r'(?:原发|发布|公开|应用|创新|实践)案例|应用实践|应用(?:研发)?参考|已投用')
OBSERVATION = re.compile(r'非采购|非招募|研究机会|政策|意见征集|短视频征集|课题')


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
    if CASE.search(title) and not re.search(r'招标|磋商|竞价|采购|成交|中标|比选|询价',title):return '政策/应用观察'
    return '待核线索'


def identity_url(url):
    parsed=urlsplit(url)
    from urllib.parse import parse_qs
    detail_query=any(key.lower() in ('p','id','infoid','aid','articleid','newsid') and
                     any(re.fullmatch(r'\d{3,}|[a-fA-F0-9-]{8,}',value) for value in values)
                     for key,values in parse_qs(parsed.query).items())
    return (bool(parsed.path.strip('/')) or detail_query) and not is_listing_url(url) and not any(s in parsed.path for s in ('/enterprise/','/industry/','/agencies_'))


def _part(title):
    """Only explicit lots or distinctly named application cases can share a URL."""
    name=re.sub(r'\s+', '', title)
    lot=re.search(r'(?:第?([一二三四五六七八九十\d]+)标段|(?:标段|采购包|分包|包)([一二三四五六七八九十\d]+)(?![一二三四五六七八九十\d年月日万元]))', name)
    if lot:
        value=lot[1] or lot[2]
        if len(value)==1 and value in '一二三四五六七八九十':
            value=str('一二三四五六七八九十'.index(value)+1)
        return 'lot:'+value
    if CASE.search(name) and kind(name)=='政策/应用观察':
        return 'case:'+re.sub(r'[（(][^（）()]*[）)]$', '', name)
    return None


def _facts(text, values):
    """Comparable diary disclosures, independent of Markdown and rewording."""
    body=plain(re.sub(r'\[[^]\n]+\]\(https?://[^)\n]+\)', '', text)).replace('：',':')
    body=re.sub(r'\s*([年/月日号时.:-])\s*',r'\1',body)
    times=set()
    for part in re.split(r'[。；\n]',body):
        if not re.search(r'报名|截止|截至|开标|应答|递交|投标|响应|申领|领件|延期|提交|获取文件', part):
            continue
        for match in re.finditer(r'(?<!\d)(?:(20\d\d)[年./-])?(\d{1,2})[月./-](\d{1,2})(?:日|号|(?=\D|$))',part):
            # A decimal sum is not a calendar date.
            month,day=int(match[2]),int(match[3])
            if 1<=month<=12 and 1<=day<=31 and not part[match.end():].startswith(('元','万元','亿元')):
                times.add(f'{match[1] or ""}-{month:02}-{day:02}')
        for hour,minute in re.findall(r'(\d{1,2})[:时](\d{2})',part):
            if int(hour)<24 and int(minute)<60:times.add(f'{int(hour):02}:{minute}')
    stages=sorted(set(re.findall(r'废标|流标|终止|撤销|暂停|延期|更正|中标|成交|合同公告|采购意向',body)))
    return {'amounts':sorted(values),'times':sorted(times),'stages':stages}


def _material_update(old, row):
    if old.get('materialHash')==row['materialHash']:return False
    # An old edition may receive a new primary notice without any price change.
    if row.get('stageEvidence') and set(row['stageEvidence']) - set(old.get('stageEvidence') or []):
        return True
    if 'materialFacts' in old:return old['materialFacts']!=row['materialFacts']
    # Legacy receipts have no full comparison data. Only compare retained fields.
    if old.get('reportedAmounts',[])!=row['reportedAmounts']:return True
    def retained(r):
        return _facts(r.get('title','')+'。'+'。'.join(r.get('reportedTimingNotes',[])),[])
    return retained(old)!=retained(row)


def import_blocks(blocks, previous, now, reviewed=None):
    previous={r['id']:r for r in previous}
    records={};aliases=defaultdict(set);directory_titles=defaultdict(set)
    for r in previous.values():
        for u in r.get('aliases',[r['url']]):
            if identity_url(u):aliases[canonical_url(u)].add(r['id'])
            elif r.get('title'):directory_titles[(canonical_url(u),r['title'])].add(r['id'])

    def owners(urls, title, day):
        ids={key for u in urls for key in aliases.get(u,())}
        part=_part(title)
        if not part:return ids
        parts={key:_part((records.get(key) or previous[key])['title']) for key in ids}
        if len(ids)==1 and part.startswith('case:'):
            key=next(iter(ids));prior=records.get(key) or previous[key]
            # A renamed case in a later edition isn't a second item. Only split
            # distinct cases explicitly listed side by side in the same edition.
            if not prior.get('sharedSource') and day not in prior.get('diaryDates',[]):return ids
        return {key for key,value in parts.items() if value in (None,part)}

    def add(title,links,text,day,group='',seed=None):
        if not links:return
        identity=[u for u in links if identity_url(u)]
        canonical=[canonical_url(u) for u in identity]
        known=next(iter(owners(canonical,title,day)),None)
        # When a formerly accepted URL becomes a directory, keep the original
        # intake ID only for the same exact title at that same directory.
        if not identity:
            same=directory_titles.get((canonical_url(links[0]),title),set())
            if len(same)==1:known=next(iter(same))
        basis=canonical[0] if canonical else title+'|'+links[0]
        if not known and aliases.get(basis) and _part(title):basis+='|'+_part(title)
        key=(seed or {}).get('id') or known or 'intel-'+hashlib.sha256(basis.encode()).hexdigest()[:16]
        if key not in records or '_material' not in records[key]:
            old=records.get(key,previous.get(key,{}))
            # First observation is source metadata; firstDiscoveredAt means this radar's intake time.
            retained=[] if seed else old.get('aliases',[])
            if not identity and old.get('url') and identity_url(old['url']) and old['url'] in retained:
                identity=[old['url']]
            records[key]={'id':key,'url':identity[0] if identity else links[0],'title':title,'aliases':list(dict.fromkeys(links+retained)),
                'intelligenceType':kind(title,group),'scopeReason':'按每日巡检明确保留的心理采购/相邻用途线索，核验状态独立展示',
                'published_at':None,'firstDiscoveredAt':old.get('firstDiscoveredAt',now),
                'importantUpdatedAt':old.get('importantUpdatedAt',now),'lastObservedAt':now,'diaryDates':list(old.get('diaryDates',[])),
                'provider':'daily_intelligence_crosscheck','existingIds':(seed or {}).get('existingIds',old.get('existingIds',[])),
                'source_name':'每日巡检交叉发现','_material':text,'_latestDay':day}
            if old.get('referenceLinks'):records[key]['referenceLinks']=list(old['referenceLinks'])
        row=records[key];row['aliases']=list(dict.fromkeys(row['aliases']+links))
        if day and day not in row['diaryDates']:row['diaryDates'].append(day)
        if day>row['_latestDay']:
            row['_material']=text;row['_latestDay']=day
            row.update(title=title,intelligenceType=kind(title,group))
        for u in canonical:aliases[u].add(key)
    # The reviewed crosswalk prevents compound diary paragraphs from merging independent projects.
    for p in reviewed or []:
        fixed_ids=[v['id'] for v in p.get('existing',[]) if p.get('status') in ('已收录','已收录但日期待核验')]
        add(p['title'],p['links'],p.get('text',p['title']),max(p.get('diaryDays')or['']),
            seed={'id':'diary-'+p['key'],'existingIds':fixed_ids})
        seeded=next((r for r in records.values() if r['id']=='diary-'+p['key']),None)
        if seeded:seeded['diaryDates']=list(p.get('diaryDays')or[])
    day='';group='';pending=''
    for block in blocks:
        if isinstance(block,dict) and block.get('kind','markdown')!='markdown':continue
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
        known=owners([canonical_url(u) for u in urls if identity_url(u)],title,day)
        if len(known)>1:
            # A shared index is retained for review, never used to attach a batch
            # amount, a result or a supplier to one of the reviewed subprojects.
            refs=[u for u in urls if not aliases.get(canonical_url(u))]
            for key in sorted(known):
                if key not in records:
                    records[key]={**previous[key],'diaryDates':list(previous[key].get('diaryDates',[]))}
                row=records[key]
                row['lastObservedAt']=now
                if refs:row['referenceLinks']=list(dict.fromkeys(row.get('referenceLinks',[])+refs))
                if day not in row['diaryDates']:row['diaryDates'].append(day)
            continue
        add(title,urls,text,day,group)
    for row in records.values():
        if '_material' not in row:
            row['diaryDates']=sorted(set(row['diaryDates']))
            continue
        material=row.pop('_material');digest=hashlib.sha256(material.encode()).hexdigest()
        latest=row.pop('_latestDay')
        old=previous.get(row['id'])
        if old and latest<old.get('materialDay',max(old.get('diaryDates') or [''])):
            row.update(old,aliases=row['aliases'],diaryDates=sorted(set(row['diaryDates'])),lastObservedAt=now)
            continue
        row['materialDay']=latest
        values={round(float(m[1].replace(',',''))*(10000 if m[2]=='万元' else 100000000 if m[2]=='亿元' else 1),2) for m in re.finditer(r'(?<![\d.])(\d[\d,]*(?:\.\d+)?)\s*(万元|亿元|元)',plain(material))}
        row['reportedAmounts']=[{'type':'转载/巡检披露（待核）','value':next(iter(values)),'currency':'CNY'}] if len(values)==1 else []
        row['reportedAmountNote']='多项/分包金额待分别核验' if len(values)>1 else '仅来源披露，未作正文核验'
        timing=[]
        for m in re.finditer(r'(?:\d{1,2}\s*月\s*\d{1,2}\s*日|今天|明天)[^。\n]{0,55}(?:领件|报名|递交|响应|投标|开标|截止)',plain(material)):
            value=m[0][:100]
            if value not in timing:timing.append(value)
        for m in re.finditer(r'(?:报名|领件|递交|响应|投标|开标|应答|提交)?(?:截止|截至|延期)(?:时间)?[为至：:\s]*(?:20\d\d[年./-])?\d{1,2}[月./-]\d{1,2}日?(?:\s*\d{1,2}[:：时]\d{2})?',plain(material)):
            if m[0] not in timing:timing.append(m[0])
        row['reportedTimingNotes']=timing[:4]
        row['materialHash']=digest
        # A review only applies to the exact material and its set of evidence URLs.
        if (old and old.get('originReview') and old.get('materialHash')==digest
                and set(old.get('aliases',[]))==set(row['aliases'])):
            row['originReview']=old['originReview']
            if row['originReview'].get('hold'):
                row['reportedAmounts']=[]
                row['reportedAmountNote']=row['originReview']['hold']
        row['stageEvidence']=sorted({
            canonical_url(link['url']) for link in markdown_links(material)
            if identity_url(link['url']) and re.search(r'合同页|合同公告|成交公告|中标公告|结果公告|更正(?:原)?公告|终止公告|废标公告|流标公告|比选原公告|首轮比选|首轮废标|校方比选公告',link['title'])
            and ((urlsplit(link['url']).hostname or '').endswith(('.gov.cn','.edu.cn'))
                 or urlsplit(link['url']).hostname in ('www.gcygov.com','gcygov.com'))
        })
        # A withdrawn result and a subsequent round can share a project number.
        # Keep all links, but never use an older award as the current price.
        voids=[link['url'] for link in markdown_links(material)
               if re.search(r'废标公告|流标公告|终止公告|结果撤销公告',link['title'])
               and canonical_url(link['url']) in row['stageEvidence']]
        if voids and re.search('废标|流标|终止|结果撤销',row['title']) and not re.search(
                '二次|重新招标|重开|重新采购|再次采购|废标后|待核|转载',row['title']):
            row['supersedingNotice']=voids[0]
            row['reportedAmounts']=[]
            row['reportedAmountNote']='原成交已失效，历史金额仅供溯源'
        row['materialFacts']=_facts(material,values)
        if old and _material_update(old,row):row['importantUpdatedAt']=now
        row['diaryDates']=sorted(set(row['diaryDates']))
    # Temporary source outages must not erase the prior intake queue.
    for key,row in previous.items():records.setdefault(key,dict(row))
    for ids in aliases.values():
        if len(ids)>1:
            for key in ids:records[key]['sharedSource']=True
    return list(records.values())
