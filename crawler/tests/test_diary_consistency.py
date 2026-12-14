import copy
import unittest

from radar.diary_intake import import_blocks


FIRST = '2026-12-07T09:00:00+08:00'
LATER = '2026-12-14T09:00:00+08:00'
URL = 'https://notice.example/notice/100'


def batch(*entries):
    return ['# 2026年12月7日', *entries]


def entry(title, text='', url=URL):
    return f'**{title}。** {text}[来源]({url})'


class DiaryConsistencyTests(unittest.TestCase):
    def test_same_notice_can_have_two_lots_on_one_page(self):
        a = entry('甲学校驻校社工（标段一）', '预算10万元。')
        b = entry('乙学校驻校社工（标段二）', '预算20万元。')
        old = import_blocks(batch(a), [], FIRST)
        split = import_blocks(batch(b, a), old, LATER)
        self.assertEqual(len(split), 2)
        self.assertTrue(all(r['sharedSource'] and r['url'] == URL for r in split))
        by_title = {r['title']: r for r in split}
        self.assertEqual(by_title[old[0]['title']]['id'], old[0]['id'])
        self.assertEqual(by_title[old[0]['title']]['firstDiscoveredAt'], FIRST)
        self.assertEqual(sorted(r['reportedAmounts'][0]['value'] for r in split), [100000, 200000])
        repeated = import_blocks(batch(a, b), split, '2026-12-21T09:00:00+08:00')
        self.assertEqual({r['id']: r['importantUpdatedAt'] for r in repeated},
                         {r['id']: r['importantUpdatedAt'] for r in split})

    def test_distinct_examples_versus_duplicate_notice(self):
        rows = import_blocks(batch(entry('甲校心理机器人（已应用案例）'),
                                   entry('甲校情绪评估（已应用案例）'),
                                   entry('乙校心理访谈（应用实践）')), [], FIRST)
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(r['intelligenceType'] == '政策/应用观察' for r in rows))
        later = import_blocks(batch(entry('乙校心理访谈（应用实践）')), rows, LATER)
        self.assertEqual({r['id'] for r in later}, {r['id'] for r in rows})
        for label in ['原发案例', '应用研发参考', '实践案例']:
            self.assertEqual(import_blocks(batch(entry('某校（'+label+'）')), [], FIRST)[0]['intelligenceType'], '政策/应用观察')
        dup = import_blocks(batch(entry('某校心理中心设计'), entry('某校心理中心设计方案（比选）')), [], FIRST)
        self.assertEqual(len(dup), 1)

    def test_common_index_is_a_reference_and_cannot_override_split(self):
        a = entry('某校心理设备', url=URL+'a')
        b = entry('某校心理空间', url=URL+'b')
        original = import_blocks(batch(a, b), [], FIRST)
        compound = entry('两项采购意向') + f'[甲]({URL}a)[乙]({URL}b)'
        for content in [batch(compound, a, b), batch(a, b, compound)]:
            rows = import_blocks(content, original, LATER)
            self.assertEqual(len(rows), 2)
            for row in rows:
                self.assertNotIn(URL, row['aliases'])
                self.assertEqual(row['referenceLinks'], [URL])
                self.assertEqual(row['importantUpdatedAt'], FIRST)

    def test_presentation_changes_are_not_market_updates_but_budget_and_deadline_are(self):
        old = import_blocks(batch(entry('学校心理咨询', '预算 3 万元。报名截止时间为 12 月 10 日 09:00。')), [], FIRST)
        rewrite = batch(entry('学校心理咨询（转载）', '报名截至12月10日9：00，预算为30,000元。再次核对。'))
        unchanged = import_blocks(rewrite, old, LATER)
        self.assertEqual(unchanged[0]['importantUpdatedAt'], FIRST)
        self.assertEqual(unchanged[0]['lastObservedAt'], LATER)
        for replacement in ['30,001元', '12月11日9：00', '12月10日9：30', '已终止']:
            content = rewrite.copy()
            content[-1] = content[-1].replace('30,000元', replacement) if '元' in replacement else content[-1].replace('12月10日9：00', replacement)
            updated = import_blocks(content, old, LATER)[0]
            self.assertEqual(updated['importantUpdatedAt'], LATER)
            self.assertEqual(updated['firstDiscoveredAt'], FIRST)

    def test_older_snapshot_or_reversal_of_order_cannot_undo_newer_deadline(self):
        newest = batch(entry('学校心理咨询变更', '报名截止12月12日。'))
        older = ['# 2026年12月6日', entry('学校心理咨询', '报名截止12月10日。')]
        rows = import_blocks(older + newest, [], FIRST)
        self.assertEqual(rows[0]['title'], '学校心理咨询变更')
        later = import_blocks(older, rows, LATER)[0]
        self.assertEqual(later['title'], rows[0]['title'])
        self.assertEqual(later['reportedTimingNotes'], rows[0]['reportedTimingNotes'])
        self.assertEqual(later['importantUpdatedAt'], FIRST)

    def test_iso_deadline_change_and_reordered_old_edition(self):
        old = import_blocks(batch(entry('某校服务', '报名截止 2026-12-11 09:00。')), [], FIRST)
        changed = import_blocks(batch(entry('某校服务', '报名截止 2026-12-12 09:00。')), old, LATER)
        self.assertEqual(changed[0]['importantUpdatedAt'], LATER)
        self.assertTrue(any('2026-12-12' in t for t in changed[0]['reportedTimingNotes']))

    def test_single_application_case_reworded_in_a_later_edition_remains_one(self):
        old = import_blocks(batch(entry('甲校AI应用（实践案例）')), [], FIRST)
        new = import_blocks(['# 2026年12月14日',entry('甲校人工智能应用（实践案例）')], old, LATER)
        self.assertEqual(len(new), 1)
        self.assertEqual(new[0]['importantUpdatedAt'], FIRST)

    def test_instruction_blocks_are_not_diary_items(self):
        data = batch({'kind':'agent_instructions','markdown':entry('非数据块')})
        self.assertEqual(import_blocks(data, [], FIRST), [])

    def test_legacy_receipt_migration_preserves_unchanged_identity(self):
        prior = import_blocks(batch(entry('某校服务', '预算10万元。')), [], FIRST)
        legacy = copy.deepcopy(prior)
        legacy[0].pop('materialFacts', None)
        row = import_blocks(batch(entry('某校服务', '预算10万元。复查无变化。')), legacy, LATER)[0]
        self.assertEqual(row['importantUpdatedAt'], FIRST)
        changed = import_blocks(batch(entry('某校服务', '预算11万元。')), legacy, LATER)[0]
        self.assertEqual(changed['importantUpdatedAt'], LATER)
        self.assertEqual(changed['id'], prior[0]['id'])
