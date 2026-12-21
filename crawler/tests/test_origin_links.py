import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from radar.origin_links import candidates, public_target
from scripts.trace_public_sources import trace

BASE = 'https://example.org/tender/123'
TARGET='https://notice.example.gov.cn/portalDetails?infoId=-344250641a22a6817202cee&infoTypeCode=100702'
SOURCE={'url':BASE,'sha256':'f'*64}


class PublicOriginTests(unittest.TestCase):
    def test_navigation_widgets_are_not_public_documents(self):
        for route in ('/login?tenantId=1234567','/exposure/jiucuo.html?url=example',
                      '/EbpuAIRobotService/frame/pages/llm/intelligent_service?appguid=example'):
            self.assertFalse(public_target('https://example.org'+route))
        frame=dict(SOURCE,frame_links=[dict(url='/lygweb/',text='iframe 公告正文入口')])
        self.assertEqual(list(candidates({},frame)),[])

    def test_truncated_label_is_not_the_url(self):
        links=[dict(url=TARGET,text='http://notice.example.gov.cn/por...'),
               dict(url=TARGET,text='原始公告')]
        rows=list(candidates(dict(links=links),SOURCE))
        self.assertEqual([r['to_url'] for r in rows],[TARGET])
        self.assertEqual(rows[0]['kind'],'original_publication_candidate')
        self.assertEqual(rows[0]['evidence_sha256'],SOURCE['sha256'])

    def test_literal_pdf_and_brand_list_do_not_mix(self):
        pdf='https://storage.example.com/悦心小屋采购需求BJCG261126110626320.pdf'
        text='（品牌商品名单详见：https://example.gov.cn/mall/detail?noticeId=962649）\n附件下载： '+pdf
        rows=list(candidates(dict(text=text),SOURCE))
        self.assertEqual([(r['kind'],r['to_url']) for r in rows],[('public_attachment',pdf)])

    def test_article_title_or_carousel_is_not_a_download(self):
        doc={'title':'市公共资源交易中心','links':[
            dict(url='https://example.gov.cn/news/593244.html',text='市公共资源交易中心强化法定责任落实提升现场管理质效'),
            dict(url='https://example.com/inviteBid/detail/20261201_652954312.html',text='工业气体采购文件XJ126120100896',kind='attachment'),
            dict(url='https://example.org/upload/guide.pdf',text='操作手册',kind='attachment'),
            dict(url='https://example.gov.cn/news?id=112233',text='品牌商品名单详见'),
            dict(url='https://example.com/app/portal?download=1',text='APP下载',kind='attachment')]}
        self.assertEqual(list(candidates(doc,SOURCE)),[])

    def test_documents_and_extra_links(self):
        doc={'links':[dict(url='docs/file.docx',text='采购附件'),dict(url=TARGET,text='打开官方公告')]}
        extra=dict(SOURCE,frame_links=[dict(url='/frame?fileId=67',text='附件')])
        self.assertEqual([x['to_url'] for x in candidates(doc,extra)],
            ['https://example.org/tender/docs/file.docx',TARGET,'https://example.org/frame?fileId=67'])

    def test_verification_frame_not_saved_as_file(self):
        receipt=dict(SOURCE,frame_links=[{'url':'https://portal.example.com/captcha?abc=2'}])
        self.assertEqual(list(candidates({},receipt)),[])

    def test_unreadable_links_excluded(self):
        for u in ['https://www.example.com/login','https://www.example.com/',
                  'https://example.org/abc?accessCode=x','https://www.example.org/[链接]?id=123',
                  'http://127.0.0.1/a.pdf','file:///tmp/x.pdf','https://**.cn/docs.pdf',
                  'https://www.example.com/doc?X-Amz-Signature=x',
                  'https://qiye.qianlima.com//#/infoCenter/infoDetail/649259218/1/zhaobiao',
                  'https://example.org/#/doc?id=77353&token=secret']:
            with self.subTest(url=u):self.assertFalse(public_target(u))

    def test_scoped_run_preserves_globals_and_reports_each_case(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);folder=root/'data/public-downloads/1';folder.mkdir(parents=True)
            raw=('<html><title>某小学教学配套</title><body><article>'
                 '<a href="'+TARGET+'">https://notice.exam...</a></article></body></html>').encode()
            (folder/'ok.bin').write_bytes(raw)
            r=dict(SOURCE,status='ok',path='ok.bin',content_type='text/html',sha256=hashlib.sha256(raw).hexdigest())
            (folder/'manifest.json').write_text(json.dumps([r]))
            saved=root/'data/source-trace';saved.mkdir();(saved/'links.json').write_text('[]')
            out=root/'data/output'
            cases=[{'title':'same source','links':[BASE]},{'title':'missing','links':['https://example.org/other']}]
            result=trace(root,out,cases)
            self.assertEqual(result['cards'],2)
            self.assertEqual(result['by_card'],{'candidate_links':1,'unavailable':1})
            self.assertEqual(json.loads((out/'links.json').read_text())[0]['to_url'],TARGET)
            self.assertEqual((saved/'links.json').read_text(),'[]')
            self.assertFalse((saved/'fetch_queue.json').exists())
            with self.assertRaises(ValueError):trace(root,saved,cases)
