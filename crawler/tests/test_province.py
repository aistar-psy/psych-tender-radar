import json
import tempfile
import unittest
from pathlib import Path

from radar.province import enrich_provinces


class ProvinceTests(unittest.TestCase):
    def test_buyer_and_title(self):
        rows = [
            {'buyer': '张家港市教育局（机关）'},
            {'title': '【招标公告】长顺县教育局学生心理测评项目'},
            {'title': '（竞价）2026年辽宁科技大学心理健康信息化管理平台项目成交结果公告-辽宁科技-招标采购管理中心'},
            {'title': '贵州贵阳｜观山湖区学生心理服务', 'diaryDates': ['2026-12-12']},
            {'buyer': '海南藏族自治州教育局'},
            {'buyer': '新疆生产建设兵团第六师教育局'},
        ]
        self.assertEqual(enrich_provinces(rows), 6)
        self.assertEqual([r['province'] for r in rows], ['江苏', '贵州', '辽宁', '贵州', '青海', '新疆生产建设兵团'])
        self.assertIn('巡检标题地区', rows[3]['provinceEvidence'])
        self.assertEqual(enrich_provinces(rows), 0)

    def test_no_weak_sources_or_conflicts(self):
        rows = [
            {'title': '深圳市教育局心理培训', 'buyer': '南昌市教育局'},
            {'buyer': '上海路小学'}, {'buyer': '通州区教育局'}, {'buyer': '朝阳区民政局'},
            {'buyer': '四川美术学院'}, {'buyer': '北京大学深圳医院'},
            {'buyer': '北京大学哈尔滨附属医院'},
            {'title': '深圳市某学校中标供应商提供心理测评服务'},
            {'buyer': '北京师范大学', 'title': '北京师范大学珠海校区心理中心'},
            {'buyer': '香港大学'}, {'buyer': '澳门大学'}, {'buyer': '台湾师范大学'},
            {'title': '关于印发四川省心理健康教育行动计划的通知', 'buyer': '四川省教育厅'},
            {'title': '山东大学获奖', 'intelligenceType': '政策/应用观察'},
            {'title': '宁波市国际招标有限公司关于学生心理健康采购公告'},
            {'buyer': '北京市项目管理有限公司'},
            {'title': '北京市某公司中标上海市教育局心理健康服务'},
            {'sourceUrl': 'https://example.gov.cn/深圳市', 'winners': [{'name': '重庆市医疗公司'}]},
        ]
        self.assertEqual(enrich_provinces(rows), 0)
        self.assertTrue(all('provinceEvidence' not in r for r in rows))
        existing = {'province': '全国', 'buyer': '南昌市教育局'}
        self.assertEqual(enrich_provinces([existing]), 0)
        self.assertEqual(existing['province'], '全国')

    def test_buyer_block_only(self):
        with tempfile.TemporaryDirectory() as work:
            path = 'bodies/' + 'a' * 64 + '.json'
            file = Path(work, path)
            file.parent.mkdir()
            ref = {'path': path, 'url': 'https://example.gov.cn/123', 'kind': '公告正文'}
            def check(text, **fields):
                file.write_text(json.dumps({'url': ref['url'], 'text': text}))
                row = dict(sourceQuality='正文已取得', fullTexts=[ref])
                row.update(fields)
                enrich_provinces([row], directory=work)
                return row
            supplier = '2.采购代理机构信息\n名称：北京某公司\n地址：北京市丰台区\n中标人地址：江苏省常州市'
            buyer = '1.采购人信息\n名\n称：南开大学\n地　址：天津市南开区卫津路94号\n'
            result = check(buyer + supplier)
            self.assertEqual(result['province'], '天津')
            self.assertEqual(result['provinceEvidence'], '采购人地址含“天津市”')
            self.assertEqual(check('采购人地址：乌鲁木齐市某地')['province'], '新疆')
            self.assertEqual(check('重庆市南岸区某小学校（采购人）采购心理服务')['province'], '重庆')
            self.assertNotIn('province', check(supplier))
            self.assertNotIn('province', check(buyer, buyer='苏州市教育局'))
            self.assertNotIn('province', check(buyer, fullTexts=[dict(ref, kind='公开附件')]))
            self.assertNotIn('province', check(buyer, sourceQuality='待核'))
            self.assertNotIn('province', check(buyer, fullTexts=[dict(ref, url='https://example.org')]))
            self.assertNotIn('province', check('采购人信息\n采购代理机构\n地址：江苏省南京市'))
            self.assertNotIn('province', check('采购人信息\n名称：教育服务中心\n供应商名称：市医院\n地址：广东省深圳市'))
            self.assertNotIn('province', check(buyer, fullTexts=[None, dict(ref, path='../other.json')]))
