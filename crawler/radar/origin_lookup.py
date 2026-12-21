"""Build an auditable, private queue of primary-source checks for the diary."""
from collections import defaultdict
import hashlib
import re
import unicodedata
from urllib.parse import urlsplit

from .public_safety import protected_url

AGGREGATORS = ('bidcenter.com.cn','jianyu360.cn','jianyu360.com','qianlima.com',
               'yfbzb.com','arrbid.com','ulilink.com','zbmy.com','chinabidding.cn')
ID = re.compile(r'(?<![A-Za-z0-9])(?:[A-Za-z]{2,12}[【〖\[](?:19|20)\d{2}[】〗\]]-?[A-Za-z0-9]{2,}(?:[-_/][A-Za-z0-9]+)*|[A-Za-z]{2,12}\([A-Za-z0-9]{1,12}\)\d{4}(?:[-_/][A-Za-z0-9]+)+|[A-Za-z][A-Za-z0-9]*(?:[-_/][A-Za-z0-9]+)*[-_/]?\d{2,}(?:[-_/][A-Za-z0-9]+)*|20\d{2}-[A-Za-z0-9]+-[A-Za-z0-9-]+|\d{11,22})(?![A-Za-z0-9])')
TAIL = re.compile(r'(?:[（(]第?[一二三四五六七八九十\d]+次[)）])?(?:公开招标|竞争性磋商|竞争性谈判|比选|招标|竞价|废标|更正|成交结果|成交|中标结果|中标|询价|采购)?公告$')


def token(*parts):
    return hashlib.sha256('\0'.join(parts).encode()).hexdigest()[:24]


def visible_name(title):
    # A trailing price, lot or status after a second separator is not the name.
    parts = title.split('｜')
    name = re.sub(r'^【[^】]{1,16}】', '', parts[1] if len(parts)>1 else parts[0])
    name = re.sub(r'^\[[^]]{1,12}\]|^（竞价）|(?<=公告)-.{1,35}$|（[0-9A-Za-z/_-]+项目编号）$', '', name)
    name = re.sub(r'[（(][^()（）]*(?:待核|转载|已核|已结束|高校心理|原公告|已中标|学校心理|复核受限)[^()（）]*[）)]$', '', name)
    return re.sub(r'\s+', '', name).strip('。， ')


def title_agrees(name, detail):
    """Index pages often include the right number under another tender's heading."""
    def clean(text):
        return re.sub(r'[^a-z0-9一-龥]', '', unicodedata.normalize('NFKC', text).lower())
    left, right = clean(name), clean(TAIL.sub('',detail))
    if min(len(left),len(right))<5:
        return False
    if left in right or right in left:
        return True
    common = ('心理健康','采购项目','服务项目','建设项目','咨询服务','系统采购','设备采购','教育服务','心理服务','心理咨询')
    return any(left[i:i+4] not in common and left[i:i+4] in right
               for i in range(len(left)-3))


def valid_link(url):
    try:
        u = urlsplit(url)
        return (u.scheme in ('http','https') and u.hostname and '.' in u.hostname
                and not u.hostname.endswith(('.chatgpt.site','.local','.internal'))
                and not re.fullmatch(r'[\d.]+', u.hostname) and not protected_url(url))
    except ValueError:
        return False


def identifiers(text):
    # A neighbouring project mentioned in the narrative is NOT an alias.
    text = unicodedata.normalize('NFKC',text).translate(str.maketrans('‐‑‒–—﹣','------'))
    text = re.split('另见|有别于|不同于|另一个|其他项目|与同校|与 *[A-Z]{2}', text)[0]
    # Keep separate package and agency IDs. Suppress a shortened reprint only
    # when both the corrected ID and the missing last character are explicit.
    if re.search(r'原(?:线索|转载|编号).{0,6}(?:漏|缺|少)(?:末位|最后一位)', text):
        corrected=[m.group() for m in ID.finditer(text)
                   if re.search(r'(?:正式|官方|原件)(?:项目)?编号\s*:?\s*$',text[max(0,m.start()-16):m.start()])]
        for full_id in corrected:
            short=re.escape(full_id[:-1])
            text=re.sub(r'((?:原转载|原线索)(?:项目)?编号\s*:?\s*)'+short+r'(?![A-Za-z0-9/_-])',
                        r'\1', text)
    return list(dict.fromkeys(x for x in ID.findall(text)
                              if len(x)>=7 and not re.fullmatch(r'1[3-9]\d{9}',x)))[:4]


