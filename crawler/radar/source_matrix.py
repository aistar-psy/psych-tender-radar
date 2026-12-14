"""Separate registered scope, connection probes, indexed searches and actual reads."""
import json,re
from datetime import datetime
from zoneinfo import ZoneInfo
from .source_scan import load_catalog,in_scope
from .pipeline import PACKAGE_ROOT,load
from .search_audit import load_audits,audit_status
from .search_recipes import load_recipes,clauses

QUERY_UNVERIFIED={'executed','executed_index'}
QUERY_EMPTY={'empty','completed_empty_results'}
QUERY_SUCCEEDED=QUERY_UNVERIFIED|QUERY_EMPTY|{'ok','completed','completed_with_candidates','completed_no_relevant_candidates','completed_no_new_original_match','completed_listing_only','completed_no_new_procurement_candidates'}
QUERY_PENDING={'not_executed','not_configured','running','planned','queued'}
BEIJING=ZoneInfo('Asia/Shanghai')
BROWSER_STATUS={
 'browser_entry_failed':'connection_failed',
 'public_entry_rendered_only':'entry_only',
 'dynamic_shell_not_loaded':'render_failed',
 'public_entry_requires_further_auth_or_field_validation':'login_or_membership_prompt',
 'access_challenge':'challenge',
}

def receipt_date(row):
 stamp=row.get('executed_at') or row.get('checked_at') or row.get('date') or row.get('end')
 if not stamp:return None
 try:
  dt=datetime.fromisoformat(str(stamp).replace('Z','+00:00'))
  return (dt.astimezone(BEIJING) if dt.tzinfo else dt).date().isoformat()
 except ValueError:return None

def current_receipt(row,today,digest):
 # Production receipts must be attributable to this run and vocabulary. Never
 # infer an execution date from an undated historical file's modification time.
 if row.get('recipe_sha256',None if row.get('log') else digest)!=digest:return False
 if row.get('end') and row['end']!=today:return False
 day=receipt_date(row)
 return day==today if day else not row.get('log')

def query_region(row):
 region=row.get('region') or str(row.get('source_id','')).removeprefix('region-index-')
 return '新疆生产建设兵团' if region=='兵团' else region

def query_targets(query,domains):
 text=query.get('query','')
 operations=list(re.finditer(r'(?<![\w-])(-?)site:\s*(["\']?[^\s()"\']+["\']?)',text,re.I))
 if operations:
  # A domain metadata field must not turn an explicit -site exclusion into a hit.
  return any(not m.group(1) and in_scope('https://'+m.group(2).strip('"\''),domains) for m in operations)
 domain=query.get('domain')
 return bool(domain and in_scope('https://'+domain,domains))

def query_logs():
 rows=[]
 for f in (PACKAGE_ROOT/'data/external-discovery').glob('*_queries.json'):
  obj=load(f,{})
  if isinstance(obj,dict):rows.extend({**x,'log':f.name} for x in obj.get('executed_queries',[]))
 return rows

def public_issue(errors,probe):
 text=' '.join(str(x) for x in errors)
 if re.search(r'SSL|TLS|CERTIFICATE|certificate',text):return '本机安全连接未成功，已转入补读或重试队列'
 if re.search(r'timed? out|timeout|超时',text,re.I):return '网站连接或读取超时，待重试'
 if '404' in text:return '入口返回404，需核对最新地址'
 if re.search(r'403|401|429|blocked|challenge|captcha',text,re.I):return '网站拒绝访问或需要验证'+('（HTTP '+re.search(r'403|401|429',text).group(0)+'）' if re.search(r'403|401|429',text) else '')+'，公开内容待补'
 if 'redirect' in text:return '入口发生跳转，需核验新网址'
 if errors:return '本轮连接或检索未成功，已保留诊断记录'
 return '有限栏目读取，年度分页未完成' if probe.get('pages_fetched') else '尚无本地栏目读取证据'

