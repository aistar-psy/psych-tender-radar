"""Export an allowlisted public snapshot, separate from crawler internals."""
import argparse
import json
import re
from collections import defaultdict
from datetime import datetime,timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
from .analysis import project_number_text
from .report import opportunity_state
from .fetch import canonical_url
from .search_recipes import vocabulary_match
from .paths import public_dir
from .candidate_urls import is_listing_url
from .public_safety import redact_public,public_project_exclusion

ROOT=Path(__file__).resolve().parent.parent

def clean(value):
    if value is None:return None
    value=str(value)
    value=re.sub(r'(?:/Users/|/private/|/home/)[^\s|<>]*','[本地记录]',value)
    value=re.sub(r'\ue200[^\ue201]*\ue201|\[wordlim:\s*\d+\]','',value)
    return value

def link(value):
    if not isinstance(value,str):return ''
    try:
        p=urlsplit(value)
        if p.scheme in ('http','https') and p.hostname and not p.username and not p.password:return value
    except ValueError:pass
    return ''

def public_rows(rows,keys):
    output=[];seen=set();contexts={};names={}
    for row in rows or []:
        item={k:link(row.get(k)) if k=='url' else clean(row.get(k)) for k in keys}
        marker=json.dumps(item,sort_keys=True,ensure_ascii=False)
        if marker in seen:continue
        seen.add(marker)
        if 'name' in keys:
            context=json.dumps({k:v for k,v in item.items() if k!='name'},sort_keys=True,ensure_ascii=False)
            if context in contexts:
                if item.get('name') and item['name'] not in names[context]:
                    names[context].append(item['name']);contexts[context]['name']='、'.join(names[context])
                continue
            contexts[context]=item;names[context]=[item['name']] if item.get('name') else []
        output.append(item)
    return output

