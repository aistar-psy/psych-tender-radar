from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from bs4 import BeautifulSoup
from scripts.agency_origin_lookup import PLANS, allowed, crawl, targets, matches_id


ENTRY='https://www.example.com/notices/1'
QUERY={'title':'荔园小学（百花校区）心理支持服务','ids':['ZHZB2026-04D07'],'terms':['百花','心理']}


class AgencyTests(unittest.TestCase):
    def test_identifier_must_not_match_prefix(self):
        self.assertFalse(matches_id('GMZX2026120703','编号 GMZX20261207030'))
        self.assertFalse(matches_id('FJSX(WJ)2026-009','编号 FJSX(WJ)2026-009-1号'))
        self.assertTrue(matches_id('FJSX(WJ)2026-009-1','编号 FJSX（WJ）2026-009-1号'))

    def test_scoped_links(self):
        for url in ['https://127.0.0.1/','https://other.example.com/notices/2',
                    ENTRY+'?accessCode=secret',ENTRY+'?token=secret',
                    'http://u:p@www.example.com/login','file:///etc/passwd']:
            self.assertFalse(allowed(url,'www.example.com'))
        self.assertTrue(allowed(ENTRY,'www.example.com'))

    def run_crawl(self,pages,max_pages=4):
        events=[];calls=[]
        def read(session, url, host):
            calls.append(url)
            raw=pages[url]
            if isinstance(raw,Exception):raise raw
            return url,BeautifulSoup(raw,'html.parser'),raw.encode()
        with TemporaryDirectory() as tmp:
            rows=crawl(ENTRY,[QUERY],Path(tmp),max_pages,3,None,events,read)
            for x in rows:self.assertTrue(Path(x['path']).is_file())
        return rows,events,calls

    def test_next_only_and_no_cross_lot_promotion(self):
        data={ENTRY:'<a href="2">下一页</a><a href="other">园岭校区心理支持服务</a>',
              ENTRY[:-1]+'2':'<a href="res">百花校区心理支持服务</a><a href="bad">百花心理</a>',
              ENTRY[:-1]+'res':'百花校区心理支持服务 ZHZB2026-04D07 招标公告',
              ENTRY[:-1]+'bad':'园岭校区心理支持服务 ZHZB2026-11P13 招标公告'}
        r,e,c=self.run_crawl(data)
        self.assertEqual([x['status']for x in r],['manual_review','unconfirmed'])
        self.assertEqual(e[-1]['status'],'no_visible_next_link')
        self.assertEqual(len(c),4)
        r,e,c=self.run_crawl(data,1)
        self.assertEqual(e[-1]['next_page'],ENTRY[:-1]+'2')
        self.assertEqual(e[-1]['status'],'page_limit')

    def test_repeats_and_blocks(self):
        text='<a href="2">下一页</a><a href="archive">已经完成的往期信息</a>'
        _,e,_=self.run_crawl({ENTRY:text,ENTRY[:-1]+'2':text})
        self.assertEqual(e[-1]['status'],'repeated_content')
        _,e,c=self.run_crawl({ENTRY:ValueError('http_403')})
        self.assertEqual(e[-1]['status'],'http_403')
        self.assertEqual(c,[ENTRY])

    def test_verified_skip_and_buyers(self):
        plans=[dict(title_pattern=t,entry=u,terms=k)for t,u,k in PLANS]
        no=[dict(title='重庆巴南道角中学校心理咨询室改造'),
            dict(title=QUERY['title'],review={'status':'verified'})]
        self.assertFalse(targets(plans,no))
        tasks=targets(plans,[dict(title='陕西西安｜西安交大二附院 PEM 心理健康管理服务')])
        self.assertEqual(list(tasks),['https://www.xjefy.cn/defsyy/zbc.htm'])
