"""Reconcile the optional cross-date project cards separately from diary entries."""
from collections import Counter, defaultdict
from datetime import datetime
import re
from zoneinfo import ZoneInfo
from .fetch import canonical_url
from .diary_intake import identity_url


def subject(title):
    return re.sub(r'[\W_]+','',re.split(r'[（(]',title,maxsplit=1)[0]).casefold()


def compare_cards(snapshot, seeds, matches, day):
    if not snapshot:
        return None
    records=snapshot['records']
    if len(records)!=snapshot.get('count') or not records:
        raise ValueError('日分类页没有加载全部项目卡片，请重新读取或记录未完成')
    if datetime.fromisoformat(snapshot['checkedAt'].replace('Z','+00:00')).astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat()!=day:
        raise ValueError('分类页快照日期不属于本轮')
    links=defaultdict(set)
    titles={}
    for entry in seeds:
        for url in entry.get('aliases') or [entry['url']]:
            links[canonical_url(url)].add(entry['id'])
        titles[entry['id']]=subject(entry['title'])
    mapped={m['seed_id']:m for m in matches if m.get('project_id')}
    details=[]
    for i,card in enumerate(records):
        candidates=set()
        for url in card.get('links',[]):
            if not url:continue
            entries=links[canonical_url(url)]
            # A directory can support only a same-title lead, never prove a
            # procurement or identify arbitrary other entries on that page.
            candidates.update(entries if identity_url(url) else
                {sid for sid in entries if titles[sid] and titles[sid]==subject(card['title'])})
        available=candidates & mapped.keys()
        exact={sid for sid in available if subject(card['title'])==titles[sid] and titles[sid]}
        directory_only=not any(identity_url(url) for url in card.get('links',[]) if url)
        accepted=set() if directory_only else available if len(candidates)==1 else exact
        status='未关联' if not available else '同名索引待核' if directory_only else '单条对应' if len(candidates)==1 else '同链接标题区分' if len(exact)==1 else '多条待核'
        details.append(dict(index=i,group=card['group'],status=status,candidates=sorted(exact or available),accepted=sorted(accepted) if len(accepted)==1 else []))
    counts=Counter(item['status'] for item in details)
    return {'summary':dict(total=len(details),single=counts['单条对应'],distinguished=counts['同链接标题区分'],
            ambiguous=counts['多条待核'],directory=counts['同名索引待核'],unmatched=counts['未关联'],
            groups=dict(Counter(item['group'] for item in details))),
            'details':details}
