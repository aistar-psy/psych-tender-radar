"""Project and money samples from public intelligence rows, without removing notices."""
from collections import defaultdict
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
from unicodedata import normalize


KINDS = ('预算', '限价', '成交', '合同')
_ALIASES = {'预算金额': '预算', '最高限价': '限价', '中标': '成交', '中标金额': '成交',
            '成交金额': '成交', '合同金额': '合同'}
_CHANGE = re.compile(r'更正|变更|澄清|终止|中止|废标|流标|撤销|重招|重新(?:招标|采购|磋商|谈判|询价)')
_PSYCH = re.compile(r'心理|心育|情绪|精神(?:卫生|健康|心理|科)|抑郁|焦虑|心理沙盘|心灵驿站|12356')
_OTHER = re.compile(
    r'教学楼|理化生|物化生|体育馆|体育场|体育课|健康体检|音乐教室|美术教室|录播[教]?室|'
    r'少(?:先)?队活动室|劳技教室|多功能报告厅|学生电脑房|游泳池|劳动技术教室|科学实验室|计算机教室|'
    r'学生发展支持系统[、和与及]心理关爱系统|综合大楼建设|工程检测及监测|'
    r'校园文化及心理|公寓粉刷|科创教室|图书室、心理|艺术中心改造|厨艺教室|'
    r'图书馆|智慧黑板|物业管理|通识教育实验室|多媒体教室|(?:办公|教学)家具|'
    r'办公、教学|(?:实验室|办公设备|教学设备|校园广播)[、及和与](?:AI)?心理|'
    r'心理.{0,14}(?:及|和|与)其他(?:部室|设备|课程|服务)|多校功能室|混合货物包')
_LOT = re.compile(
    r'(?:采购包|合同包|品目|包号|标段|包件|分包|包组|(?<!承)包)[:：]?([0-9一二三四五六七八九十]+|[A-Z](?![A-Z]))'
    r'|第?([0-9一二三四五六七八九十]+|(?<![A-Z])[A-Z])(?:标段|标包|包)(?!含|括|装)')


def _norm(value):
    return re.sub(r'\s+', '', normalize('NFKC', str(value or ''))).upper()


def buyer_name(value):
    """Trim trailing labelled fields in flat source tables before grouping."""
    name = re.split(r'(?:地\s*址|联\s*系\s*(?:人|方\s*式)|申购部门|项目名称|邮编|电话)\s*[:：]',
                    str(value or ''), maxsplit=1)[0].strip()
    if re.search(r'[×*]|XX|^某|未披露|未取得|未知|待核|^无$|^采购(?:人|项目名称)$|^[-—]+$', _norm(name)):
        return ''
    return name


def _key(row, index):
    # Keep separators and Chinese lot suffixes. A missing buyer is not a wildcard.
    number = re.sub(r'[—–－-]+', '-', _norm(row.get('number') or row.get('reconciledProjectNumber'))).strip('.。')
    buyer = _norm(buyer_name(row.get('buyer')))
    if (not buyer or len(re.sub(r'\W', '', number)) < 6 or not re.search(r'\d', number)
            or re.search(r'待核|未披露|未知|公告|[×*]', number)
            or re.fullmatch(r'20\d{2}[-./]?\d{2}([-./]?\d{2})?', number)):
        return ('row', row['id']) if row.get('id') else ('position', index)
    lots = {a or b for text in (number, _norm(row.get('title'))) for a, b in _LOT.findall(text)}
    if len(lots) > 1:
        return ('row', row['id']) if row.get('id') else ('position', index)
    return ('project', buyer, number, next(iter(lots), ''))


_CONTRACT_ID = re.compile(
    r'(?:^|[、|\s])(?:采购)?合同编号[ \t]*[：:|]\s*'
    r'([\w.()（）〔〕【】/\[\]—–－-]{6,100})(?=\s|[|，,；;]|$)')
_CONTRACT_NAME = re.compile(r'合同名称[ \t]*[：:|]\s*([^\n|]{2,180})')


def _contract_evidence(row, body_dir):
    """Only use the notice's own public text, never a related notice or attachment."""
    ids, names = set(), set()
    for item in row.get('fullTexts') or []:
        if item.get('kind') not in ('公告正文', '公开公告正文') or not item.get('path'):
            continue
        file = (body_dir.parent / item['path']).resolve()
        if file.parent != body_dir or file.suffix != '.json':
            continue
        try:
            raw = file.read_bytes()
            if re.fullmatch(r'[0-9a-f]{64}', file.stem) and hashlib.sha256(raw).hexdigest() != file.stem:
                continue
            body = json.loads(raw)
        except (OSError, ValueError):
            continue
        if not row.get('sourceUrl') or body.get('url') != row['sourceUrl']:
            continue
        text = body.get('text') or ''
        ids.update(_norm(x) for x in _CONTRACT_ID.findall(text))
        names.update(_norm(x) for x in _CONTRACT_NAME.findall(text))
    if len(ids) != 1 or len(names) > 1:
        return None
    number = ids.pop()
    if not re.search(r'\d', number) or re.search(r'待核|未知|未披露|XX|^\d{6,8}$', number):
        return None
    return number, next(iter(names), '')


