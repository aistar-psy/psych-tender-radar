from copy import deepcopy
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from radar.lot_review import attachment_items, parameter_items, table_items, review


HEADER = '序号 | 名称 | 数量(单位) | 单价(元) | 总价(元) | 规格型号/服务要求'
ROW = '4 | AI心理互动系统 | 2(套) | ￥105,000.00 | ￥210,000.00 | AI心理伙伴系统V1.0'
TITLE = '某中学智慧校园建设政府采购合同公告'
PDF = ('项目编码：\nAA-123456\n）项目\n合同包1（图书室）\n中标（成交）总价：90,000元\n'
       '、合同包\n2\n（人工智能 AI ⼼理平台）\n中标（成交）\n总价：\n385,000.00\n元\n'
       '合同包3（其他设备）\n中标（成交）总价：50,000元')


class TableReviewTests(unittest.TestCase):
    def test_explicit_package_and_separate_summed_field(self):
        text = ('分包号 | 包名称 | 项目基本情况 | 预算金额（元)\n'
                '1 | 教学仪器 | 详细 | 50000\n3 | 心理咨询设备 | 详细 | 538000\n'
                '采购预算金额：6,000,000元')
        row, = table_items(text, '市直学校教育装备采购')
        self.assertEqual((row['line'], row['kind'], row['lot'], row['amountYuan']),
                         (3, '分包预算', '分包号 3', 538000))

    def test_table_uses_independent_item_and_unit(self):
        row, = table_items(HEADER+'\n'+ROW, TITLE)
        self.assertEqual(row['quantity'], '2(套)')
        self.assertEqual(row['unitYuan'], 105000)
        self.assertEqual(row['amountYuan'], 210000)
        self.assertEqual(row['spec'], 'AI心理伙伴系统V1.0')
        self.assertEqual(row['kind'], '合同分项')
        self.assertEqual(row['headerLine'], 1)

    def test_item_budget_wan(self):
        row, = table_items('品目号 | 采购标的 | 品目预算（万元）\n2-1 | 心理沙盘 | 2.4', '采购公告')
        self.assertEqual(row['amountYuan'], 24000)

    def test_incomplete_or_disputed_values_not_estimated(self):
        for text in (ROW, HEADER+'\n'+ROW.replace('210,000', '213,000'),
                     HEADER+'\n'+ROW.replace('210,000', '210,000万元'),
                     HEADER+'\n'+ROW.replace('210,000', '210,00'),
                     HEADER+'\n'+ROW.replace('210,000.00', '***'),
                     HEADER+'\n'+ROW.replace('210,000.00', '-210,000.00'),
                     HEADER+'\n'+ROW+' | data',
                     HEADER+'\n其他公告\n'+ROW):
            with self.subTest(text=text):
                self.assertEqual(list(table_items(text, TITLE)), [])

    def test_never_assign_combined_names_or_supplier_evidence(self):
        for name in ('办公教学与心理咨询设备', '图书阅览室心理疏导室等房屋整体改造',
                     '学校劳技教室、心理室', '话剧社团心理健康中心', '采购中心理论计算',
                     '专业沙盘推演教学系统', '胃肠生物反馈', '心理咨询有限公司',
                     '心理设备联系人12345678901', '建设工程'):
            with self.subTest(name=name):
                self.assertEqual(list(table_items(HEADER+'\n'+ROW.replace('AI心理互动系统', name), TITLE)), [])

    def test_unit_price_alone_and_personal_data(self):
        row, = table_items('序号 | 标的名称 | 品牌 | 规格型号 | 数量 | 单价(元)\n'
                           '14 | 智能心理平台 | 品牌甲 | 电话12345678901 | 1 | 189800', '成交公告')
        self.assertEqual(row['unitYuan'], 189800)
        self.assertIsNone(row['amountYuan'])
        self.assertEqual(row['spec'], '品牌甲')

    def test_no_unsupported_budget_or_agent_fee(self):
        for header in ('采购预留金额（元）', '代理服务费金额（万元）', '履约保证金（元）', '品目预算'):
            self.assertEqual(list(table_items('序号 | 采购标的 | '+header+'\n1 | 心理咨询室 | 888888', '采购公告')), [])


