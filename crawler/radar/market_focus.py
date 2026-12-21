"""Evidence-linked annual samples of purchasing organisations, awardees and AI."""
from collections import defaultdict
import re

from .fetch import canonical_url
from .market_metrics import _key, _norm, buyer_name, mixed_package
from .public_safety import public_project_exclusion
from .relevance import purchase_context, TARGET, HOTLINE_TARGET


_ORG = re.compile(
    r'(?:局|厅|委员会|政府|民政部|教育部|学校|大学|学院|小学|中学|幼儿园|研究院|医院|'
    r'卫生院|福利院|少年宫|中心|公司|协会|基金会|促进会|研究所|学会|服务站|联合会|联合社|'
    r'联合总会|团体|合作社|办事处|支队|大队|法院|检察院|工会|集团|办公室|工作室|分行)'
    r'(?:\([^()]{1,28}\))?$'
)
_NOT_ENTITY = re.compile(
    r'代理|招标|交易中心|采购中心|项目管理|采购公告|成交公告|中标候选|供应商|采购人|'
    r'采购单位|详见|待定|某|表格|未公|不详|地址|电话|联合体|未知|[<>|,;:\[\]、。…]|1\d{10}'
)
_CANCELLED = re.compile(r'废标|流标|无效|中止|终止|取消|撤销|作废|失败|更正|变更|澄清|候选')
_AWARD = re.compile(r'(?:中标|成交).{0,12}(?:公告|公示|结果|通知书)|采购(?:项目)?结果(?:公告|公示)')
_EDU = {'教育核心', '教育相关'}
_AI = r'(?:(?<![A-Z])AI(?![A-Z])|人工智能|大模型|智能体|数字人)'
_PSY = r'(?:心理|心育|精神心理|精神科|情绪(?:识别|管理|干预))'
_AI_CONTEXT = re.compile(
    _AI + r'[\+“”"·-]*(?:赋能|辅助|驱动|支持|干预|智能|基于|的|一站式|青少年|校园|学生|儿童|数字化|多模态){0,4}'
    + _PSY + r'|'
    + _PSY + r'(?:健康|测评|辅导|服务|对话|咨询|关怀|预警|教育|发展|指导|筛查|与|及|干预|智能|评估|辅助|诊疗|的|专用){0,5}'
    + _AI
)


def ai_product_title(title, buyer):
    # A lab or discipline can supply both keywords with no AI deliverable.
    text = _norm(title).replace(_norm(buyer), '')
    text = re.sub(_AI + r'心理学(?:实验室|研究院|研究所|系|学院|专业)', '', text)
    if re.search(r'不(?:含|包括|涉及|要求|采购)(?:任何)?' + _AI + r'|无须AI|非AI', text):
        return False
    return bool(_AI_CONTEXT.search(text))


def _entity(value):
    name = buyer_name(value).strip('　 。')
    normal = _norm(name)
    if 4 <= len(normal) <= 55 and not _NOT_ENTITY.search(normal) and _ORG.search(normal):
        return name
    return ''


def _own_body(row):
    return any(item.get('kind') in ('公告正文', '公开公告正文') and
               item.get('url') == row['sourceUrl'] for item in row.get('fullTexts') or ())


def _winners(row, buyer):
    """Only trust award fields from the same result notice, never a merged contract."""
    if not _AWARD.search(row['title']) or '合同公告' in row['title'] or mixed_package(row):
        return {}
    out = {}
    for w in row.get('winners') or ():
        if w.get('role') != '中标单位' or w.get('url') != row['sourceUrl']:
            continue
        name = _entity(w.get('name'))
        text = _norm(w.get('text'))
        if (name and _norm(name) != _norm(buyer) and _norm(name) in text
                and not re.search(r'代理机构|候选人|合同供应商|乙方', text)
                and (re.search(r'供应商名称|中标(?:单位|人)|成交(?:供应商|单位)', text)
                     or ('|' in text and '/row:' in (w.get('locator') or '')))):
            out[_norm(name)] = name
    return out


