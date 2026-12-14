import unittest
from radar.diary_comparison import compare_cards

DAY='2026-12-14'
URL='https://a.example.cn/notices/1234'
SEEDS=[dict(id=key,url=URL,title=title) for key,title in (
    ('1','甲校心理辅导（采购）'),('2','乙校心理辅导（结果）'))]
MATCHES=[dict(seed_id=s['id'],project_id='p'+s['id']) for s in SEEDS]


def make(title, links=None):
    return dict(checkedAt='2026-12-13T18:00:00Z',count=1,
                records=[dict(title=title,group='教育类',links=links if links is not None else [URL])])


class Cards(unittest.TestCase):
    def test_shared_link_needs_additional_evidence(self):
        out=compare_cards(make('甲校心理辅导'),SEEDS,MATCHES,DAY)
        self.assertEqual(out['summary']['distinguished'],1)
        self.assertEqual(out['details'][0]['accepted'],['1'])
        self.assertEqual(compare_cards(make('学校采购'),SEEDS,MATCHES,DAY)['summary']['ambiguous'],1)
        self.assertEqual(compare_cards(make('甲校心理辅导',[]),SEEDS,MATCHES,DAY)['summary']['unmatched'],1)

    def test_old_or_partial_snapshots_are_rejected(self):
        for invalid in [dict(count=349),dict(checkedAt='2026-12-12T14:00:00Z')]:
            with self.assertRaises(ValueError):
                compare_cards(dict(make('甲校心理辅导'),**invalid),SEEDS,MATCHES,DAY)
        self.assertIsNone(compare_cards(None,SEEDS,MATCHES,DAY))

    def test_import_without_a_valid_project_is_not_a_match(self):
        self.assertEqual(compare_cards(make('甲校心理辅导'),SEEDS,[],DAY)['summary']['unmatched'],1)
