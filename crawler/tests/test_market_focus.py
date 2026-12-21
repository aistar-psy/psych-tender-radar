from copy import deepcopy
import unittest

from radar.market_focus import market_focus


def notice(i, buyer='测试一中学', **changes):
    url = f'https://example.edu.cn/info/1001/{i}.htm'
    award = {'name': '明心科技有限公司', 'role': '中标单位', 'url': url,
             'text': '供应商名称：明心科技有限公司', 'locator': 'html/line:15'}
    row = dict(id=str(i), sourceQuality='正文已取得', intelligenceType='心理采购',
               buyer=buyer, number='EDU2026-01', category='教育核心',
               title='校园心理健康平台成交结果公告', sourceUrl=url, winners=[award],
               fullTexts=[{'kind': '公告正文', 'url': url}])
    row.update(changes)
    return row


class TestMarketFocus(unittest.TestCase):
    def test_one_project_per_number_and_lot(self):
        notices = [notice(1), notice(2), notice(3, title='校园心理健康平台采购公告')]
        notices[0]['winners'] *= 3
        notices.extend([notice(4, title='校园心理健康平台采购包2成交结果公告', category='其他心理'),
                        notice(5, number=None)])
        original = deepcopy(notices)
        report = market_focus(notices)
        self.assertEqual(original, notices)
        for key in ('buyers', 'suppliers'):
            self.assertEqual(len(report[key]), 1)
            self.assertEqual(report[key][0]['count'], 2)
            self.assertEqual(report[key][0]['education'], 1)
            self.assertEqual(set(report[key][0]), {'name', 'count', 'education', 'title', 'sourceUrl', 'id'})

    def test_no_weak_or_unverified_items(self):
        rows = [notice(1, buyer='某学校'), notice(2, buyer='代理机构有限公司'),
                notice(3, sourceQuality='待核验'), notice(4, intelligenceType='待核线索'),
                notice(5, intelligenceType='相邻需求'), notice(6, title='校园心理平台废标公告'),
                notice(7, sourceUrl='javascript:alert(1)'), notice(8, fullTexts=[]),
                notice(9, category='排除'), notice(10, buyer='西安市精神卫生中心',
                                             title='西安市精神卫生中心车辆租赁采购公告')]
        self.assertEqual(market_focus(rows), dict(buyers=[], suppliers=[], ai=[]))

    def test_only_same_result_role_name_and_evidence(self):
        for change in [{'role': '合同供应商'}, {'role': '中选机构'}, {'name': '代理机构有限公司'},
                       {'text': '采购代理机构：明心科技有限公司'}, {'text': '供应商名称：不同公司'},
                       {'url': 'https://other.example.org/1'}]:
            row = notice(1)
            row['winners'][0].update(change)
            self.assertFalse(market_focus([row])['suppliers'])
        for title in ('学校心理辅导室采购合同公告', '心理咨询室中标候选人公告',
                      '心理设备招标公告', '心理咨询室与物化生实验室成交结果公告'):
            self.assertFalse(market_focus([notice(1, title=title)])['suppliers'])

    def test_corresponding_award_not_tender_link(self):
        tender = notice(1, title='校园心理平台采购项目招标公告')
        award = notice(2)
        tender['events'] = [{'title': award['title'], 'url': award['sourceUrl']}]
        tender['winners'] = award['winners']
        self.assertFalse(market_focus([tender])['suppliers'])
        tender['fullTexts'].extend(award['fullTexts'])
        result = market_focus([tender])['suppliers'][0]
        self.assertEqual(result['sourceUrl'], award['sourceUrl'])
        self.assertEqual(result['id'], tender['id'])
        self.assertEqual(result['title'], award['title'])
        tender['events'].append({'title': '中标结果更正公告'})
        self.assertFalse(market_focus([tender])['suppliers'])

    def test_different_awards_pending_review(self):
        a, b = notice(1), notice(2)
        b['winners'][0].update(name='其他科技有限公司', text='供应商名称：其他科技有限公司')
        self.assertFalse(market_focus([a, b])['suppliers'])

    def test_ai_requires_direct_link(self):
        for title in ('人工智能心理学实验室设备系统采购进口产品采购公示', '心理服务平台（不含AI心理测评）采购',
                      '心理咨询室、AI循证教研录播教室设备采购公告', '人工智能医学院心理量表采购',
                      '心理健康中心AI打印机采购', '采购RAIN心理平台', '校园心理AI比选项目监理服务',
                      '基于大模型的学生发展支持系统、心理关爱系统采购公告'):
            self.assertFalse(market_focus([notice(1, title=title)])['ai'], title)
        for title in ('校园心理对话数字人项目采购公告', '青少年心理健康发展指导智能体建设项目',
                      '学生AI+心理健康平台', '青少年智能心理筛查与干预大模型开发与转化系统采购公告'):
            row = notice(1, title=title, number=None)
            result = market_focus([row, dict(row, id='2')])['ai']
            self.assertEqual(len(result), 1)
            self.assertEqual(result[0]['name'], title)
            self.assertEqual(result[0]['title'], row['buyer'])
            self.assertEqual(result[0]['count'], 1)

    def test_limit_and_order(self):
        rows = [notice(i, buyer=f'示例第{i}中学', title='AI心理辅导室采购公告') for i in range(22)]
        self.assertEqual(len(market_focus(rows)['buyers']), 10)
        self.assertEqual(len(market_focus(rows)['ai']), 10)
        self.assertEqual(market_focus(rows), market_focus(reversed(rows)))
