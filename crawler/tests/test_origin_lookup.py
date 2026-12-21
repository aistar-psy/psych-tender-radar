import tempfile
import unittest
from pathlib import Path

from radar.origin_lookup import build, identifiers, schedule, valid_link
from radar.diary_intake import import_blocks
from radar.intelligence import integrate

EXAMPLE='https://example.com/notice/20'
ROW=dict(title='宁夏银川｜校园心理服务设备',summary='SZNX-CG-2026070、NXGZ2-26-11-524/H，转载',links=[EXAMPLE])
SOURCES=[dict(id='ccgp-ningxia',region='宁夏',domains=['ccgp.example.gov.cn']),
         dict(id='ggzy-ningxia',region='宁夏',domains=['ggzy.example.gov.cn'])]
DOC={'url':EXAMPLE,'kind':'document','text':'国 采 云 平 台','analysis':{
    'title':'【招标公告】校园心理健康支持服务设备采购项目（二次）比选公告','project_number':'SZNX-CG-2026070'}}
NOW='2026-12-16T16:00:00+08:00'


class ReverseSearch(unittest.TestCase):
    def test_platform_title_and_number_are_separate(self):
        cases=build([ROW],SOURCES,[DOC])
        plan=schedule(cases)
        self.assertEqual(plan[0]['query'],'校园心理健康支持服务设备采购项目')
        self.assertIn('NXGZ2-26-11-524/H',[r['query'] for r in plan])
        self.assertTrue({'ccgp.example.gov.cn','ggzy.example.gov.cn'}.issubset({r['domain'] for r in plan}))
        self.assertEqual(len(plan),len(set(r['id'] for r in plan)))
        self.assertNotEqual(schedule(cases,plan[:1])[0]['id'],plan[0]['id'])

    def test_explicitly_truncated_reprint_is_not_a_second_project_number(self):
        note='正式编号 GMZX20261207030，原线索漏末位 0。原转载编号 GMZX2026120703。'
        self.assertEqual(identifiers(note),['GMZX20261207030'])
        case=build([{**ROW,'summary':note}],SOURCES,[])[0]
        self.assertNotIn('GMZX2026120703',[q['query'] for q in case['queries']])
        self.assertEqual(identifiers('项目编号 GMZX2026120703、GMZX20261207030，另见邻校'),
                         ['GMZX2026120703','GMZX20261207030'])
        self.assertEqual(identifiers(note+'代理编号 ZBDL2026-001。'),
                         ['GMZX20261207030','ZBDL2026-001'])

    def test_mismatched_id_and_neighbour(self):
        row={**ROW,'summary':'KDWSJJCG2026-354，与 KDWSJJCG2026-353 分开。转载'}
        self.assertEqual(identifiers(row['summary']),['KDWSJJCG2026-354'])
        self.assertFalse(build([row],SOURCES,[DOC])[0]['matchedCache'])
        self.assertFalse(valid_link(EXAMPLE+'?token=secret'))

    def test_new_round_reopens_review(self):
        case=build([ROW],SOURCES,[DOC])[0]
        receipt=dict(source=case['source'],fingerprint=case['fingerprint'],status='verified')
        self.assertFalse(schedule(build([ROW],SOURCES,[DOC],[receipt])))
        self.assertTrue(schedule(build([{**ROW,'summary':ROW['summary']+'更正'}],SOURCES,[DOC],[receipt])))
        self.assertTrue(schedule(build([ROW],SOURCES,[DOC],[{**receipt,'status':'partial'}])))

    def test_old_award_cannot_override_newer_cancellation(self):
        url='https://a.edu.cn/info/1008/3795.htm'
        blocks=['# 2026年12月11日','- **学校心理服务（废标，校方原件已核）。** 原成交9万元。'
                '[校方废标公告]('+url+') · [原成交公告（已失效）](https://a.edu.cn/info/1008/3801.htm)']
        rows=import_blocks(blocks,[],NOW)
        self.assertEqual(rows[0]['supersedingNotice'],url)
        self.assertEqual(rows[0]['reportedAmounts'],[])
        data={'archiveProjects':[],'runs':[]}
        evidence=[dict(url=rows[0]['aliases'][1],validBody=True,text='学校心理服务项目成交公告',read_at=NOW,sha256='demo',
                       analysis=dict(title='学校心理服务项目成交公告',category='教育核心',notice_type='成交公告',
                       is_procurement=True,amounts=[{'type':'成交','value':90000}]))]
        with tempfile.TemporaryDirectory() as folder:
            integrate(data,rows,evidence,Path(folder),NOW)
            row=data['archiveProjects'][0]
            self.assertEqual((row['sourceUrl'],row['amountEligible'],row['winners'],row['amounts']),(url,False,[],[]))
        blocks[1]=blocks[1].replace('废标，校方原件已核','首轮废标，二次比选')
        self.assertNotIn('supersedingNotice',import_blocks(blocks,rows,NOW)[0])



