"""Reject commercially masked excerpts even when site advertising is long."""
import hashlib,json,re
from pathlib import Path
from urllib.parse import urlsplit
from .fetch import canonical_url
from .candidate_urls import is_listing_url
from .relevance import VERSION, specialty_reason, SPECIALTY, DRILL_SAND, incidental_reason, INCIDENTAL_HINT, BIOFEEDBACK_NAME, ADJACENT_SCOPES

GENERIC_TITLE = re.compile(r'^(?:标题待核验|招投标|公开\s*-\s*.{2,50}|[一二三四五六七八九十]+\s*、其他补充事宜|.{1,50}采购信息网-二级单位结果公告|.{1,50}采购代理服务费支出预算编制标准)$')


def notice_heading(text):
 lines=[s.strip() for s in text.splitlines() if s.strip()]
 for i,line in enumerate(lines[:60]):
  if not 8<=len(line)<=120 or re.search('上一篇|下一篇|推荐|相关新闻|[|。]',line):
   continue
  if not re.search('心理|心育|家庭教育指导|精神卫生',line):continue
  if re.search('公告$|公示$',line):return line
  if i+1<len(lines) and re.fullmatch('成交结果公告|中标公告|中选公告|采购公告',lines[i+1]):
   return line+lines[i+1]
 found=re.search(r'(?m)^\s*(?:\d+[.、]\s*)?项目名称\s*[:：]\s*([^\n|。]{8,100})\s*$',text)
 return found[1].strip() if found else None


def repair_result_fields(row,out):
 """Re-read explicit result rows from older exports that captured column labels."""
 from .enrichment import awarded_suppliers,supplier_name
 winners=row.get('winners') or []
 bad={w.get('url') for w in winners if not supplier_name(w.get('name') or '')}
 if not bad:return False
 result=[w for w in winners if supplier_name(w.get('name') or '')]
 seen={(w['role'],w['name']) for w in result}
 buyers=set()
 for ref in row.get('fullTexts',[]):
  url=ref.get('url')
  if not url or url not in bad or ref.get('kind')!='公告正文' or row.get('sharedSource'):continue
  if not re.fullmatch(r'bodies/[a-f0-9]{64}\.json',ref.get('path','')):continue
  try:text=json.loads((out/ref['path']).read_text())['text']
  except (OSError,ValueError,KeyError):continue
  title=next((e['title'] for e in row.get('events',[]) if e.get('url')==url and e.get('title')),None)
  if not title:continue
  blocks=[];table=0;inside=False
  for n,line in enumerate(text.splitlines(),1):
   if '|' not in line:
    inside=False
    continue
   if not inside or '供应商名称' in line:
    table+=1
    inside=bool('供应商名称' in line and re.search(r'中标|成交',line) and '金额' in line)
   if inside:blocks.append(dict(text=line,locator=f'正文表{table}/row:{n}',kind='table_row'))
  values=awarded_suppliers(title,blocks,url)
  for w in values:
   key=w['role'],w['name']
   if key not in seen:result.append(w);seen.add(key)
  if values:buyers.update(result_buyers(text))
 if not row.get('buyer') and len(buyers)==1:
  row['buyer']=buyers.pop()
  if row['buyer'].endswith('教育局'):row['buyerType']='G/事业单位'
 row.update(winners=result,winnerStatus='正文提取，按原公告复核' if result else '未取得中标信息')
 return True


def result_buyers(text):
 return set(re.findall(r'采购人信息[：:\s]*(?:采购包\d+(?:、采购包\d+)*\s+)?单位名称[：:]\s*([^\n|：:]{3,70})\s*$',text,re.M))


def public_source_label(name,url):
 """A headline from the first discovery is not the name of a publisher."""
 if (name or '').endswith('（公开发布来源）') and (
     len(name)>29 or re.search('采购|公告|项目|征集|招标|需求|中标|询价',name)):
  return urlsplit(url or '').hostname or '公开来源'
 return name


