"""Stable intelligence inclusion, independently verified evidence and time scopes."""
import hashlib
import json
import re
from urllib.parse import urlsplit
from .fetch import canonical_url
from .public_safety import redact_public
from .search_recipes import load_recipes, match_recipes

LABELS=('心理采购','待核线索','相邻需求','政策/应用观察')


def signal_type(project):
    return project.get('intelligenceType') or ('心理采购' if project.get('sourceQuality')=='正文已取得' else '待核线索')


def in_period(project,start,end):
    dates=[project.get('publishedAt'),project.get('published_at'),project.get('firstDiscoveredAt'),project.get('importantUpdatedAt')]
    dates += [r.get('publishedAt') for r in project.get('events',[])]
    return any(start<=str(d)[:10]<=end for d in dates if d)


def header_publication_date(doc):
    """Only a standalone timestamp immediately after the exact notice heading."""
    title=re.sub(r'\s+','',doc.get('title',''))
    blocks=doc.get('blocks',[])
    for i,b in enumerate(blocks[:6]):
        value=b.get('text','').strip()
        m=re.fullmatch(r'(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?',value)
        if not m or i==0 or not title:continue
        previous=re.sub(r'\s+','',blocks[i-1].get('text',''))
        if previous!=title:continue
        try:
            from datetime import date
            return date(*map(int,m.groups())).isoformat()
        except ValueError:continue
    return None


def _public_body(row,out):
    value=redact_public({'title':row['analysis'].get('title'),'url':row['url'],'readAt':row.get('read_at'),
        'sha256':row.get('sha256'),'kind':'公开公告正文','text':row.get('text',''),
        'contentType':'text/plain','provider':row.get('provider','independent_public_read')})
    encoded=json.dumps(value,ensure_ascii=False,separators=(',',':')).encode()
    path='bodies/'+hashlib.sha256(encoded).hexdigest()+'.json';target=out/path
    target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(encoded)
    return {'path':path,'url':row['url'],'title':value['title'],'readAt':value['readAt'],
        'sha256':value['sha256'],'kind':value['kind'],'characters':len(value['text'])}


def material_facts(row):
    """Ignore page layout and fetch metadata when determining important changes."""
    def items(key, fields):
        return frozenset(tuple(re.sub(r'\s+', '', str(item.get(k) or '')) for k in fields)
                         for item in row.get(key) or [])
    return (row.get('publishedAt'), row.get('deadline'), row.get('openingAt'),
            items('amounts', ('type','value','currency')), items('winners', ('name','role')),
            items('products', ('name','text')), items('parameters', ('text',)),
            items('events', ('type','publishedAt','deadline')))


