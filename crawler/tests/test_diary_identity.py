import copy
import unittest

from radar.diary_intake import import_blocks

FIRST = '2026-12-10T09:00:00+08:00'
NEXT = '2026-12-17T09:00:00+08:00'
DAY = '# 2026年12月10日'
CHECK_DAY = '# 2026年12月16日'
URL = 'https://example.edu.cn/notice/100.html'
CHANGE = 'https://example.edu.cn/notice/101.html'


class DiaryIdentityTests(unittest.TestCase):
    def test_leading_case_label_and_shared_report(self):
        items = [f'**{name}（教育学院报道）。**【AI案例】教学展示。[报道]({URL})'
                 for name in ('甲小学心育平台', '乙中学心理健康课', '丙学校心育课')]
        old = import_blocks([DAY, *items], [], FIRST)
        self.assertEqual(len(old), 3)
        self.assertTrue(all(r['sharedSource'] and r['intelligenceType']=='政策/应用观察' for r in old))
        new = import_blocks([DAY, *reversed(items)], old, NEXT)
        self.assertEqual({r['id']: {**r, 'lastObservedAt': NEXT} for r in old}, {r['id']: r for r in new})
        ordinary = import_blocks([DAY, f'**某校采购。** 非【AI案例】。[公告]({URL})'], [], FIRST)
        self.assertEqual(ordinary[0]['intelligenceType'], '待核线索')

    def test_checkin_has_no_authority_over_project_facts(self):
        original = f'**某校心理筛查服务。** 预算85万元。[招标]({URL})'
        overview = f'**窗口复查。** 原公告[链接]({URL})，其他学校58万元，12月22日报名截止。'
        update = original + f'实际中标84万元。[中标公告]({CHANGE})'
        baseline = import_blocks([DAY, original], [], FIRST)
        for batch in ([DAY, update, CHECK_DAY, overview], [CHECK_DAY, overview, DAY, update]):
            result = import_blocks(batch, baseline, NEXT)
            self.assertEqual(len(result), 1)
            row = result[0]
            self.assertEqual(row['id'], baseline[0]['id'])
            self.assertEqual(row['firstDiscoveredAt'], FIRST)
            self.assertEqual(row['title'], '某校心理筛查服务')
            self.assertEqual(row['materialFacts']['amounts'], [840000, 850000])
            self.assertEqual(row['materialFacts']['times'], [])
            self.assertEqual(row['stageEvidence'], [CHANGE])
            self.assertEqual(row['diaryDates'], ['2026-12-10', '2026-12-16'])
            self.assertEqual(import_blocks(batch, result, NEXT), result)

    def test_bare_legacy_recap_requires_unambiguous_named_owner(self):
        original = f'**甲校咨询服务。** 预算35万元。[采购]({URL})'
        old = import_blocks([DAY, original, CHECK_DAY, f'**旧摘要。** 另一个项目85万元。[更正]({CHANGE})'], [], FIRST)
        legacy = old[1]
        legacy['title'] = '窗口复查'
        snapshot = copy.deepcopy(old)
        self.assertEqual(import_blocks([], old, NEXT), snapshot)
        batch = [DAY, original + f'[更正]({CHANGE})']
        merged = import_blocks(batch, old, NEXT)
        self.assertEqual(snapshot, old)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]['mergedDiaryIds'], [legacy['id']])
        self.assertEqual(merged[0]['materialFacts']['amounts'], [350000])
        self.assertEqual(merged, import_blocks(batch, merged, NEXT))
        legacy['existingIds'] = ['independent-project']
        self.assertEqual(len(import_blocks(batch, old, NEXT)), 2)

    def test_review_survives_roundup_only(self):
        item = f'**心理健康服务。** 预算15万元。[采购]({URL})'
        rows = import_blocks([DAY, item], [], FIRST)
        rows[0]['originReview'] = {'status': 'verified'}
        new = import_blocks([CHECK_DAY, f'**窗口复查。** 其他学校85万元。[采购]({URL})'], rows, NEXT)
        self.assertEqual(new[0]['originReview'], rows[0]['originReview'])
        self.assertEqual(new[0]['importantUpdatedAt'], FIRST)
        self.assertEqual(new[0]['lastObservedAt'], NEXT)
        self.assertEqual(rows[0]['diaryDates'], ['2026-12-10'])

    def test_mixed_standardization_reference_separates_without_new_market_signal(self):
        register = 'https://example.gov.cn/pilots/10.html'
        draft = 'https://example.org/draft.html'
        item = f'**甲市心理筛查。** 预算15万元。[采购]({URL})'
        support = ('**投标前先核对。** 乙城区的学校心理健康服务标准化试点具有参考价值，'
                   f'不能当作甲市招标要求。[试点清单]({register}) · [试点标准稿]({draft})')
        previous = import_blocks([DAY, item], [], FIRST)
        previous[0]['aliases'].extend([register, draft])
        snapshot = copy.deepcopy(previous)
        for blocks in ([DAY, item, support], [DAY, support, item]):
            rows = import_blocks(blocks,previous,NEXT)
            self.assertEqual(snapshot, previous)
            self.assertEqual(len(rows), 2)
            purchase = next(r for r in rows if r['id']==previous[0]['id'])
            policy = next(r for r in rows if r['id']!=previous[0]['id'])
            self.assertEqual(purchase['aliases'],[URL])
            self.assertEqual(purchase['materialFacts']['amounts'],[150000])
            self.assertEqual(policy['intelligenceType'],'政策/应用观察')
            self.assertTrue(policy['title'].startswith('乙城区｜'))
            self.assertEqual(policy['reportedAmounts'],[])
            self.assertEqual(policy['firstDiscoveredAt'],FIRST)
            self.assertEqual(policy['importantUpdatedAt'],FIRST)
            self.assertEqual(rows,import_blocks(blocks,rows,NEXT))
        ordinary = import_blocks([DAY, item+support],[],FIRST)
        self.assertEqual(len(ordinary),1)
        self.assertEqual(ordinary[0]['intelligenceType'],'待核线索')

    def test_reused_number_counterexample_is_removed_for_one_record_only(self):
        original = f'**中学驻校社工。** 项目编号XX-0035。[政府原公告]({URL})'
        mixed = f'{original} 编号复用，标的和代理均不同，不是驻校社工结果。[1月另一项目结果]({CHANGE})'
        legacy = import_blocks([DAY, original+f'[参考]({CHANGE})'],[],FIRST)
        saved = copy.deepcopy(legacy)
        fixed = import_blocks([DAY, mixed],legacy,NEXT)
        self.assertEqual(legacy,saved)
        self.assertEqual(fixed[0]['aliases'],[URL])
        self.assertEqual(fixed[0]['excludedAliases'],[CHANGE])
        self.assertEqual(fixed[0]['firstDiscoveredAt'],FIRST)
        self.assertEqual(import_blocks([DAY,mixed],fixed,NEXT),fixed)
        different = f'**批阅机租赁。** 项目编号XX-0035。[中标公告]({CHANGE})'
        other = import_blocks([DAY, different,original+f'[中标公告]({CHANGE})'],fixed,NEXT)
        self.assertEqual(len(other),2)
        by_url = {r['url']:r for r in other}
        self.assertEqual(by_url[URL]['aliases'],[URL])
        self.assertEqual(by_url[URL]['stageEvidence'],[])
        self.assertEqual(by_url[CHANGE]['stageEvidence'],[CHANGE])
