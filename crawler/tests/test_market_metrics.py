import copy
import json
from pathlib import Path
import tempfile
import unittest

from radar.market_metrics import annotate_market_exclusions, market_metrics, mixed_package, reconcile_contracts


def notice(**changes):
    return dict({
        'title': '附属中学校园心理安全服务采购邀请',
        'sourceQuality': '正文已取得',
        'intelligenceType': '心理采购',
        'number': 'J-FWCG-2026-045',
        'buyer': '西南交通大学',
        'amountEligible': True,
        'amounts': [{'type': '预算', 'value': 290000, 'currency': '元'}],
    }, **changes)


class MarketMetricsTests(unittest.TestCase):
    def _contract_pair(self, public):
        (public / 'bodies').mkdir(exist_ok=True)
        rows = []
        for i, title in enumerate(('心理咨询室改造工程政府采购合同公告', '心理咨询室改造工程履约验收公告')):
            url = 'https://school.example/' + str(i)
            path = f'bodies/{i}.json'
            doc = {'url': url, 'text': '一、合同编号：\nHT-府谷县-2026-00046\n二、合同名称：\n心理咨询室改造工程'}
            (public / path).write_text(json.dumps(doc))
            rows.append(notice(id=str(i), title=title, sourceUrl=url,
                               number='ZCSP-府谷县-2025-01800' if i == 0 else None,
                               fullTexts=[{'path': path, 'kind': '公告正文'}],
                               amounts=[{'type': '合同', 'value': 150810}]))
        return rows

    def test_acceptance_uses_full_contract_identifier_without_changing_source_fields(self):
        with tempfile.TemporaryDirectory() as folder:
            public = Path(folder)
            rows = self._contract_pair(public)
            self.assertEqual(reconcile_contracts(rows, public), 1)
            self.assertIsNone(rows[1]['number'])
            self.assertEqual(rows[1]['reconciledContractNumber'], 'HT-府谷县-2026-00046')
            self.assertEqual(market_metrics(rows)['amounts']['合同'], {'records': 1, 'yuan': 150810})
            again = copy.deepcopy(rows)
            reconcile_contracts(rows, public)
            self.assertEqual(rows, again)
            (public / 'bodies/1.json').unlink()
            self.assertEqual(reconcile_contracts(rows, public), 0)
            self.assertEqual(market_metrics(rows)['projects'], 2)

    def test_unmatched_lot_department_ambiguous_contract_or_unrelated_source_stay_separate(self):
        with tempfile.TemporaryDirectory() as folder:
            public = Path(folder)
            for reason in ('lot', 'buyer', 'attachment', 'other_url', 'contradictory_id', 'contract_name'):
                with self.subTest(reason=reason):
                    rows = self._contract_pair(public)
                    if reason == 'lot':
                        rows[0]['title'] += '（一标包）'
                        rows[1]['title'] += '（二标包）'
                    elif reason == 'buyer':
                        rows[1]['buyer'] += '附属中学'
                    elif reason == 'attachment':
                        rows[1]['fullTexts'][0]['kind'] = '采购附件'
                    elif reason == 'other_url':
                        rows[1]['sourceUrl'] = 'https://school.example/other'
                    elif reason == 'contradictory_id':
                        rows.append(dict(rows[0], number='ZCSP-府谷县-2025-01801'))
                    else:
                        file = public / 'bodies/1.json'
                        body = json.loads(file.read_text())
                        body['text'] = body['text'].replace('改造工程', '设备采购')
                        file.write_text(json.dumps(body))
                    self.assertEqual(reconcile_contracts(rows, public), 0)
                    self.assertNotIn('reconciledProjectNumber', rows[1])

    def test_same_project_on_different_sites_but_distinct_price_types(self):
        data = [
            notice(id='school', sourceUrl='https://school.example/a'),
            notice(id='mirror', sourceUrl='https://mirror.example/b', number='Ｊ－ＦＷＣＧ－２０２６－０４５',
                   amounts=[{'type': '预算', 'value': 29, 'currency': '万元'}]),
            notice(id='award', amounts=[{'type': '中标', 'value': 26.04, 'currency': '万元'}]),
            notice(id='contract', amounts=[{'type': '合同', 'value': 260400}]),
        ]
        original = copy.deepcopy(data)
        result = market_metrics(data)
        self.assertEqual(result['projects'], 1)
        self.assertEqual(result['eligibleProjects'], 1)
        self.assertEqual(result['amounts']['预算'], {'yuan': 290000, 'records': 1})
        self.assertEqual(result['amounts']['成交']['yuan'], 260400)
        self.assertEqual(result['amounts']['合同']['yuan'], 260400)
        self.assertEqual(data, original)

    def test_reused_number_and_distinct_chinese_lots_are_not_duplicates(self):
        rows = [notice(number='YXJS2026-ND-C001-品目一'), notice(number='YXJS2026-ND-C001-品目二'),
                notice(number='YXJS2026-ND-C001-品目二', buyer='另一家采购单位'),
                notice(title='心理咨询设备（第一包）'), notice(title='心理咨询设备（第二包）')]
        result = market_metrics(rows)
        self.assertEqual(result['projects'], 5)
        self.assertEqual(result['buyers'], 2)
        self.assertEqual(result['amounts']['预算']['records'], 5)

    def test_missing_or_masked_identifiers_do_not_merge_by_similar_titles(self):
        rows = [notice(id='a', number=None), notice(id='b', number=None),
                notice(id='c', buyer=None), notice(id='d', buyer='××学校'),
                notice(number='2026'), notice(number='2026')]
        result = market_metrics(rows)
        self.assertEqual(result['projects'], len(rows))
        self.assertEqual(result['buyers'], 1)

    def test_buyer_headers_and_trailing_contact_columns_are_not_distinct_buyers(self):
        rows = [notice(), notice(buyer='西南交通大学  地  址：某街道 联系人：采购办'),
                notice(buyer='采购 项目名称'), notice(buyer='地 址：某街道')]
        result = market_metrics(rows)
        self.assertEqual(result['buyers'], 1)
        self.assertEqual(result['projects'], 3)

    def test_partial_conflict_preserves_award_and_survives_week_filtering(self):
        rows = [notice(), notice(amounts=[{'type': '预算', 'value': 280000},
                                          {'type': '成交', 'value': 250000}])]
        expected = market_metrics(rows)
        self.assertEqual(expected['excludedConflicts'], 1)
        self.assertEqual(expected['amounts']['预算']['records'], 0)
        self.assertEqual(expected['amounts']['成交']['yuan'], 250000)
        annotate_market_exclusions(rows)
        self.assertEqual(expected, market_metrics(rows))
        for row in rows:
            self.assertEqual(market_metrics([row])['amounts']['预算']['records'], 0)
        once = copy.deepcopy(rows)
        annotate_market_exclusions(rows)
        self.assertEqual(once, rows)

    def test_unresolved_change_stops_same_project_across_weeks(self):
        for change in ('流标公告', '变更公告', '重新招标公告', '废标公告', '更正公告', '终止公告'):
            with self.subTest(change=change):
                rows = [notice(), notice(title='校园心理安全服务' + change, amounts=[], amountEligible=False)]
                self.assertEqual(market_metrics(rows)['eligibleProjects'], 0)
                annotate_market_exclusions(rows)
                self.assertEqual(market_metrics(rows[:1])['eligibleProjects'], 0)
                self.assertFalse(rows[0]['amountEligible'])

    def test_mixed_or_unattributed_price_is_kept_for_review(self):
        for row in [notice(title='高中部提升建设工程EPC总承包', matchEvidence=[{'text': '包含心理咨询室'}]),
                    notice(title='理化生、心理咨询室设备采购项目'),
                    notice(title='少队活动室、心理咨询室改造工程政府采购合同公告'),
                    notice(title='心理辅导室及少先队活动室设施采购项目'),
                    notice(title='社区功能室建设及心理健康教育中心维修改造及新生公寓粉刷'),
                    notice(title='校园文化及心理健康部室项目政府采购合同公告'),
                    notice(title='心理健康管理系统采购', products=[{'text': '人工智能体育课、心理系统、健康体检'}])]:
            self.assertTrue(mixed_package(row))
            annotate_market_exclusions([row])
            self.assertEqual(row['amounts'][0]['value'], 290000)
            self.assertFalse(row['amountEligible'])
            self.assertEqual(market_metrics([row])['projects'], 1)
        self.assertFalse(mixed_package(notice(title='中小学心理健康监测筛查与预警服务采购')))

    def test_unverified_and_adjacent_are_not_market_samples(self):
        rows = [notice(sourceQuality='搜索线索待核验'), notice(intelligenceType='待核线索'),
                notice(intelligenceType='政策/应用观察'), notice(intelligenceType='相邻需求')]
        result = market_metrics(rows)
        self.assertEqual((result['projects'], result['buyers'], result['eligibleProjects']), (0, 0, 0))

    def test_unsupported_currency_intention_and_unverified_prices_do_not_enter_totals(self):
        rows = [notice(title='学校心理咨询室建设采购意向'), notice(amountEligible=False),
                notice(amounts=[{'type': '预算', 'value': 8, 'currency': 'USD'},
                                {'type': '成交', 'value': 'NaN'}, {'type': '合同', 'value': 0}])]
        self.assertEqual(market_metrics(rows)['eligibleProjects'], 0)