def repair_identity(row,out):
 changed=False
 labels={}
 for ref in row.get('sourceLinks') or []:
  name=ref.get('name')
  clean=public_source_label(name,ref.get('url'))
  if clean!=name:
   labels[name]=clean
   ref['name']=clean
   changed=True
 if labels and row.get('sourceNames'):
  row['sourceNames']=list(dict.fromkeys(labels.get(n,n) for n in row['sourceNames']))
 number=row.get('number') or ''
 if isinstance(number,str) and number.endswith('项目名称'):
  # In linearized HTML, "2.项目名称" is the field following "1.项目编号".
  clean=re.sub(r'(?:2[.、．])?项目名称$', '',number).strip()
  row['number']=clean if clean and not re.search(r'【[Xx*]+】',clean) else None
  changed=True
 if row.get('buyer')=='中国科学院' and row.get('sourceQuality')=='正文已取得':
  institute=re.match(r'中国科学院[\u4e00-\u9fff]{2,18}?研究所',row.get('title') or '')
  if institute:
   for ref in row.get('fullTexts') or []:
    if ref.get('url')!=row.get('sourceUrl') or not re.fullmatch(r'bodies/[a-f0-9]{64}\.json',ref.get('path','')):continue
    try:body=json.loads((out/ref['path']).read_text())['text']
    except (KeyError,ValueError,OSError):continue
    if institute[0]+'现就' in re.sub(r'\s+','',body):
     row['buyer']=institute[0]
     changed=True
 return changed


def repair_notice(row,out):
 if row.get('sourceQuality')!='正文已取得' or row.get('sharedSource'):return False
 if not GENERIC_TITLE.fullmatch(row.get('title','')):return False
 for ref in row.get('fullTexts',[]):
  if ref.get('url')!=row.get('sourceUrl') or not re.fullmatch(r'bodies/[a-f0-9]{64}\.json',ref.get('path','')):continue
  try:text=json.loads((out/ref['path']).read_text())['text']
  except (OSError,ValueError,KeyError):continue
  title=notice_heading(text)
  if not title:continue
  if re.search('家庭教育指导',title) and not re.search('心理|心育',title):
   refs=[line for line in text.splitlines() if '心理' in line]
   if refs and all(re.search('专业背景|专业高级职称|医师执业资格|每提供|不计分',line) for line in refs):
    row.update(intelligenceType='相邻需求',amountEligible=False,
               scopeReason='心理相关字样仅见于人员资质或过往业绩要求，保留为相邻需求',
               amountScope='家庭教育服务未披露单独心理采购价格，不计入合计')
  row.update(title=title,titleEvidence='同一来源公告标题或项目名称字段')
  return True
 return False

AGGREGATORS=('bidcenter.com.cn','yfbzb.com','arrbid.com','lfzct.com','ixbang.com','yiliaozhaobiao.com','zhuangxiuzhaobiao.cn','xinxihuazhaobiao.com','yobest.cn','toubiaoke.cn','cgtb.cn','zhaobiaocn.com')


def restrict_reposts(row):
 """Keep the text and reported values, but require evidence of the correct stage."""
 from .origin_lookup import AGGREGATORS as OTHER_AGGREGATORS
 domains=AGGREGATORS+OTHER_AGGREGATORS+('zhaobiao.cn','bidradar.com.cn','bidizhaobiao.com')
 def repost(url):
  host=urlsplit(url or '').hostname or ''
  return any(host==d or host.endswith('.'+d) for d in domains)
 if row.get('sourceQuality')!='正文已取得':return False
 original_refs={x['url'] for x in row.get('fullTexts',[]) if x.get('url') and
                '公告' in (x.get('kind') or '') and not repost(x['url'])}
 if not repost(row.get('sourceUrl')) and not any(repost(a.get('url')) for a in row.get('amounts',[])):
  return False
 changed=False
 if not original_refs and repost(row.get('sourceUrl')) and row.get('intelligenceType') in (None,'心理采购'):
  row.update(intelligenceType='待核线索',scopeReason='已取得转载正文，原始发布平台和公告阶段待核。')
  changed=True
 if row.get('amountEligible') and (not original_refs or any(
     repost(a.get('url') or row.get('sourceUrl')) or
     (repost(row.get('sourceUrl')) and a.get('url') not in original_refs)
     for a in row.get('amounts',[]))):
  row.update(amountEligible=False,amountScope='转载披露金额尚缺同阶段原件佐证，暂不计入合计。')
  changed=True
 return changed

