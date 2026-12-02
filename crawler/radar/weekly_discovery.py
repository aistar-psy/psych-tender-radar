"""Incremental original recipes first; independent annual and cross-domain channels."""
import hashlib
from datetime import timedelta
from .search_recipes import build_recipe_plan, clauses, load_recipes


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
    regional=[];adjacent=[]
    regions=['北京','天津','河北','山西','内蒙古','辽宁','吉林','黑龙江','上海','江苏','浙江','安徽','福建','江西','山东','河南','湖北','湖南','广东','广西','海南','重庆','四川','贵州','云南','西藏','陕西','甘肃','青海','宁夏','新疆','兵团']
    original=next(q for q in weekly if q['recipe_id']=='A' and q['terms']==['心理健康']) if weekly else None
    for region in regions:
        if original:
            q={**original,'source_id':'region-index-'+region,'domain':None,'query':region+' "心理健康" after:'+start+' before:'+str((now+timedelta(days=1)).date()),'channel':'regional_original','native_pagination_complete':False,'counts_as_site_completion':False}
            q['id']=hashlib.sha256((q['query']+cfg['source_sha256']).encode()).hexdigest()[:24];regional.append(q)
        for term in ('驻校社工','学生谈心谈话','社会与情感能力'):
            query=region+' "'+term+'" after:'+start+' before:'+str((now+timedelta(days=1)).date())
            adjacent.append({'id':hashlib.sha256(query.encode()).hexdigest()[:24],'channel':'adjacent_discovery','source_id':'region-index-'+region,'region':region,'query':query,'start':start,'end':end,'status':'not_executed','counts_as_original':False,'postfilter_required':True})
    return {'weekly_original':weekly,'annual_delta':annual,'regional_original':regional,'adjacent':adjacent,
        'version':cfg['version'],'recipe_sha256':cfg['source_sha256'],'budgets':{'weekly_original':192,'regional_original':32,'adjacent':32,'annual_delta':96},
        'limitation':'各预算只代表本轮上限；每条原式、字段和站内分页仍独立验收，不以单分支完成替代整条原式'}


def weekly_schedule(plan,offset=0,core_offset=0):
    core=[q for q in plan if q.get('priority')=='weekly_core']
    if core:
        core_offset%=len(core);core=core[core_offset:]+core[:core_offset]
    tail=[q for q in plan if q.get('priority')!='weekly_core']
    if not tail:return core
    offset%=len(tail)
    return core+tail[offset:]+tail[:offset]
