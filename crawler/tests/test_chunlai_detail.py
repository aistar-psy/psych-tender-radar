import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from radar.documents import parse_document
from radar.intelligence_evidence import collect


DETAIL = 'https://bid.chunlaiedu.com/yicai-base/th_project/publicProjectDetail.html?projectid=abc123'
NAME = '荆州学院关于大学生心理健康教育中心扩建升级项目'
ROW = f'<tr><td>项目名称</td><td>{NAME}</td></tr>'
METHOD = '<tr><td>采购方式</td><td>竞争性磋商</td></tr>'


def page(rows):
    return (f'<html><title>项目公告一览</title><body>'
            '<ul class="header-nav-l"><li><a href="bidPublicity.html">中标公告</a></li></ul>'
            f'<table>{rows}</table><p>项目编号：TEST20261216</p>'
            f'<p>{"工程范围包括大学生心理健康教育中心装修。" * 18}</p></body></html>').encode()


class ChunlaiDetailTests(unittest.TestCase):
    def test_detail_title_uses_project_field_and_ignores_award_navigation(self):
        doc = parse_document(page(ROW + METHOD), DETAIL, 'text/html')
        self.assertEqual(doc['title'], NAME)
        self.assertEqual(doc['title_evidence']['locator'], 'html/table:1/row:1')
        self.assertEqual(doc['title_evidence']['method'], 'explicit_project_name')
        self.assertNotIn('中标公告', doc['text'])

    def test_directory_or_ambiguous_rows_do_not_supply_a_project_name(self):
        for url, rows in [
            (DETAIL.replace('publicProjectDetail', 'bidding'), ROW + METHOD),
            (DETAIL.split('?')[0], ROW + METHOD),
            (DETAIL + '&projectid=other', ROW + METHOD),
            (DETAIL.replace('bid.chunlaiedu.com', 'example.org'), ROW + METHOD),
            (DETAIL, ROW + METHOD + ROW.replace(NAME, '另一所学校项目')),
            (DETAIL, ROW.replace(NAME, '发布时间') + METHOD),
            (DETAIL, '<tr><th>项目名称</th><th>发布日期</th></tr><tr><td>校心理项目</td><td>2026-12-16</td></tr>'),
            (DETAIL, METHOD),
        ]:
            with self.subTest(url=url, rows=rows):
                self.assertEqual(parse_document(page(rows), url, 'text/html')['title'], '项目公告一览')

    def test_collect_accepts_single_detail_but_rejects_multi_project_page(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            base = root / 'data/public-downloads/test'
            base.mkdir(parents=True)
            records = []
            for i, rows in enumerate((ROW + METHOD, ROW + METHOD + ROW.replace(NAME, '另一个学院项目'))):
                raw = page(rows)
                (base / str(i)).write_bytes(raw)
                records.append(dict(url=DETAIL + str(i), status='ok', content_type='text/html', path=str(i),
                                    sha256=hashlib.sha256(raw).hexdigest(), read_at='2026-12-16T08:00:00Z'))
            (base / 'manifest.json').write_text(json.dumps(records))
            good, bad = collect(root, records)
            self.assertTrue(good['validBody'])
            self.assertNotEqual(good['analysis']['notice_type'], '中标公告')
            self.assertFalse(bad['validBody'])
            self.assertEqual(bad['rejectedReason'], 'listing_or_portal')