def reconcile_contracts(rows, public_dir):
    """Associate an acceptance with a unique signed contract for reporting only."""
    body_dir = (public_dir / 'bodies').resolve()
    groups = defaultdict(list)
    for row in rows:
        row.pop('reconciledProjectNumber', None)
        row.pop('reconciledContractNumber', None)
        buyer = _norm(buyer_name(row.get('buyer')))
        if (not buyer or row.get('sourceQuality') != '正文已取得'
                or row.get('intelligenceType') not in (None, '心理采购')
                or not re.search(r'合同|验收', row.get('title') or '')):
            continue
        evidence = _contract_evidence(row, body_dir)
        if evidence:
            number, name = evidence
            groups[buyer, number].append((row, name))
    linked = 0
    for (_, contract), matches in groups.items():
        if len(matches) < 2 or len({name for _, name in matches if name}) > 1:
            continue
        known = [row for row, _ in matches if row.get('number')]
        keys = {_key(row, i) for i, row in enumerate(known)}
        if len(keys) != 1 or next(iter(keys))[0] != 'project':
            continue
        project_number = known[0]['number']
        for row, _ in matches:
            if row.get('number') or '验收' not in row['title']:
                continue
            if _key(dict(row, number=project_number), 0) in keys:
                row.update(reconciledProjectNumber=project_number, reconciledContractNumber=contract)
                linked += 1
    return linked


def mixed_package(row):
    """True if attribution of the price to psychological purchasing is unclear.

    A genuine item in a larger package is still useful intelligence. Its parent
    price requires a separate line-item review before it can enter the totals.
    """
    from .relevance import purchase_context
    title = purchase_context(_norm(row.get('title')))
    if not _PSYCH.search(title) or _OTHER.search(title):
        return True
    for field in ('matchEvidence', 'products', 'parameters'):
        for item in row.get(field) or []:
            line = _norm(item.get('text')) if isinstance(item, dict) else ''
            if _PSYCH.search(line) and _OTHER.search(line) and re.search(r'、|[;；]|\|', line):
                return True
    return False


def _yuan(amount):
    currency = _norm(amount.get('currency') or 'CNY')
    if currency not in ('CNY', 'RMB', '人民币', '元', '万元'):
        return None
    try:
        value = Decimal(str(amount.get('value')))
    except InvalidOperation:
        return None
    if not value.is_finite() or value <= 0:
        return None
    return value * 10000 if currency == '万元' else value


def _groups(rows):
    groups = defaultdict(list)
    for index, row in enumerate(rows):
        if row.get('sourceQuality') != '正文已取得' or row.get('intelligenceType') not in (None, '心理采购'):
            continue
        groups[_key(row, index)].append(row)
    return groups.values()


def _prices(group):
    """Evaluate all related stages together. Never sum identical disclosures."""
    values = defaultdict(set)
    blocked = set()
    changed = False
    for row in group:
        changed |= bool(_CHANGE.search(row.get('title') or '') or any(
            _CHANGE.search((e.get('title') or '') + (e.get('type') or ''))
            for e in row.get('events') or []))
        blocked.update(row.get('excludedAmountTypes') or [])
        if (row.get('amountEligible') is not True or mixed_package(row)
                or '采购意向' in (row.get('title') or '')):
            continue
        for amount in row.get('amounts') or []:
            kind = _ALIASES.get(amount.get('type'), amount.get('type'))
            value = _yuan(amount)
            if kind in KINDS and value is not None:
                values[kind].add(value)
    blocked.update(kind for kind, prices in values.items() if changed or len(prices) > 1)
    return {k: next(iter(v)) for k, v in values.items() if k not in blocked}, blocked, changed


def annotate_market_exclusions(rows):
    """Apply once to the full archive before slicing weeks so later changes carry back."""
    for group in _groups(rows):
        _, blocked, changed = _prices(group)
        for row in group:
            if blocked:
                row['excludedAmountTypes'] = [k for k in KINDS if k in blocked]
            if row.get('amountEligible') is not True:
                continue
            if changed:
                row.update(amountEligible=False, amountScope='同项目有更正、流标或重新采购等记录，生效金额待核，不计入合计')
            elif '采购意向' in (row.get('title') or ''):
                row.update(amountEligible=False, amountScope='采购意向金额不计入合计')
            elif mixed_package(row):
                row.update(amountEligible=False, amountScope='尚未确认心理采购单列金额，保留披露值，不计入合计')
            elif blocked:
                kinds = {_ALIASES.get(a.get('type'), a.get('type')) for a in row.get('amounts') or []
                         if _yuan(a) is not None}
                row['amountScope'] = '同项目金额存在冲突，' + '、'.join(row['excludedAmountTypes']) + '不计入合计'
                if not ((kinds & set(KINDS)) - blocked):
                    row['amountEligible'] = False


def market_metrics(rows):
    """Count verified psychology samples and project-level, separately priced amounts.

    eligibleProjects counts projects priced in at least one category. A project
    with a disputed budget and a usable award may also enter excludedConflicts.
    """
    groups = _groups(rows)
    buyers = {_norm(buyer_name(row.get('buyer'))) for group in groups for row in group} - {''}
    amounts = {kind: {'yuan': Decimal(0), 'records': 0} for kind in KINDS}
    eligible = conflicts = 0
    for group in groups:
        prices, blocked, _ = _prices(group)
        eligible += bool(prices)
        conflicts += bool(blocked)
        for kind, value in prices.items():
            amounts[kind]['yuan'] += value
            amounts[kind]['records'] += 1
    for amount in amounts.values():
        amount['yuan'] = float(amount['yuan'])
    return {'projects': len(groups), 'buyers': len(buyers), 'amounts': amounts,
            'eligibleProjects': eligible, 'excludedConflicts': conflicts}
