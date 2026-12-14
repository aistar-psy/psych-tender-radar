"""Read psychological lot evidence without granting authority to change price totals."""
import hashlib
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal
from unicodedata import normalize
from urllib.parse import urlsplit

from .market_metrics import mixed_package
from .public_safety import protected_url
from .relevance import purchase_context

_NOTICE = ('公告正文', '公开公告正文')
_PSY = re.compile(r'心理|心育|情绪(?:管理|调节|识别|疏导|宣泄|展示)|心灵驿站')
_MIXED = re.compile(
    r'及其[他它]|等(?:设备|设施|项目|功能室)|理化生|物化生|话剧|图书馆|音乐教室|办公|教学楼|学生电脑房|'
    r'教学设备|劳技|录播|美术室|体育|图书室|阅览室|少队|门诊楼|社会实践|施工总承包|校园文化|采购代理|'
    r'包括|含有|及其他|等房屋|教室改造及|等部室|装修工程|等项目|等服务|其他学科|书法|食堂|餐厅|'
    r'[，,、；;。|]|[与和及]|有限公司|中心理化|心理学院|研究中心理论|体检|面试|笔试')
_SKIP_STAGE = re.compile(r'意向|更正|澄清|终止|流标|废标|变更|撤销|中止|失败公告|重新采购|重新招标')
_PRIVATE = re.compile(r'电话|联系人|联系方式|地址[:：]|身份证|[0-9]{11}|@|https?://|/Users/|[<>]')
_NUM = r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,6})?'
_LOT = re.compile(r'合同包(\d{1,3})\(([^()]{2,55})\)')
_PRICE = re.compile(r'中标\(成交\)总价:[￥¥]?(' + _NUM + r')元')


def _compact(s):
    return re.sub(r'\s+', '', normalize('NFKC', s or ''))


def _safe_url(s):
    try:
        u = urlsplit(s or '')
        return u.scheme in ('https', 'http') and u.hostname and not protected_url(s)
    except ValueError:
        return False


def _specific(item):
    name = _compact(item)
    return (2 < len(name) <= 55 and _PSY.search(purchase_context(name))
            and not _MIXED.search(name) and not _PRIVATE.search(name))


def _amount(s, header):
    m = re.fullmatch(r'(?:人民币|¥)?(' + _NUM + r')(万元|元)?', _compact(s))
    if not m or len(m[1]) > 21:
        return None
    unit = '万元' if '万元' in header else '元' if '元' in header else m[2]
    if not unit or m[2] and unit != m[2]:
        return None
    value = Decimal(m[1].replace(',', '')) * (10000 if unit == '万元' else 1)
    if value > 0 and value == value.quantize(Decimal('.01')):
        return value
    return None


def _split(line):
    return [x.strip() for x in line.split('|')]


def _field(cols, pattern):
    found = [k for k in cols if re.fullmatch(pattern, k)]
    return found[0] if len(found) == 1 else ''


def _headers(line):
    h = [_compact(s) for s in _split(line)]
    item = _field(h, '采购标的|标的名称|采购条目名称|包名称|采购项|名称|产品名称|服务内容')
    ref = _field(h, '分包号|包号|合同包号|品目号|采购条目编号') or _field(h, '序号')
    if not item or not ref or len(set(h)) != len(h) or '' in h:
        return None
    if ref == '序号' and item in ('名称', '服务内容') and not _field(h, r'(?:验收)?数量(?:\(单位\))?'):
        return None
    return h, item, ref


def _detail(row, item_key, ref_key, title, line, first):
    item = re.sub(r'[,，]采购数量[:：]\s*[\d.]+[;；]?$', '', row[item_key]).strip()
    ref = _compact(row[ref_key])
    if not _specific(item) or not re.fullmatch(r'[\w-]{1,38}', ref) or _PRIVATE.search(ref):
        return None
    if ref_key == '序号' and not re.fullmatch(r'\d{1,5}', ref):
        return None
    qty = _compact(row.get(_field(row, r'(?:验收)?数量(?:\(单位\))?'), ''))
    unit = _compact(row.get(_field(row, '单位|计量单位'), ''))
    qty = qty + unit
    count = re.fullmatch(r'(\d{1,7}(?:\.\d{1,6})?)(?:\(?[\u4e00-\u9fff]{1,5}\)?)?', qty)
    if qty and (not count or not Decimal(count[1])):
        return None
    spec = row.get(_field(row, '规格型号|规格型号/服务要求|技术参数|技术规格、参数及要求|技术需求或服务要求'), '')
    if re.search(r'^无$|^详见|^见附件|^/|^-', spec) or _PRIVATE.search(spec):
        spec = ''
    brand = row.get('品牌', '')
    if brand and not _PRIVATE.search(brand) and not re.match('详见|无|/', brand):
        spec = (brand + ' ' + spec).strip()
    spec = spec[:90]
    lot = ref_key + ' ' + ref
    budget = _field(row, r'(?:包预算|品目预算|采购预算|预算金额)(?:\((?:元|万元|人民币)\))?')
    total = _field(row, r'(?:总价|金额|成交总价|合计|验收金额)(?:\((?:元|万元)\))?')
    price = _field(row, r'(?:成交)?单价(?:\((?:元|万元)\))?')
    if budget and total:
        return None
    if budget:
        kind = '分包预算' if ref_key in ('分包号', '包号', '合同包号') else '品目预算'
    elif total:
        if '验收' in title:
            kind = '验收分项'
        elif '合同' in title:
            kind = '合同分项'
        elif re.search('中标|成交|结果公告|结果公示', title):
            kind = '成交分项'
        else:
            return None
    elif price:
        kind = '单价待核'
    elif spec:
        kind = '参数待核'
    else:
        return None
    amount = _amount(row[budget or total], budget or total) if budget or total else None
    each = _amount(row[price], price) if price else None
    if budget or total:
        if amount is None or price and (not each or not count or each * Decimal(count[1]) != amount):
            return None
    if price and not each:
        return None
    return dict(item=item, lot=lot, kind=kind, quantity=qty, spec=spec,
                line=line, headerLine=first, amountYuan=float(amount) if amount else None,
                unitYuan=float(each) if each else None)


