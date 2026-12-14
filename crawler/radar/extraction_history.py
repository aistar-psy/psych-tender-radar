"""Preserve the earliest documented vocabulary for unchanged notice bodies."""
import json
from pathlib import Path
import re

from .fetch import canonical_url


def evidence_key(item):
    digest = item.get('sha256') or ''
    if not item.get('url') or not re.fullmatch('[a-f0-9]{64}', digest):
        return None
    return canonical_url(item['url']), digest


def recorded_versions(snapshots):
    history = {}
    for file in sorted(snapshots):
        text = file.read_text()
        data = json.loads(text[text.index('{'):text.rfind('}') + 1])
        for row in data.get('archiveProjects', []):
            if row.get('sourceQuality') != '正文已取得':
                continue
            for ref in row.get('fullTexts', []):
                key = evidence_key(ref)
                version = ref.get('extractionVersion') or row.get('keywordVersion')
                if key and version:
                    history.setdefault(key, version)
    return history


def preserve_versions(data, root):
    history = recorded_versions((Path(root)/'data/weekly').glob('*/before.js'))
    for group in [data.get('archiveProjects', []), *(run.get('projects', []) for run in data.get('runs', []))]:
        for row in group:
            if row.get('sourceQuality') != '正文已取得':
                continue
            versions = set()
            for ref in row.get('fullTexts', []):
                version = history.get(evidence_key(ref)) or ref.get('extractionVersion') or row.get('keywordVersion')
                if version:
                    ref['extractionVersion'] = version
                    versions.add(version)
            if versions:
                row['extractionVersions'] = sorted(versions)
