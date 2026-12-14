import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from radar.evidence_quality import sanitize_public_evidence, marketing_page
from radar.relevance import specialty_reason, assess_relevance


class SpecialtyTests(unittest.TestCase):
    def test_specific_disease_only_removed_even_when_line_wraps(self):
        for text in ('盆底生物反馈治疗仪', '生物反馈胃肠 动力仪', '生物反馈胃动力仪',
                     '功能性便秘生物反馈仪', '生物反馈神经肌肉刺激治疗仪'):
            with self.subTest(text=text):
                self.assertTrue(specialty_reason([text]))
        result = assess_relevance('采购项目', [{'text':'生物反馈胃动力仪'}], body_available=True)
        self.assertEqual(result['status'], 'review_required')

    def test_other_targets_in_the_same_package_veto_removal(self):
        for text in ('心理测评系统', '情绪调节平台', '学生心理咨询', '团体生物反馈仪',
                     '脑电生物反馈训练仪', '放松训练', '心育课程'):
            with self.subTest(text=text):
                self.assertIsNone(specialty_reason(['生物反馈胃肠动力仪',text]))
                self.assertIsNone(specialty_reason(['盆底生物反馈仪及'+text]))
        result = assess_relevance('采购项目', [{'text':'盆底生物反馈设备、心理辅导服务'}], body_available=True)
        self.assertEqual(result['status'], 'related')

    def test_drill_only_excluded_but_course_in_attachment_is_valid(self):
        self.assertTrue(specialty_reason(['数字化预案与沙盘推演教学系统']))
        self.assertIsNone(specialty_reason(['数字化预案与沙盘推演教学系统', '开发心\n理 危机预防与干预课程']))
        self.assertIsNone(specialty_reason(['社区心理沙盘游戏']))

    def test_keyword_never_proves_false_positive_without_context(self):
        self.assertIsNone(specialty_reason(['生物反馈仪教学设备']))
        self.assertIsNone(specialty_reason(['脑电生物反馈治疗仪']))
        self.assertIsNone(specialty_reason(['肌电生物反馈仪']))
        self.assertIsNone(specialty_reason([]))


class EvidenceRefreshTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.public = self.root/'publish'
        (self.root/'data').mkdir()
        (self.public/'bodies').mkdir(parents=True)
        (self.public/'runs').mkdir()

    def evidence(self, text, url='https://example.com/notice', kind='公告正文'):
        raw = json.dumps(dict(url=url,text=text,kind=kind)).encode()
        name = 'bodies/'+hashlib.sha256(raw).hexdigest()+'.json'
        (self.public/name).write_bytes(raw)
        return dict(path=name, url=url, kind=kind)

    def row(self, *refs):
        return dict(id='test',title='医疗设备采购',sourceUrl='https://example.com/notice',
                    sourceQuality='正文已取得',fullTexts=list(refs),intelligenceType='心理采购',
                    amounts=[{'type':'预算','value':200000}],amountEligible=True)

    def test_marketplace_is_not_notice_or_attachment_and_is_preserved_privately(self):
        ad = self.evidence('首页 招投标大数据 大数据商城', 'https://shuju.bidcenter.com.cn/', '公开附件')
        p = self.row(ad)
        p.update(intelligenceProvenance='curated_daily_public_links',sourceTrace=[ad])
        data = dict(archiveProjects=[p])
        receipt = sanitize_public_evidence(data,self.public,'test')
        self.assertEqual(receipt['marketingPublicBodies'], 1)
        self.assertEqual(receipt['archiveDemoted'], 1)
        self.assertEqual(p['intelligenceType'], '待核线索')
        self.assertEqual(p['sourceTrace'], [])
        self.assertEqual(p['fullTexts'], [])
        self.assertFalse(p['amountEligible'])
        self.assertEqual(p['amounts'], [])
        self.assertEqual(p['acquisition']['label'], '正文解析待补')
        self.assertTrue((self.root/'data/relevance-audit/specialty/test'/ad['path']).is_file())
        self.assertTrue((self.public/ad['path']).is_file())

    def test_marketplace_removed_even_when_genuine_notice_remains(self):
        ad = self.evidence('大数据商城 免费申请API接口 年度招标数量与趋势', 'https://m.bidcenter.com.cn/ad')
        real = self.evidence('采购标的 | 心理服务')
        p = self.row(ad,real)
        sanitize_public_evidence({'archiveProjects':[p]},self.public,'test')
        self.assertEqual(p['fullTexts'], [real])
        self.assertEqual(p['sourceQuality'], '正文已取得')
        self.assertFalse(marketing_page('免费申请API接口 大数据商城 年度招标数量与趋势 项目名称：心理设备', 'https://m.bidcenter.com.cn/notice/1'))

    def test_multidocument_positive_is_not_filtered_out(self):
        p = self.row(self.evidence('生物反馈胃动力仪'),self.evidence('生物反馈胃动力仪',kind='公开附件'),
                     self.evidence('需心理危机干预课程',kind='公开附件'))
        data = dict(archiveProjects=[p])
        sanitize_public_evidence(data,self.public,'test')
        self.assertEqual(len(data['archiveProjects']), 1)
        self.assertEqual(p['sourceQuality'], '正文已取得')

    def test_curated_disease_retained_but_removed_from_totals(self):
        p = self.row(self.evidence('生物反馈胃动力仪'))
        p['diaryDates']=['2026-12-13']
        data = dict(archiveProjects=[p])
        sanitize_public_evidence(data,self.public,'test')
        self.assertEqual(len(data['archiveProjects']), 1)
        self.assertEqual(p['intelligenceType'], '待核线索')
        self.assertFalse(p['amountEligible'])
        self.assertEqual(p['fullTexts'], [])

    def test_regular_record_removed_from_both_lists_and_audited_with_old_run_intact(self):
        p = self.row(self.evidence('生物反馈胃动力仪'))
        p['publishedAt']='2026-12-10'
        old = 'runs/'+('b'*64)+'.json'
        (self.public/old).write_text(json.dumps([p]))
        data = dict(archiveProjects=[p],runs=[{'projectsRef':old}],
                    yearRange={'start':'2025-12-15','end':'2026-12-14'},
                    relevanceAudit=dict(archiveRemoved=0,archiveAfter=1,historicalRowsRemoved=0,
                                        annualRemoved=0,reviewRows=[]))
        receipt = sanitize_public_evidence(data,self.public,'test')
        self.assertEqual(data['archiveProjects'], [])
        self.assertEqual(receipt['specialtyHistoryRemoved'], 1)
        self.assertEqual(data['relevanceAudit']['annualRemoved'], 1)
        self.assertEqual(data['runs'][0]['projectCount'], 0)
        self.assertNotEqual(data['runs'][0]['projectsRef'],old)
        self.assertTrue((self.public/old).is_file())
        self.assertTrue((self.root/'data/relevance-audit/specialty/test/records.json').is_file())


