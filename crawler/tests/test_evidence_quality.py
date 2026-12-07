import json,tempfile,unittest,hashlib
from pathlib import Path
from radar.evidence_quality import masked_summary, sanitize_public_evidence

MASKED='编号 | 项目名称 | 采购需求概况\n1 | ×(杨舍镇)8所学校驻校社工心理健康服务项目 | ××《关于下发202×一校一社工通知》，为8所学校购买服务。\n采购规模走势 立即试用 点击查看 '+('登录查看 潜在中标人 立即试用 '*100)

class EvidenceQualityTests(unittest.TestCase):
 def test_advertising_cannot_inflate_masked_excerpt_into_full_notice(self):
  self.assertTrue(masked_summary(MASKED,'https://m.bidcenter.com.cn/news-2-457864905.html'))
  self.assertFalse(masked_summary('采购心理设备，尺寸1200×800毫米。'+('具体技术参数及采购需求。'*50),'https://m.bidcenter.com.cn/news-1-123.html'))
 def test_public_archive_and_history_demote_masked_body_but_keep_lead_and_link(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);(root/'bodies').mkdir();(root/'runs').mkdir();name='bodies/'+('a'*64)+'.json';(root/name).write_text(json.dumps({'url':'https://m.bidcenter.com.cn/news-2-457864905.html','text':MASKED}))
   p={'id':'one','title':'学校心理服务','sourceUrl':'https://m.bidcenter.com.cn/news-2-457864905.html','sourceQuality':'正文已取得','intelligenceType':'心理采购','fullTexts':[{'path':name,'url':'https://m.bidcenter.com.cn/news-2-457864905.html'}],'amounts':[{'type':'预算','value':1350000}],'amountEligible':True}
   old='runs/'+('b'*64)+'.json';(root/old).write_text(json.dumps([p]));data={'archiveProjects':[dict(p)],'runs':[{'id':'old','projectsRef':old}]}
   receipt=sanitize_public_evidence(data,root,'2026-12-07')
   self.assertEqual(data['archiveProjects'][0]['sourceUrl'],p['sourceUrl']);self.assertEqual(data['archiveProjects'][0]['intelligenceType'],'待核线索');self.assertFalse(data['archiveProjects'][0]['amountEligible']);self.assertEqual(data['archiveProjects'][0]['fullTexts'],[])
   self.assertEqual(receipt['archiveDemoted'],1);self.assertNotEqual(data['runs'][0]['projectsRef'],old)
