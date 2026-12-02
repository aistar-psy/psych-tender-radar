"""Prepare separate incremental, regional, adjacent and annual execution queues."""
import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from radar.weekly_discovery import build_weekly_plan
from radar.source_scan import load_catalog
from radar.pipeline import write_json

if __name__=='__main__':
    root=Path(__file__).resolve().parents[1];now=datetime.now(ZoneInfo('Asia/Shanghai'))
    plan=build_weekly_plan(load_catalog(),now);folder=root/'data/weekly-plan'/now.strftime('%Y%m%d')/plan['recipe_sha256'][:12]
    for key in ('weekly_original','annual_delta','regional_original','adjacent'):write_json(folder/(key+'.json'),plan[key])
    result={k:v for k,v in plan.items() if not isinstance(v,list)}|{'planned':{k:len(v) for k,v in plan.items() if isinstance(v,list)},'executed':0}
    write_json(folder/'summary.json',result);print(json.dumps(result,ensure_ascii=False))