def integrate(data,seeds,evidence,out,now,previous=None,receipts=None):
    """Attach curated discoveries without ever promoting diary text to a notice body."""
    from .diary_intake import ADJACENT, identity_url
    cfg=load_recipes();projects=data.setdefault('archiveProjects',[])
    by_id={p['id']:p for p in projects};by_url={canonical_url(u):p for p in projects for u in [p.get('sourceUrl')]+[e.get('url') for e in p.get('events',[])] if u and identity_url(u)}
    fetched={canonical_url(r['url']):r for r in evidence}
    rejected={canonical_url(r['url']) for r in evidence if r.get('rejectedReason')=='listing_or_portal'}
    from .store import placeholder_identity
    prior_id={p['id']:p for p in (previous or {}).get('archiveProjects',[]) if not placeholder_identity(p)}
    prior_url={canonical_url(u):p for p in prior_id.values() for u in [p.get('sourceUrl')]+[e.get('url') for e in p.get('events',[])] if u and identity_url(u)}
    added=0;linked=0
    for seed in seeds:
        aliases=list(dict.fromkeys([seed['url']]+seed.get('aliases',[])))
        shared=bool(seed.get('sharedSource'))
        existing=by_id.get(seed['id']) or next((by_id[i] for i in seed.get('existingIds',[]) if i in by_id),None)
        old=prior_id.get(seed['id']) or next((prior_id[i] for i in seed.get('existingIds',[]) if i in prior_id),None)
        if not shared:
            existing=existing or next((by_url[canonical_url(u)] for u in aliases if identity_url(u) and canonical_url(u) in by_url),None)
            old=old or next((prior_url[canonical_url(u)] for u in aliases if identity_url(u) and canonical_url(u) in prior_url),None)
        if old and existing is None:
            import copy
            existing=copy.deepcopy(old);projects.append(existing);by_id[existing['id']]=existing
        elif old and existing:
            for key in ('firstDiscoveredAt','importantUpdatedAt','evidenceVersion'):
                if old.get(key):existing[key]=old[key]
        if existing and existing.get('sourceUrl') not in aliases:aliases.append(existing['sourceUrl'])
        allow_readable=seed.get('intelligenceType') in ('相邻需求','政策/应用观察')
        reads=list({r['url']:r for u in aliases if (r:=fetched.get(canonical_url(u))) and (r.get('validBody') or allow_readable and r.get('readableBody'))}.values())
        from .origin_proof import review_source,apply_review
        primary_doc=review_source(seed,fetched) if not shared else None
        if primary_doc and primary_doc not in reads:reads.append(primary_doc)
        # A multi-notice project page must not mix intent, tender and result fields.
        numbers={re.sub(r'[^a-z0-9]','',r.get('analysis',{}).get('project_number')or'',flags=re.I).lower() for r in reads}
        numbers={n for n in numbers if len(n)>=10}
        portal=any('czju.suzhou.gov.cn/zfcg/html/project/' in r['url'] for r in reads)
        # A city timeline may contain several stages. It cannot replace a
        # separately saved result on the provincial exchange for the same ID.
        primary=(existing or {}).get('sourceUrl') or ''
        public_number=re.sub(r'[^a-z0-9]','',(existing or {}).get('number') or '',flags=re.I).lower()
        keep_result=(portal and not shared and public_number and numbers=={public_number}
            and primary.startswith('https://jsggzy.jszwfw.gov.cn/jyxx/003004/003004006/')
            and existing.get('sourceQuality')=='正文已取得'
            and any(ref.get('kind')=='公告正文' and ref.get('url')==primary for ref in existing.get('fullTexts',[]))
            and any(e.get('url')==primary and e.get('type') in ('中标公告','成交公告') for e in existing.get('events',[])))
        if keep_result:
            reads=[r for r in reads if r['url']==primary]
            portal=False
        multi=shared or portal or len(numbers)>1
        best=max(reads,key=lambda r:(r.get('analysis',{}).get('published_at')or'',r.get('text_chars',len(r.get('text','')))),default=None)
        if primary_doc and not keep_result:
            best=primary_doc
        elif keep_result:primary_doc=None
        a=best.get('analysis',{}) if best else {}
        version=hashlib.sha256(json.dumps(sorted((r['url'],r.get('sha256')) for r in reads)).encode()).hexdigest() if reads else None
        observation=seed.get('intelligenceType','待核线索')
        if keep_result and observation=='待核线索':observation='心理采购'
        if best and observation not in ('相邻需求','政策/应用观察') and not multi:observation='心理采购'
        if ADJACENT.search(seed['title']) and not any(re.search(r'心理|心育',r.get('text','')) for r in reads):observation='相邻需求'
        if existing:
            p=existing;linked+=1
            if not identity_url(p.get('sourceUrl') or '') and identity_url(seed['url']) and not p.get('fullTexts'):
                p['sourceUrl']=seed['url']
            if any(canonical_url(f.get('url','')) in rejected for f in p.get('fullTexts',[])):
                p['fullTexts']=[f for f in p.get('fullTexts',[]) if canonical_url(f.get('url','')) not in rejected]
                p['events']=[e for e in p.get('events',[]) if canonical_url(e.get('url','')) not in rejected]
                if not p['fullTexts']:
                    p.update(sourceQuality='搜索线索待核验',amountEligible=False,amounts=[],winners=[],products=[],parameters=[],publishedAt=None,deadline=None,openingAt=None)
                    p['detailStatus']='原保存页面为目录或门户，已撤销正文标记；线索继续追查原公告'
                    p['acquisition']={'code':'content_unavailable','label':'正文解析待补','reason':p['detailStatus'],'attemptedAt':now}
                    if not reads:observation=seed.get('intelligenceType','待核线索')
            if p.get('sourceQuality')=='正文已取得' and observation=='待核线索' and not multi:observation=signal_type(p)
        else:
            title=a.get('title') if best and not multi else seed['title']
            if not title or len(title)<8 or re.match(r'^一\s*[、.]|项目编号|公共资源交易中心$',title) or '政府采购信息公开平台' in title:title=seed['title']
            p={'id':seed['id'],'title':title,'sourceUrl':best['url'] if best else seed['url'],
                'category':a.get('category')or'待核验','buyer':a.get('buyer'),'number':a.get('project_number'),
                'province':a.get('province'),'buyerType':a.get('buyer_type'),'publishedAt':None,'events':[],
                'sourceQuality':'搜索线索待核验','detailStatus':'公开线索已纳入，正文和采购属性继续核验',
                'status':'待核验','products':[],'parameters':[],'amounts':[],'fullTexts':[],'winners':[],
                'gaps':[{'name':'公告正文/采购阶段','status':'待核验','reason':'纳入情报不等于原文与字段已经核实','url':seed['url']}],
                'keywordVersion':cfg['version'],'relevance':a.get('relevance')or{'status':'unconfirmed','reason':'交叉巡检线索，心理用途与采购属性继续核验'},'amountEligible':bool(best and not multi and a.get('is_procurement') and a.get('notice_type')!='采购意向')}
            projects.append(p);by_id[p['id']]=p;added+=1
        before=material_facts(old or p)
        prior_version=(old or p).get('evidenceVersion')
        old_date=(old or p).get('publishedAt')
        if p.get('id')==seed['id'] and ('政府采购信息公开平台' in p['title'] or re.match(r'^一\s*[、.]|项目编号',p['title'])):p['title']=seed['title']
        first=p.get('firstDiscoveredAt') or min(filter(None, [seed['firstDiscoveredAt'],
            ((old or p).get('acquisition')or{}).get('attemptedAt') if existing else None]))
        update=p.get('importantUpdatedAt') or (first if existing else seed.get('importantUpdatedAt'))
        p.update(intelligenceType=observation,scopeReason=seed.get('scopeReason'),
                 firstDiscoveredAt=first,
                 importantUpdatedAt=update,
                 lastObservedAt=seed.get('lastObservedAt'),diaryDates=seed.get('diaryDates',[]),
                 discoveryChannel='每日巡检交叉发现',intelligenceProvenance='curated_daily_public_links')
        p['reportedAmounts']=seed.get('reportedAmounts',[])
        p['reportedAmountNote']=seed.get('reportedAmountNote')
        p['reportedTimingNotes']=seed.get('reportedTimingNotes',[])
        p['sourceLinks']=list({r['url']:r for r in p.get('sourceLinks',[])+[{'name':urlsplit(u).hostname,'url':u} for u in aliases]}.values())
        p['sourceNames']=list(dict.fromkeys(r.get('name')or urlsplit(r['url']).hostname for r in p['sourceLinks']))
        if reads:
            p['fullTexts']=list({r['path']:r for r in p.get('fullTexts',[])+[_public_body(r,out) for r in reads]}.values())
            if not multi:
                from .web_export import public_rows
                changed=p.get('evidenceVersion')!=version
                if changed:
                    p['deadline']=a.get('deadline');p['openingAt']=a.get('opening_at')
                    p['amounts']=a.get('amounts',[])
                    if a.get('published_at'):p['publishedAt']=a['published_at'];p['dateEvidence']='公开正文/元数据'
                p['evidenceVersion']=version
                if a.get('buyer') and (not p.get('buyer') or p.get('buyer') in ('直属学校','市属学校','中小学校','单校')):p['buyer']=a['buyer']
                read_urls={canonical_url(r['url']) for r in reads}
                for field,keys in (('products',('name','text','locator','url')),('parameters',('text','locator','url'))):
                    current=public_rows(a.get(field,[]),keys)
                    if changed:
                        retained=[r for r in p.get(field,[]) if canonical_url(r.get('url','')) not in read_urls]
                        p[field]=list({json.dumps(r,ensure_ascii=False,sort_keys=True):r for r in retained+current}.values())
                    else:p[field]=p.get(field) or current
                if not p.get('buyer'):
                    entity=re.search(r'(?:^|｜)([^｜]{2,50}?(?:大学|学院|医院|小学|中学|学校|教育局|委员会))',seed['title'])
                    if entity and entity[1] not in ('直属学校','市属学校','中小学校','单校') and entity[1] in best.get('text',''):p['buyer']=entity[1]
                if not p.get('publishedAt'):
                    date=a.get('published_at')or header_publication_date({'title':a.get('title'),'blocks':best.get('blocks',[])})
                    p['publishedAt']=date;p['dateEvidence']='公开正文/元数据' if date else '发布日期待核验；发现日期单列'
                p['sourceQuality']='正文已取得'
                if best.get('validBody'):
                    p['amountEligible']=bool(a.get('is_procurement') and a.get('notice_type')!='采购意向')
                if p.get('category') in (None,'待核验'):p['category']=a.get('category')or'待核验'
                p['amounts']=p.get('amounts')or a.get('amounts',[])
                p['deadline']=p.get('deadline')or a.get('deadline');p['openingAt']=p.get('openingAt')or a.get('opening_at')
                from .report import opportunity_state
                p['status']=opportunity_state(a,now)
                from .enrichment import awarded_suppliers,purchase_time
                p['procurementTime']=purchase_time(best.get('blocks',[]),p.get('publishedAt'))
                for key,field in (('number','project_number'),('province','province'),('buyerType','buyer_type')):
                    if not p.get(key) and a.get(field):p[key]=a[field]
                winners=awarded_suppliers(a.get('title',''),best.get('blocks',[]),best['url'],notice_type=a.get('notice_type'))
                if changed and re.search(r'更正|废标|终止',a.get('title','')):p['winners']=[]
                if winners:p['winners']=winners
                for read in reads:
                    da=read.get('analysis',{})
                    event={'title':da.get('title'),'url':read['url'],'publishedAt':da.get('published_at'),'deadline':da.get('deadline'),'type':da.get('notice_type'),'contentSha256':read.get('sha256')}
                    if event not in p['events']:p['events'].append(event)
                p['gaps']=[g for g in p.get('gaps',[]) if g['name'] not in ('公告正文/采购阶段','公告正文')]
                p['detailStatus']='公告正文已保存；公开附件及字段生效关系继续核验'
                p['acquisition']={'code':'body_obtained','label':'正文已取得','reason':'独立公开页面读取；非日报摘要','attemptedAt':best.get('read_at'),'method':best.get('provider'),'httpStatus':best.get('status_code',200)}
            else:
                p.update(title=seed['title'],number=None,sourceQuality='汇聚页已取得，公告阶段待核',detailStatus='同页或所列来源存在多个采购事项/公告阶段，未拆分前不混用日期、金额和供应商',amounts=[],winners=[],products=[],parameters=[],publishedAt=None,deadline=None,openingAt=None,status='公告阶段待核',procurementTime={'value':None,'label':'公告阶段待核'})
                p['acquisition']={'code':'content_unavailable','label':'汇聚页阶段待核','reason':p['detailStatus'],'attemptedAt':best.get('read_at'),'method':best.get('provider'),'httpStatus':best.get('status_code',200)}
        if primary_doc:
            apply_review(p,seed,primary_doc)
            p['acquisition']={'code':'body_obtained','label':'正文已取得','reason':'核实原件及公告阶段','attemptedAt':primary_doc.get('read_at')}
        if existing and not multi and reads and (old_date!=p.get('publishedAt') or
                (prior_version and prior_version!=version and before!=material_facts(p))):
            p['importantUpdatedAt']=now
        elif not existing or seed.get('importantUpdatedAt')!=seed.get('firstDiscoveredAt'):
            p['importantUpdatedAt']=max(p.get('importantUpdatedAt')or'',seed.get('importantUpdatedAt')or'')
        if not p.get('acquisition') or (not reads and receipts and p.get('sourceQuality')=='搜索线索待核验'):
            from .recovery import acquisition_state
            attempts=[receipts[canonical_url(u)] for u in aliases if receipts and canonical_url(u) in receipts]
            receipt=max(attempts,key=lambda r:r.get('read_at') or '',default={})
            if attempts or not p.get('acquisition'):
                p['acquisition']=acquisition_state(receipt,{},p.get('sourceQuality')=='正文已取得')
        mixed=bool(re.search(r'及其他|汽车教学|物业|照料|通识教育实验室|实验室设备及心理|理化生实验室|混合货物包|多校功能室',p['title']))
        unresolved=any(re.search(r'更正|废标|终止',e.get('title')or'') for e in p.get('events',[]))
        p['amountEligible']=bool(observation=='心理采购' and p.get('sourceQuality')=='正文已取得' and not multi and not mixed and not unresolved and p.get('amountEligible',False))
        if not p['amountEligible']:p['amountScope']='情报保留披露信息；待核、相邻、批次总包及阶段未核金额不计已核实心理金额'
        elif re.search(r'情报保留披露信息|搜索索引金额待复核|金额口径待核验',p.get('amountScope') or ''):
            p['amountScope']='公开正文已披露金额；预算、限价、成交和合同分别统计，同类多值不合计'
        if seed.get('supersedingNotice') in aliases and not shared:
            # The current notice overrides previously cached award fields.
            p.update(amountEligible=False, amounts=[], winners=[], reportedAmounts=[],
                     sourceUrl=seed['supersedingNotice'], title=seed['title'],
                     status='终止或废标',amountScope='原结果已失效，不计入成交统计')
        # A linked old award, aggregate lot or supplier quotation is not a
        # verified price for the current notice. Reviews can only restrict use.
        review=seed.get('originReview') or {}
        if (review.get('source') in aliases and review.get('materialHash')
                and review['materialHash']==seed.get('materialHash')):
            if review.get('hold'):
                p.update(amountEligible=False,amountScope=review['hold'],reportedAmounts=[],amounts=[])
            if review.get('withdrawn') or review.get('referenceOnly'):
                p.update(winners=[],amountEligible=False,amounts=[],reportedAmounts=[])
            if review.get('withdrawn'):
                p.update(status='终止或废标',deadline=None,openingAt=None,title=seed['title'],
                         sourceUrl=review['source'])
            elif review.get('referenceOnly') and not primary_doc:
                p.update(status='公告阶段待核',title=seed['title'],sourceUrl=seed['url'],
                         deadline=None,openingAt=None,publishedAt=None,
                         procurementTime={'value':None,'label':'当前阶段日期待核'})
                if review.get('status')=='partial':
                    p.update(sourceQuality='原始公告待核',detailStatus='目前只有转载或原件入口，待核原件和采购阶段',
                             acquisition={'code':'content_unavailable','label':'原始公告待核','reason':'已发现入口，原文未读取'})
        if not p.get('matchedTerms'):
            terms=[t for f in cfg['families'] for t in f['terms'] if t.casefold() in (p['title']+' '+(best.get('text','') if best else '')).casefold()]
            p['matchedTerms']=list(dict.fromkeys(terms));p['matchPoints']=[f.get('name',f.get('id','词族')) for f in cfg['families'] if any(t in terms for t in f['terms'])]
            p['recipeIds']=match_recipes(p['title'],best.get('text','') if best else '')
        if shared:
            p.update(sharedSource=True, title=seed['title'],sourceUrl=seed['url'],amountEligible=False,amounts=[],winners=[],products=[],parameters=[],number=None,buyer=None,deadline=None,openingAt=None,publishedAt=None,events=[],procurementTime={'value':None,'label':'同页分项待核'})
            p['amountScope']='同一来源涉及多个事项，未单独核实的金额不计入合计'
            p['reportedAmounts']=[]
            p['reportedTimingNotes']=[]
            p['detailStatus']='同页分项保留独立线索，采购单位、日期及分项金额仍需单独核实'
            continue
        for u in aliases:
            if identity_url(u):by_url[canonical_url(u)]=p
    for p in projects:p.setdefault('intelligenceType',signal_type(p))
    from collections import Counter
    data['intelligencePolicy']={'version':'2026-12-02','includeUnverified':True,'includeAdjacent':True,'includeExpired':True,
        'timeBasis':'公告事件日期或本雷达首次发现/重要更新；未知发布日期不猜测','amountBasis':'情报纳入与已核实心理金额分开'}
    data['intelligenceCoverage']={'intakeRecords':len(seeds),'added':added,'linkedExisting':linked,
        'types':dict(Counter(signal_type(p) for p in projects)),'limitation':'日报与公开链接作为交叉发现通道；不是全国全量，也不是独立市场项目计数'}
    return data
