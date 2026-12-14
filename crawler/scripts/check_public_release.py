"""Read-only integrity check for a generated site. Exit nonzero on drift."""
import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from radar.intelligence import in_period
from radar.market_metrics import market_metrics
from radar.paths import public_dir
from radar.public_safety import protected_url
from radar.snapshot_metrics import period_stats, previous_week


def _read_js(path, name):
    prefix, assignment, value = path.read_text().partition('=')
    if not assignment or prefix.strip() != 'window.' + name:
        raise ValueError('Invalid data assignment')
    return json.loads(value.strip().removesuffix(';'))


def _valid_url(value):
    if not isinstance(value, str):
        return False
    try:
        parsed = urlsplit(value)
        fragment_query = parsed.fragment.partition('?')[2]
        return bool(parsed.scheme in ('http', 'https') and parsed.hostname and
                    not protected_url(value) and
                    not protected_url(parsed._replace(query=fragment_query, fragment='').geturl()))
    except ValueError:
        return False


def _verify_site(out, result, errors):
    data = _read_js(out / 'data.js', 'RADAR_DATA')
    stamp = data['builtAt']
    datetime.fromisoformat(stamp)
    result['builtAt'] = stamp
    if 'href="insights.html"' in (out/'index.html').read_text():
        review=(out/'insights.html').read_text() if (out/'insights.html').exists() else ''
        if '数据更新 '+stamp not in review or not all('id="'+key+'"' in review for key in ('recall','lots','matches','ai')):
            errors['insights_snapshot']+=1
    if not re.search(r'''<script\b[^>]*\bsrc=["'](?:\./)?data\.js(?:\?[^"']*)?["']''', (out / 'index.html').read_text()):
        errors['index_data'] += 1
    sop = _read_js(out / 'sop-data.js', 'RADAR_SOP')
    # The SOP file is exported later. Its lastDataset is the report snapshot.
    if sop['lastDataset'].get('builtAt') != stamp:
        errors['sop_timestamp'] += 1
    annual = (out / 'annual-projects.html').read_text()
    report = (out / 'recovery-report.html').read_text()
    if not re.search(r'数据更新\s*'+re.escape(stamp)+r'\s*</p>', annual):
        errors['annual_timestamp'] += 1
    if not re.search(r'生成时间：\s*'+re.escape(stamp)+r'\s*<br', report):
        errors['report_timestamp'] += 1

    bodies = {}
    def read_ref(name, folder):
        if not isinstance(name, str) or not re.fullmatch(folder + r'/[0-9a-f]{64}\.json', name):
            errors[folder+'_path'] += 1
            return None
        path = out / name
        if not path.is_file() or not path.resolve().is_relative_to(out):
            errors[folder+'_missing'] += 1
            return None
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != path.stem:
            errors[folder+'_hash'] += 1
            return None
        try:
            return json.loads(raw)
        except ValueError:
            errors[folder+'_json'] += 1
            return None

    def verify_rows(rows):
        ids = set()
        for row in rows:
            key = row.get('id')
            if not key or key in ids:
                errors['duplicate_id'] += 1
            ids.add(key)
            if not _valid_url(row.get('sourceUrl')):
                errors['invalid_url'] += 1
            for field in ('sourceLinks', 'events', 'fullTexts'):
                for item in row.get(field, []):
                    if item.get('url') and not _valid_url(item['url']):
                        errors['invalid_url'] += 1
            valid = False
            for ref in row.get('fullTexts', []):
                name = ref.get('path')
                if name not in bodies:
                    body = read_ref(name, 'bodies')
                    text = body.get('text') if isinstance(body, dict) else None
                    bodies[name] = bool(isinstance(text, str) and text.strip())
                    if body is not None and not bodies[name]:
                        errors['empty_text'] += 1
                valid |= bodies[name]
            if row.get('sourceQuality') == '正文已取得' and not valid:
                errors['body_without_text'] += 1

    rows = data['archiveProjects']
    verify_rows(rows)
    for run in data.get('runs', []):
        if 'projects' in run:
            verify_rows(run['projects'])
        if 'projectsRef' in run:
            historical = read_ref(run['projectsRef'], 'runs')
            if isinstance(historical, list):
                verify_rows(historical)
            else:
                errors['invalid_run'] += 1
    result.update(archive=len(rows), runs=len(data.get('runs', [])), bodies=len(bodies))
    previous = previous_week(data['weekRange'])
    if data.get('previousWeekRange') != previous:
        errors['previous_range'] += 1
    for name, heading in [('week','本周市场概况'), ('previousWeek','最近一个完整周')]:
        period = data['weekRange'] if name == 'week' else previous
        selected = [r for r in rows if in_period(r, period['start'], period['end'])]
        stats = market_metrics(selected)
        reasons = period_stats(selected, period)
        result[name] = {'records':len(selected), 'reasons':reasons, 'projects':stats['projects'],
                        'eligibleProjects':stats['eligibleProjects']}
        if sum(reasons.values()) != len(selected) or data.get('marketMetrics', {}).get(name) != dict(stats, reasons=reasons):
            errors[name+'_metrics'] += 1
        section = report.partition('<h2>'+heading+'</h2>')[2].partition('<h2>')[0]
        summary = re.sub(r'<[^>]*>', '', section.partition('<table>')[0])
        expected = [f"{period['start']} — {period['end']}，共 {len(selected)} 条记录",
                    f"归为 {stats['projects']} 个项目样本", f"其中 {stats['eligibleProjects']} 个有可汇总金额",
                    f"公告事件纳入 {reasons['event']} 条", f"首次发现补入 {reasons['discovery']} 条",
                    f"重要更新补入 {reasons['update']} 条"]
        if not all(piece in summary for piece in expected):
            errors[name+'_summary'] += 1
        table = section.partition('<table>')[2].partition('</table>')[0]
        amounts = re.findall(r'<tr><td>([^<]+)</td><td>([^<]+) 万元</td><td>(\d+)</td></tr>',table)
        if sorted(amounts) != sorted((kind, format(item['yuan']/10000, ',.2f'), str(item['records']))
                                     for kind, item in stats['amounts'].items()):
            errors[name+'_amounts'] += 1


def check_release(directory=None):
    result = {}
    errors = Counter()
    try:
        _verify_site(Path(directory or public_dir(ROOT)).resolve(), result, errors)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        # Do not print raw URLs, file paths or document contents into CI logs.
        errors['invalid_input_'+type(exc).__name__] += 1
    return dict(result, ok=not errors, errors=dict(errors))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--public-dir', type=Path)
    result = check_release(parser.parse_args().public_dir)
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(0 if result['ok'] else 1)
