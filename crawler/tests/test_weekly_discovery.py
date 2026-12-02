import unittest
from datetime import datetime
from radar.weekly_discovery import build_weekly_plan

class WeeklyDiscoveryTests(unittest.TestCase):
    def test_incremental_core_for_each_source_precedes_annual_backfill(self):
        sources=[{'id':'one','domains':['one.example']},{'id':'two','domains':['two.example']}]
        p=build_weekly_plan(sources,datetime.fromisoformat('2026-12-02T09:00:00+08:00'))
        self.assertEqual([r['source_id'] for r in p['weekly_original'][:2]],['one','two'])
        self.assertTrue(all(r['recipe_id']=='A' and r['terms']==['心理健康'] for r in p['weekly_original'][:2]))
        self.assertEqual(p['weekly_original'][0]['start'],'2026-11-18')
        self.assertNotEqual(p['annual_delta'][0]['start'],p['weekly_original'][0]['start'])
        self.assertEqual({r['recipe_id'] for r in p['weekly_original']},set('ABCDEF'))
        self.assertTrue(all(r['status']=='not_executed' for r in p['weekly_original']))

    def test_cross_domain_and_adjacent_channels_cannot_count_as_site_completion(self):
        p=build_weekly_plan([{'id':'one','domains':['one.example']}],datetime.fromisoformat('2026-12-02T09:00:00+08:00'))
        self.assertTrue(p['regional_original'])
        self.assertTrue(all('site:' not in q['query'] for q in p['regional_original']))
        self.assertTrue(all(q['native_pagination_complete'] is False for q in p['regional_original']))
        self.assertTrue(all(q['channel']=='adjacent_discovery' and q['counts_as_original'] is False for q in p['adjacent']))

    def test_core_failure_cursor_can_rotate_to_untried_sources(self):
        from radar.weekly_discovery import weekly_schedule
        plan=build_weekly_plan([{'id':str(i),'domains':[str(i)+'.example']} for i in range(5)],datetime.fromisoformat('2026-12-02T09:00:00+08:00'))['weekly_original']
        first=weekly_schedule(plan,0,0)[:3]
        next_run=weekly_schedule(plan,0,3)[:2]
        self.assertEqual([q['source_id'] for q in first],['0','1','2'])
        self.assertEqual([q['source_id'] for q in next_run],['3','4'])