class IncidentalUseTests(unittest.TestCase):
    EXAMPLES = [
        ('小学保安服务成交公告', '外貌端正心理健康无精神病记录，品行端正。'),
        ('医院安保服务项目', '服务要求：身体健康相貌端正 ，心理健康 ，仪表大方，无传染性疾病。'),
        ('医院物业服务', '办公楼、门急诊楼、住院病房和心理服务中心及司法鉴定所。'),
        ('学院部分楼宇物业服务', '商业街一二号楼、心理健康中心和卫生所的物业服务及校园室外环境卫生。'),
        ('学校物业服务更正公告', '文创园、实境课堂、心理咨询中心、快递中心等区域。'),
        ('养老上门服务更正公告', '具有人社部门颁发的心理咨询师证书，每有1个得0.5分。'),
        ('养老援助服务更正公告', '持有社会工作师、心理咨询师证书的，满足一项得1分。'),
        ('社区服务成交公告', '1 | 某心理发展中心 | 000000000000000000 | 99分 | 325000元'),
        ('改造工程设计', '满足使用者的功能需求和心理需求。室内设计需完整。'),
        ('学校提升改造设计', '使建筑形态主动响应学习与心理需求，实现教育功能。'),
        ('学校标牌系统更正公告', '采购文件修改为“不含定制心理沙盘套装，定制实木陈列柜置物架”。'),
    ]

    def test_incidental_mentions_are_not_independent_purchase_evidence(self):
        for title, text in self.EXAMPLES:
            with self.subTest(text=text):
                result = assess_relevance(title,[{'text':text}],body_available=True)
                self.assertEqual(result['status'],'review_required')

    def test_preserve_psychology_components_next_to_non_purchase_clause(self):
        for title, text in self.EXAMPLES:
            with self.subTest(text=text):
                result = assess_relevance(title,[{'text':text+'另设心理咨询室，配备智能心理测评系统。'}],
                                          body_available=True)
                self.assertEqual(result['status'],'related')

    def test_cached_records_rechecked_beyond_old_excerpts(self):
        with TemporaryDirectory() as tmp:
            public = Path(tmp)
            (public/'bodies').mkdir()
            def project(title, text):
                raw = json.dumps({'url':'https://example.com/notice','text':text}).encode()
                path = 'bodies/'+hashlib.sha256(raw).hexdigest()+'.json'
                (public/path).write_bytes(raw)
                return dict(title=title, sourceUrl='https://example.com/notice',
                            sourceQuality='正文已取得',fullTexts=[{'path':path}],
                            relevance={'status':'related','evidence':[{'term':'心理'}]},
                            intelligenceType='心理采购',amountEligible=True)
            records = [project(t,s) for t,s in self.EXAMPLES]
            good = project('综合采购', '计划不含定制心理沙盘。另购心理危机培训服务。')
            adj = project('学校社工服务项目', '社工应根据儿童的生理、心理特点开展工作。')
            records.extend([good,adj])
            data = {'archiveProjects':records}
            sanitize_public_evidence(data,public,'test')
            self.assertEqual(data['archiveProjects'],[good,adj])
            self.assertEqual(good['intelligenceType'],'心理采购')
            self.assertEqual(adj['intelligenceType'],'相邻需求')
            self.assertFalse(adj['amountEligible'])