def table_items(text, title):
    """A header belongs only to its immediately contiguous, rectangular rows."""
    active = None
    for n, line in enumerate(text.splitlines(), 1):
        if line.count('|') < 2:
            active = None
            continue
        fresh = _headers(line)
        if fresh:
            active, first = fresh, n
            continue
        if not active:
            continue
        keys, item, ref = active
        cells = _split(line)
        if len(keys) != len(cells):
            active = None
            continue
        found = _detail(dict(zip(keys, cells)), item, ref, title, n, first)
        if found:
            yield found


def attachment_items(text, number):
    """PDF text can split Chinese glyphs, labels and money across lines."""
    number = _compact(number)
    if len(number) < 6 or not re.search(r'\d', number):
        return
    lines = [_compact(s) for s in text.splitlines()]
    joined = ''.join(lines)
    labels = list(re.finditer(r'项目(?:编号|编码)[:：]', joined))
    if not labels or any(not re.match(re.escape(number) + r'(?![a-zA-Z0-9._-])',
                                      joined[m.end():m.end()+len(number)+1]) for m in labels):
        return
    pos = 0
    start = 0
    for lot in _LOT.finditer(joined):
        if lot.start() < labels[0].end() or not _specific(lot[2]):
            continue
        # Require the award label inside the same lot before the next heading/table.
        tail = re.split(r'合同包|采购包|标的明细|项目(?:编号|编码)', joined[lot.end():lot.end()+180])[0]
        prices = list(_PRICE.finditer(tail))
        if len(prices) != 1:
            continue
        price = prices[0]
        amount = _amount(price[1], '元')
        if not amount:
            continue
        while pos + len(lines[start]) <= lot.start():
            pos += len(lines[start])
            start += 1
        end, at = start, pos
        while at + len(lines[end]) < lot.end() + price.end():
            at += len(lines[end])
            end += 1
        yield dict(item=lot[2], lot='合同包 ' + lot[1], kind='分包成交', quantity='', spec='',
                   line=start+1, endLine=end+1, amountYuan=float(amount), unitYuan=None)


def parameter_items(text, number):
    """Keep exact requirement clauses and their original line spans, never estimated prices."""
    if '标的名称' not in text:
        return
    lines = [_compact(s) for s in text.splitlines()]
    joined = ''.join(lines)
    number = _compact(number)
    if (len(number) < 6 or not re.search(r'\d', number) or
            not re.search(r'(?<![\w.-])' + re.escape(number) + r'(?![a-zA-Z0-9._-])', joined)):
        return
    heads = [n for n, line in enumerate(lines) if line.startswith('标的名称:')]
    for start, stop in zip(heads, heads[1:] + [len(lines)]):
        header = next((k for k in range(start+1, min(start+5, stop)) if lines[k] == '序号'), None)
        if header is None or '技术参数' not in ''.join(lines[header:header+8]):
            continue
        name = ''.join(lines[start:header]).split(':', 1)[-1]
        if not _specific(name):
            continue
        taken = 0
        for k in range(header, min(stop, header+250)):
            if not re.match(r'^(?:\)|\d+\.|)(?:需支持|需至少支持|处理器:|存储容量:|舱体规格:|舱体材质:|屏幕尺寸:)', lines[k]):
                continue
            end = next((n for n in range(k, min(stop, k+9)) if re.search(r'[;。]$', lines[n])), None)
            if end is None:
                continue
            spec = ''.join(lines[k:end+1]).lstrip(')').rstrip(';。')
            if not 6 <= len(spec) <= 90 or _PRIVATE.search(spec) or '|' in spec:
                continue
            yield dict(item=name, lot='标的名称', kind='技术要求', quantity='', spec=spec,
                       line=k+1, endLine=end+1, headerLine=start+1, amountYuan=None, unitYuan=None)
            taken += 1
            if taken == 4:
                break


