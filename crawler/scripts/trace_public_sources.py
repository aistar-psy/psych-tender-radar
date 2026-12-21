"""Follow public announcement/attachment links in saved HTML without inferring URLs."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from radar.documents import parse_document
from radar.pipeline import PACKAGE_ROOT, write_json
from radar.search_recipes import vocabulary_match
from radar.fetch import canonical_url
from radar.web_export import timestamp
from radar.recovery import latest_receipts
from radar.enrichment import cached_html_parse
from radar.origin_links import candidates, public_target


def read(path):
    return json.loads(path.read_text()) if path.is_file() else []


def trace(root, output, cases=None, manifests=()):
    """A scoped run has a separate output and never rewrites global trace or cache."""
    scoped=cases is not None
    if scoped and output.resolve()==(root/'data/source-trace').resolve():
        raise ValueError('Use a separate output directory for a scoped run')
    selected=defaultdict(list)
    audit=[]
    for case in cases or []:
        if case.get('status') not in (None,'pending','partial','待核','部分核实','仍待反查') or (case.get('review') or {}).get('status')=='verified':continue
        urls=case.get('links') or case.get('primaryLinks') or [case.get('source') or case.get('url')]
        row={'title':case['title'],'key':case.get('key'),'sources':[]}
        audit.append(row)
        for url in dict.fromkeys(urls):
            item={'url':url,'status':'no_saved_html','targets':[]}
            row['sources'].append(item)
            if not public_target(url):item['status']='not_notice_route';continue
            selected[canonical_url(url)].append(item)
    latest={};queue={};relations=[]
    old={(x['from_url'],x['to_url']):x for x in read(output/'links.json')}
    receipts=latest_receipts(root)
    for manifest in sorted([p for folder in ('public-downloads','cloud-downloads')
                        for p in (root/'data'/folder).glob('*/manifest.json')]+list(manifests)):
        rows=read(manifest)
        for r in rows.get('results',[]) if isinstance(rows,dict) else rows:
            if not r.get('url'):continue
            u=canonical_url(r['url'])
            if scoped and u not in selected:continue
            if u not in receipts or timestamp(r.get('read_at'))>timestamp(receipts[u].get('read_at')):
                receipts[u]=r
            if r.get('status')!='ok' or not r.get('path') or 'html' not in (r.get('content_type') or '').lower():
                continue
            prior=latest.get(u)
            if not prior or timestamp(r.get('read_at'))>timestamp(prior[0].get('read_at')):
                latest[u]=(r,manifest.parent/r['path'])
    for u,items in selected.items():
        if u not in latest and u in receipts:
            for item in items:
                item.update(status='saved_other_format' if receipts[u].get('status')=='ok' else 'prior_read_failed',
                            reason=receipts[u].get('error_type'))
    def link(rel,manual=False):
        url=rel['to_url'];key=canonical_url(url)
        if not public_target(url):return
        if manual and any(x['from_url']==rel['from_url'] and x['to_url']==url for x in relations):return
        raw=receipts.get(key)
        rel['status']=old.get((rel['from_url'],url),{}).get('status','pending_read')
        if raw:
            rel.update(status='downloaded_pending_parse' if raw.get('status')=='ok' else 'read_failed',
                       read_at=raw.get('read_at'),error_type=raw.get('error_type'))
        relations.append(rel)
        queue[key]={'url':url,'title':rel.get('link_text',''),
                    'kind':'attachment' if rel['kind']=='public_attachment' else 'document','parent_url':rel['from_url']}
    for u,(r,path) in latest.items():
        stage='checked';targets=[]
        try:
            if not path.resolve().is_relative_to((root/'data').resolve()):
                raise ValueError('untrusted_path')
            raw=path.read_bytes()
            if hashlib.sha256(raw).hexdigest()!=r.get('sha256'):raise ValueError('hash_mismatch')
            doc=(parse_document if scoped else cached_html_parse)(raw,r.get('final_url') or r['url'],r['content_type'])
            if re.search(r'图形验证|请完成安全验证|访问验证|人机验证|验证码验证',doc.get('title','')):
                stage='challenge'
            elif not scoped and not vocabulary_match(doc.get('title','')+' '+doc.get('text','')):
                continue
            else:
                if doc.get('content_status')=='unavailable':stage='partial_html'
                for rel in candidates(doc,r):
                    link(rel);targets.append(rel['to_url'])
        except (ValueError,OSError,TypeError,KeyError) as exc:
            stage=str(exc) if str(exc) in ('hash_mismatch','untrusted_path') else 'parse_failed'
        for item in selected.get(u,[]):
            item.update(status=stage,targets=targets,sha256=r.get('sha256'),read_at=r.get('read_at'))
    if not scoped:
        for rel in read(root/'data/source-trace/verified_lookups.json'):
            if (rel.get('kind')=='verified_title_lookup' and rel.get('evidence_sha256')
                    and public_target(rel.get('from_url')) and public_target(rel.get('to_url'))):
                link(rel,manual=True)
        # Dynamic contract tabs expose files only after a normal browser click.
        # Preserve the parent evidence and never turn a contract into a seed.
        for rel in read(root/'data/source-trace/verified_attachments.json'):
            receipt=receipts.get(canonical_url(rel.get('to_url') or ''),{})
            if (rel.get('kind')=='public_attachment' and rel.get('evidence_sha256')
                    and receipt.get('status')=='ok' and receipt.get('kind')=='attachment'
                    and receipt.get('sha256') and receipt['sha256']==rel.get('attachment_sha256')
                    and public_target(rel.get('from_url')) and public_target(rel.get('to_url'))):
                link(rel,manual=True)
    output.mkdir(mode=0o700,parents=True,exist_ok=True)
    write_json(output/'links.json',relations)
    write_json(output/'fetch_queue.json',list(queue.values()))
    stats=dict(at=datetime.now(timezone.utc).isoformat(),saved_html=len(latest),relations=len(relations),
               linked_documents=len(queue),types=Counter(x['kind'] for x in queue.values()))
    if scoped:
        for row in audit:
            sources=row['sources']
            row['status']=('candidate_links' if any(x['targets'] for x in sources) else
                           'checked_no_target' if any(x['status']=='checked' for x in sources) else
                           'partial_html' if any(x['status']=='partial_html' for x in sources) else
                           'unavailable')
        stats.update(cards=len(audit),by_card=Counter(x['status'] for x in audit),
                     by_link=Counter(s['status'] for x in audit for s in x['sources']))
        write_json(output/'cases.json',audit)
    write_json(output/'summary.json',stats)
    return stats


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--cases',type=Path,help='A pending case array, outcomes file or classified.json')
    cli.add_argument('--output',type=Path,help='Private directory under data/; required with --cases')
    cli.add_argument('--manifest',action='append',type=Path,default=[],help='Additional local public GET manifest')
    args=cli.parse_args()
    root=PACKAGE_ROOT
    output=args.output or root/'data/source-trace'
    if not output.resolve().is_relative_to((root/'data').resolve()):cli.error('output must be under data/')
    cases=None
    if args.cases:
        if not args.output or not args.cases.is_file():cli.error('--cases needs a real file and separate --output')
        cases=read(args.cases)
        if isinstance(cases,dict):cases=cases['records']
    print(json.dumps(trace(root,output,cases,args.manifest),ensure_ascii=False))
