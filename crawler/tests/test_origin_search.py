import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from radar.fetch import FetchError
from radar.origin_search import execute


def site(i):
    return dict(id=str(i), channel='site', domain='example.gov.cn',
                query='site:example.gov.cn "学校心理设备"', source='weekly')


def native(i):
    return dict(id=str(i), channel='native_gcy', domain='www.gcygov.com', query='学校心理设备')


class OriginSearch(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.out = Path(directory.name)

    @patch('radar.origin_search.discover')
    def test_scope_and_query_budget(self, discover):
        discover.return_value = dict(status='ok', links=[
            {'url':'https://sub.example.gov.cn/1','text':'公告标题'},
            {'url':'https://example.gov.cn.bad.org/1','text':'错域'},
            {'url':'https://spam@example.gov.cn/2','text':'不允许'}])
        rows = execute([site(0),site(1)], self.out, 1)
        self.assertEqual(len(rows), 1)
        self.assertTrue(site(0).items() <= rows[0].items())
        self.assertEqual([h['title'] for h in rows[0]['hits']], ['公告标题'])
        self.assertIsNone(rows[0]['hits'][0]['publishedAt'])
        self.assertEqual(discover.call_count, 1)
        discover.return_value = dict(status='ok', links=[{'url':'https://wrong.example.org/1'}])
        self.assertEqual(execute([site(1)],self.out)[0]['status'], 'irrelevant_results')
        self.assertEqual(execute([{**site(1),'query':'site:wrong.example.org 设备'}],self.out)[0]['status'],'invalid_query')
        self.assertEqual(discover.call_count,2)

    @patch.dict('os.environ', {'SERPER_API_KEY':''})
    @patch('radar.origin_search.Fetcher')
    def test_blocking_breaker_does_not_claim_empty(self, fetcher):
        fetcher.return_value.side_effect=FetchError('blocked','HTTP 429')
        rows=execute([site(i) for i in range(6)],self.out)
        self.assertEqual([r['status'] for r in rows], ['blocked']*3)
        self.assertEqual(len((self.out/'origin-search.jsonl').read_text().splitlines()),3)

    @patch('radar.origin_search.discover')
    def test_empty_is_distinct_from_failed(self, discover):
        blocked=dict(status='blocked',links=[])
        empty=dict(status='empty',links=[])
        discover.side_effect=[blocked,blocked,empty,blocked]
        rows=execute([site(i) for i in range(4)],self.out)
        self.assertEqual([r['status'] for r in rows], ['blocked','blocked','empty','blocked'])

    @patch('radar.origin_search.subprocess.run')
    def test_native_links_provenance_and_access_stop(self, run):
        def fake(command, **opts):
            record=dict(title='学校心理设备采购',url='https://www.gcygov.com/a/1',
                        publishedAt='2026-12-07 18:05:40',pdf='https://www.gcygov.com/1.pdf')
            receipt=dict(status='blocked',query='学校心理设备',results=[record],pages=[{'page':1}],
                         reportedTotal=8,nextPage=2,errors=[{'reason':'access_required'}])
            Path(command[-1]).write_text(json.dumps(receipt))
            return SimpleNamespace(returncode=1)
        run.side_effect=fake
        rows=execute([native(0),native(1)],self.out)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['status'],'blocked')
        self.assertEqual(rows[0]['pagination']['nextPage'],2)
        self.assertEqual(rows[0]['hits'][0]['title'],'学校心理设备采购')
        self.assertTrue((self.out/rows[0]['receipt']).is_file())
