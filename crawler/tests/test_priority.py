import unittest
from datetime import date, datetime, timedelta

from radar.documents import parse_document
from radar.weekly_discovery import build_weekly_plan
from radar.diary_intake import import_blocks
from scripts.prepare_priority_notices import queue
from scripts.build_insights import compare, href


class PriorityChecks(unittest.TestCase):
    def test_backdated_contract_link_triggers_one_update(self):
        dates=['2026-12-07T09:00:00+08:00','2026-12-14T09:00:00+08:00','2026-12-14T16:00:00+08:00']
        blocks=['# 2026年12月3日', '- **甲校心理设备。** 成交20万元。[结果](https://abc.gov.cn/notice/123)']
        old=import_blocks(blocks,[],dates[0])
        blocks[-1]+=' [第一标段合同页](https://abc.gov.cn/notice/124)'
        revised=import_blocks(blocks,old,dates[1])
        self.assertEqual(len(revised),1)
        self.assertEqual(revised[0]['importantUpdatedAt'],dates[1])
        self.assertEqual(revised[0]['firstDiscoveredAt'],dates[0])
        blocks[-1]+='。已复查。'
        self.assertEqual(import_blocks(blocks,revised,dates[2])[0]['importantUpdatedAt'],dates[1])

    def test_weekly_rotation_covers_all_regions_and_school_service_names(self):
        start=datetime(2026,12,14)
        choices=set()
        for w in range(5):
            adjacent=build_weekly_plan([],start+timedelta(weeks=w))['adjacent'][:32]
            self.assertEqual(len({r['region'] for r in adjacent}),32)
            self.assertFalse(any(r['counts_as_original'] for r in adjacent))
            choices.add(next(r['query'].split('"')[1] for r in adjacent if r['region']=='江苏'))
        self.assertTrue({'学校社会工作服务','驻校社工','学校社会工作专业服务'}<=choices)

    def test_only_current_verified_official_listing_links_go_to_download(self):
        today=date(2026,12,14)
        row=dict(title='心理健康服务采购公告',url='https://jsggzy.jszwfw.gov.cn/jyxx/sample.html',link_verified=True,published_at='2026-11-12')
        log=dict(source_id='ggzy-jiangsu',end=str(today),start='2025-12-15',checked_at='2026-12-13T20:00:00Z',recipe_sha256='today',records=[row,row])
        self.assertEqual(len(queue([log],today,'today')),1)
        for delta in [dict(link_verified=False),dict(url='https://example.org/jyxx/sample.html'),dict(published_at='')]:
            self.assertFalse(queue([dict(log,records=[dict(row,**delta)])],today,'today'))
        self.assertFalse(queue([log],today,'old'))
        self.assertFalse(queue([dict(log,checked_at='2026-12-13T07:00:00Z')],today,'today'))

    def test_jiangsu_title_and_meta_beat_body_subheadings(self):
        t='心理教室建设中标公告采购包1'
        html=f'<html><head><meta name="PubDate" content="2026-12-11 11:12:02"></head><body><h2 class="ewb-trade-h">{t}</h2><article><h2>二 、 项目名称：心理教室建设项目较长说明</h2><p>采购人信息</p></article></body></html>'
        doc=parse_document(html.encode(),'https://jsggzy.jszwfw.gov.cn/jyxx/example.html','text/html')
        self.assertEqual(doc['title'],t)
        self.assertIn('2026-12-11',doc['text'])

    def test_post_import_match_is_not_an_independent_discovery(self):
        row={'id':'one','sourceUrl':'https://example.org/notice/112','title':'学校咨询服务'}
        seed=dict(id='one',url=row['sourceUrl'],firstDiscoveredAt='2026-12-14')
        daily=[dict(seed_id='one',project_id='one')]
        self.assertEqual(compare([row],[seed],[],daily,'2026-12-14')[0]['status'],'上期未对应')
        self.assertEqual(compare([row],[seed],[row],daily,'2026-12-14')[0]['status'],'上期已对应')

    def test_protected_links_rejected(self):
        for u in ['javascript:void(0)','https://example.org/?token=TEST_ONLY']:
            with self.assertRaises(ValueError):href(u,'example')
        self.assertNotIn('<b>',href('https://a.com/a','<b>'))
