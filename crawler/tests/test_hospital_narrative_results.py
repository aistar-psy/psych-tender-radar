import unittest
from radar.documents import parse_document
from radar.analysis import analyze_document
from radar.enrichment import awarded_suppliers

URL='https://www.ahmhcentre.com/list_news/article/1813/19238.html'
TITLE='合肥市第四人民医院网络版心理测评系统采购结果公示'
BODY='合肥市第四人民医院于2026年11月27日进行了公开采购，共有3家单位参加了本次项目，分别为：1.合肥盛芮医疗器械有限公司2.上海旭洋科技服务中心3.上海瑾苏健康科技有限公司。中标单位为：合肥盛芮医疗器械有限公司，得分：89.67分特此公示。'

class HospitalResultTests(unittest.TestCase):
    def document(self):
        raw=f'<html><title>{TITLE}-公告公示-医院官网</title><div>健康园地 医疗设备</div><h1>公告公示</h1><div class="m_dycotent">{TITLE}</div><div class="m_fenleit">时间：2026/11/27 作者：adminsy</div><div id="m_main_body"><p>{BODY}</p><p>公示期：2026年11月27日至2026年11月29日</p></div><div class="m_shangxia">下一篇：生活垃圾清运服务采购公告</div></html>'
        return parse_document(raw.encode(),URL,'text/html')

    def test_official_container_and_publication_time(self):
        doc=self.document()
        self.assertEqual(doc['title'],TITLE)
        self.assertNotIn('生活垃圾',doc['text'])
        self.assertNotIn('健康园地',doc['text'])
        analysis=analyze_document(doc,URL,'2026-11-30T09:00:00+08:00')
        self.assertEqual(analysis['published_at'],'2026-11-27')

    def test_narrative_procurement_buyer(self):
        analysis=analyze_document(self.document(),URL,'2026-11-30T09:00:00+08:00')
        self.assertEqual(analysis['buyer'],'合肥市第四人民医院')
        self.assertEqual(analysis['notice_type'],'成交结果公告')
        self.assertTrue(analysis['is_procurement'])

    def test_explicit_winner_excludes_other_participants_and_score(self):
        doc=self.document()
        winners=awarded_suppliers(TITLE,doc['blocks'],URL)
        self.assertEqual([w['name'] for w in winners],['合肥盛芮医疗器械有限公司'])
        self.assertEqual(winners[0]['role'],'中标单位')
        self.assertEqual(winners[0]['url'],URL)

    def test_candidates_are_not_final_winners(self):
        doc=self.document()
        self.assertEqual(awarded_suppliers(TITLE.replace('采购结果公示','采购中标候选人公示'),doc['blocks'],URL),[])

    def test_non_hospital_time_is_not_promoted_from_body(self):
        doc=parse_document('<article><h1>学校心理设备采购公告</h1><p>项目编号：CG-1</p><p>服务时间：2026/11/27</p></article>'.encode(), 'https://example.org/n','text/html')
        self.assertIsNone(analyze_document(doc,'https://example.org/n','2026-11-30T09:00:00+08:00')['published_at'])


class IntermediarySelectionTests(unittest.TestCase):
    def blocks(self):
        return [
            {'text':'采购人 | 重庆市两江新区教育委员会','kind':'table_row','locator':'html/table:1/row:1'},
            {'text':'服务金额 | ￥488400.0元至￥498400.0元','kind':'table_row','locator':'html/table:1/row:2'},
            {'text':'中选机构名称 | 重庆华怡心辰心理咨询有限公司','kind':'table_row','locator':'html/table:1/row:3'},
            {'text':'中选金额 | ￥495400.0元','kind':'table_row','locator':'html/table:1/row:4'},
        ]

    def test_explicit_selection_result_and_amount(self):
        title='关于【2026—2027学年两江新区小学生心理健康专项服务】中选结果的公告'
        blocks=self.blocks();doc={'title':title,'text':'\n'.join(b['text'] for b in blocks),'blocks':blocks}
        analysis=analyze_document(doc,'https://example.gov.cn/result','2026-11-30T09:00:00+08:00')
        self.assertTrue(analysis['is_procurement'])
        self.assertEqual(analysis['notice_type'],'成交结果公告')
        self.assertEqual([(x['type'],x['value']) for x in analysis['amounts']],[('成交',495400)])
        found=awarded_suppliers(title,blocks,'https://example.gov.cn/result')
        self.assertEqual([(w['name'],w['role']) for w in found],[('重庆华怡心辰心理咨询有限公司','中选机构')])

    def test_open_selection_notice_cannot_assert_a_winner(self):
        title='关于为【小学生心理健康专项服务】公开选取机构的公告'
        self.assertEqual(awarded_suppliers(title,self.blocks(),'https://example.gov.cn/notice'),[])