def marketing_page(text,url):
 host=urlsplit(url or '').hostname or ''
 if not (host=='bidcenter.com.cn' or host.endswith('.bidcenter.com.cn')):return False
 root=not urlsplit(url).path.strip('/')
 return ((host=='shuju.bidcenter.com.cn' and root) or
         ('大数据商城' in text and '申请API接口' in text and '招标数量与趋势' in text and
          not re.search(r'采购项目编号|项目名称\s*[:：]|采购标的\s*\|',text)))


def masked_summary(text,url):
 if marketing_page(text,url):return True
 host=urlsplit(url).hostname or ''
 if not any(host==h or host.endswith('.'+h) for h in AGGREGATORS):return False
 core=re.split(r'采购规模走势|潜在报名单位|潜在中标人|相关项目推荐|相关推荐',text,maxsplit=1)[0]
 member=bool(re.search(r'登录查看|点击查看|登录后|未点击登录|立即试用|会员|解锁',text))
 masked=bool(re.search(r'20\d[×＊*#]|×{2,}|(?:项目名称|采购单位|采购人|供应商)[^\n]{0,45}[×＊*#]{2,}|#\d*\s*(?:\||$)',core))
 return member and (masked or len(core.strip())<300)

def _daily(row):
 return row.get('intelligenceProvenance')=='curated_daily_public_links' or bool(row.get('diaryDates'))


def _unverified(row,reason,now,label='正文解析待补'):
 if not row.get('reportedAmounts'):row['reportedAmounts']=[{**a,'type':'转载披露（待核）'} for a in row.get('amounts',[])]
 signal=row.get('intelligenceType')
 if signal not in ('相邻需求','政策/应用观察'):signal='待核线索'
 row.update(sourceQuality=label,detailStatus=reason,scopeReason=reason,intelligenceType=signal,
            amountEligible=False,amounts=[],winners=[],products=[],parameters=[],qualityCorrectedAt=now,
            amountScope='转载披露待核，不计已核实心理采购金额',fullTexts=[],
            relevance={'status':'unconfirmed','version':VERSION,'reason':reason,'evidence':[]})
 row['acquisition']={**row.get('acquisition',{}),'code':'content_unavailable','label':label,'reason':reason}
 row['gaps']=[g for g in row.get('gaps',[]) if g.get('name') not in ('公告正文','公告正文/采购阶段','详细正文')]+[{'name':'详细正文','status':label,'reason':reason,'url':row.get('sourceUrl')}]


def _preserve_removed(out,records,now):
 """Keep original evidence outside the site before the exporter prunes orphaned files."""
 import shutil
 if not records:return
 root=out.parent if out.name=='publish' else out/'crawler'
 if not (root/'data').is_dir():return
 folder=root/'data/relevance-audit/specialty'/re.sub(r'[^0-9A-Za-z_-]','',str(now))
 (folder/'bodies').mkdir(parents=True,exist_ok=True)
 (folder/'records.json').write_text(json.dumps(records,ensure_ascii=False))
 for entry in records:
  for ref in entry['project'].get('fullTexts',[]):
   path=ref.get('path','')
   if not re.fullmatch(r'bodies/[0-9a-f]{64}\.json',path):continue
   if (out/path).is_file() and (out/path).resolve().parent==(out/'bodies').resolve() and not (folder/path).exists():shutil.copy2(out/path,folder/path)


