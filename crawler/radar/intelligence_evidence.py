"""Resolve selected public GET receipts, retaining failed/dynamic pages as gaps."""
import hashlib
import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
from .fetch import canonical_url
from .documents import parse_document
from .analysis import analyze_document
from .candidate_urls import is_listing_url
from .evidence_quality import masked_summary


def collect(root,seeds,projects=None):
    wanted={canonical_url(u) for s in seeds for u in s.get('aliases',[s['url']])}
    known_ids={i for s in seeds for i in s.get('existingIds',[])}
    wanted.update(canonical_url(p['sourceUrl']) for p in projects or [] if p['id'] in known_ids)
    chosen={}
    for folder in ('public-downloads','cloud-downloads'):
        for manifest in (root/'data'/folder).glob('*/manifest.json'):
            try:rows=json.loads(manifest.read_text())
            except (ValueError,OSError):continue
            if isinstance(rows,dict):rows=rows.get('results',[])
            for r in rows:
                if not isinstance(r,dict) or not r.get('url') or canonical_url(r['url']) not in wanted or r.get('status')!='ok':continue
                u=canonical_url(r['url']);old=chosen.get(u)
                if not old or str(r.get('read_at')or'')>str(old[0].get('read_at')or''):chosen[u]=(r,manifest.parent)
    results=[]
    for r,base in chosen.values():
        try:
            path=(base/r['path']).resolve()
            if not path.is_relative_to(base.resolve()):continue
            body=path.read_bytes()
            if hashlib.sha256(body).hexdigest()!=r['sha256']:continue
            doc=parse_document(body,r.get('final_url')or r['url'],r.get('content_type',''))
            analysis_now=datetime.fromisoformat(r['read_at'].replace('Z','+00:00')).astimezone(ZoneInfo('Asia/Shanghai')).isoformat()
            analysis=analyze_document(doc,r['url'],analysis_now)
        except (ValueError,OSError,KeyError):continue
        from .diary_intake import identity_url
        title=doc.get('title','')
        portal=not re.search(r'公告|公示|采购项目|意向|更正|中标|成交|询价|磋商|比选|需求',title) and bool(re.search(r'公共资源交易|招标采购办公室|招标采购管理中心|政府采购网',title))
        listing=not identity_url(r['url']) or portal or title.strip()=='项目公告一览' or is_listing_url(r['url']) or any(t in r['url'] for t in ['/zhongbiaodanweilist-','/sydwndbggs/','/industry/','/enterprise/','scjgj.beijing.gov.cn/bsfw/'])
        body=doc.get('text','')
        # A syndication page can return HTTP 200 but contain only a list of
        # recommended notices, or the verification/loading screen.
        if 'arrbid.com/' in r['url'] and not re.search(r'公告正文|项目概况|项目基本情况|采购人信息|合同主要信息|中标（成交）信息',body):
            listing=True
        masked=masked_summary(body,r['url'])
        valid=bool(analysis.get('is_procurement') and analysis.get('content_status')=='available' and analysis.get('relevance',{}).get('status')=='related' and len(doc.get('text',''))>=300 and not listing and not masked)
        readable=analysis.get('content_status')=='available' and len(doc.get('text',''))>=300 and not listing and not masked
        results.append({**r,'analysis':analysis,'blocks':doc.get('blocks',[]),'text':doc.get('text',''),'text_chars':len(doc.get('text','')),'validBody':valid,'readableBody':readable,'rejectedReason':'listing_or_portal' if listing else 'masked_or_member_summary' if masked else None})
    return results