def public_run(summary,documents,tasks):
    by_region=defaultdict(lambda:{'planned':0,'executed':0,'failed':0,'unexecuted':0})
    coverage={'planned':0,'executed':0,'failed':0,'unexecuted':0,'registered':0,'byRegion':[]}
    for task in tasks:
        if task.get('kind')=='source_registry':coverage['registered']+=1;continue
        if task.get('kind') not in ('search','listing'):continue
        state=task.get('status','not_executed');region=task.get('region') or '全国'
        counts=by_region[region]
        for bucket in (coverage,counts):
            bucket['planned']+=1
            if state in ('not_executed','not_configured','running'):bucket['unexecuted']+=1
            else:
                bucket['executed']+=1
                if state not in ('ok','empty'):bucket['failed']+=1
    coverage['byRegion']=[{'region':clean(k),**v} for k,v in by_region.items()]
    grouped=defaultdict(list)
    from .store import safe_document_id
    for d in documents:grouped[safe_document_id(d['url'],d['analysis'],d['project_id'])].append(d)
    projects=[]
    for pid,items in grouped.items():
        # Latest publication drives metadata; all notices retain their own parameter evidence.
        primary=max(items,key=lambda d:(d['analysis'].get('published_at') or '',d.get('fetched_at') or ''))
        a=primary['analysis'];gaps=[];events=[]
        for d in items:
            da=d['analysis'];events.append({'title':clean(da.get('title')),'type':clean(da.get('notice_type')),
                'url':link(d.get('url')),'publishedAt':clean(da.get('published_at')),'deadline':clean(da.get('deadline'))})
            if d.get('main_content_status')=='unavailable':
                gaps.append({'name':'公告正文','status':'未取得','reason':'公告页正文不可用，当前采购内容取自其公开附件；需回到各附件核验。','url':link(d.get('url'))})
            if not d.get('attachments'):
                gaps.append({'name':'完整采购文件','status':'未取得','reason':'公告未发现公开附件；细化技术参数可能需另行获取。','url':link(d.get('url'))})
            for att in d.get('attachments',[]):
                if att.get('status') not in ('ok','parsed'):
                    reasons={'blocked':'访问受限','network_error':'网络请求未成功','deferred':'本轮预算未处理','needs_ocr':'扫描件需OCR','access_page':'只取得登录或权限页面'}
                    gaps.append({'name':clean(att.get('name') or '采购附件'),'status':clean(att.get('status')),
                                 'reason':reasons.get(att.get('status'),'文件尚未完成读取或解析'),'url':link(att.get('url'))})
        amounts=[]
        for m in a.get('amounts',[]):
            amounts.append({'type':clean(m.get('type')),'value':m.get('value') if isinstance(m.get('value'),(int,float)) else None,
                            'currency':clean(m.get('currency')),'raw':clean(m.get('raw'))})
        as_of=summary.get('actual_started_at') or summary.get('window_end') or datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()
        projects.append({'id':str(pid),'title':clean(a.get('title') or '标题待核验'),'category':clean(a.get('category') or '待核验'),
            'buyer':clean(a.get('buyer')),'number':clean(project_number_text(a.get('project_number'))),'publishedAt':clean(a.get('published_at')),
            'deadline':clean(a.get('deadline')),'status':opportunity_state(a,as_of),'detailStatus':clean(primary.get('detail_status') or '待核验'),
            'sourceUrl':link(primary.get('url')),'amounts':amounts,
            'province':clean(a.get('province')),'buyerType':clean(a.get('buyer_type')),
            'openingAt':clean(a.get('opening_at')),'bidAt':clean(a.get('bid_at')),
            'sourceQuality':'正文已取得','fetchMode':'普通浏览器渲染' if any(e.get('provider')=='public_browser' for e in primary.get('evidence',[])) else ('云端公开HTTP' if any(e.get('provider')=='github_public_fetch' for e in primary.get('evidence',[])) else '本机公开HTTP'),'amountEligible':a.get('category') in ('教育核心','教育相关','其他心理') and a.get('notice_type')!='采购意向',
            'amountScope':'金额为规则提取候选；同类多值或批次意向不计入合计',
            'products':public_rows([p for d in items for p in d['analysis'].get('products',[])],('name','text','locator','url')),
            'parameters':public_rows([p for d in items for p in d['analysis'].get('parameters',[])],('text','locator','url')),
            'events':events,'gaps':gaps})
        # A documented mixed package can contain genuine psychology needs while
        # its published total is not an independently priced psychology item.
        if re.search(r'心理[^，。；]{0,10}(?:及|和|与)其他(?:部室|设备|课程|服务)|通识教育实验室(?:及|和|与)(?:AI)?心理健康平台|(?:录播室|理化生科技室|美术室)[^，。；]{0,45}心理咨询室|物业管理服务|站内照料(?:及|和|与)医疗救治期间特殊护理服务',a.get('title') or '',re.I):
            projects[-1].update(amountEligible=False,amountScope='采购包整体金额，未核实单列心理部分，不计入合计')
        if any(re.search(r'更正|废标|终止', (e.get('type') or '')+' '+(e.get('title') or '')) for e in events):
            projects[-1].update(amountEligible=False,amountScope='存在更正、废标或终止公告，字段生效关系待复核，不计入合计')
    rank={'教育核心':0,'教育相关':1,'其他心理':2,'待核验':3,'排除':4}
    projects.sort(key=lambda p:(rank.get(p['category'],5),p['title']))
    return {'id':summary['run_id'],'label':('综合试跑' if coverage['planned'] else '详情补抓')+' · '+summary.get('window_end','')[:10],
            'start':summary.get('window_start'),'end':summary.get('window_end'),
            'executedAt':summary.get('actual_started_at'),'status':summary.get('status','partial'),'coverage':coverage,'projects':projects}

def merge_project(newer,older):
    primary,secondary=(newer,older) if (newer.get('publishedAt') or '') >= (older.get('publishedAt') or '') else (older,newer)
    result=dict(primary)
    for field in ('events','parameters','products','gaps','fullTexts','matchEvidence','winners','sourceNames','sourceLinks','sourceTrace','matchedTerms','matchPoints','recipeIds'):
        seen=set();values=[]
        for item in primary.get(field,[])+secondary.get(field,[]):
            k=json.dumps(item,ensure_ascii=False,sort_keys=True)
            if k not in seen:seen.add(k);values.append(item)
        result[field]=values
    if any(re.search(r'更正|废标|终止', (e.get('type') or '')+' '+(e.get('title') or '')) for e in result['events']):
        result.update(amountEligible=False,amountScope='含更正、废标或终止与历史公告，字段生效待复核，不计入合计')
    result['detailStatus']='含多份公告/历史参数证据，按各自来源核验有效性'
    return result

