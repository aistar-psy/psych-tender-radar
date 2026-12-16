"""Review reposts locally, optionally run a bounded set of public searches.

Never writes the diary or marks a search hit as a confirmed source.
"""
import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from radar.origin_lookup import build, schedule
from radar.origin_search import execute
from radar.origin_routes import due, link_rounds, rotation, run_channels, run_index, retrieve_targets

HERE = ROOT / 'data/origin-lookup'
TZ = ZoneInfo('Asia/Shanghai')


def load(path, empty=None):
    if empty is not None and not path.is_file():
        return empty
    return json.loads(path.read_text(encoding='utf-8'))


def save(path, data):
    tmp = path.with_suffix('.new')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    tmp.chmod(0o600)
    tmp.replace(path)


def validated_cards(folder):
    receipt = load(folder/'browser-receipt.json')
    cards = load(folder/'classified.json')
    start, end = (datetime.fromisoformat(receipt[k].replace('Z','+00:00')) for k in ('startedAt','finishedAt'))
    ts = datetime.fromisoformat(cards['checkedAt'].replace('Z','+00:00'))
    if (not receipt.get('complete') or not start <= ts <= end
        or ts.astimezone(TZ).strftime('%Y%m%d') != folder.name
        or not cards['records'] or len(cards['records']) != receipt['cards']
        or any('summary' not in row or 'status' not in row for row in cards['records'])):
        raise ValueError('Incomplete/stale snapshot, run sync_diary.py first')
    return cards


def run(live=False, max_queries=12):
    now = datetime.now(TZ)
    folder = ROOT/'data/diary-intake'/now.strftime('%Y%m%d')
    cards = validated_cards(folder)
    cases = build(cards['records'], load(ROOT/'config/source_catalog.json'),
                  load(ROOT/'data/intelligence/evidence.json',[]),load(HERE/'confirmed.json',[]))
    batch = HERE / now.strftime('%Y%m%d-%H%M%S-%f')
    batch.mkdir(parents=True,mode=0o700)
    history = []
    for file in sorted(HERE.glob('20*/origin-search.jsonl')):
        for line in file.read_text().splitlines():
            if line.strip():
                history.append({'id':json.loads(line)['id']})
    queue=due(cases,now)
    plan = schedule(queue,history)
    external=[]
    for file in sorted(HERE.glob('*/external-search.jsonl')):
        for line in file.read_text().splitlines():
            if line.strip():external.append(json.loads(line))
    save(batch/'followup-cases.json',queue)
    public_plan=rotation(queue,external)
    save(batch/'external-plan.json',public_plan)
    save(batch/'related-rounds.json',link_rounds(cases))
    save(batch/'cases.json', cases)
    save(batch/'queries.json', plan)
    results = execute(plan,batch,max_queries) if live else []
    channels=run_channels(ROOT,batch) if live and queue else {}
    index=linked={'attempted':0}
    if live and queue:
        from radar.paths import public_dir
        sys.path.insert(0,str(public_dir(ROOT)))
        from fetch_public_notices import fetch_notice
        linked=retrieve_targets(batch,max_queries,fetch_notice)
        index=run_index(public_plan,batch,max_queries)
    summary = dict(publicIndex=index,linkedTargets=linked,dueCards=len(queue),channels=channels,batch=batch.name,snapshot=cards['checkedAt'],cards=len(cards['records']),
                   flagged=len(cases),matchedCache=sum(c['matchedCache'] for c in cases),
                   reviews=Counter((c['review'] or {}).get('status','pending') for c in cases),
                   planned=len(plan),attempted=len(results),casesAttempted=len({r['case'] for r in results}),
                   outcomes=Counter(r['status'] for r in results),candidateHits=sum(len(r['hits']) for r in results))
    save(batch/'summary.json',summary)
    print(json.dumps(summary,ensure_ascii=False))
    return batch


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--live',action='store_true',help='Search public platforms for names and identifiers')
    parser.add_argument('--max-queries',type=int,default=12)
    args=parser.parse_args()
    if not 1 <= args.max_queries <= 192:
        parser.error('max-queries must be 1..192')
    run(args.live,args.max_queries)