def _load(root, ref):
    path = ref.get('path') or ''
    if not re.fullmatch(r'bodies/[0-9a-f]{64}\.json', path):
        return None
    file = root / path
    if file.resolve().parent != (root/'bodies').resolve():
        return None
    try:
        raw = file.read_bytes()
        if hashlib.sha256(raw).hexdigest() != file.stem:
            return None
        obj = json.loads(raw)
    except (ValueError, OSError):
        return None
    if (not isinstance(obj, dict) or obj.get('kind') != ref['kind'] or obj.get('url') != ref.get('url')
            or obj.get('title') != ref.get('title')):
        return None
    return obj.get('text') if isinstance(obj.get('text'), str) else None


def _lines(r, root, stats):
    docs = r.get('fullTexts') or []
    by_title = defaultdict(set)
    for ref in docs:
        if ref.get('kind') in _NOTICE and _safe_url(ref.get('url')):
            by_title[ref.get('title')].add(ref['url'])
    for ref in docs:
        kind, title = ref.get('kind'), ref.get('title') or ''
        if kind in _NOTICE and ref.get('url') == r['sourceUrl']:
            url = r['sourceUrl']
            attachment = False
        elif kind == '公开附件' and title and len(by_title[title]) == 1:
            url = next(iter(by_title[title]))
            attachment = True
        else:
            continue
        if _SKIP_STAGE.search(title):
            continue
        text = _load(root, ref)
        if not text:
            stats['invalidEvidence'] += 1
            continue
        stats['attachmentsRead' if attachment else 'noticesRead'] += 1
        if attachment:
            items = list(parameter_items(text, r.get('number')))
            if re.search('中标|成交|结果', title):
                items.extend(attachment_items(text, r.get('number')))
        else:
            items = table_items(text, r['title'])
        for item in items:
            yield dict(item, evidencePath=ref['path'], evidenceUrl=url, evidenceKind=kind,
                       title=r['title'], sourceUrl=r['sourceUrl'], id=r['id'], category=r.get('category'))


def review(rows, root):
    """Queue all unresolved titles by opaque id. Do not change the source records."""
    stats = Counter(noticesRead=0, attachmentsRead=0, invalidEvidence=0)
    lines, queue, hints, parameters = [], [], [], []
    stats['documentsCheckedRecords'] = 0
    for r in rows:
        if (r.get('sourceQuality') != '正文已取得' or r.get('intelligenceType') != '心理采购'
                or not mixed_package(r)):
            continue
        reason = ''
        if (_SKIP_STAGE.search((r.get('title') or '') + (r.get('amountScope') or ''))
                or r.get('excludedAmountTypes')
                or any(_SKIP_STAGE.search((ev.get('title') or '') + (ev.get('type') or ''))
                       for ev in r.get('events') or [])):
            reason = '意向、变更或金额冲突待复核'
        elif not _safe_url(r.get('sourceUrl')) or _PRIVATE.search(r.get('title') or ''):
            reason = '来源或标题待核'
        else:
            grouped = defaultdict(dict)
            read_before = stats['noticesRead'] + stats['attachmentsRead']
            clauses = {}
            for item in _lines(r, root, stats):
                if item['kind'] == '技术要求':
                    clauses.setdefault((item['item'], item['spec']), item)
                    continue
                key = item['kind'], item['lot'], _compact(item['item'])
                amount = item['amountYuan'], item['unitYuan'], item['quantity']
                grouped[key].setdefault(amount, item)
            if stats['noticesRead'] + stats['attachmentsRead'] > read_before:
                stats['documentsCheckedRecords'] += 1
            if any(len(v) > 1 for v in grouped.values()):
                reason = '同品目数量或价格冲突'
            else:
                evidence = [next(iter(v.values())) for v in grouped.values()]
                priced = [v for v in evidence if v['amountYuan']]
                parameters.extend(clauses.values())
                hints.extend(v for v in evidence if not v['amountYuan'])
                lines.extend(priced)
                if not priced:
                    reason = '仅有单价或参数' if evidence or clauses else '未定位可单列的心理分项价格'
        if reason:
            queue.append(dict(id=r.get('id'), reason=reason))

    lines.sort(key=lambda x: (not (x.get('category') or '').startswith('教育'),
                              not x['kind'].startswith('分包'), 'AI' not in x['item'],
                              not x['spec'], x['id'], x['line']))
    ids = {x['id'] for x in lines}
    stats.update(reviewedRecords=len(ids)+len(queue), pricedRecords=len(ids), pricedLines=len(lines),
                 parameterLines=len(parameters),
                 pendingRecords=len(queue), hintLines=len(hints))
    samples, seen = [], set()
    for item in lines:
        identity = item['kind'], item['item'], item['amountYuan']
        if item['id'] not in seen and identity not in seen:
            samples.append(item)
            seen.update((item['id'], identity))
    return dict(summary=dict(stats), samples=samples[:16], lines=lines, queue=queue, hints=hints,
                parameters=parameters)