def merge_numbered_corrections(projects):
    """Link corrections when number, named project and publishing host agree.

    A missing buyer is not a conflicting buyer. A number alone is insufficient:
    reused numbers at another buyer, host or named project stay separate.
    """
    def core(title):
        title=re.sub(r'^【[^】]+】','',title or '')
        title=re.sub(r'[（(]第[一二三四五六七八九十0-9]+次[）)]$','',title)
        title=re.sub(r'(?:公开招标招标|公开招标|竞争性磋商|竞争性谈判|询价|磋商|谈判|招标|采购)公告$','',title)
        return re.sub(r'(?:中标[（(]成交[）)]|中标|成交|采购)?(?:结果)?(?:更正|变更|终止|废标)?公告$','',title).strip()
    positions={p['id']:i for i,p in enumerate(projects)}
    grouped=defaultdict(list);others=[]
    for project in projects:
        number=re.sub(r'\s+','',project.get('number') or '').casefold()
        name=core(project.get('title'));host=urlsplit(project.get('sourceUrl') or '').hostname
        if len(number)>=6 and len(name)>=6 and host:grouped[(host,number,name)].append(project)
        else:others.append(project)
    for group in grouped.values():
        buyers={re.sub(r'\s+','',p['buyer']) for p in group if p.get('buyer')}
        correction=any('更正' in (p.get('title') or '') or any('更正' in (e.get('type') or '') or '更正' in (e.get('title') or '') for e in p.get('events',[])) for p in group)
        if len(group)<2 or len(buyers)>1 or not correction:
            others.extend(group);continue
        merged=group[0]
        for project in group[1:]:
            buyer=merged.get('buyer') or project.get('buyer')
            merged=merge_project(merged,project)
            merged['buyer']=buyer
        merged['mergedIds']=list(dict.fromkeys(i for p in group for i in [p['id']]+p.get('mergedIds',[])))
        others.append(merged)
    return sorted(others,key=lambda p:min(positions.get(i,len(projects)) for i in [p['id']]+p.get('mergedIds',[])))

def cloud_attempts(directory):
    latest={}
    for path in Path(directory).glob('*/manifest.json'):
        rows=json.loads(path.read_text());rows=rows.get('results',[]) if isinstance(rows,dict) else rows
        for row in rows:
            if not link(row.get('url')):continue
            url=canonical_url(row['url'])
            if url not in latest or (row.get('read_at') or '') > (latest[url].get('read_at') or ''):latest[url]=row
    failed={u:'cloud_'+(r.get('error_type') or 'failed') for u,r in latest.items() if r.get('status')!='ok'}
    return {'attempted':len(latest),'downloaded':sum(r.get('status')=='ok' for r in latest.values()),'failed':len(failed),
        'scope':'公开HTTP正文下载；取得响应不等于已取得有效采购公告，仍须经过正文解析与采购属性检查'},failed

def latest_document_versions(documents):
    latest={}
    for document in documents:
        url=canonical_url(document['url'])
        if url not in latest or timestamp(document.get('fetched_at')) > timestamp(latest[url].get('fetched_at')):latest[url]=document
    return list(latest.values())

def timestamp(value):
    try:return datetime.fromisoformat(str(value).replace('Z','+00:00')).timestamp()
    except (ValueError,TypeError):return 0

