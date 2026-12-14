import tempfile
import unittest
from pathlib import Path

from radar.analysis import project_number_text, analyze_document
from radar.fetch import canonical_url
from radar.intelligence import integrate
from radar.recovery import recovery_queue
from radar.relevance import assess_relevance
from radar.snapshot_metrics import attach_metrics
from radar.web_export import restore_discoveries
from scripts.recovery_report import display_amount

NOW = '2026-12-14T09:00:00+08:00'
PAST = '2026-12-07T09:00:00+08:00'
URL = 'https://example.org/#/publish/1'


class Review(unittest.TestCase):
    def test_directory_cannot_supply_a_project_and_own_heading_wins(self):
        from radar.candidate_urls import is_listing_url
        from radar.evidence_quality import notice_heading
        self.assertTrue(is_listing_url('https://www.bidcenter.com.cn/luyinbi/'))
        self.assertFalse(is_listing_url('https://www.bidcenter.com.cn/news-454301668-4.html'))
        self.assertEqual(notice_heading('采购管理处\n某校心理测评采购\n成交结果公告\n下一篇：心理设备采购公告'), '某校心理测评采购成交结果公告')
        self.assertEqual(notice_heading('项目名称 :2026年市直学校教育装备采购\n第三包 | 心理咨询'), '2026年市直学校教育装备采购')
    def test_original_extraction_requires_same_body_and_url(self):
        import json
        from radar.extraction_history import preserve_versions
        ref=dict(url=URL,sha256='0'*64)
        row=dict(sourceQuality='正文已取得',keywordVersion='V1.5',fullTexts=[ref])
        current=dict(row,keywordVersion='V1.7',fullTexts=[ref,dict(ref,sha256='1'*64),dict(ref,url=URL+'2')])
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)/'data/weekly/20261026'
            folder.mkdir(parents=True)
            (folder/'before.js').write_text('window.RADAR_DATA='+json.dumps({'archiveProjects':[row]})+';')
            preserve_versions({'archiveProjects':[current]},directory)
        self.assertEqual([r['extractionVersion'] for r in current['fullTexts']],['V1.5','V1.7','V1.7'])
        self.assertEqual(current['keywordVersion'],'V1.7')
    def test_education_only_counts_verified_purchases_under_same_rules(self):
        from radar.snapshot_metrics import education_metrics
        sample=dict(sourceQuality='正文已取得',category='教育核心',intelligenceType='心理采购',
                    amountEligible=True,title='某校心理测评',amounts=[dict(type='预算',value=800)])
        rows=[sample,dict(sample,intelligenceType='相邻需求'),dict(sample,category='其他心理'),
              dict(sample,title='学生发展支持系统、心理关爱系统采购')]
        result=education_metrics(rows)
        self.assertEqual(result['projects'],2)
        self.assertEqual(result['amounts']['预算'],{'yuan':800,'records':1})
    def test_fallback_counts_unique_today_and_rotates_prior_sites(self):
        from scripts.prepare_index_fallback import remainder
        plan=[dict(id=str(i),source_id=str(i),domain='site.test',atom_id='A.003',
                   start='2026-11-30',end='2026-12-14',recipe_sha256='same') for i in range(4)]
        today=dict(plan[0],status='irrelevant_results')
        old=dict(plan[1],status='executed_index',end='2026-12-07',id='old')
        other=dict(plan[2],status='ok',recipe_sha256='different')
        self.assertEqual(remainder(plan,[today,today,old,other],3,'weekly'),plan[2:])

    def test_document_routes_and_pdf_page_anchors(self):
        self.assertNotEqual(canonical_url(URL), canonical_url(URL+'2'))
        self.assertEqual(canonical_url('https://example.org/p.pdf#page=2'), 'https://example.org/p.pdf')

    def test_recovery_uses_all_scope_dates(self):
        pending=[dict(id=str(i),title='服务项目',sourceUrl=URL+str(i),**kw) for i,kw in enumerate([
            {'importantUpdatedAt':NOW}, {'firstDiscoveredAt':NOW}, {'events':[{'publishedAt':PAST}]},
            {'firstDiscoveredAt':NOW,'sourceQuality':'正文已取得','publishedAt':NOW}, {}])]
        data={'yearRange':{'start':'2026-12-07','end':'2026-12-14'},'archiveProjects':pending,
              'weekRange':{'start':'2026-12-14','end':'2026-12-14'}}
        attach_metrics(data)
        self.assertEqual(data['marketMetrics']['week']['reasons'],{'event':1,'discovery':1,'update':1})
        self.assertEqual(data['marketMetrics']['previousWeek']['reasons']['event'],1)
        self.assertEqual(len(recovery_queue(data)),3)

    def test_discovery_is_not_date_of_cache_replay(self):
        old={'builtAt':PAST,'archiveProjects':[{'sourceUrl':URL}]}
        rows=[{'sourceUrl':URL},{'sourceUrl':URL+'2'}]
        restore_discoveries(rows,old,{URL:NOW,URL+'2':NOW},NOW)
        self.assertNotIn('firstDiscoveredAt',rows[0])
        self.assertEqual(rows[1]['firstDiscoveredAt'],NOW)
        self.assertIsNone(rows[1].get('publishedAt'))

    def test_two_school_lots_on_same_page_have_no_shared_amount(self):
        seeds=[dict(id=str(i),url=URL,title=f'第{i}小学驻校社工服务',
                    firstDiscoveredAt=PAST,sharedSource=True) for i in (1,2)]
        receipt={URL:{'status':'failed','error_type':'TimeoutError'}}
        data={'archiveProjects':[]}
        with tempfile.TemporaryDirectory() as d:
            for _ in range(2):
                integrate(data,seeds,[],Path(d),NOW,receipts=receipt)
        self.assertEqual(len(data['archiveProjects']),2)
        for row in data['archiveProjects']:
            self.assertFalse(row['amountEligible'])
            self.assertEqual(row['acquisition']['code'],'connection_failed')

    def test_layout_only_change_does_not_refresh_the_week(self):
        seed=dict(id='test',url=URL,title='某校心理咨询采购公告',firstDiscoveredAt=PAST)
        data={'archiveProjects':[]}
        with tempfile.TemporaryDirectory() as d:
            for time in [PAST,NOW]:
                evidence=dict(url=URL,validBody=True,sha256=time,text=seed['title'],
                              analysis={'title':seed['title'],'published_at':'2026-12-06',
                                        'notice_type':'采购公告','is_procurement':True})
                integrate(data,[seed],[evidence],Path(d),time)
        self.assertNotEqual(data['archiveProjects'][0].get('importantUpdatedAt'),NOW)

    def test_nonpsychological_word_boundaries(self):
        for text in ['化学与生物学交叉研究中心理论计算机时采购','负责工资、福利、食宿、交通、人身安全、心理健康等事项']:
            self.assertEqual(assess_relevance(text,[],body_available=True)['status'],'review_required')
        self.assertEqual(assess_relevance('初中心理健康课程',[],body_available=True)['status'],'related')

    def test_money_units_and_spurious_project_numbers(self):
        self.assertIsNone(project_number_text('发布时间：'))
        self.assertEqual(display_amount({'type':'成交','value':10,'currency':'万元'}),'成交 10.00 万元')
        self.assertEqual(display_amount({'type':'成交','value':100000}),'成交 10.00 万元')

    def test_title_overrides_footer(self):
        for title,expected in [('某大学心理测评平台结果公告','成交结果公告'),('某大学心理测评平台磋商公告','磋商公告')]:
            result=analyze_document({'title':title,'blocks':[{'text':'供应商名称：某公司。页面导航 更正公告','locator':'p1'}]}, URL, NOW)
            self.assertEqual(result['notice_type'],expected)
