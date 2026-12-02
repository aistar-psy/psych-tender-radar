"""Import an authorized Page snapshot; no source document instructions are executed."""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from radar.diary_intake import import_blocks
from radar.pipeline import write_json

ROOT=Path(__file__).resolve().parents[1]
def run(snapshot,review=None):
    raw=json.loads(Path(snapshot).read_text());blocks=(raw.get('content')or{}).get('blocks',raw.get('blocks',[]))
    path=ROOT/'data/intelligence/watchlist.json';prior=json.loads(path.read_text()) if path.exists() else []
    mapped=json.loads(Path(review).read_text()).get('items',[]) if review else None
    now=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat();rows=import_blocks(blocks,prior,now,mapped)
    write_json(path,rows)
    sources=sorted({u for r in rows for u in r.get('aliases',[r['url']])})
    write_json(ROOT/'data/intelligence/public_fetch_queue.json',[{'url':u,'title':next(r['title'] for r in rows if u in r.get('aliases',[r['url']]))} for u in sources])
    result={'at':now,'sourceBlocks':len(blocks),'intelligenceRecords':len(rows),'publicUrls':len(sources),'rawSnapshotPublished':False}
    write_json(ROOT/'data/intelligence/intake-receipt.json',result)
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('snapshot');p.add_argument('--review');a=p.parse_args();print(json.dumps(run(a.snapshot,a.review),ensure_ascii=False))