def write_run_history(data,out):
    """Keep immutable historical projects outside the initial page payload."""
    import hashlib
    folder=Path(out)/'runs';folder.mkdir(parents=True,exist_ok=True);referenced=set()
    for run in data['runs']:
        run['projectCount']=len(run['projects'])
        if run['id']==data.get('defaultRunId'):continue
        encoded=json.dumps(redact_public(run.pop('projects')),ensure_ascii=False,separators=(',',':'))
        name=hashlib.sha256(encoded.encode()).hexdigest()+'.json'
        (folder/name).write_text(encoded,encoding='utf-8');referenced.add(name)
        run['projectsRef']='runs/'+name
    for old in folder.glob('*.json'):
        if re.fullmatch(r'[a-f0-9]{64}\.json',old.name) and old.name not in referenced:old.unlink()

def strip_listing_evidence(projects):
    """Older snapshots may contain navigation pages mislabeled as attachments."""
    for project in projects:
        for field in ('fullTexts','products','parameters','matchEvidence','winners','sourceTrace','gaps'):
            if field in project:project[field]=[row for row in project[field] if not is_listing_url(row.get('url',''))]
        if 'matchEvidence' in project:
            project['matchedTerms']=list(dict.fromkeys(row['term'] for row in project['matchEvidence']))
            project['matchPoints']=list(dict.fromkeys(row['point'] for row in project['matchEvidence']))
        if project.get('sourceQuality')=='正文已取得' and not project.get('fullTexts'):
            reason='已存导航目录不是采购正文，详细公告仍需补抓'
            project.update(sourceQuality='搜索线索待核验',amountEligible=False,detailStatus=reason)
            project['acquisition']={**project.get('acquisition',{}),'code':'content_unavailable','label':'正文解析待补','reason':reason}

def restore_discoveries(rows, previous, discoveries, built_at):
    """Keep established dates. Historic imports and replays are not fresh discoveries."""
    old = {canonical_url(u): r for r in (previous or {}).get('archiveProjects', [])
           for u in [r.get('sourceUrl'), *(e.get('url') for e in r.get('events', []))] if u}
    previous_build = (previous or {}).get('builtAt')
    for row in rows:
        if row.get('sharedSource') or row.get('firstDiscoveredAt'):
            continue
        urls = [canonical_url(u) for u in [row.get('sourceUrl'), *(e.get('url') for e in row.get('events', []))] if u]
        known = [old[u] for u in urls if u in old]
        dates = [r['firstDiscoveredAt'] for r in known if r.get('firstDiscoveredAt')]
        if dates:
            row['firstDiscoveredAt'] = min(dates)
        elif not known and previous_build:
            # Only trust real discovery receipts after the prior snapshot. Older
            # bulk imports can carry the date of a replay rather than first sight.
            first = min((discoveries[u] for u in urls if u in discoveries), default=None)
            if first and previous_build < first <= built_at:
                row['firstDiscoveredAt'] = first
        updates = [r['importantUpdatedAt'] for r in known if r.get('importantUpdatedAt')]
        if updates:
            row['importantUpdatedAt'] = max(updates)


