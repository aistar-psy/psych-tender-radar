import copy
import tempfile
import unittest
from pathlib import Path

from radar.diary_intake import import_blocks
from radar.intelligence import integrate, in_period, signal_type

NOW='2026-12-02T12:00:00+08:00'
BLOCKS=['# 2026年12月1日','### 待核线索',
        '- **某校心理咨询服务（待核）。** 报名已截止，原公告未核。[公告转载](https://e.example/notice/11)',
        '### 相邻需求',
        '- **某校学生谈心谈话分析模块。** 原文待核。[采购入口](https://s.example/notice/12)']

class IntelligenceTests(unittest.TestCase):
    def test_unverified_and_adjacent_and_expired_are_all_retained(self):
        rows=import_blocks(BLOCKS,[],NOW)
        self.assertEqual(len(rows),2)
        self.assertEqual({r['intelligenceType'] for r in rows},{'待核线索','相邻需求'})
        self.assertTrue(all(r['published_at'] is None for r in rows))

    def test_repeat_import_keeps_first_seen_and_does_not_fabricate_update(self):
        old=import_blocks(BLOCKS,[],NOW)
        new=import_blocks(BLOCKS,old,'2026-12-09T12:00:00+08:00')
        self.assertEqual([r['id'] for r in old],[r['id'] for r in new])
        self.assertEqual(new[0]['firstDiscoveredAt'],NOW)
        self.assertEqual(new[0]['importantUpdatedAt'],old[0]['importantUpdatedAt'])
        self.assertFalse(in_period(new[0],'2026-12-07','2026-12-13'))

    def test_changed_existing_notice_gets_update_date_not_new_identity(self):
        old=import_blocks(BLOCKS,[],NOW)
        changed=BLOCKS[:];changed[2]=changed[2].replace('报名已截止','报名延期至12月10日')
        new=import_blocks(changed,old,'2026-12-09T12:00:00+08:00')
        self.assertEqual(new[0]['id'],old[0]['id'])
        self.assertEqual(new[0]['firstDiscoveredAt'],NOW)
        self.assertTrue(in_period(new[0],'2026-12-07','2026-12-13'))

    def test_late_discovered_old_publication_and_unknown_date_are_visible(self):
        self.assertTrue(in_period({'publishedAt':'2026-10-12','firstDiscoveredAt':NOW},'2026-11-30','2026-12-06'))
        self.assertTrue(in_period({'publishedAt':None,'firstDiscoveredAt':NOW},'2026-11-30','2026-12-06'))
        self.assertFalse(in_period({'publishedAt':'2026-10-12'},'2026-11-30','2026-12-06'))

    def test_confirmed_psychology_remains_separate_from_unverified_money(self):
        snapshot={'archiveProjects':[],'runs':[]}
        rows=import_blocks(BLOCKS,[],NOW)
        with tempfile.TemporaryDirectory() as directory:
            integrate(snapshot,rows,[],Path(directory),NOW)
        self.assertEqual(len(snapshot['archiveProjects']),2)
        self.assertTrue(all(p['amountEligible'] is False for p in snapshot['archiveProjects']))
        self.assertEqual({signal_type(p) for p in snapshot['archiveProjects']},{'待核线索','相邻需求'})

    def test_body_is_written_only_for_independently_checked_public_evidence(self):
        rows=import_blocks(BLOCKS,[],NOW);url=rows[0]['url']
        evidence=[{'url':url,'validBody':True,'read_at':NOW,'sha256':'raw-sha',
                   'text':'项目名称：某校心理咨询服务。采购学生心理咨询和团体辅导服务。',
                   'analysis':{'title':'某校心理咨询服务采购公告','published_at':'2026-11-26','category':'教育核心','buyer':'某校','amounts':[]}}]
        with tempfile.TemporaryDirectory() as directory:
            data={'archiveProjects':[],'runs':[]};integrate(data,rows,evidence,Path(directory),NOW)
            p=next(p for p in data['archiveProjects'] if p['sourceUrl']==url)
            self.assertEqual(p['sourceQuality'],'正文已取得')
            self.assertEqual(p['intelligenceType'],'心理采购')
            self.assertTrue((Path(directory)/p['fullTexts'][0]['path']).exists())

    def test_title_qualification_or_broad_library_cannot_reintroduce_removed_rows(self):
        from radar.public_safety import public_project_exclusion
        p={'title':'乡村文艺展演合同','sourceUrl':'https://e.example/a','relevance':{'status':'review_required'}}
        self.assertEqual(public_project_exclusion(p),'psychology_evidence_missing')

    def test_repeated_integration_does_not_duplicate_or_relabel_old_versions(self):
        rows=import_blocks(BLOCKS,[],NOW)
        data={'archiveProjects':[],'runs':[{'id':'old','projects':[{'id':'oldp','keywordVersion':'V1.5'}]}]}
        with tempfile.TemporaryDirectory() as directory:
            integrate(data,rows,[],Path(directory),NOW)
            integrate(data,rows,[],Path(directory),'2026-12-03T12:00:00+08:00')
        self.assertEqual(len(data['archiveProjects']),2)
        self.assertEqual(data['runs'][0]['projects'][0]['keywordVersion'],'V1.5')

    def test_bare_publication_timestamp_must_follow_the_exact_notice_title(self):
        from radar.analysis import analyze_document
        title='社区心灵驿站心理测评系统采购询价公告'
        blocks=[{'text':title},{'text':'2026-11-26 15:01'},{'text':'采购心理测评系统。'}]
        a=analyze_document({'title':title,'blocks':blocks},'https://e.example/a',NOW)
        self.assertEqual(a['published_at'],'2026-11-26')
        blocks=[{'text':title},{'text':'报名截止时间：'},{'text':'2026-12-15 17:00'}]
        a=analyze_document({'title':title,'blocks':blocks},'https://e.example/a',NOW)
        self.assertIsNone(a['published_at'])

    def test_existing_known_notice_does_not_become_new_on_first_crosscheck(self):
        seed=import_blocks(BLOCKS,[],NOW)[0]
        p={'id':'old','sourceUrl':seed['url'],'title':'学校心理采购公告','sourceQuality':'正文已取得','publishedAt':'2026-10-01','acquisition':{'attemptedAt':'2026-10-02T09:00:00+08:00'}}
        with tempfile.TemporaryDirectory() as directory:
            data={'archiveProjects':[p]};integrate(data,[seed],[],Path(directory),NOW)
        self.assertEqual(p['firstDiscoveredAt'],'2026-10-02T09:00:00+08:00')
        self.assertFalse(in_period(p,'2026-11-30','2026-12-06'))

    def test_procurement_unit_name_is_not_confused_with_school_audience_or_agent(self):
        from radar.analysis import analyze_document
        rows=[{'text':s} for s in ['1.采购人信息','单位名称：连云港市大数据管理中心','2.采购代理机构信息','单位名称：连云港市公共资源交易中心']]
        a=analyze_document({'title':'直属学校校园心理健康服务采购公告','blocks':rows},'https://e.example/a',NOW)
        self.assertEqual(a['buyer'],'连云港市大数据管理中心')

    def test_source_link_changes_keep_identity_without_review_map(self):
        a=['# 2026年12月1日','- **某校心理服务。** [转载](https://e.example/a) · [原文](https://g.example/b)']
        old=import_blocks(a,[],NOW)
        new=import_blocks(['# 2026年12月2日','- **某校心理服务。** [原文](https://g.example/b)'],old,NOW)
        self.assertEqual(len(new),1)
        self.assertEqual(old[0]['id'],new[0]['id'])

    def test_shared_agent_homepage_cannot_merge_two_projects(self):
        rows=import_blocks(['# 2026年12月1日',
          '- **甲学校心理服务。** [代理官网](https://agent.example/) [公告甲](https://e.example/a)',
          '- **乙医院心理系统。** [代理官网](https://agent.example/) [公告乙](https://e.example/b)'],[],NOW)
        self.assertEqual(len(rows),2)
        self.assertEqual({r['url'] for r in rows},{'https://e.example/a','https://e.example/b'})
        with tempfile.TemporaryDirectory() as directory:
            data={'archiveProjects':[]};integrate(data,rows,[],Path(directory),NOW)
        self.assertEqual(len(data['archiveProjects']),2)

    def test_new_evidence_replaces_current_fields_and_retains_versions(self):
        seed=import_blocks(BLOCKS[:3],[],NOW)
        def proof(day,deadline,money,sha):
            return [{'url':seed[0]['url'],'validBody':True,'read_at':day,'sha256':sha,'text':'心理咨询服务采购。',
                'analysis':{'title':'某校心理咨询采购公告','published_at':day[:10],'deadline':deadline,'is_procurement':True,
                            'category':'教育核心','amounts':[{'type':'预算','value':money,'currency':'CNY'}]}}]
        data={'archiveProjects':[]}
        with tempfile.TemporaryDirectory() as directory:
            integrate(data,seed,proof(NOW,'2026-12-03',100000,'one'),Path(directory),NOW)
            later='2026-12-08T12:00:00+08:00'
            integrate(data,seed,proof(later,'2026-12-12',200000,'two'),Path(directory),later)
        p=data['archiveProjects'][0]
        self.assertEqual(p['deadline'],'2026-12-12')
        self.assertEqual(p['amounts'][0]['value'],200000)
        self.assertEqual(p['publishedAt'],'2026-12-08')
        self.assertEqual(p['importantUpdatedAt'],later)
        self.assertEqual(len(p['events']),2)

    def test_result_supplier_comes_from_actual_notice_not_diary(self):
        seed=import_blocks(BLOCKS[:3],[],NOW)
        proof={'url':seed[0]['url'],'validBody':True,'sha256':'winner','read_at':NOW,'text':'供应商名称：某心理科技有限公司。',
          'blocks':[{'text':'供应商名称：某心理科技有限公司','locator':'result:1'}],
          'analysis':{'title':'学校心理服务中标公告','notice_type':'中标公告','category':'教育核心'}}
        with tempfile.TemporaryDirectory() as directory:
            data={'archiveProjects':[]};integrate(data,seed,[proof],Path(directory),NOW)
        self.assertEqual(data['archiveProjects'][0]['winners'][0]['name'],'某心理科技有限公司')

    def test_reported_budget_is_visible_but_never_becomes_verified_amount(self):
        rows=import_blocks(['# 2026年12月1日','- **学校心理设备｜35万元（待核）。** [转载](https://e.example/a)'],[],NOW)
        with tempfile.TemporaryDirectory() as directory:
            data={'archiveProjects':[]};integrate(data,rows,[],Path(directory),NOW)
        p=data['archiveProjects'][0]
        self.assertEqual(p['reportedAmounts'][0]['value'],350000)
        self.assertEqual(p['amounts'],[])
        self.assertFalse(p['amountEligible'])

    def test_prior_compound_links_do_not_merge_or_crash_on_repeat(self):
        old=import_blocks(['# 2026年12月1日',
          '- **甲学校心理服务。** [公告](https://e.example/a)',
          '- **乙医院心理系统。** [公告](https://e.example/b)'],[],NOW)
        later='2026-12-03T12:00:00+08:00'
        new=import_blocks(['# 2026年12月2日','- **两项心理采购跟踪。** [甲](https://e.example/a) [乙](https://e.example/b)', '- **甲学校心理服务。** [公告](https://e.example/a)'],old,later)
        self.assertEqual({r['id'] for r in new},{r['id'] for r in old})
        self.assertTrue(all(r['firstDiscoveredAt']==NOW and r['importantUpdatedAt']==NOW for r in new))
        self.assertTrue(all('2026-12-02' in r['diaryDates'] for r in new))
