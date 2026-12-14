"""Resumable original-recipe index discovery, with explicit page/field gaps."""
import argparse,json,hashlib
from datetime import datetime
from zoneinfo import ZoneInfo
from .pipeline import PACKAGE_ROOT,write_json,load
from .source_scan import load_catalog,in_scope
from .weekly_discovery import build_weekly_plan, weekly_schedule, distribute_atoms, rotate
from .discovery import discover
from .fetch import Fetcher
from .search_recipes import match_recipes,load_recipes

def scheduled_plan(plan,offset=0):
 # build_weekly_plan orders the migration tiers. Keep whole, unmodified clauses.
 groups={}
 for task in plan:groups.setdefault(task.get('priority'),[]).append(task)
 return rotate([q for group in groups.values() for q in distribute_atoms(group)],offset)

def run(max_queries=60,source_ids=None,max_pages=3,phase='weekly'):
 now=datetime.now(ZoneInfo('Asia/Shanghai'));end=now.date().isoformat()
 sources=[s for s in load_catalog() if not source_ids or s['id'] in source_ids]
 if source_ids and not sources:raise ValueError('No registered source matches requested ids')
 bundle=build_weekly_plan(sources,now);plan=bundle['weekly_original' if phase=='weekly' else 'annual_delta'];start=plan[0]['start'] if plan else end
 prefix=end+'_'+phase
 root=PACKAGE_ROOT/'data/external-discovery';path=root/(prefix+'_recipe_queries.json');old=load(path,{'executed_queries':[]});logs={x['id']:x for x in old['executed_queries']};candidates={x['url']:x for x in load(root/(prefix+'_recipe_combined.json'),[])}
 cursor_file=PACKAGE_ROOT/'data/source-audit'/('keyword_cursor-'+phase+'-'+hashlib.sha256(json.dumps(sorted(source_ids or [])).encode()).hexdigest()[:8]+'.json')
 cursor=load(cursor_file,{})
 digest=load_recipes()['source_sha256']
 if cursor.get('recipe_sha256')!=digest:cursor={}
 # The old annual cursor addressed all A–F branches without migration tiers.
 # Never apply that position to the newly prioritised part of a different plan.
 if phase=='annual_delta' and cursor.get('schedule_version')!=2:cursor={}
 offset=cursor.get('next_index',0)
 fetch=Fetcher(timeout=10,retries=0,interval=1);failed=0;count=0
 core_offset=cursor.get('core_next_index',0)
 service_offset=cursor.get('service_next_index',0)
 schedule=weekly_schedule(plan,offset,core_offset,service_offset) if phase=='weekly' else scheduled_plan(plan,offset)
 for task in schedule:
  if task['id'] in logs:continue
  if count>=max_queries or failed>=3:break
  result=discover(task['query'],fetch,max_pages)
  row={**task,'phase':phase,'provider':result['provider'],'status':result['status'],'error':result.get('error'),'pagination':result.get('pagination',{}),'attempts':result.get('attempts',[]),'executed_at':datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()}
  logs[task['id']]=row;count+=1
  if phase=='weekly' and task.get('priority')=='weekly_core':core_offset+=1
  elif phase=='weekly' and task.get('priority')=='weekly_service':service_offset+=1
  else:offset+=1
  failed=failed+1 if result['status'] not in ('ok','empty') else 0
  for hit in result['links']:
   if not in_scope(hit['url'],[task['domain']]):continue
   title=hit.get('text','');snippet=hit.get('snippet','')
   if not all(t in title+' '+snippet for t in task['terms']):continue
   candidates.setdefault(hit['url'],{'url':hit['url'],'title':title,'provider':result['provider'],'query':task['query'],'source_id':task['source_id'],'recipe_ids':match_recipes(title,snippet),'published_at':None,'source_status':'search_only','discovered_at':now.isoformat()})
  write_json(root/(prefix+'_recipe_combined.json'),list(candidates.values()))
  write_json(path,{'executed_queries':list(logs.values())})
  write_json(cursor_file,{'next_index':offset,'core_next_index':core_offset,'service_next_index':service_offset,'schedule_version':2,'phase':phase,'recipe_sha256':digest,'updated_at':row['executed_at']})
 attempted=sum(q['id'] in logs for q in plan)
 progress={'phase':phase,'recipe_sha256':digest,'planned':len(plan),'attempted':attempted,'remaining':len(plan)-attempted,'window':{'start':start,'end':end},'complete':False}
 write_json(PACKAGE_ROOT/'data/source-audit'/('keyword_progress-'+phase+'.json'),progress)
 write_json(PACKAGE_ROOT/'data/source-audit/keyword_progress.json',progress)
 return {'attempted_this_run':count,'attempted':attempted,'planned':len(plan),'candidates':len(candidates)}
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--max-queries',type=int,default=60);p.add_argument('--source',action='append');p.add_argument('--max-pages',type=int,default=3);p.add_argument('--phase',choices=('weekly','annual_delta'),default='weekly');a=p.parse_args();print(json.dumps(run(a.max_queries,a.source,a.max_pages,a.phase),ensure_ascii=False))
