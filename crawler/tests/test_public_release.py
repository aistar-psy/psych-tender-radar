import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from radar.snapshot_metrics import attach_metrics
from scripts import recovery_report
from scripts.check_public_release import check_release


class PublicReleaseTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.public = root / 'publish'
        for folder in (root / 'docs', self.public / 'bodies', self.public / 'runs'):
            folder.mkdir(parents=True)
        (self.public / 'index.html').write_text('<script src="data.js?v=1"></script>')
        self.body = self.store('bodies', {'text': '公开心理咨询采购公告'})
        row = {'id': 'p1', 'title': '某校心理咨询采购公告', 'sourceUrl': 'https://example.org/p1',
               'publishedAt': '2026-12-07', 'importantUpdatedAt': '2026-12-14',
               'fullTexts': [{'path': self.body}], 'sourceQuality': '正文已取得',
               'intelligenceType': '心理采购', 'buyer': '某市第一中学', 'amountEligible': True,
               'amounts': [{'type': '预算', 'value': 350000, 'currency': 'CNY'}]}
        self.history = self.store('runs', [row])
        self.data = {'builtAt': '2026-12-14T09:00:00+08:00',
                     'weekRange': {'start': '2026-12-14', 'end': '2026-12-14'},
                     'yearRange': {'start': '2025-12-15', 'end': '2026-12-14'},
                     'archiveProjects': [row], 'runs': [{'id':'run','projectsRef':self.history}]}
        attach_metrics(self.data)
        self.save()
        sop = {'builtAt': '2026-12-14T09:10:00+08:00', 'lastDataset': {'builtAt':self.data['builtAt']}}
        (self.public / 'sop-data.js').write_text('window.RADAR_SOP = '+json.dumps(sop)+';')
        with patch.object(recovery_report, 'ROOT', root), contextlib.redirect_stdout(io.StringIO()):
            recovery_report.build(self.public / 'data.js', 'test')

    def store(self, folder, data):
        raw = json.dumps(data).encode()
        path = folder + '/' + hashlib.sha256(raw).hexdigest() + '.json'
        (self.public / path).write_bytes(raw)
        return path

    def save(self):
        (self.public / 'data.js').write_text('window.RADAR_DATA = '+json.dumps(self.data)+';')

    def test_real_report_and_independent_sop_export_time(self):
        result = check_release(self.public)
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['week']['reasons']['update'], 1)
        self.assertEqual(result['previousWeek']['reasons']['event'], 1)

    def test_rejects_tampered_historical_reference_and_missing_body(self):
        (self.public / self.history).write_text('[]')
        (self.public / self.body).unlink()
        errors = check_release(self.public)['errors']
        self.assertIn('runs_hash', errors)
        self.assertIn('bodies_missing', errors)
        self.assertIn('body_without_text', errors)

    def test_unique_ids_and_protected_urls(self):
        row = self.data['archiveProjects'][0]
        row['sourceUrl'] = 'https://example.org/notice?access_token=never-log'
        self.data['archiveProjects'].append(dict(row, sourceUrl='javascript:bad'))
        self.save()
        result = check_release(self.public)
        self.assertIn('duplicate_id', result['errors'])
        self.assertIn('invalid_url', result['errors'])
        self.assertNotIn('never-log', json.dumps(result))

    def test_ignores_unrelated_timestamp_and_fails_mismatched_periods(self):
        page = self.public / 'annual-projects.html'
        stamp = self.data['builtAt']
        page.write_text(page.read_text().replace(stamp,'old') + stamp)
        report = self.public / 'recovery-report.html'
        report.write_text(report.read_text().replace('35.00 万元', '42.00 万元'))
        self.data['marketMetrics']['week']['reasons']['update'] = 0
        self.save()
        errors = check_release(self.public)['errors']
        self.assertIn('annual_timestamp', errors)
        self.assertIn('week_metrics', errors)
        self.assertIn('previousWeek_amounts', errors)