def export(out=None,run_dirs=None):
    out=Path(out or public_dir(ROOT));out.mkdir(parents=True,exist_ok=True)
    if run_dirs is None:
        snapshots=list((ROOT/'data/reprocessed/runs').glob('*/summary.json'))+list((ROOT/'data/cloud_replay/runs').glob('*/summary.json'))+list((ROOT/'data/site_backfill/runs').glob('*/summary.json'))+list((ROOT/'data/expanded/runs').glob('*/summary.json'))+list((ROOT/'data/annual/runs').glob('*/summary.json'))+list((ROOT/'data/runtime/runs').glob('*/summary.json'))+list((ROOT/'data/validated/runs').glob('*/summary.json'))
        run_dirs=[p.parent for p in sorted(snapshots,key=lambda p:p.stat().st_mtime,reverse=True)]
    rejected_path=ROOT/'data/external-discovery/v15_rejected.json'
    rejected_urls={canonical_url(r['url']) for r in json.loads(rejected_path.read_text())} if rejected_path.exists() else set()
    run_documents={};runs=[];read_urls=set();task_status={};task_times={};task_details={};all_documents=[]
    for directory in run_dirs:
        directory=Path(directory)
        read=lambda name:json.loads((directory/name).read_text(encoding='utf-8'))
        documents=[d for d in read('documents.json') if canonical_url(d['url']) not in rejected_urls and not is_listing_url(d['url'])];tasks=read('execution.json');summary=read('summary.json')
        all_documents.extend(documents)
        read_urls.update(canonical_url(d['url']) for d in documents)
        for t in tasks:
            if t.get('kind')=='document' and t.get('url'):
                if t.get('status') in ('not_in_cloud_batch','not_executed','deferred_document'):continue
                u=canonical_url(t['url']);when=timestamp(t.get('executed_at') or summary.get('actual_started_at'))
                if u not in task_times or when>task_times[u]:task_times[u]=when;task_status[u]=t['status'];task_details[u]=t
        runs.append(public_run(summary,documents,tasks));run_documents[summary['run_id']]=documents
    runs.sort(key=lambda r:r.get('executedAt') or '',reverse=True)
    latest_documents=[d for d in latest_document_versions(all_documents) if task_status.get(canonical_url(d['url'])) not in ('content_unconfirmed','not_procurement')]
    read_urls={canonical_url(d['url']) for d in latest_documents}
    preferred=next((r for r in runs if r['coverage']['planned']),runs[0] if runs else None)
    data={'title':'心育采购观察','builtAt':datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
          'defaultRunId':preferred['id'] if preferred else None,'runs':runs}
    # Archive all successful snapshots; enrich only with explicit discovery provenance.
    candidates={};discoveries={}
    for f in sorted((ROOT/'data/external-discovery').glob('*combined.json')):
        for seed in json.loads(f.read_text()):
            if not seed.get('url') or is_listing_url(seed['url']):continue
            url=canonical_url(seed['url'])
            candidates[url]=seed
            try:
                date=datetime.fromisoformat(str(seed.get('discovered_at')).replace('Z','+00:00'))
            except ValueError:
                continue
            if date.tzinfo is not None:
                stamp=date.astimezone(ZoneInfo('Asia/Shanghai')).isoformat()
                discoveries[url]=min(stamp,discoveries.get(url,stamp))
    archive={};seen_urls=set();url_project={};excluded_urls=set()
    # Corrected parsers supersede older interpretations of the same URL. Distinct
    # procurement/correction/result URLs still contribute their own evidence.
    archive_run=public_run({'run_id':'archive','actual_started_at':data['builtAt']},latest_documents,[])
    for r in [archive_run]:
        for project in r['projects']:
            urls={canonical_url(e['url']) for e in project['events'] if e.get('url')};seed=next((candidates[u] for u in urls if u in candidates),{})
            project['province']=project.get('province') or (seed.get('province') or seed.get('region'))
            if project['province']:
                project['province']=re.sub(r'壮族自治区|回族自治区|维吾尔自治区|自治区|省|市','',project['province'])
            if project['title'] in ('新闻网','通知公告','招标公告','标题待核验','公告内容文档') and seed.get('title'):project['title']=clean(seed['title'])
            project['discoveryDate']=seed.get('published_at')
            project['dateEvidence']='正文' if project.get('publishedAt') else '搜索索引日期，待核验'
            project['publishedAt']=project.get('publishedAt') or seed.get('published_at')
            project['buyer']=project.get('buyer') or seed.get('buyer')
            if 'axhu.edu.cn' in project['sourceUrl']:project['buyerType']='B端·企业采购（教育）'
            if project['category']=='排除':excluded_urls.update(urls);continue
            if project['category']=='待核验' and not vocabulary_match(project['title']+' '.join(x.get('text') or '' for x in project['parameters'])):excluded_urls.update(urls);continue
            # Cross-run project ids are derived from source identity; URLs catch alternate ids.
            existing=project['id'] if project['id'] in archive else next((url_project[u] for u in urls if u in url_project),None)
            if existing:archive[existing]=merge_project(archive[existing],project)
            else:existing=project['id'];archive[existing]=project
            for u in urls:url_project[u]=existing
            seen_urls.update(urls)
    import hashlib
    for url,seed in candidates.items():
        if url in seen_urls or url in excluded_urls or url in rejected_urls or task_status.get(url)=='not_procurement':continue
        pid='lead-'+hashlib.sha256(url.encode()).hexdigest()[:12]
        archive[pid]={'id':pid,'title':clean(seed['title']),'sourceUrl':link(url),'category':clean(seed.get('category') or '待核验'),
            'buyer':clean(seed.get('buyer')),'province':clean(seed.get('province') or seed.get('region')),'buyerType':None,
            'publishedAt':seed.get('published_at'),'dateEvidence':'搜索索引日期，待核验','sourceQuality':'搜索线索待核验',
            'amountEligible':False,'amounts':seed.get('amounts',[]),'amountScope':'搜索索引金额待复核，不计入汇总',
            'openingAt':seed.get('opening_at'),'deadline':seed.get('deadline'),'number':seed.get('number'),
            'products':[],'parameters':[{'text':clean(seed['search_note']),'locator':'搜索摘要，非本地正文','url':link(url)}] if seed.get('search_note') else [],'events':[],
            'detailStatus':'正文待获取或采购属性待核验','status':'待核验',
            'gaps':[{'name':'公告正文','status':'待核验','reason':'尚未完成正文核验，不计入已核验金额','url':link(url)}]}
    archive={p['id']:p for p in merge_numbered_corrections(list(archive.values()))}
    for r in runs:r['projects']=merge_numbered_corrections(r['projects'])
    from .enrichment import enrich
    match_cache={}
    enrich(list(archive.values()),latest_documents,out,match_cache=match_cache)
    for r in runs:enrich(r['projects'],run_documents[r['id']],out,match_cache=match_cache)
    match_cache.clear()
    strip_listing_evidence(list(archive.values())+[p for r in runs for p in r['projects']])
    from .recovery import latest_receipts,acquisition_state
    receipts=latest_receipts(ROOT)
    for project in list(archive.values())+[p for r in runs for p in r['projects']]:
        u=canonical_url(project['sourceUrl'])
        state=acquisition_state(receipts.get(u,{}),task_details.get(u,{}),project.get('sourceQuality')=='正文已取得')
        project['acquisition']=state
        if project.get('sourceQuality')!='正文已取得':
            project['detailStatus']=state['label']+'：'+state['reason']
            project['gaps']=[g for g in project.get('gaps',[]) if g.get('name')!='公告正文']+[{'name':'公告正文','status':state['label'],'reason':state['reason'],'url':project['sourceUrl']}]

    # Download-only evidence stays private until its public parent notice is verified.
    excluded_links=defaultdict(int);quarantined=[];gate_scope='archive'
    def publishable(project):
        reason=public_project_exclusion(project)
        if reason:
            excluded_links[reason]+=1
            if reason=='psychology_evidence_missing':quarantined.append({'scope':gate_scope,'reason':reason,'project':project})
        return reason is None
    archive={pid:p for pid,p in archive.items() if publishable(p)}
    archive_link_exclusions=dict(excluded_links);excluded_links.clear()
    gate_scope='historicalRunRows'
    for run in runs:run['projects']=[p for p in run['projects'] if publishable(p)]
    data['publicationExclusions']={'archive':archive_link_exclusions,'historicalRunRows':dict(excluded_links)}

    cloud,cloud_failed=cloud_attempts(ROOT/'data/cloud-downloads')
    for url,status in cloud_failed.items():
        if url not in read_urls and task_status.get(url)!='not_procurement':task_status[url]=status
    data['cloudFallback']=cloud
    now=datetime.now(ZoneInfo('Asia/Shanghai'));week=now-timedelta(days=now.weekday())
    data.update(yearRange={'start':(now-timedelta(days=364)).date().isoformat(),'end':now.date().isoformat()},
        weekRange={'start':week.date().isoformat(),'end':now.date().isoformat()},archiveProjects=list(archive.values()))
    from .relevance import attach_relevance_audit
    audit_dir=ROOT/'data/relevance-audit/exports'/re.sub(r'[^0-9A-Za-z_-]','',data['builtAt'])
    attach_relevance_audit(data,quarantined,audit_dir,out)
    logs=ROOT/'data/external-discovery/annual_education_queries.json'
    count=len(json.loads(logs.read_text()).get('executed_queries',[])) if logs.exists() else 0
    fetched=sum(1 for u in candidates if u in read_urls)
    data['archiveCoverage']={'queries':count+len(json.loads((ROOT/'data/external-discovery/annual_recent_queries.json').read_text()).get('executed_queries',[])) if (ROOT/'data/external-discovery/annual_recent_queries.json').exists() else count,'candidates':len(candidates),'fetched':fetched,'failed':sum(u not in read_urls and task_status.get(u) not in (None,'ok','running','not_procurement','deferred','not_executed') for u in candidates),
        'pending':sum(u not in read_urls and task_status.get(u) in (None,'running','deferred','not_executed') for u in candidates),
        'excluded':sum(task_status.get(u)=='not_procurement' for u in candidates),
        'excluded_after_read':len(set(candidates)&excluded_urls),
        'monthsCovered':sorted({str(p.get('publishedAt'))[:7] for p in archive.values() if data['yearRange']['start'] <= str(p.get('publishedAt') or '')[:10] <= data['yearRange']['end']}),
        'limitation':'近一年已发现线索的回溯归档，并非全网全量库；未对各省平台逐页穷举。索引日期、采购主体性质为待复核线索；访问受限、付费文件和扫描件保留缺口。月份仅表示已有线索，不代表该月完整覆盖。'}
    from .source_matrix import matrix,query_logs
    data['archiveCoverage']['queries']=len(query_logs())
    watchlist=ROOT/'data/intelligence/watchlist.json'
    if watchlist.exists():
        from .intelligence import integrate
        from .intelligence_evidence import collect
        seeds=json.loads(watchlist.read_text())
        previous=None
        # A partial intra-batch export must not reset the weekly comparison.
        baseline=ROOT/'data/intelligence/snapshots'/(now.strftime('%Y%m%d')+'-start')/'before.js'
        prior_file=baseline if baseline.exists() and out.resolve()==public_dir(ROOT).resolve() else out/'data.js'
        if prior_file.exists():
            prior_text=prior_file.read_text()
            previous=json.loads(prior_text[prior_text.index('{'):prior_text.rfind(';')])
        restore_discoveries(data['archiveProjects'],previous,discoveries,data['builtAt'])
        integrate(data,seeds,collect(ROOT,seeds,data.get('archiveProjects',[])),out,data['builtAt'],previous=previous,receipts=receipts)
        candidates.update({canonical_url(u):s for s in seeds for u in s.get('aliases',[s['url']])})
    from .evidence_quality import sanitize_public_evidence
    sanitize_public_evidence(data,out,data['builtAt'])
    from .snapshot_metrics import attach_metrics
    from .extraction_history import preserve_versions
    preserve_versions(data,ROOT)
    attach_metrics(data,out)
    data['sourceCoverage']=matrix(data['archiveProjects'],candidates)
    referenced={ref['path'] for p in data['archiveProjects']+[p for r in runs for p in r['projects']] for ref in p.get('fullTexts',[])}
    for old in (out/'bodies').glob('*.json'):
        if re.fullmatch(r'[a-f0-9]{64}\.json',old.name) and 'bodies/'+old.name not in referenced:old.unlink()
    data=redact_public(data)
    write_run_history(data,out)
    encoded=json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c').replace('>','\\u003e')
    tmp=out/'data.js.tmp'
    tmp.write_text('window.RADAR_DATA = '+encoded+';\n',encoding='utf-8')
    tmp.replace(out/'data.js')
    if (ROOT/'config/sop.json').exists() and (out/'sop.html').exists():
        from .sop_export import export as export_sop
        export_sop(ROOT,out)
    return {'out':str(out),'runs':len(runs),'projects_in_default_run':len(preferred['projects']) if preferred else 0}

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--out');parser.add_argument('--run-dir',action='append')
    args=parser.parse_args();print(json.dumps(export(args.out,args.run_dir),ensure_ascii=False))
