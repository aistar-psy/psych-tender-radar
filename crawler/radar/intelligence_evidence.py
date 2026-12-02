"""Resolve selected public GET receipts, retaining failed/dynamic pages as gaps."""
import hashlib
import json
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
from .fetch import canonical_url
from .documents import parse_document
from .analysis import analyze_document
from .candidate_urls import is_listing_url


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
        listing=is_listing_url(r['url'])or any(t in r['url'] for t in ['/zhongbiaodanweilist-','/sydwndbggs/','/industry/','/enterprise/','scjgj.beijing.gov.cn/bsfw/'])
        valid=bool(analysis.get('is_procurement') and analysis.get('content_status')=='available' and analysis.get('relevance',{}).get('status')=='related' and len(doc.get('text',''))>=300 and not listing)
        readable=analysis.get('content_status')=='available' and len(doc.get('text',''))>=300 and not listing
        results.append({**r,'analysis':analysis,'blocks':doc.get('blocks',[]),'text':doc.get('text',''),'text_chars':len(doc.get('text','')),'validBody':valid,'readableBody':readable})
    return results
