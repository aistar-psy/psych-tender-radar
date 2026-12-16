import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from datetime import datetime,timedelta,timezone
from tempfile import TemporaryDirectory

from radar.origin_lookup import identifiers
from radar.origin_routes import due,rotation,link_rounds,run_channels,run_index,retrieve_targets
from radar.origin_proof import review_source,apply_review
from scripts.trace_public_sources import trace

URL='https://p.example.org/notice/1234567'
ROW=dict(key='row',region='江苏',date=None,title='学校心理项目',core='心理辅导室建设',
         ids=['TEST-2026-01','TEST-2026-02'])
NOW=datetime(2026,12,16,tzinfo=timezone.utc)


class OriginRotation(TestCase):
    def test_identifiers_are_whole(self):
        self.assertEqual(identifiers('FJSX（WJ）2026–009－1号，FJSX(WJ)2026-009'),
                         ['FJSX(WJ)2026-009-1','FJSX(WJ)2026-009'])
        self.assertEqual(identifiers('NBJS【2026】-192 有别于 NBJS【2026】-185'),['NBJS【2026】-192'])
        self.assertEqual(identifiers('SZNX-CG-2026070、NXGZ2-26-11-524/H'),
                         ['SZNX-CG-2026070','NXGZ2-26-11-524/H'])

    def test_rotation_requires_execution(self):
        rows=[ROW,dict(ROW,key='other')]
        first=rotation(rows)
        self.assertEqual(first,rotation(rows,first))
        second=rotation(rows,[dict(first[0],executed_at=NOW.isoformat())])
        self.assertEqual(second[0]['case'],'other')
        self.assertIn('TEST-2026-02',second[1]['query'])
        self.assertTrue(all(not r['merge'] for r in link_rounds(rows)))
        self.assertEqual(2,len(link_rounds(rows)))

    def test_partial_and_nonfinal_reviews(self):
        def case(scope,age,status='verified'):
            return dict(ROW,review=dict(status=status,scope=scope,checkedAt=(NOW-timedelta(days=age)).isoformat()))
        rows=[case('中标已核',10),case('采购公告已核',7),case('单一来源公示已核',2),case('部分核实',1,'partial'),
              case('合同已核，数量待核',9),dict(ROW,review={'status':'verified','checkedAt':None})]
        queue=due(rows,NOW)
        self.assertEqual(len(queue),4)
        self.assertEqual(rows[1]['review']['status'],'verified')
        with TemporaryDirectory() as folder:
            root=Path(folder)
            self.assertEqual(trace(root,root/'local',queue)['cards'],4)

    @patch('subprocess.run')
    def test_exit_zero_without_receipt(self,run):
        run.return_value.returncode=0
        with TemporaryDirectory() as folder:
            log=run_channels(Path(folder),Path(folder))
            self.assertEqual(len(log),3)
            self.assertTrue(all(item['status']=='incomplete' for item in log.values()))

    @patch('radar.discovery.discover')
    def test_stop_failed_provider_and_keep_unattempted(self,search):
        search.return_value=dict(status='blocked',links=[])
        with TemporaryDirectory() as folder:
            p=Path(folder)
            stats=run_index(rotation([dict(ROW,key=str(i))for i in range(5)]),p,5)
            self.assertEqual(stats['attempted'],3)
            self.assertEqual(len((p/'external-search.jsonl').read_text().splitlines()),3)

    def test_one_hop_only(self):
        with TemporaryDirectory() as folder:
            p=Path(folder);(p/'trace').mkdir()
            (p/'trace/links.json').write_text(json.dumps([dict(to_url=url,kind='public_attachment')
                for url in [URL+'.pdf',URL+'.pdf',URL+'?token=abc','http://127.0.0.1/a']]))
            result=retrieve_targets(p,10,lambda r,sub:dict(status='failed'))
            self.assertEqual(result['attempted'],1)
            self.assertTrue((p/'linked-attachments/manifest.json').is_file())
            self.assertFalse((p/'linked-notices').exists())


class SourceProof(TestCase):
    def test_review_evidence_binding(self):
        facts=dict(phase='成交公告',title='心理设备',buyer='某学校',winner='示例供应商',yuan=84400,sha256='1'*64,note='核验')
        review=dict(source=URL,facts=facts,status='verified',scope='成交已核',materialHash='same')
        seed=dict(aliases=[URL],materialHash='same',originReview=review)
        doc=dict(url=URL,readableBody=True,sha256='1'*64,text='某学校 成交供应商 示例供应商 8.44万元')
        self.assertEqual(review_source(seed,{URL:doc}),doc)
        self.assertIsNone(review_source(seed,{URL:dict(doc,sha256='2'*64)}))
        self.assertIsNone(review_source(dict(seed,materialHash='new'),{URL:doc}))
        self.assertIsNone(review_source(dict(seed,sharedSource=True),{URL:doc}))
        self.assertIsNone(review_source(seed,{URL:dict(doc,text=doc['text'].replace('8.44','18.44'))}))
        p={'amountEligible':False}
        apply_review(p,seed,doc)
        self.assertFalse(p['amountEligible'])
        self.assertEqual(p['winners'][0]['name'],'示例供应商')
        facts['phase']='拟单一来源公示'
        self.assertIsNone(review_source(seed,{URL:doc}))
