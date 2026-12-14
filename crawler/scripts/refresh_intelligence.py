"""Refresh the public intelligence layer without replaying all historical runs."""
import argparse
import json
import sys
import shutil
from datetime import datetime,timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from radar.intelligence import integrate
from radar.intelligence_evidence import collect
from radar.public_safety import redact_public
from radar.paths import public_dir

ROOT=Path(__file__).resolve().parents[1]
def run(base_snapshot=None):
    now=datetime.now(ZoneInfo('Asia/Shanghai'));out=public_dir(ROOT);file=out/'data.js'
    s=Path(base_snapshot).read_text() if base_snapshot else file.read_text();data=json.loads(s[s.index('{'):s.rfind(';')]);before=data['builtAt']
    folder=ROOT/'data/intelligence/snapshots'/now.strftime('%Y%m%dT%H%M%S');folder.mkdir(parents=True)
    shutil.copy2(file,folder/'before.js')
    seeds=json.loads((ROOT/'data/intelligence/watchlist.json').read_text());evidence=collect(ROOT,seeds,data.get('archiveProjects',[]))
    from radar.recovery import latest_receipts
    integrate(data,seeds,evidence,out,now.isoformat(),receipts=latest_receipts(ROOT))
    from radar.evidence_quality import sanitize_public_evidence
    sanitize_public_evidence(data,out,now.isoformat())
    data.update(builtAt=now.isoformat(),yearRange={'start':str((now-timedelta(days=364)).date()),'end':str(now.date())},weekRange={'start':str((now-timedelta(days=now.weekday())).date()),'end':str(now.date())})
    from radar.source_matrix import matrix
    candidates={}
    for f in (ROOT/'data/external-discovery').glob('*combined.json'):
        candidates.update({r['url']:r for r in json.loads(f.read_text()) if r.get('url')})
    from radar.snapshot_metrics import attach_metrics
    from radar.fetch import canonical_url
    from radar.extraction_history import preserve_versions
    preserve_versions(data,ROOT)
    attach_metrics(data,out)
    candidates.update({canonical_url(u):r for r in seeds for u in r.get('aliases',[r['url']])})
    data['sourceCoverage']=matrix(data['archiveProjects'],candidates)
    encoded=json.dumps(redact_public(data),ensure_ascii=False,separators=(',',':')).replace('<','\\u003c').replace('>','\\u003e')
    temp=file.with_suffix('.tmp');temp.write_text('window.RADAR_DATA = '+encoded+';\n');temp.replace(file)
    (ROOT/'data/intelligence/evidence.json').write_text(json.dumps(evidence,ensure_ascii=False,default=str))
    result={'beforeBuiltAt':before,'builtAt':data['builtAt'],'records':len(data['archiveProjects']),**data['intelligenceCoverage'],'validPublicEvidence':sum(r['validBody'] for r in evidence),'snapshot':str(folder/'before.js')}
    (ROOT/'data/intelligence/refresh-receipt.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    return result

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--base-snapshot');args=parser.parse_args()
    print(json.dumps(run(args.base_snapshot),ensure_ascii=False))
