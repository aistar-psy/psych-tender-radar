import unittest
from unittest.mock import patch
from radar import keyword_scan
from radar.search_recipes import build_recipe_plan
from radar.keyword_scan import scheduled_plan

class KeywordScheduleTests(unittest.TestCase):
    def setUp(self):
        self.plan=build_recipe_plan([{'id':str(i),'domains':[f's{i}.example.org']} for i in range(135)],'2025-09-15','2026-09-14')
    def test_limited_budget_reaches_all_recipes_and_sources(self):
        rows=scheduled_plan(self.plan,0)
        self.assertEqual({x['source_id'] for x in rows[:135]},{str(i) for i in range(135)})
        self.assertEqual({x['recipe_id'] for x in rows[:192]},set('ABCDEF'))
        self.assertEqual({x['id'] for x in rows},{x['id'] for x in self.plan})
        self.assertEqual(len(rows),len(self.plan))
    def test_resume_advances_without_modifying_original_queries(self):
        first=scheduled_plan(self.plan,0)
        following=scheduled_plan(self.plan,192)
        self.assertEqual(following[0],first[192])
        self.assertEqual(following[-1],first[191])

    def test_failure_cutoff_resumes_each_lane_and_keeps_both_phase_receipts(self):
        sources=[{'id':str(i),'domains':[f's{i}.example.org']} for i in range(12)]
        # Use an in-memory journal. No live index or on-disk cursor is involved.
        saved={}
        failure={'provider':'none','status':'irrelevant_results','links':[]}
        with patch.object(keyword_scan,'load_catalog',return_value=sources), \
             patch.object(keyword_scan,'Fetcher'), \
             patch.object(keyword_scan,'discover',return_value=failure) as discover, \
             patch.object(keyword_scan,'load',side_effect=lambda path,default:saved.get(path.name,default)), \
             patch.object(keyword_scan,'write_json',side_effect=lambda path,data:saved.update({path.name:data})):
            for phase in ['weekly','annual_delta','weekly']:
                self.assertEqual(keyword_scan.run(192,phase=phase)['attempted_this_run'],3)
        self.assertEqual(discover.call_count,9)
        self.assertEqual(saved['keyword_progress-weekly.json']['attempted'],6)
        self.assertEqual(saved['keyword_progress-annual_delta.json']['attempted'],3)
        rows=next(v['executed_queries'] for k,v in saved.items() if k.endswith('_weekly_recipe_queries.json'))
        self.assertEqual(len({r['source_id'] for r in rows}),6)
        self.assertEqual({r['priority'] for r in rows[:3]}, {'weekly_core','weekly_service','rotation'})
        self.assertEqual({r['priority'] for r in rows[3:]}, {'weekly_core','weekly_service','rotation'})
