"""Bounded original-notice lookup. A search hit is a candidate, not a verified notice."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from .discovery import discover
from .fetch import Fetcher, FetchError
from .source_scan import in_scope

_ROOT = Path(__file__).resolve().parent.parent
_ZONE = ZoneInfo('Asia/Shanghai')


def _valid_url(url, domain):
    try:
        parsed = urlsplit(url)
        return (not parsed.username and not parsed.password and parsed.port in (None, 80, 443)
                and in_scope(url, [domain]))
    except (TypeError, ValueError, AttributeError):
        return False


def _site(task, fetch):
    domain = task['domain'].lower()
    sites = [s.strip('"\'').lower() for s in re.findall(r'(?<![\w-])site:([^\s()]+)', task['query'], re.I)]
    if not sites or any(s != domain for s in sites):
        return dict(status='invalid_query', error='site_domain_mismatch', hits=[], pagination={})

    def read(url):
        # Fetcher raises for HTTP 403/429. Keep that distinction in discovery's
        # independent engine receipts, even if a fallback engine returns empty.
        try:
            return fetch(url)
        except FetchError as exc:
            if exc.kind == 'blocked':
                code = re.fullmatch(r'HTTP (401|403|429)', str(exc))
                if code:
                    return {'status_code': int(code[1]), 'body': b''}
                return {'status_code': 200, 'body': b'verify you are human'}
            # Transport exceptions can include proxy credentials or signed URLs.
            raise FetchError(exc.kind, exc.kind) from None

    result = discover(task['query'], read, max_pages=3)
    hits = [{'url': item['url'], 'title': item.get('text') or item.get('title', ''),
             'snippet': item.get('snippet', ''), 'publishedAt': None}
            for item in result.get('links', []) if _valid_url(item.get('url'), domain)]
    status, error = result['status'], result.get('error', '')
    attempts = result.get('attempts', [])
    pagination = result.get('pagination') or {'complete': False, 'pages': [], 'stop_reason': status}
    if status == 'ok' and not hits:
        status, error = 'irrelevant_results', 'no_in_scope_hits'
    if status != 'ok' and any(a.get('status') == 'blocked' for a in attempts):
        status = 'blocked'
        error = next((a.get('error') for a in attempts if a.get('status') == 'blocked'), '') or 'search_challenged'
    if status == 'ok' and pagination.get('stop_reason') in ('page_failed', 'repeated_page'):
        status, error = 'partial', pagination['stop_reason']
    return dict(status=status, hits=hits, provider=result.get('provider'), error=error,
                pagination=pagination, attempts=attempts)


def _native(task, out_dir):
    domain = task['domain'].lower()
    if domain not in ('www.gcygov.com','gcygov.com'):
        return dict(status='invalid_query', error='native_domain_mismatch', hits=[], pagination={})
    token = hashlib.sha256((str(task['id']) + '\n' + task['query']).encode()).hexdigest()[:20]
    file = out_dir / ('gcy-' + token + '-' + datetime.now(_ZONE).strftime('%H%M%S%f') + '.json')
    command = ['node', str(_ROOT / 'scripts/gcy_lookup.cjs'), '--query', task['query'], '--out', str(file)]
    timeout = False
    try:
        proc = subprocess.run(command, cwd=_ROOT, capture_output=True, timeout=180, check=False)
    except subprocess.TimeoutExpired:
        timeout = True
    if not file.is_file():
        return dict(status='error', hits=[], error='browser_timeout' if timeout else 'missing_browser_receipt', pagination={})
    data = json.loads(file.read_text(encoding='utf-8'))
    if data.get('query') != task['query']:
        return dict(status='error', hits=[], error='browser_query_mismatch', pagination={})
    raw = data.get('results', [])
    hits = [item for item in raw if _valid_url(item.get('url'), domain)
            and item.get('title') and item.get('publishedAt') and item.get('pdf')]
    status = data['status']
    errors = [e.get('reason','unknown') for e in data.get('errors', [])]
    if timeout or (proc.returncode and status not in ('blocked', 'error')):
        errors.append('browser_timeout' if timeout else 'browser_failure')
    if len(hits) != len(raw) or (status == 'ok' and not hits):
        errors.append('invalid_browser_results')
    if errors and status not in ('blocked','error'):
        status = 'partial' if hits or data.get('pages') else 'error'
    return dict(status=status, hits=hits, provider='native_gcy', error=', '.join(errors),
                receipt=file.name, pagination={'pages':data.get('pages',[]),
                'complete':bool(data.get('paginationComplete')), 'nextPage':data.get('nextPage'),
                'reportedTotal':data.get('reportedTotal'), 'pending':len(data.get('pending', []))})


def execute(queries, out_dir, max_queries=12):
    """Run at most max_queries; stop a failing channel without marking unseen queries executed."""
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    fetch = Fetcher(timeout=10, retries=0, interval=1)
    logs = []
    failures = {'site':0, 'native_gcy':0}
    for task in queries:
        if len(logs) >= max_queries:
            break
        channel = task['channel']
        if failures.get(channel, 0) >= 3:
            continue
        try:
            if channel == 'site':
                outcome = _site(task, fetch)
            elif channel == 'native_gcy':
                outcome = _native(task, out_dir)
            else:
                outcome = dict(status='invalid_query', error='unknown_channel', hits=[], pagination={})
        except (OSError, ValueError, KeyError, TypeError, FetchError, subprocess.SubprocessError) as exc:
            outcome = dict(status=getattr(exc,'kind','error'), hits=[], error=type(exc).__name__, pagination={})
        row = {**task, **outcome, 'executed_at':datetime.now(_ZONE).isoformat()}
        logs.append(row)
        if row['status'] in ('ok', 'empty', 'no_visible_match'):
            failures[channel] = 0
        elif row['status'] != 'invalid_query':
            failures[channel] = (3 if channel == 'native_gcy' and row['status']=='blocked'
                                 else failures[channel]+1)
        with (out_dir/'origin-search.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(row, ensure_ascii=False)+'\n')
    return logs
