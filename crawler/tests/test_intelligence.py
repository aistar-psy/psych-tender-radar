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
                            'category':'教育核心','products':[{'name':'测评设备','text':'数量'+str(money),'url':seed[0]['url']}], 'parameters':[{'text':'参数'+str(money),'url':seed[0]['url']}],'amounts':[{'type':'预算','value':money,'currency':'CNY'}]}}]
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
        self.assertEqual(p['products'][0]['text'],'数量200000')
        self.assertEqual(p['parameters'][0]['text'],'参数200000')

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

    def test_query_id_notice_is_identity_but_homepage_search_is_not(self):
        from radar.diary_intake import identity_url
        self.assertTrue(identity_url('https://www.gdjdjl.com/?p=8275'))
        self.assertFalse(identity_url('https://www.gdjdjl.com/?s=心理'))
        old=import_blocks(['# 2026年12月2日','- **建斌学校驻校社工。** [原公告](https://www.gdjdjl.com/?p=8275)'],[],NOW)
        new=import_blocks(['# 2026年12月7日','- **中山市建斌职业技术学校驻校社工更新。** [原公告](https://www.gdjdjl.com/?p=8275)'],old,'2026-12-07T09:00:00+08:00')
        self.assertEqual(len(new),1)
        self.assertEqual(new[0]['firstDiscoveredAt'],NOW)

    def test_ai_application_tag_does_not_demote_a_procurement_notice(self):
        from radar.diary_intake import kind
        self.assertEqual(kind('浙江杭州｜AI多模态生理心理检测设备（AI＋心理应用，竞价转载待核）'),'待核线索')
        self.assertEqual(kind('某大学多模态心理风险预警（高校心理；AI标签；应用参考）'),'政策/应用观察')
        self.assertEqual(kind('某校心理课堂案例（已开展课堂案例，非采购／招募）'),'政策/应用观察')

    def test_procurement_portal_is_not_notice_body_even_with_psychology_links(self):
        from radar.intelligence_evidence import collect
        from unittest.mock import patch
        import json,hashlib
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);base=root/'data/public-downloads/batch';base.mkdir(parents=True)
            body=b'<html><title>portal</title></html>';(base/'body.bin').write_bytes(body)
            (base/'manifest.json').write_text(json.dumps([{'url':'https://g.example/zyggzyw/','path':'body.bin','status':'ok','sha256':hashlib.sha256(body).hexdigest(),'read_at':NOW}]))
            doc={'title':'某市公共资源交易中心','text':'心理设备采购公告列表'*100,'blocks':[]}
            analysis={'title':doc['title'],'content_status':'available','is_procurement':True,'relevance':{'status':'related'}}
            with patch('radar.intelligence_evidence.parse_document',return_value=doc),patch('radar.intelligence_evidence.analyze_document',return_value=analysis):
                rows=collect(root,[{'url':'https://g.example/zyggzyw/'}])
        self.assertFalse(rows[0]['validBody'])
        self.assertFalse(rows[0]['readableBody'])
        self.assertEqual(rows[0]['rejectedReason'],'listing_or_portal')

    def test_previously_mistaken_portal_body_is_removed_without_deleting_lead(self):
        seed=import_blocks(BLOCKS[:3],[],NOW)[0];seed['existingIds']=['old']
        p={'id':'old','title':'心理设备线索','sourceUrl':seed['url'],'sourceQuality':'正文已取得','publishedAt':'2026-11-01',
           'fullTexts':[{'path':'bodies/old.json','url':seed['url']}],'events':[], 'amounts':[{'type':'预算','value':100000}], 'amountEligible':True}
        proof=[{'url':seed['url'],'validBody':False,'readableBody':False,'rejectedReason':'listing_or_portal'}]
        with tempfile.TemporaryDirectory() as directory:
            data={'archiveProjects':[p]};integrate(data,[seed],proof,Path(directory),NOW)
        self.assertEqual(len(data['archiveProjects']),1)
        self.assertEqual(p['fullTexts'],[])
        self.assertFalse(p['amountEligible'])
        self.assertNotEqual(p['sourceQuality'],'正文已取得')

    def test_verified_backfill_can_promote_previously_unverified_amount(self):
        seed=import_blocks(BLOCKS[:3],[],NOW)
        data={'archiveProjects':[]}
        proof={'url':seed[0]['url'],'validBody':True,'read_at':NOW,'sha256':'real-notice','text':'心理咨询采购服务',
          'analysis':{'title':'学校心理咨询采购公告','is_procurement':True,'notice_type':'采购公告','category':'教育核心',
                      'amounts':[{'type':'预算','value':100000,'currency':'CNY'}]}}
        with tempfile.TemporaryDirectory() as directory:
            integrate(data,seed,[],Path(directory),NOW)
            self.assertFalse(data['archiveProjects'][0]['amountEligible'])
            integrate(data,seed,[proof],Path(directory),NOW)
        self.assertTrue(data['archiveProjects'][0]['amountEligible'])
        self.assertNotIn('待核',data['archiveProjects'][0].get('amountScope',''))

    def test_full_export_rebuild_preserves_prior_discovery_and_evidence_version(self):
        seed=import_blocks(BLOCKS[:3],[],'2026-12-02T12:00:00+08:00')
        old={'id':seed[0]['id'],'sourceUrl':seed[0]['url'],'title':'学校心理咨询采购','sourceQuality':'搜索线索待核验','publishedAt':None,
             'firstDiscoveredAt':'2026-12-02T12:00:00+08:00','importantUpdatedAt':'2026-12-02T12:00:00+08:00','events':[],'fullTexts':[],'evidenceVersion':'prior-version'}
        rebuilt={'archiveProjects':[]}
        with tempfile.TemporaryDirectory() as directory:
            integrate(rebuilt,seed,[],Path(directory),'2026-12-07T12:00:00+08:00',previous={'archiveProjects':[old]})
        self.assertEqual(rebuilt['archiveProjects'][0]['firstDiscoveredAt'],old['firstDiscoveredAt'])
        self.assertEqual(rebuilt['archiveProjects'][0]['evidenceVersion'],'prior-version')
        self.assertEqual(rebuilt['intelligenceCoverage']['added'],0)

    def test_unreviewed_portal_cannot_become_market_project_after_cache_replay(self):
        from radar.public_safety import public_project_exclusion
        for url,title in [('https://e.example/','某集团首页'),('https://g.example/zyggzyw/','某市公共资源交易中心'),('https://e.example/projectDetail?id=1234','项目公告一览')]:
            with self.subTest(url=url):self.assertEqual(public_project_exclusion({'title':title,'sourceUrl':url,'relevance':{'status':'related'}}),'source_directory')
        self.assertIsNone(public_project_exclusion({'title':'学校心理咨询采购公告','sourceUrl':'https://e.example/?p=8275','relevance':{'status':'related'}}))

    def test_mixed_lab_and_psychology_total_is_not_psychology_market_amount(self):
        title='濉溪县理化生实验室心理咨询室设备采购公告'
        seed=import_blocks(['# 2026年12月1日','- **'+title+'。** [公告](https://e.example/mixed)'],[],NOW)
        proof={'url':seed[0]['url'],'validBody':True,'read_at':NOW,'sha256':'mixed','text':title,
          'analysis':{'title':title,'is_procurement':True,'notice_type':'采购公告','category':'教育核心','amounts':[{'type':'预算','value':100000,'currency':'CNY'}]}}
        with tempfile.TemporaryDirectory() as directory:
            data={'archiveProjects':[]};integrate(data,seed,[proof],Path(directory),NOW)
        self.assertFalse(data['archiveProjects'][0]['amountEligible'])

    def test_notice_backfill_sets_procurement_time_and_missing_identity_fields(self):
        seed=import_blocks(BLOCKS[:3],[],NOW);data={'archiveProjects':[]}
        proof={'url':seed[0]['url'],'validBody':True,'read_at':NOW,'sha256':'intent-fields','text':'预计采购时间：2027年01月',
          'blocks':[{'text':'预计采购时间：2027年01月'}],
          'analysis':{'title':'学校心理服务采购意向','published_at':'2026-12-01','is_procurement':True,'notice_type':'采购意向',
            'project_number':'TEST-2026-12','province':'江苏','buyer_type':'G端教育','category':'教育核心','amounts':[]}}
        with tempfile.TemporaryDirectory() as directory:
            integrate(data,seed,[],Path(directory),NOW);integrate(data,seed,[proof],Path(directory),NOW)
        p=data['archiveProjects'][0]
        self.assertEqual(p['procurementTime'],{'value':'2027-01','label':'预计采购月份'})
        self.assertEqual(p['number'],'TEST-2026-12');self.assertEqual(p['province'],'江苏');self.assertEqual(p['buyerType'],'G端教育')
        self.assertFalse(p['amountEligible'])

    def test_multi_notice_page_clears_stale_stage_fields_and_body_receipt(self):
        seed=import_blocks(BLOCKS[:3],[],NOW)[0];seed['aliases'].append('https://e.example/notice/other');seed['existingIds']=['old']
        p={'id':'old','title':'学校心理服务','sourceUrl':seed['url'],'sourceQuality':'正文已取得','publishedAt':'2026-11-01','deadline':'2026-11-30',
          'openingAt':'2026-11-30','events':[],'fullTexts':[],'amounts':[],'acquisition':{'code':'body_obtained','label':'正文已取得'}}
        proofs=[{'url':u,'validBody':True,'read_at':NOW,'sha256':str(i),'text':'学校心理采购服务','analysis':{'title':'学校心理采购公告','project_number':'TEST-PROJECT-2026-'+str(i),'is_procurement':True}} for i,u in enumerate(seed['aliases'])]
        with tempfile.TemporaryDirectory() as directory:integrate({'archiveProjects':[p]},[seed],proofs,Path(directory),NOW)
        self.assertEqual(p['intelligenceType'],'待核线索')
        self.assertNotEqual(p['acquisition']['label'],'正文已取得')
        self.assertIsNone(p['publishedAt']);self.assertIsNone(p['deadline']);self.assertIsNone(p['openingAt'])
