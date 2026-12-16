"""Use reviewed facts only while both the card and its public evidence still match."""
import re
from decimal import Decimal
from .fetch import canonical_url
from .origin_links import public_target

RESULTS=('中标公告','成交公告')


def review_source(seed, fetched):
    review=seed.get('originReview') or {}
    facts=review.get('facts') or {}
    u=review.get('source')
    if (not facts or not public_target(u) or u not in seed.get('aliases',[])
            or review.get('status')!='verified' or not review.get('materialHash')
            or review['materialHash']!=seed.get('materialHash') or seed.get('sharedSource')
            or seed.get('supersedingNotice')):
        return None
    doc=fetched.get(canonical_url(u)) or {}
    if (not doc.get('readableBody') or not doc.get('sha256') or doc['sha256']!=facts.get('sha256')
            or not doc.get('text') or canonical_url(doc['url'])!=canonical_url(u)):
        return None

    def compact(text):
        return ''.join(text.split()).replace(',','').replace('〖','【').replace('〗','】')
    text=compact(doc['text'])
    if not facts.get('phase') or not facts.get('title'):return None
    if any(compact(facts[k]) not in text for k in ('number','buyer','winner') if facts.get(k)):return None
    if facts.get('winner') and facts['phase'] not in RESULTS:return None
    price=facts.get('yuan')
    if price is not None:
        if type(price) not in (int,float) or not 0<price<1e12:return None
        # The manual receipt assigns the unit and scope. Refuse changed values.
        values=[re.escape(format((Decimal(str(price))/d).normalize(),'f')) for d in (1,10000)]
        if not any(re.search(r'(?<![\d.])'+v+r'(?:\.0+)?(?![\d.])',text) for v in values):return None
    for extra in facts.get('official',[]):
        url=extra.get('source')
        if not public_target(url) or url not in seed['aliases']:return None
        ref=fetched.get(canonical_url(url)) or {}
        if not ref.get('readableBody') or not ref.get('sha256') or ref['sha256']!=extra.get('sha256'):return None
    return doc


def apply_review(project, seed, doc):
    """Retain all stage documents but do not borrow amounts or deadlines between rounds."""
    review=seed['originReview']
    f=review['facts']
    phase=f['phase']
    result=phase in RESULTS
    source=review['source']
    date=f.get('published')

    project.update(sourceUrl=source,title=f['title'],number=f.get('number'),buyer=f.get('buyer'),
                   publishedAt=date,status='结果/历史研究' if result else review['scope'],
                   dateEvidence='原公告核对' if date else '公告发布日期待核',
                   procurementTime={'value':date,'label':'公告发布' if date else '发布日期待核'},
                   sourceQuality='正文已取得',detailStatus=review['scope']+'。'+f['note'],
                   reportedAmounts=[],reportedTimingNotes=[],winners=[],amounts=[])
    project.update(deadline=f.get('deadline'),openingAt=f.get('openingAt'))
    if f.get('winner') and result:
        winner=f['winner']
        b=next((b for b in doc.get('blocks',[]) if winner in b['text'] and
                any(k in b['text'] for k in ('中标供应商','成交供应商','竞价成交人'))),{})
        project['winners']=[dict(name=winner,url=source,role='中标单位',locator=b.get('locator','结果公告供应商栏'),text=winner)]
    if f.get('yuan') and not review.get('hold') and not review.get('referenceOnly'):
        project['amounts']=[dict(type='成交' if result else '预算',value=f['yuan'],currency='CNY',url=source)]
    else:project['amountEligible']=False
    project['events']=[e for e in project.get('events',[]) if e.get('url')!=source]+[
        dict(title=f['title'],url=source,publishedAt=date,type=phase,contentSha256=doc['sha256'])]
    # An explicit check never relaxes broader exclusion rules or re-prices a shared lot.
    if review.get('hold') or review.get('referenceOnly'):project['amountEligible']=False