class AttachmentReviewTests(unittest.TestCase):
    def test_explicit_project_lot_and_text_span(self):
        found, = attachment_items(PDF, 'AA-123456')
        self.assertEqual(found['lot'], '合同包 2')
        self.assertEqual(found['amountYuan'], 385000)
        self.assertEqual((found['line'], found['endLine']), (6, 12))

    def test_adjacent_lot_wrong_project_disputed_or_mixed(self):
        for text in (PDF.replace('AA-123456', 'AA-1234567'), PDF.replace('AA-123456', 'AA-123456-B'),
                     PDF.replace('385,000.00', '无'), PDF.replace('人工智能 AI ⼼理平台', '心理指导和话剧社团'),
                     PDF.replace('385,000.00', '385,000.00元 中标（成交）总价：20,000'),
                     PDF+'\n项目编号：ZZ-44444', PDF.replace('中标（成交）\n总价：', '代理服务费：')):
            self.assertEqual(list(attachment_items(text, 'AA-123456')), [])

    def test_parameter_location_and_scope(self):
        text = ('项目编码：AA-123456\n标的名称：\nAI\n心理互动系统\n序号\n技术参数与性能指标\n'
                '）需支持聊天历史回放；\n标的名称：其他设备\n序号\n技术参数\n需支持视频录制；')
        found, = parameter_items(text, 'AA-123456')
        self.assertEqual((found['item'], found['spec'], found['line']), ('AI心理互动系统', '需支持聊天历史回放', 7))
        self.assertIsNone(found['amountYuan'])
        self.assertEqual(list(parameter_items(text, 'AA-1234567')), [])


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root/'bodies').mkdir()
        self.row = dict(id='test', number='AA-123456', sourceUrl='https://example.com/notice',
                        sourceQuality='正文已取得', intelligenceType='心理采购', title=TITLE, fullTexts=[])

    def document(self, text, url=None, title=TITLE, kind='公告正文'):
        ref = dict(url=self.row['sourceUrl'] if url is None else url, title=title, kind=kind)
        raw = json.dumps(dict(ref, text=text)).encode()
        ref['path'] = 'bodies/'+hashlib.sha256(raw).hexdigest()+'.json'
        (self.root/ref['path']).write_bytes(raw)
        self.row['fullTexts'].append(ref)
        return ref

    def test_distinct_mirrors_never_multiply_prices_or_change_records(self):
        self.document(HEADER+'\n'+ROW+'\n'+ROW)
        self.document(HEADER+'\n'+ROW, kind='公开公告正文')
        self.document(HEADER+'\n'+ROW.replace('105,000', '15,000'), url='https://example.com/other')
        before = deepcopy(self.row)
        result = review([self.row], self.root)
        self.assertEqual(result['summary']['pricedLines'], 1)
        self.assertEqual(result['summary']['pricedRecords'], 1)
        self.assertEqual(before, self.row)

    def test_conflicts_and_corrections_are_quarantined(self):
        self.document(HEADER+'\n'+ROW)
        self.document(HEADER+'\n'+ROW.replace('105,000', '100,000').replace('210,000', '200,000'))
        self.assertEqual(review([self.row], self.root)['lines'], [])
        self.row['fullTexts'].pop()
        self.row['events'] = [{'type':'更正公告'}]
        result = review([self.row], self.root)
        self.assertEqual(result['summary']['pendingRecords'], 1)
        self.assertFalse(result['lines'])

    def test_rejects_unlinked_attachment_or_bad_digest(self):
        self.document(PDF, url='', title='中标结果公告', kind='公开附件')
        self.assertFalse(review([self.row], self.root)['lines'])
        ref = self.document(HEADER+'\n'+ROW)
        (self.root/ref['path']).write_text('tampered')
        result = review([self.row], self.root)
        self.assertEqual(result['summary']['invalidEvidence'], 1)
        self.assertFalse(result['lines'])

    def test_retains_precise_link_for_award_attachment(self):
        self.document('公告正文', url='https://example.com/result', title='中标结果公告')
        ref = self.document(PDF, url='', title='中标结果公告', kind='公开附件')
        found, = review([self.row], self.root)['lines']
        self.assertEqual(found['evidenceUrl'], 'https://example.com/result')
        self.assertEqual(found['evidencePath'], ref['path'])
