"""Reject commercially masked excerpts even when site advertising is long."""
import hashlib,json,re
from pathlib import Path
from urllib.parse import urlsplit
from .fetch import canonical_url

AGGREGATORS=('bidcenter.com.cn','yfbzb.com','arrbid.com','lfzct.com','ixbang.com','yiliaozhaobiao.com','zhuangxiuzhaobiao.cn','xinxihuazhaobiao.com','yobest.cn','toubiaoke.cn','cgtb.cn','zhaobiaocn.com')

def masked_summary(text,url):
 host=urlsplit(url).hostname or ''
 if not any(host==h or host.endswith('.'+h) for h in AGGREGATORS):return False
 core=re.split(r'采购规模走势|潜在报名单位|潜在中标人|相关项目推荐|相关推荐',text,maxsplit=1)[0]
 member=bool(re.search(r'登录查看|点击查看|登录后|未点击登录|立即试用|会员|解锁',text))
 masked=bool(re.search(r'20\d[×＊*#]|×{2,}|(?:项目名称|采购单位|采购人|供应商)[^\n]{0,45}[×＊*#]{2,}|#\d*\s*(?:\||$)',core))
 return member and (masked or len(core.strip())<300)

def sanitize_public_evidence(data,out,now):
 out=Path(out);bad=set()
 for file in (out/'bodies').glob('*.json'):
  try:r=json.loads(file.read_text())
  except (OSError,ValueError):continue
  if masked_summary(r.get('text',''),r.get('url','')):bad.add('bodies/'+file.name)
 def clean(rows):
  demoted=0;changed=False
  for p in rows:
   for field in ('buyer','number'):
    if re.search(r'点击查看|登录查看|^[×＊*#\s]+$',str(p.get(field) or '')):p[field]=None;changed=True
   refs=p.get('fullTexts',[]);removed=[r for r in refs if r.get('path') in bad]
   if not removed:continue
   changed=True;p['fullTexts']=[r for r in refs if r.get('path') not in bad]
   if p['fullTexts']:continue
   demoted+=p.get('sourceQuality')=='正文已取得'
   p['sourceQuality']='摘要或掩码待核';p['detailStatus']='商业站页面含会员摘要或关键正文掩码，未作为详细正文；继续追查公开发布源'
   if p.get('intelligenceType')=='心理采购':p['intelligenceType']='待核线索'
   if not p.get('reportedAmounts'):p['reportedAmounts']=[{**a,'type':'转载披露（待核）'} for a in p.get('amounts',[])]
   p.update(amountEligible=False,amounts=[],winners=[],products=[],parameters=[],qualityCorrectedAt=now)
   p['amountScope']='转载披露待核，不计已核实心理采购金额'
   p['acquisition']={**p.get('acquisition',{}),'code':'content_unavailable','label':'摘要或掩码待核','reason':p['detailStatus']}
   p['gaps']=[g for g in p.get('gaps',[]) if g.get('name') not in ('公告正文','公告正文/采购阶段','详细正文')]+[{'name':'详细正文','status':'摘要或掩码待核','reason':p['detailStatus'],'url':p.get('sourceUrl')}]
  return demoted,changed
 archive_demoted,_=clean(data.get('archiveProjects',[]));history_demoted=0
 for run in data.get('runs',[]):
  if 'projects' in run:
   n,_=clean(run['projects']);history_demoted+=n;continue
  ref=run.get('projectsRef','')
  if not re.fullmatch(r'runs/[a-f0-9]{64}\.json',ref):continue
  try:rows=json.loads((out/ref).read_text())
  except (OSError,ValueError):continue
  n,changed=clean(rows);history_demoted+=n
  if changed:
   encoded=json.dumps(rows,ensure_ascii=False,separators=(',',':'));name='runs/'+hashlib.sha256(encoded.encode()).hexdigest()+'.json';(out/name).write_text(encoded);run['projectsRef']=name
 receipt={'maskedPublicBodies':len(bad),'archiveDemoted':archive_demoted,'historicalRowsDemoted':history_demoted,'correctedAt':now}
 data['bodyQualityAudit']=receipt
 from collections import Counter
 if data.get('intelligenceCoverage'):data['intelligenceCoverage']['types']=dict(Counter(p.get('intelligenceType','待核线索') for p in data.get('archiveProjects',[])))
 return receipt