def _result_pages(row):
    """A merged project can lead with its tender, while a later event is its award."""
    yield row
    seen = {row['sourceUrl']}
    for event in row.get('events') or ():
        source = event.get('url')
        title = event.get('title') or ''
        if not source or source in seen or not _AWARD.search(title):
            continue
        page = dict(row, sourceUrl=source, title=title, publishedAt=event.get('publishedAt'))
        if public_project_exclusion(page) or not _own_body(page):
            continue
        seen.add(source)
        yield page


def _date(row):
    return (row.get('publishedAt') or '')[:10], row['id']


def _item(name, row, education, *, count=1, title=None):
    return {'name': name, 'count': count, 'education': int(education),
            'title': title or row['title'], 'sourceUrl': row['sourceUrl'], 'id': row['id']}


def _rank(index):
    items = []
    for samples in index.values():
        name, row, _ = max(samples, key=lambda item: _date(item[1]))
        items.append(_item(name, row, sum(e for _, _, e in samples), count=len(samples)))
    return sorted(items, key=lambda item: (-item['count'], -item['education'], item['name']))[:10]


def market_focus(rows):
    """Rank uniquely numbered buyer/lot samples. AI examples may lack a number."""
    groups = defaultdict(list)
    for index, row in enumerate(rows):
        if (row.get('sourceQuality') != '正文已取得' or row.get('intelligenceType') != '心理采购'
                or row.get('category') in ('排除', '待核验', '分类待确认')
                or not row.get('id') or not row.get('title') or row.get('sharedSource')
                or public_project_exclusion(row) or not _own_body(row)):
            continue
        buyer = _entity(row.get('buyer'))
        if not buyer:
            continue
        groups[_key(row, index)].append((buyer, row))
    buyers, suppliers = defaultdict(list), defaultdict(list)
    ai = []
    for key, group in groups.items():
        # Retain all stages in the archive. Avoid drawing conclusions from a
        # disputed, cancelled or superseded project while its status is open.
        if any(_CANCELLED.search(r['title']) or any(
                _CANCELLED.search((e.get('title') or '') + (e.get('type') or ''))
                for e in r.get('events') or ()) for _, r in group):
            continue
        ranked = []
        for name, row in group:
            subject = purchase_context(_norm(row['title']).replace(_norm(name), ''))
            if not (TARGET.search(subject) or HOTLINE_TARGET.search(subject)):
                continue
            if re.search(r'采购意向|中选结果|抽取.{0,15}机构|代理服务', subject):
                continue
            ranked.append((name, row, row.get('category') in _EDU))
        if not ranked:
            continue
        examples = [item for item in ranked
                    if ai_product_title(item[1]['title'], item[0])
                    and not re.search(r'项目研发设备|项目配套装修|监理服务', item[1]['title'])]
        if examples:
            ai.append(max(examples, key=lambda item: _date(item[1])))
        if key[0] != 'project':
            continue
        name, representative, _ = max(ranked, key=lambda item: _date(item[1]))
        education = any(item[2] for item in ranked)
        buyers[_norm(name)].append((name, representative, education))
        claims = [(page, _winners(page, buyer)) for buyer, r, _ in ranked for page in _result_pages(r)]
        claims = [(r, winners) for r, winners in claims if winners]
        if len({frozenset(winners) for _, winners in claims}) == 1:
            award, winners = max(claims, key=lambda item: _date(item[0]))
            for identity, supplier in winners.items():
                suppliers[identity].append((supplier, award, education))
    examples, seen = [], set()
    for buyer, row, edu in sorted(ai, key=lambda item: (item[2], _date(item[1])), reverse=True):
        link = canonical_url(row['sourceUrl'])
        if link not in seen:
            seen.add(link)
            examples.append(_item(row['title'], row, edu, title=buyer))
    return {'buyers': _rank(buyers), 'suppliers': _rank(suppliers), 'ai': examples[:10]}
