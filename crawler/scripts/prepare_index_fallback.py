"""Plan the remaining index budget using the same intact original clauses."""
from datetime import datetime
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from radar.keyword_scan import scheduled_plan
from radar.pipeline import PACKAGE_ROOT, write_json
from radar.source_matrix import QUERY_PENDING, query_logs, receipt_date
from radar.source_scan import load_catalog
from radar.weekly_discovery import build_weekly_plan, weekly_schedule


def remainder(plan, logs, budget, phase):
    if not plan:
        return []
    day, digest = plan[0]['end'], plan[0]['recipe_sha256']
    attempted, last = set(), {}
    for row in logs:
        if not row.get('status') or row['status'] in QUERY_PENDING or row.get('recipe_sha256') != digest:
            continue
        if not row.get('atom_id') or not row.get('domain') or row.get('counts_as_original') is False:
            continue
        if row.get('channel') in ('adjacent_discovery', 'mother_bundle_wide', 'regional_original'):
            continue
        when = receipt_date(row)
        if not when or when > day:
            continue
        if when == day and row.get('end') == day:
            attempted.add(row['id'])
        # Date windows change the query id. Track the same branch by source
        # for rotation only. Annual work cannot consume a weekly slot.
        if not row.get('start') or not row.get('end'):
            continue
        is_annual = (datetime.fromisoformat(row['end']) - datetime.fromisoformat(row['start'])).days >= 300
        if is_annual == (phase == 'annual_delta'):
            key = row['source_id'], row['atom_id']
            last[key] = max(last.get(key, ''), when)
    pending = [r for r in plan if r['id'] not in attempted]
    limit = max(0, budget - (len(plan) - len(pending)))
    tiers = {'annual_new': 0, 'annual_changed': 1, 'annual_baseline': 2}
    return sorted(pending, key=lambda r: (tiers.get(r.get('priority'), 0),
                  last.get((r['source_id'], r['atom_id']), '')))[:limit]


def main():
    now = datetime.now(ZoneInfo('Asia/Shanghai'))
    bundle = build_weekly_plan(load_catalog(), now)
    folder = PACKAGE_ROOT / 'data/weekly-plan' / now.strftime('%Y%m%d') / bundle['recipe_sha256'][:12]
    folder.mkdir(parents=True, exist_ok=True)
    logs = query_logs()
    for name, phase, order in [('weekly_original','weekly',weekly_schedule),
                               ('annual_delta','annual_delta',scheduled_plan)]:
        rows = remainder(order(bundle[name]), logs, bundle['budgets'][name], phase)
        write_json(folder / (phase + '_fallback.json'), rows)
        print(phase, '待站外补检', len(rows))


if __name__ == '__main__':
    main()
