"""Compute the same evidence and market views for the dashboard and reports."""
from datetime import date, timedelta
from .intelligence import in_period
from .market_metrics import annotate_market_exclusions, buyer_name, market_metrics


def event_dates(project):
    return [d for d in [project.get('publishedAt'), project.get('published_at'),
                        *(e.get('publishedAt') for e in project.get('events', []))] if d]


def previous_week(week):
    monday = date.fromisoformat(week['start'][:10])
    return {'start': str(monday - timedelta(days=7)), 'end': str(monday - timedelta(days=1))}


def education_metrics(rows):
    return market_metrics([row for row in rows if row.get('category') in ('教育核心', '教育相关')])


def period_stats(rows, period):
    """Each record has one primary reason, even if several dates match."""
    def inside(d):
        return bool(d and period['start'] <= str(d)[:10] <= period['end'])
    counts = {'event': 0, 'discovery': 0, 'update': 0}
    for row in rows:
        if any(inside(d) for d in event_dates(row)):
            counts['event'] += 1
        elif inside(row.get('firstDiscoveredAt')):
            counts['discovery'] += 1
        elif inside(row.get('importantUpdatedAt')):
            counts['update'] += 1
    return counts


def attach_metrics(data, public_dir=None):
    from .market_metrics import reconcile_contracts
    rows = data.get('archiveProjects', [])
    if public_dir:
        from .province import enrich_provinces
        enrich_provinces(rows, directory=public_dir)
    for row in rows:
        if row.get('buyer'):
            row['buyer'] = buyer_name(row['buyer']) or None
    if public_dir:
        data['contractLinks'] = reconcile_contracts(rows, public_dir)
    annotate_market_exclusions(rows)
    data['previousWeekRange'] = previous_week(data['weekRange'])
    summaries = {}
    education = {}
    for name in ('week','previousWeek','year'):
        period = data[name + 'Range']
        selected = [r for r in rows if in_period(r, period['start'], period['end'])]
        summaries[name] = dict(market_metrics(selected), reasons=period_stats(selected, period))
        education[name] = education_metrics(selected)
    summaries['all'] = market_metrics(rows)
    summaries['undated'] = market_metrics([r for r in rows if not event_dates(r)])
    data['marketMetrics'] = summaries
    education['all'] = education_metrics(rows)
    education['undated'] = education_metrics([r for r in rows if not event_dates(r)])
    data['educationMetrics'] = education
    for run in data.get('runs', []):
        if 'projects' in run:
            if public_dir:
                reconcile_contracts(run['projects'], public_dir)
            annotate_market_exclusions(run['projects'])
            run['marketMetrics'] = market_metrics(run['projects'])
            run['educationMetrics'] = education_metrics(run['projects'])
