"""Public SOP/configuration metadata, kept separate from historical collection."""
import json,re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from .search_recipes import clauses
from .source_matrix import QUERY_PENDING, QUERY_SUCCEEDED, QUERY_UNVERIFIED, receipt_date
from .paths import public_dir

ROOT=Path(__file__).resolve().parents[1]
SUCCEEDED=QUERY_SUCCEEDED-QUERY_UNVERIFIED


def execution_report(reports,built_at):
    """A recovery-only result may have the same timestamp as the final report."""
    day=receipt_date({'date':built_at})
    if not day:return {}
    matching=[]
    for report in reports:
        execution=report.get('weeklyExecution')
        if report.get('builtAt')!=built_at or not execution:continue
        if execution.get('date',day)!=day or receipt_date(execution) not in (day,None):continue
        matching.append(report)
    return max(matching,key=lambda r:(bool(r['weeklyExecution'].get('vocabulary')),
                                     r['weeklyExecution'].get('executed_at') or ''),default={})


def query_summary(queries,digest,built_at):
    """Count dated attempts for the displayed snapshot, never native coverage."""
    day=receipt_date({'date':built_at})
    attempts=successes=unverified=history=regional=0
    for row in queries:
        if row.get('recipe_sha256')!=digest or row.get('recipe_id') not in tuple('ABCDEF') or not row.get('atom_id'):continue
        status=row.get('status')
        if not status or status in QUERY_PENDING or row.get('counts_as_original') is False:continue
        channel=row.get('channel')
        if channel in ('mother_bundle','mother_bundle_wide','adjacent_discovery'):continue
        date=receipt_date(row)
        if not day or not date or date>day:continue
        if date<day:
            if channel!='regional_original' and status in SUCCEEDED:history+=1
            continue
        if row.get('end') and row['end']!=day:continue
        if channel=='regional_original':
            regional+=1
            continue
        if row.get('counts_as_site_completion') is False:continue
        attempts+=1
        successes+=status in SUCCEEDED
        unverified+=status in QUERY_UNVERIFIED
    return {'asOf':day,'queriesAttempted':attempts,'queriesExecuted':successes,
            'unverifiedIndexQueries':unverified,'failedQueries':attempts-successes-unverified,
            'regionalAttempts':regional,'historicalQueriesExecuted':history,
            'status':'partial' if successes else 'attempted_unverified' if attempts else 'planned_not_executed',
            'annualComplete':False}

def build_payload(config,snapshot,sop,report,queries,migration):
    digest=config['source_sha256']
    rows=snapshot.get('archiveProjects',[]);period=snapshot.get('yearRange',{})
    if period.get('start') and period.get('end'):
        from .intelligence import in_period
        rows=[p for p in rows if in_period(p,period['start'],period['end'])]
    vocabulary=report.get('weeklyExecution',{}).get('vocabulary',{})
    return {'schemaVersion':1,'builtAt':datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
        'configuration':{'version':config['version'],'updated':config['updated'],'sourceSha256':digest,
            'terms':sum(len(f['terms']) for f in config['families']),'atoms':sum(len(clauses(r['syntax'])) for r in config['recipes']),
            'families':[{'id':f['id'],'name':f['name'],'terms':f['terms']} for f in config['families']],
            'recipes':[{k:r[k] for k in ('id','name','syntax','field')}|{'atoms':len(clauses(r['syntax']))} for r in config['recipes']]},
        'lastDataset':{'builtAt':snapshot.get('builtAt'),'yearRange':period,'weekRange':snapshot.get('weekRange',{}),
            'records':len(rows),'bodies':sum(p.get('sourceQuality')=='正文已取得' for p in rows),
            'extractionVersions':sorted({v for p in rows for v in p.get('extractionVersions') or [p.get('keywordVersion')] if v}),
            'executionVersion':vocabulary.get('version'),'executionSha256':vocabulary.get('source_sha256')},
        'migration':{'from':migration.get('from'),'to':config['version'],'addedTerms':migration.get('addedTerms',[]),
            'removedTerms':migration.get('removedTerms',[]),'changedRecipes':migration.get('changedRecipes',[]),
            **query_summary(queries,digest,snapshot.get('builtAt'))},
        'sop':sop}

def export(root=None,out=None):
    root=Path(root or ROOT);out=Path(out or public_dir(root));out.mkdir(parents=True,exist_ok=True)
    read=lambda p:json.loads(p.read_text())
    config=read(root/'config/search_recipes.json');sop=read(root/'config/sop.json');migration=read(root/'config/vocabulary_migration.json')
    text=(out/'data.js').read_text();snapshot=json.loads(text[text.index('{'):text.rfind(';')])
    reports=[read(f) for f in (root/'data/recovery').glob('*/result.json')]
    report=execution_report(reports,snapshot.get('builtAt'))
    queries=[]
    for f in (root/'data/external-discovery').glob('*_queries.json'):
        obj=read(f)
        if isinstance(obj,dict):queries.extend(obj.get('executed_queries',[]))
    payload=build_payload(config,snapshot,sop,report,queries,migration)
    encoded=json.dumps(payload,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c').replace('>','\\u003e')
    (out/'sop-data.js').write_text('window.RADAR_SOP = '+encoded+';\n')
    assets=('sop.html','sop.css','sop-data.js','sop-state.js','sop.js')
    if all((out/name).exists() for name in assets):
        page=(out/'sop.html').read_text()
        page=re.sub(r'<link rel="stylesheet" href="sop\.css(?:\?[^"]*)?">',
                    lambda _: '<style>'+(out/'sop.css').read_text()+'</style>',page)
        for name in ('sop-data.js','sop-state.js','sop.js'):
            page=re.sub(r'<script src="'+re.escape(name)+r'(?:\?[^"]*)?"></script>',
                        lambda _: '<script>'+(out/name).read_text()+'</script>',page)
        for name in ('index.html','recovery-report.html','annual-projects.html','sop.html','sop-offline.html'):
            page=page.replace('href="'+name,'href="https://aistar-psy.github.io/psych-tender-radar/'+name)
        (out/'sop-offline.html').write_text(page)
    lines=['# '+sop['title'],'',f"规范版本：{sop['version']}；当前词库：{config['version']}；更新：{config['updated']}。",'',
        'SOP是操作规范。浏览器中的人工复核不是机器执行回执；配置升级不表示历史数据已按新版回补。','',
        '## 范围与边界','']
    lines+=['- '+x['name']+'：'+x['range']+'。'+x['boundary'] for x in sop['scope']]
    for step in sop['steps']:
        lines+=['','## '+step['title'],'','输入：'+step['input'],'']+['- '+x for x in step['actions']]+['','产物：'+step['output'],'','完成条件：'+step['acceptance'],'','失败处理：'+step['failure']]
        if step['commands']:lines+=['','在项目根目录运行；“本轮独立批次”等占位值须替换。','', '```sh']+step['commands']+['```']
    lines+=['','## 项目字段','']+['- '+x for x in sop['fields']]
    (root/'docs/每周采集SOP.md').write_text('\n'.join(lines)+'\n')
    return payload

if __name__=='__main__':
    p=export();print(json.dumps({'version':p['configuration']['version'],'terms':p['configuration']['terms'],'atoms':p['configuration']['atoms'],'migration':p['migration']['status']},ensure_ascii=False))
