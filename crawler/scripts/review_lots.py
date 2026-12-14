"""Build an independent, non-billable review queue for mixed purchases."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from radar.lot_review import review
from radar.paths import public_dir
from scripts.recovery_report import read_snapshot, selected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--batch', help='YYYYMMDD, defaults to the actual snapshot date')
    args = parser.parse_args()
    public = public_dir(ROOT)
    data = read_snapshot(public/'data.js')
    batch = args.batch or datetime.fromisoformat(data['builtAt']).strftime('%Y%m%d')
    if datetime.strptime(batch, '%Y%m%d').strftime('%Y%m%d') != batch:
        parser.error('Expected YYYYMMDD')
    result = review(selected(data, data['yearRange']), public)
    result.update(builtAt=data['builtAt'], yearRange=data['yearRange'],
                  basis='混合采购候选按公告记录复核。同一项目可多次披露，同一记录可有多个品目。仅保留复核证据，不计入市场金额。')
    out = ROOT/'data'/'weekly'/batch/'lot_review.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result['summary'], ensure_ascii=False))


if __name__ == '__main__':
    main()