class ReleaseCheck(unittest.TestCase):
    def test_matching_revision_alone_is_insufficient(self):
        from scripts.check_diary_release import snapshot, check
        doc={'metadata':{'current_sequence':110},'content':{'blocks':[
            {'kind':'agent_instructions','markdown':'not a dated entry'},
            {'kind':'markdown','markdown':'# 2026年12月1日'},
            {'kind':'markdown','markdown':'公告内容'}]}}
        expected=snapshot(doc)
        self.assertEqual(check(expected,expected)['status'],'verified')
        self.assertEqual(check(expected)['status'],'readable')
        self.assertEqual(check({**expected,'revision':109},expected)['status'],'different')
        self.assertEqual(check({**expected,'blocks':expected['blocks'][:1]},expected)['status'],'different')
        self.assertEqual(check(expected)['blocks'],2)
        with self.assertRaises(ValueError):
            check({'revision':110,'blocks':['登录后查看']})


class DiaryNameQuality(unittest.TestCase):
    def test_price_and_lot_are_not_search_terms(self):
        from radar.origin_lookup import visible_name
        self.assertEqual(visible_name('山东济南｜儿童医院心理测查终端软件｜包 1 为 11 万元'), '儿童医院心理测查终端软件')

    def test_same_number_in_an_unrelated_heading_does_not_replace_the_subject(self):
        wrong = {**DOC,'analysis':{**DOC['analysis'],'title':'高铁平车设备采购项目二次招标公告'}}
        case = build([ROW],SOURCES,[wrong])[0]
        self.assertFalse(case['matchedCache'])
        self.assertEqual(case['core'],'校园心理服务设备')

    def test_separate_lots_with_same_source_keep_their_own_receipts(self):
        from radar.origin_lookup import token
        cards=[dict(title='商丘｜儿童心理评估第'+i+'标段',summary='已公布成交',links=[EXAMPLE]) for i in '一二']
        reviews=[dict(source=EXAMPLE,status='verified',fingerprint=token(r['title'],r['summary'],EXAMPLE)) for r in cards]
        cases=build(cards,SOURCES,[],reviews)
        self.assertEqual([c['review'] for c in cases], reviews)
        self.assertFalse(schedule(cases))
        cards[0]['summary']='新更正待核'
        self.assertIsNone(build(cards,SOURCES,[],reviews)[0]['review'])

class ExchangeHeading(unittest.TestCase):
    def test_header_external_to_notice_container(self):
        from radar.documents import parse_document
        for url,node in [
            ('https://ggzyjy.sc.gov.cn/jyxx/002002/002002002/20261204/abc123.html','<h2 class="detailed-title" id="title">{}</h2>'),
            ('https://ggzyfw.beijing.gov.cn/xtggtjcjjg/20261203/5811189.html','<div class="div-title">{}</div>'),
            ('https://ggzy.qingdao.gov.cn/webTransaction/Announcement/details?type=12&keyguid=12345','<p class="title_p">{}</p>')]:
            title='学校心理健康教育中心采购更正公告'
            html='<html><title>公共资源交易信息网</title><body>'+node.format(title)+'<article>采购项目编号：TEST-2026-0001<br>更正事项：采购文件</article></body></html>'
            with self.subTest(url=url):
                self.assertEqual(parse_document(html.encode(),url,'text/html')['title'],title)
                for special in (html.replace(node.format(title),node.format(title)*2),html.replace('采购项目编号','检索条件')):
                    self.assertNotEqual(parse_document(special.encode(),url,'text/html')['title'],title)

class ReviewedStage(unittest.TestCase):
    def test_same_content_retains_hold_and_does_not_reopen_cancelled_round(self):
        blocks=['# 2026年12月16日','**学校心理服务（取消已核）** 20 万元 [取消公告]('+EXAMPLE+')']
        first=import_blocks(blocks,[],NOW)
        first[0]['originReview']=dict(source=EXAMPLE,materialHash=first[0]['materialHash'],withdrawn=True,hold='采购取消')
        rows=import_blocks(blocks,first,NOW)
        self.assertIn('originReview',rows[0])
        data={'archiveProjects':[]}
        with tempfile.TemporaryDirectory() as folder:
            integrate(data,rows,[],Path(folder),NOW)
        row=data['archiveProjects'][0]
        self.assertEqual((row['amountEligible'],row['status'],row['reportedAmounts']),(False,'终止或废标',[]))
        blocks[1]=blocks[1].replace('取消已核','重新招标')
        self.assertNotIn('originReview',import_blocks(blocks,rows,NOW)[0])
