import hashlib
import json
import unittest
from scripts.sync_diary import verify, render
from radar.diary_intake import import_blocks
from radar.diary_comparison import compare_cards


class DiaryBrowserChecks(unittest.TestCase):
    def test_freshness_integrity_and_links(self):
        snapshot={'metadata':{'dates':['2026-12-14']},'content':{'blocks':[
            {'markdown':'# 2026年12月14日'},
            {'markdown':'**学校项目** [公告](https://example.org/notice/1) <script>alert(1)</script>'}]}}
        sha=hashlib.sha256(json.dumps(snapshot['content'],ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
        ack=dict(contentSha256=sha,complete=True,editions=1,cards=1,startedAt='2026-12-13T19:30:00Z')
        issues=verify(snapshot,ack,'2026-12-14')
        body=render(issues,'03:30')
        self.assertIn('href="https://example.org/notice/1"',body)
        self.assertNotIn('<script>alert',body)
        for overrides in [dict(complete=False),dict(cards=0),dict(contentSha256='abc'),dict(editions=2)]:
            with self.assertRaises(ValueError):verify(snapshot,dict(ack,**overrides),'2026-12-14')
        with self.assertRaises(ValueError):verify(snapshot,ack,'2026-12-15')

    def test_directory_leads_have_no_direct_notice_claim(self):
        url='https://m.bidcenter.com.cn/bidlist-4-0-0-1.html'
        now='2026-12-14T00:12:34+08:00'
        blocks=['# 2026年12月14日','**甲校心理测评** [转载]('+url+')']
        previous=import_blocks(blocks,[],now)
        previous[0]['id']='old'
        again=import_blocks(blocks,previous,now)
        self.assertEqual([r['id'] for r in again],['old'])
        records=[dict(title=title,group='学校',links=[url]) for title in ['甲校心理测评','乙校心理测评']]
        result=compare_cards(dict(checkedAt=now,count=2,records=records),again,
                             [dict(seed_id='old',project_id='archive')],now[:10])
        self.assertEqual(result['summary']['directory'],1)
        self.assertEqual(result['summary']['unmatched'],1)
        self.assertFalse(result['details'][0]['accepted'])

class DiaryAIReview(unittest.TestCase):
    def test_separate_reviewed_from_names_and_recheck_new_matches(self):
        from scripts.sync_diary import audit_ai_cards
        cards=dict(aiTotals=dict(ai=1,names=1,pending=0,cases=0,related=0),records=[
          dict(title='心理室设备',aiVerdict='清单或需求',aiBasis='清单列 AI 心理筛查',links=['https://example.org/notice']),
          dict(title='AI心理服务',aiVerdict='仅品名',aiBasis='仅见产品名称',links=['https://example.org/b']),
          dict(title='乙校心理健康智能体')])
        result=audit_ai_cards(cards)
        self.assertTrue(result['countsMatch'])
        self.assertEqual(result['counts']['ai'],1)
        self.assertEqual(result['flags'][0]['title'],'乙校心理健康智能体')
        cards['records'][0]['aiBasis']='不能证明 AI'
        cards['aiTotals']['ai']=99
        result=audit_ai_cards(cards)
        self.assertFalse(result['countsMatch'])
        self.assertEqual(len(result['flags']),2)
