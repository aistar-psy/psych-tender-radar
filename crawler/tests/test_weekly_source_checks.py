import json
import unittest
import tempfile
from pathlib import Path
from radar.evidence_quality import restrict_reposts
from radar.snapshot_metrics import keep_unchanged_dates


class SourceAuditTests(unittest.TestCase):
    def test_repost_readable_is_not_verified_price(self):
        row = dict(sourceQuality='正文已取得', sourceUrl='https://m.bidcenter.com.cn/post',
                   intelligenceType='心理采购', amounts=[dict(value=7)], amountEligible=True)
        self.assertTrue(restrict_reposts(row))
        self.assertFalse(row['amountEligible'])
        self.assertEqual(row['intelligenceType'], '待核线索')
        self.assertFalse(restrict_reposts(row))
        self.assertEqual(row['amounts'][0]['value'], 7)

    def test_source_per_price(self):
        u = 'https://buyer.example.org/1'
        row = dict(sourceUrl='https://www.arrbid.com/abc', fullTexts=[dict(url=u, kind='公开公告正文')],
                   sourceQuality='正文已取得', amounts=[dict(url=u, value=23)], amountEligible=True)
        self.assertFalse(restrict_reposts(row))
        self.assertTrue(row['amountEligible'])
        row['amounts'][0]['url'] = 'https://www.arrbid.com/abc'
        self.assertTrue(restrict_reposts(row))
        self.assertFalse(row['amountEligible'])

    def test_restore_timestamp_and_keep_change(self):
        with tempfile.TemporaryDirectory() as base:
            p = Path(base) / 'data/intelligence/snapshots/20261221-start/before.js'
            p.parent.mkdir(parents=True)
            old = dict(id='x', title='测试项目', importantUpdatedAt='2026-12-01')
            p.write_text('window.RADAR_DATA='+json.dumps(dict(archiveProjects=[old]))+';')
            row = dict(old, importantUpdatedAt='2026-12-21', lastObservedAt='2026-12-21')
            data = dict(archiveProjects=[row], builtAt='2026-12-21T09:10:00+08:00')
            self.assertEqual(keep_unchanged_dates(data,Path(base)/'publish'),1)
            self.assertEqual(row['importantUpdatedAt'],'2026-12-01')
            row.update(importantUpdatedAt='2026-12-21',reportedAmounts=[dict(value=123)])
            self.assertEqual(keep_unchanged_dates(data,Path(base)/'publish'),0)
            self.assertEqual(row['importantUpdatedAt'],'2026-12-21')