def matrix(projects,candidates):
 native,checks,total_atoms=load_audits(PACKAGE_ROOT)
 catalog=load_catalog();probes={r['source_id']:r for r in load(PACKAGE_ROOT/'data/source-audit/scan_results.json',[])};logs=query_logs();rows=[]
 today=datetime.now(BEIJING).date().isoformat();digest=load_recipes()['source_sha256']
 current=[];history=[]
 for q in logs:
  if current_receipt(q,today,digest):current.append(q)
  elif q.get('status') in QUERY_SUCCEEDED:history.append(q)
 regions=set(load(PACKAGE_ROOT/'config/regions.json',[]))
 for s in catalog:
  dom=s['domains'];r=probes.get(s['id'],{})
  targeted=[q for q in current if q.get('source_id',s['id'])==s['id'] and query_targets(q,dom)]
  historical=sum(1 for q in history if q.get('source_id',s['id'])==s['id'] and query_targets(q,dom))
  qs=[q for q in targeted if q.get('status') in QUERY_SUCCEEDED]
  failed_qs=[q for q in targeted if q.get('status') not in QUERY_SUCCEEDED|QUERY_PENDING]
  hits={u for u in candidates if in_scope(u,dom)}
  docs={e['url'] for p in projects if p.get('sourceQuality')=='正文已取得' for e in p.get('events',[]) if in_scope(e.get('url',''),dom)}
  last_check=checks.get(s['id'],{})
  check=last_check.copy() if receipt_date(last_check)==today else {}
  if check.get('status') in BROWSER_STATUS:
   check['status']=BROWSER_STATUS[check['status']]
  audit=audit_status([q for q in native if q.get('source_id')==s['id']],check,total_atoms)
  index_state='站外索引返回空结果·站内未核实' if not failed_qs and all(q['status'] in QUERY_EMPTY for q in qs) else '站外检索已执行·结果待核'
  state='已取得部分正文' if docs else '已发现线索·正文待补' if hits else '站内已发现结果·待筛选入库' if audit['nativeResultUrls'] else index_state if qs else '定向检索失败·待重试' if failed_qs else '连接探测失败·待重试' if r and not r.get('pages_fetched') else '栏目读取部分失败·待重试' if r.get('status')=='partial_error' else '仅连接探测·待接检索' if r else '待接入'
  errors=[x.get('error') for x in r.get('records',[]) if x.get('error')]
  errors.extend(q.get('error') or '检索未确认成功：'+str(q.get('status','unknown')) for q in failed_qs)
  rows.append({'id':s['id'],'name':s['name'],'url':s.get('active_url') or s['url'],'registeredUrl':s['url'],'tier':s['tier'],'region':s['region'],
     'lastNativeCheckAt':last_check.get('checked_at'),
     'domains':dom,'probeStatus':r.get('status','unprobed'),'pages':r.get('pages_fetched',0),'indexQueries':len(qs),
     'queryAttempts':len(qs)+len(failed_qs),'failedQueries':len(failed_qs),'unexecutedQueries':sum(q.get('status') in QUERY_PENDING for q in targeted),
     'historicalIndexQueries':historical,'unverifiedIndexQueries':sum(q['status'] in QUERY_UNVERIFIED for q in qs),
     **audit,'indexRecipeAtoms':len({q.get('atom_id') for q in qs if q.get('atom_id') and q.get('recipe_sha256')==digest and q.get('counts_as_original',True) and q.get('channel') not in ('mother_bundle','mother_bundle_wide','adjacent_discovery','regional_original')}),'candidates':len(hits),'documents':len(docs),'coverageStatus':state,'issue':audit['diagnosis'] or check.get('limitation') or public_issue(errors,r),
     'provenance':s.get('provenance_url'),'checkedAt':r.get('checked_at'),'complete':False})
 return {'sources':rows,'searchRecipes':[{**r,'atoms':len(clauses(r['syntax']))} for r in load_recipes()['recipes']], 'recipeVersion':load_recipes()['version'],'summary':{'registered':len(rows),'domains':len({d for r in rows for d in r['domains']}),
   'probed':sum(r['probeStatus']!='unprobed' for r in rows),'accessible':sum(r['pages']>0 for r in rows),
   'queried':sum(r['indexQueries']>0 for r in rows),'withDocuments':sum(r['documents']>0 for r in rows),'complete':0,
   'nativeSources':sum(r['nativePages']>0 for r in rows),'nativePages':sum(r['nativePages'] for r in rows),'verifiedEmpty':sum(r['verifiedEmpty'] for r in rows),
   'failedQueries':sum(r['failedQueries'] for r in rows),
   'asOf':today,'historicalQueried':sum(r['historicalIndexQueries']>0 for r in rows),
   'unverifiedIndexQueries':sum(r['unverifiedIndexQueries'] for r in rows),
   'provinceQueries':len({query_region(q) for q in current if query_region(q) in regions and q.get('status') in QUERY_SUCCEEDED})},
   'limitation':f'定向检索与站外分支按 {today} 当日词库和检索回执统计，线索与正文为累计。站外检索只记录已执行的查询，结果、字段与站内分页须分别核实。地区查询不代表已检索该省每个网站。商业付费及非公开数据存在缺口。'}
