"""Incremental original recipes first; independent annual and cross-domain channels."""
import hashlib
import json
from datetime import timedelta
from itertools import zip_longest
from pathlib import Path
from .search_recipes import build_recipe_plan, load_recipes


def _migration(digest):
    path=Path(__file__).resolve().parents[1]/'config/vocabulary_migration.json'
    migration=json.loads(path.read_text()) if path.exists() else {}
    if migration.get('newSha256')!=digest or migration.get('annualComplete'):
        return set(),set()
    return set(migration.get('changedRecipes',[])),set(migration.get('addedTerms',[]))


def build_weekly_plan(sources,now):
    cfg=load_recipes();end=str(now.date());start=str((now-timedelta(days=14)).date())
    weekly=build_recipe_plan(sources,start,end)
    core=[q for q in weekly if q['recipe_id']=='A' and q['terms']==['心理健康']]
    service=[q for q in weekly if q['recipe_id']=='E' and q['terms']==['心理咨询服务']]
    priority_ids={q['id'] for q in core+service}
    remainder=[q for q in weekly if q['id'] not in priority_ids]
    for q in core:q['priority']='weekly_core'
    for q in service:q['priority']='weekly_service'
    for q in remainder:q['priority']='rotation'
    weekly=core+service+remainder
    annual=build_recipe_plan(sources,str((now-timedelta(days=364)).date()),end)
    changed,added=_migration(cfg['source_sha256'])
    for row in annual:
        if row['recipe_id'] in changed:
            row['priority']='annual_new' if added.intersection(row['terms']) else 'annual_changed'
        else:
            row['priority']='annual_baseline'
    annual.sort(key=lambda row: ('annual_new','annual_changed','annual_baseline').index(row['priority']))
    regional=[];adjacent=[]
    regions=['北京','天津','河北','山西','内蒙古','辽宁','吉林','黑龙江','上海','江苏','浙江','安徽','福建','江西','山东','河南','湖北','湖南','广东','广西','海南','重庆','四川','贵州','云南','西藏','陕西','甘肃','青海','宁夏','新疆','兵团']
    original=next(q for q in weekly if q['recipe_id']=='A' and q['terms']==['心理健康']) if weekly else None
    for region in regions:
        if original:
            q={**original,'source_id':'region-index-'+region,'region':region,'domain':None,'query':region+' "心理健康" after:'+start+' before:'+str((now+timedelta(days=1)).date()),'channel':'regional_original','native_pagination_complete':False,'counts_as_site_completion':False}
            q['id']=hashlib.sha256((q['query']+cfg['source_sha256']).encode()).hexdigest()[:24];regional.append(q)
        for term in ('驻校社工','学校社会工作服务','学校社会工作专业服务','学生谈心谈话','社会与情感能力'):
            query=region+' "'+term+'" after:'+start+' before:'+str((now+timedelta(days=1)).date())
            adjacent.append({'id':hashlib.sha256(query.encode()).hexdigest()[:24],'channel':'adjacent_discovery','source_id':'region-index-'+region,'region':region,'query':query,'start':start,'end':end,'status':'not_executed','counts_as_original':False,'postfilter_required':True})
    # With a 32-query budget all regions get one rotating, distinct topic.
    groups=[adjacent[i:i+5] for i in range(0,len(adjacent),5)]
    week=now.date().toordinal()//7
    adjacent=interleave([rotate(rows,week+i) for i,rows in enumerate(groups)])
    return {'weekly_original':weekly,'annual_delta':annual,'regional_original':regional,'adjacent':adjacent,
        'version':cfg['version'],'recipe_sha256':cfg['source_sha256'],'budgets':{'weekly_original':192,'regional_original':32,'adjacent':32,'annual_delta':96},
        'limitation':'各预算只代表本轮上限；每条原式、字段和站内分页仍独立验收，不以单分支完成替代整条原式'}


def rotate(rows,offset):
    if not rows:return []
    offset%=len(rows)
    return rows[offset:]+rows[:offset]


def interleave(groups):
    return [r for batch in zip_longest(*groups) for r in batch if r is not None]


def distribute_atoms(plan):
    """Visit every source before a second pass and stagger the first recipe."""
    sources={}
    for row in plan:
        sources.setdefault(row['source_id'],{}).setdefault(row['recipe_id'],[]).append(row)
    groups=[]
    for i,recipes in enumerate(sources.values()):
        # Cycling recipe letters alone repeats just the first atom on hundreds
        # of sites. Stagger depth as well, without splitting any AND clause.
        depth = i // len(recipes)
        rows=interleave([rotate(bucket, depth) for bucket in recipes.values()])
        groups.append(rotate(rows,i%len(recipes)))
    return interleave(groups)


def weekly_schedule(plan,offset=0,core_offset=0,service_offset=None):
    # A three-error circuit breaker must not leave the service and A–F lanes idle.
    if service_offset is None:service_offset=core_offset
    core=[q for q in plan if q.get('priority')=='weekly_core']
    service=[q for q in plan if q.get('priority')=='weekly_service']
    tail=distribute_atoms(q for q in plan if q.get('priority') not in ('weekly_core','weekly_service'))
    # Stagger the three starting sources so a short run visits different domains.
    stride=len(core)//3
    lanes=[rotate(core,core_offset),rotate(service,service_offset+stride),rotate(tail,offset+2*stride)]
    return interleave(rotate(lanes,core_offset+service_offset+offset))
