"""Create a date-bound public read queue from directly verified Jiangsu list entries."""
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from radar.search_recipes import load_recipes
from radar.pipeline import write_json


def queue(logs, today, sha):
    rows={}
    start=str(today-timedelta(days=364))
    for q in logs:
        if (q.get('source_id')!='ggzy-jiangsu' or q.get('end')!=str(today) or q.get('start')!=start
                or q.get('recipe_sha256')!=sha or q.get('superseded') or not q.get('checked_at')):
            continue
        if datetime.fromisoformat(q['checked_at'].replace('Z','+00:00')).astimezone(ZoneInfo('Asia/Shanghai')).date()!=today:
            continue
        for r in q.get('records',[]):
            u=urlsplit(r.get('url',''))
            if not (r.get('link_verified') is True and u.scheme=='https' and u.netloc=='jsggzy.jszwfw.gov.cn'
                    and u.path.startswith('/jyxx/') and r.get('title') and start<=(r.get('published_at') or '')<=str(today)):
                continue
            rows.setdefault(r['url'],dict(url=r['url'],title=r['title']))
    return sorted(rows.values(),key=lambda r: '心理' not in r['title'])


if __name__=='__main__':
    today=datetime.now(ZoneInfo('Asia/Shanghai')).date()
    logs=json.loads((ROOT/'data/native-search/queries-browser-ggzy-jiangsu.json').read_text())
    rows=queue(logs,today,load_recipes()['source_sha256'])
    write_json(ROOT/'data/weekly'/today.strftime('%Y%m%d')/'jiangsu_public_queue.json',rows)
    print('Verified list links to read:',len(rows))