def sanitize_public_evidence(data,out,now):
 out=Path(out);bad=set();marketing=set();suspect=set();saved=[];removed_rows=[]
 texts={};decisions={}
 for file in (out/'bodies').glob('*.json'):
  try:r=json.loads(file.read_text())
  except (OSError,ValueError):continue
  path='bodies/'+file.name
  text=r.get('text') or '';url=r.get('url') or ''
  if marketing_page(text,url):marketing.add(path)
  if masked_summary(text,url):bad.add(path);continue
  if ('反' in text and '馈' in text) or ('沙' in text and '盘' in text) or '心理' in text:
   compact=re.sub(r'\s+','',text)
   if SPECIALTY.search(compact) or BIOFEEDBACK_NAME.search(compact) or DRILL_SAND.search(compact) or INCIDENTAL_HINT.search(compact):
    suspect.add(path);texts[path]=text
 def inappropriate(row):
  if row.get('sourceQuality')!='正文已取得':return None
  paths=tuple(x.get('path','') for x in row.get('fullTexts',[]) if x.get('path') not in bad)
  title=row.get('title') or ''
  if not paths or not (suspect.intersection(paths) or SPECIALTY.search(title) or BIOFEEDBACK_NAME.search(title) or DRILL_SAND.search(title)):return None
  if '心理' in title and not re.search('不含|不包括|不包含|不采购',title):return None
  key=(title,paths)
  if key not in decisions:
   for path in paths:
    if path in texts:continue
    if not re.fullmatch(r'bodies/[0-9a-f]{64}\.json',path):return None
    try:texts[path]=json.loads((out/path).read_text())['text']
    except (OSError,ValueError,KeyError):return None
   blocks=[title]+[texts[path] for path in paths]
   decisions[key]=specialty_reason(blocks) or incidental_reason(title,blocks)
  return decisions[key]
 def clean(rows,scope='history'):
  demoted=0;changed=False
  keep=[]
  for p in rows:
   reason=inappropriate(p)
   if reason in ADJACENT_SCOPES:
    if p.get('intelligenceType') not in ('相邻需求','政策/应用观察') or p.get('amountEligible'):
     kind='政策/应用观察' if p.get('intelligenceType')=='政策/应用观察' else '相邻需求'
     p.update(intelligenceType=kind,amountEligible=False,scopeReason=reason,
              amountScope=ADJACENT_SCOPES[reason])
     changed=True
    reason=None
   if reason:
    saved.append({'scope':scope,'project':dict(p),'reason':reason})
    if _daily(p):
     demoted+=1;changed=True
     _unverified(p,reason+'，保留巡检线索待复核',now)
    else:
     if scope=='archive':removed_rows.append((p,reason))
     continue
   if is_listing_url(p.get('sourceUrl') or '') and not _daily(p):continue
   keep.append(p)
  if len(keep)!=len(rows):rows[:]=keep;changed=True
  for p in rows:
   if repair_identity(p,out):changed=True
   if repair_notice(p,out):changed=True
   if repair_result_fields(p,out):changed=True
   for field in ('buyer','number'):
    if re.search(r'点击查看|登录查看|^[×＊*#\s]+$',str(p.get(field) or '')):p[field]=None;changed=True
   refs=p.get('fullTexts',[]);removed=[r for r in refs if r.get('path') in bad]
   if not removed:continue
   if any(r['path'] in marketing for r in removed):
    saved.append({'scope':scope,'project':dict(p),'reason':'营销页面误作附件'})
    urls={r.get('url') for r in removed if r.get('url')}
    for field in ('sourceTrace','matchEvidence','parameters','products','sourceLinks'):
     if field in p:p[field]=[x for x in p[field] if x.get('url') not in urls]
   changed=True;p['fullTexts']=[r for r in refs if r.get('path') not in bad]
   if p['fullTexts']:continue
   demoted+=p.get('sourceQuality')=='正文已取得'
   if any(r['path'] in marketing for r in removed):
    _unverified(p,'仅有数据商城或推广页，未取得可核实的公告正文或采购附件',now)
   else:
    _unverified(p,'商业站页面含会员摘要或关键正文掩码，未作为详细正文；继续追查公开发布源',now,'摘要或掩码待核')
  for row in rows:
   if restrict_reposts(row):changed=True
  return demoted,changed
 archive_demoted,_=clean(data.get('archiveProjects',[]),'archive');history_demoted=0
 for run in data.get('runs',[]):
  if 'projects' in run:
   n,changed=clean(run['projects']);history_demoted+=n;run['projectCount']=len(run['projects'])
   if changed:
    from .market_metrics import market_metrics
    from .snapshot_metrics import education_metrics
    run.update(marketMetrics=market_metrics(run['projects']),educationMetrics=education_metrics(run['projects']))
   continue
  ref=run.get('projectsRef','')
  if not re.fullmatch(r'runs/[a-f0-9]{64}\.json',ref):continue
  try:rows=json.loads((out/ref).read_text())
  except (OSError,ValueError):continue
  n,changed=clean(rows);history_demoted+=n
  if changed:
   from .market_metrics import market_metrics
   from .snapshot_metrics import education_metrics
   run.update(projectCount=len(rows),marketMetrics=market_metrics(rows),educationMetrics=education_metrics(rows))
   encoded=json.dumps(rows,ensure_ascii=False,separators=(',',':'));name='runs/'+hashlib.sha256(encoded.encode()).hexdigest()+'.json';(out/name).write_text(encoded);run['projectsRef']=name
 _preserve_removed(out,saved,now)
 history=[x for x in saved if x['scope']=='history' and not _daily(x['project']) and x['reason']!='营销页面误作附件']
 history_removed=len(history)
 incidental_archive=sum(reason.startswith('仅命中') for _,reason in removed_rows)
 incidental_history=sum(entry['reason'].startswith('仅命中') for entry in history)
 if removed_rows and data.get('relevanceAudit'):
  from .intelligence import in_period
  audit=data['relevanceAudit'];period=data.get('yearRange',{})
  audit['ruleVersion']=VERSION
  audit['archiveRemoved']+=len(removed_rows);audit['archiveAfter']-=len(removed_rows)
  audit['historicalRowsRemoved']+=history_removed
  if period:audit['annualRemoved']+=sum(in_period(p,period['start'],period['end']) for p,_ in removed_rows)
  audit['reviewRows'].extend({'title':p['title'],'sourceUrl':p['sourceUrl'],'reason':reason} for p,reason in removed_rows)
  for name,count,incidental in [('archive',len(removed_rows),incidental_archive),('historicalRunRows',history_removed,incidental_history)]:
   reasons=audit.setdefault('reasons',{}).setdefault(name,{})
   if count>incidental:reasons['specialty_only']=reasons.get('specialty_only',0)+count-incidental
   if incidental:reasons['incidental_only']=reasons.get('incidental_only',0)+incidental
 receipt={'maskedPublicBodies':len(bad-marketing),'marketingPublicBodies':len(marketing),
          'specialtyArchiveRemoved':len(removed_rows)-incidental_archive,
          'specialtyHistoryRemoved':history_removed-incidental_history,
          'incidentalArchiveRemoved':incidental_archive,'incidentalHistoryRemoved':incidental_history,
          'archiveDemoted':archive_demoted,'historicalRowsDemoted':history_demoted,'correctedAt':now}
 data['bodyQualityAudit']=receipt
 from collections import Counter
 if data.get('intelligenceCoverage'):data['intelligenceCoverage']['types']=dict(Counter(p.get('intelligenceType','待核线索') for p in data.get('archiveProjects',[])))
 return receipt