def targets(catalog, location):
    local = [s for s in catalog if s.get('region') and s['region'] in location and
             s['id'].startswith(('ccgp-', 'ggzy-')) and s['region']!='全国']
    local.sort(key=lambda s:(-len(s['region']),not s['id'].startswith('ccgp-')))
    return list(dict.fromkeys(d for s in local for d in s['domains']))


def build(cards, catalog, evidence, confirmed=()):
    by_link = {e['url']:e for e in evidence if e.get('url')}
    known = {(r['source'],r.get('fingerprint')):r for r in confirmed}
    result = []
    for row in cards:
        links = [u for u in row.get('primaryLinks',row.get('links',[])) if valid_link(u)]
        name = visible_name(row['title'])
        if not name:
            continue
        location = row['title'].partition('｜')[0] if '｜' in row['title'] else ''
        note = row.get('summary','')
        pending = bool(re.search('转载|待核|未取得|复核受限|原件未|待查|原文未',
                                 row.get('status','')+row['title']+note)
                       or any(any(urlsplit(u).hostname==d or urlsplit(u).hostname.endswith('.'+d)
                                  for d in AGGREGATORS) for u in links))
        # Several separately reviewed lots can share the same tender URL.
        fingerprint = token(row['title'],note,*links)
        verified = next((known[(u,fingerprint)] for u in links if (u,fingerprint) in known),None)
        if not pending and not verified:
            continue
        source = links[0] if links else ''
        docs = [by_link[u] for u in links if u in by_link and by_link[u].get('kind')=='document']
        ids = identifiers(note)
        usable = []
        for doc in docs:
            a = doc.get('analysis') or {}
            detail = visible_name(str(a.get('title') or ''))
            number = str(a.get('project_number') or '')
            if len(detail)<7 or re.search(r'招标信息汇总|招标采购网|注册登录|企业名录|验证码|https?:|site:',detail,re.I):
                continue
            if ids and number and number not in ids:
                continue
            if not title_agrees(name,detail):
                continue
            if not (number and number in ids or name in detail or TAIL.sub('',detail) in name):
                continue
            usable.append(doc)
        doc = usable[0] if usable else {}
        a = doc.get('analysis') or {}
        full = visible_name(a.get('title') or name)
        core = TAIL.sub('',full) or full
        if not ids:
            ids=identifiers(str(a.get('project_number') or ''))
        buyer = str(a.get('buyer') or '')
        text = re.sub(r'\s+','', (doc.get('text') or '')+note)
        domains = targets(catalog,location)
        if '大学' in name or '学院' in name:
            domains.append('edu.cn')
        if '公司' in name+buyer or '中国招标投标公共服务平台' in text:
            domains.append('cebpubservice.com')
        domains.extend(['ccgp.gov.cn','gov.cn'])
        key = token(location,name,source)
        # Reuse a manual finding only for this specific diary version and URL.
        queries = []
        def add(domain, q, channel='site'):
            if len(q)<6 or len(q)>160 or re.search(r'https?:|site:|[\x00-\x1f"<>{}]',q,re.I):
                return
            query=q if channel=='native_gcy' else f'site:{domain} "{q}"'
            qid=token(key,domain,query)
            if all(x['id']!=qid for x in queries):
                queries.append(dict(id=qid,case=key,domain=domain,query=query,channel=channel))
        if '国采云' in text or 'gcygov.com' in text:
            for q in [core,*ids,full]:
                add('www.gcygov.com',q,'native_gcy')
        for d in dict.fromkeys(domains):
            for q in [*ids,core,full,name]:
                add(d,q)
            if buyer and buyer not in core and len(buyer)>=4:
                add(d,buyer+' '+core)
        result.append(dict(key=key,fingerprint=fingerprint,title=row['title'],date=row.get('date'),
                           source=source,links=links,full=full,core=core,ids=ids,
                           buyer=buyer,region=location,matchedCache=bool(doc),
                           review=verified,queries=queries))
    return result


def schedule(cases, previous=()):
    """Round robin across cards. Track attempts independently of verification."""
    count=defaultdict(int)
    for row in previous:
        count[row['id']]+=1
    output=[]
    for c in cases:
        if (c.get('review') or {}).get('status')=='verified':
            continue
        lanes=defaultdict(list)
        for q in c['queries']:
            lanes[q['channel']].append(q)
        for channel,lane in lanes.items():
            ordered=sorted(lane,key=lambda q:count[q['id']])
            for pos,q in enumerate(ordered):
                output.append(((count[q['id']],pos,channel!='native_gcy'),q))
    return [q for _,q in sorted(output,key=lambda x:x[0])]