class GeneralLibraryContextTests(unittest.TestCase):
    def test_general_library_genre_is_not_a_psychology_subpackage(self):
        from radar.relevance import assess_relevance
        row={'text':'通识类文献占65%，涵盖思想政治、党史文化、人文历史、美育心理、职业素养等通识读物。','locator':'table:1/row:2'}
        self.assertEqual(assess_relevance('某职业学院年度纸质图书采购合同公告',[row],body_available=True)['status'],'review_required')

    def test_explicit_psychology_readers_in_mixed_library_remain_related(self):
        from radar.relevance import assess_relevance
        rows=[{'text':'涵盖思想政治、美育心理、职业素养等通识读物。','locator':'table:1/row:2'},
              {'text':'单列采购心理健康成长读本200册，面向学生心理健康教育活动使用。','locator':'table:1/row:3'}]
        self.assertEqual(assess_relevance('某学校图书采购公告',rows,body_available=True)['status'],'related')


class SelectionSupplierIdentityTests(unittest.TestCase):
    def test_selection_supplier_name_alone_is_not_purchase_evidence(self):
        from radar.relevance import assess_relevance
        rows=[{'text':'采购内容 | 办公楼保洁服务','kind':'table_row','locator':'table:1/row:1'},
              {'text':'中选机构名称 | 某心理服务有限公司','kind':'table_row','locator':'table:1/row:2'}]
        self.assertEqual(assess_relevance('办公楼保洁服务中选结果公告',rows,body_available=True)['status'],'review_required')

    def test_multiline_selection_supplier_name_is_also_identity(self):
        from radar.relevance import assess_relevance
        rows=[{'text':'中选机构名称：','locator':'line:1'}, {'text':'某心理咨询服务中心','locator':'line:2'}]
        self.assertEqual(assess_relevance('办公楼保洁服务中选结果公告',rows,body_available=True)['status'],'review_required')


class AggregatorDirectoryTests(unittest.TestCase):
    def test_yfb_purchaser_and_topic_pages_are_discovery_only(self):
        from radar.candidate_urls import is_listing_url
        from radar.public_safety import public_project_exclusion
        for url in ('https://www.yfbzb.com/purchaser/90101.html','https://www.yfbzb.com/zbzt/177/8/','https://m.yfbzb.com/purchaser/90101.html'):
            with self.subTest(url=url):
                self.assertTrue(is_listing_url(url))
                self.assertEqual(public_project_exclusion({'sourceUrl':url,'title':'心理采购公告汇总'}),'source_directory')

    def test_yfb_actual_notice_route_remains_publishable(self):
        from radar.candidate_urls import is_listing_url
        url='https://www.yfbzb.com/inviteBid/detail/20261126_651410064.html'
        self.assertFalse(is_listing_url(url))


class NarrativeSupplierIdentityTests(unittest.TestCase):
    def test_narrative_winner_name_does_not_make_janitorial_purchase_psychology(self):
        from radar.relevance import assess_relevance
        title='某医院办公楼保洁服务采购结果公示'
        body='某医院于2026年11月27日进行了公开采购。中标单位为：某心理咨询有限公司，得分：89分。'
        rows=[{'text':body,'locator':'line:1'}]
        analysis=analyze_document({'title':title,'text':body,'blocks':rows},'https://example.org/result','2026-11-30T09:00:00+08:00')
        self.assertTrue(analysis['is_procurement'])
        self.assertEqual(assess_relevance(title,rows,body_available=True)['status'],'review_required')

    def test_multiline_narrative_winner_is_still_only_identity(self):
        from radar.relevance import assess_relevance
        rows=[{'text':'中标单位为：','locator':'line:1'}, {'text':'某心理咨询服务中心','locator':'line:2'}]
        self.assertEqual(assess_relevance('办公楼保洁服务采购结果公示',rows,body_available=True)['status'],'review_required')
