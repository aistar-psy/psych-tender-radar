import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from radar.enrichment import awarded_suppliers, supplier_name
from radar.evidence_quality import repair_result_fields
from radar.intelligence import integrate

RESULT='https://jsggzy.jszwfw.gov.cn/jyxx/003004/003004006/20261211/example.html'
PORTAL='https://czju.suzhou.gov.cn/zfcg/html/project/example.shtml'
TITLE='学校驻校社工心理健康服务项目中标公告'
HEADER='序号 | 供应商名称 | 社会信用代码 | 供应商地址 | 评审总得分 | 中标/成交金额'
LINE='1 | 甲市社会工作服务中心 | 123456789012345678 | 甲市 | 98.56 | 50000元'
DATE='2026-12-14T16:00:00+08:00'


class Results(unittest.TestCase):
    def test_placeholder_never_groups_unrelated_notices(self):
        from radar.store import Store, key, safe_document_id, placeholder_identity
        from radar.analysis import project_number_text
        old=key('m.bidcenter.com.cn|点击查看')
        self.assertTrue(placeholder_identity(dict(id=old,sourceUrl='https://m.bidcenter.com.cn/news-1-1.html')))
        with TemporaryDirectory() as tmp:
            store=Store(Path(tmp)/'state.db')
            for marker in ('点击查看','登 录 后 查 看','****','JSZC-***-2026'):
                self.assertIsNone(project_number_text(marker))
                data=dict(project_number=marker)
                ids=set()
                for i in (1,2):
                    url=f'https://m.bidcenter.com.cn/news-1-{i}.html'
                    saved=store.save_document(url,data,'h','test')
                    self.assertEqual(saved,safe_document_id(url,data,old))
                    ids.add(saved)
                self.assertEqual(len(ids),2)
            store.db.close()

    def test_directory_never_proves_prior_match(self):
        from scripts.build_weekly_audit import reconcile
        for index in ['https://m.bidcenter.com.cn/zhaobiao/zbkeyw-69635-500000.html',
                      'https://320282.bidcenter.com.cn/bidlist-1-0-0-3-2.html']:
            old=dict(id='first',sourceUrl=RESULT,sourceLinks=[dict(url=index)])
            seed=dict(id='second',url=index)
            self.assertIsNone(reconcile([old],[seed])[0]['project_id'])
            self.assertEqual(reconcile([old],[dict(seed,url=RESULT)])[0]['project_id'],'first')

    def test_result_table_requires_value_row(self):
        for header in ('社会信用代码','统一社会信用代码','社会 信用 代码'):
            self.assertIsNone(supplier_name(header))
        blocks=[dict(kind='table_row',text=t,locator=f'html/table:1/row:{i}') for i,t in enumerate([HEADER,LINE])]
        self.assertFalse(awarded_suppliers(TITLE,blocks[:1],RESULT))
        self.assertFalse(awarded_suppliers('学校心理服务采购公告',blocks,RESULT))
        self.assertEqual([w['name'] for w in awarded_suppliers(TITLE,blocks,RESULT)],['甲市社会工作服务中心'])

    def test_repair_preserves_evidence_and_other_stages(self):
        path='bodies/'+'a'*64+'.json'
        row=dict(fullTexts=[dict(url=RESULT,path=path,kind='公告正文')],
                 events=[dict(url=RESULT,title=TITLE)],
                 winners=[dict(name='社会信用代码',url=RESULT,role='中标单位'),
                          dict(name='乙市服务中心',url='https://example.cn/2',role='合同供应商')])
        with TemporaryDirectory() as tmp:
            out=Path(tmp)
            (out/'bodies').mkdir()
            (out/path).write_text(json.dumps(dict(text='\n'.join([HEADER,LINE,HEADER,LINE,
                '1.采购人信息','采购包1、采购包2','单位名称：甲市教育局','2.代理机构','单位名称：甲市代理']))))
            self.assertTrue(repair_result_fields(row,out))
            self.assertFalse(repair_result_fields(row,out))
        self.assertEqual(row['buyer'],'甲市教育局')
        self.assertEqual([w['name'] for w in row['winners']],['乙市服务中心','甲市社会工作服务中心'])
        self.assertEqual(row['winners'][1]['text'],LINE)

    def test_timeline_cannot_overwrite_independent_result(self):
        seed=dict(id='daily',url=PORTAL,title='市教育局统采',firstDiscoveredAt=DATE,existingIds=['result'])
        base=dict(id='result',sourceUrl=RESULT,title=TITLE,number='JSZC-2026-003',publishedAt=DATE,
                  sourceQuality='正文已取得',amountEligible=True,amounts=[dict(type='成交',value=50000)],
                  events=[dict(type='中标公告',url=RESULT,title=TITLE)],fullTexts=[dict(kind='公告正文',url=RESULT,path='file')])
        for number in ['JSZC-2026-003','JSZC-2026-009',None]:
            row=copy.deepcopy(base)
            evidence=dict(url=PORTAL,validBody=True,text='采购意向与其他阶段',read_at=DATE,
                          analysis=dict(project_number=number,title='政府采购意向'))
            with TemporaryDirectory() as tmp:
                integrate(dict(archiveProjects=[row]),[seed],[evidence],Path(tmp),DATE)
            if number==base['number']:
                self.assertEqual(row['title'],TITLE)
                self.assertEqual(row['amounts'],base['amounts'])
                self.assertTrue(row['amountEligible'])
            else:
                self.assertFalse(row['amounts'])
                self.assertFalse(row['amountEligible'])
