"""Conservative mainland buyer geography. No IP, URL or supplier inference."""
import json
import re
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from .paths import public_dir

ROOT = Path(__file__).resolve().parents[1]
_FOREIGN = re.compile(r'^(?:中国)?(?:香港|澳门|台湾|境外|海外)')
_AGENT = re.compile(
    r'代理机构|招标代理|采购代理|项目管理|招标(?:采购|咨询|服务|有限|公司)|受.{1,45}委托|'
    r'中标人|供应商名称|中标供应商|成交供应商|公共资源交易中心|采购中心'
)
_UNIT = re.compile(
    r'教育局|教体局|民政局|司法局|信访办|卫健委|公安局|卫生健康|工会|管理局|文体旅局|服务中心|'
    r'技术中心|政府|委员会|共青团|妇联|学校|大学|学院|中学|小学|幼儿园|医院|卫生中心|教育体育|'
    r'研究院|救助站|职业技术|心理健康|教学仪器站|教师进修|机关|图书馆|办事处|福利院|某单位|某部'
)
_BRANCH = re.compile(r'分校|校区|分院|分行|分中心|异地|分公司')
_MISLEADING = re.compile(r'^(?:河北工业大学|四川美术学院|四川外国语大学|西藏民族大学|北京师范大学珠海|海南州)')
_ROLE = re.compile(r'^(?:采购人|采购单位|招标人|采购方|采购人[（(]甲方[)）])(?:名称|信息|及联系方式)?[：:|]+([^|，,。；;]{1,65})')
_ADDR = re.compile(r'^(?:采购人|招标人|采购单位|采购方)(?:的|联系|单位)?地址[：:|]+([^|，,。；;]{1,55})')
_DECOR = re.compile(r'^(?:[（(【〖\[][^\]】〗）)]{1,24}[】〗\]）)]|[·、：: ]|关于|公开遴选|为【|20\d\d年(?:度)?|[0-9一二三四五六七八九十]+[.、])+')
_PROV_SUFFIX = r'(?:壮族自治区|回族自治区|维吾尔自治区|自治区|省|市)$'
_BINGTUAN = '新疆生产建设兵团'


@lru_cache(maxsize=1)
def _places():
    data = json.loads((ROOT / 'config/province_evidence.json').read_text())['divisions']
    names = defaultdict(set)
    short = defaultdict(set)
    for code, name in data.items():
        province = re.sub(_PROV_SUFFIX, '', data[code[:2] + '0000'])
        names[name].add(province)
        if code.endswith('0000'):
            short[province].add(province)
        elif code.endswith('00') and name.endswith('市'):
            short[name[:-1]].add(province)
    names[_BINGTUAN].add(_BINGTUAN)
    other_names = re.compile('|'.join(sorted(short, key=len, reverse=True)))
    return names, short, max(map(len, names)), other_names


def _match(value, *, label=False, address=False):
    """Match longest leading place only, never a substring like 上海路."""
    names, short, limit, other_names = _places()
    for n in range(min(limit, len(value)), 1, -1):
        key = value[:n]
        if key in names:
            if len(names[key]) == 1 and not value[n:].startswith(('路', '街', '大道')):
                return next(iter(names[key])), key
            return None
    if address or _MISLEADING.match(value):
        return None
    for n in range(min(len(value), 9), 1, -1):
        key = value[:n]
        if key not in short or len(short[key]) != 1:
            continue
        rest = value[n:]
        # Short forms are only reliable as a region label or part of an
        # institution name. Avoid company head-office and branch inference.
        if not label and (not _UNIT.search(rest[:18]) or re.search(r'公司|集团', value[:36]) or _BRANCH.search(value[:36])):
            return None
        if any(short[place] != short[key] for place in other_names.findall(rest[:18])):
            return None
        if re.search('香港|澳门|台湾', rest[:25]) or rest.startswith(('路', '街', '大道', '区', '县', '镇', '村', '州')):
            return None
        return next(iter(short[key])), key
    return None


def _fields(text):
    """Only field-bound buyer details. Stop on the first non-buyer line."""
    in_buyer = False
    text = re.sub(r'([地名])\s*[\r\n]\s*([址称])(?=\s*[：:|])', r'\1\2', text)
    for line in text.splitlines():
        line = re.sub(r'\s+', '', line)
        line = re.sub(r'^(?:[一二三四五六七八九十0-9]+[.、]|[（(]\d+[）)])', '', line)
        if _AGENT.search(line):
            in_buyer = False
            continue
        match = _ADDR.match(line)
        if not match and in_buyer:
            match = re.match(r'^(?:单位|联系|通讯)?地址[：:|]+(.+)', line)
        if match:
            yield '采购人地址', match[1]
            in_buyer = False
            continue
        role = _ROLE.match(line)
        if role:
            yield '正文采购人', role[1]
            in_buyer = True
        elif in_buyer and (name := re.match(r'^(?:单位)?名称[：:|]+(.+)', line)):
            yield '正文采购人', name[1]
        elif (owner := re.match(r'^([^|，。；]{3,45})[（(]采购人[）)]', line)):
            yield '正文采购人', owner[1]
            in_buyer = False
        else:
            in_buyer = bool(re.fullmatch(r'(?:采购人|采购单位|招标人|采购方)信息[：:|]?', line))


def _texts(row, directory):
    if row.get('sourceQuality') != '正文已取得':
        return
    for item in row.get('fullTexts') or ():
        if not isinstance(item, dict):
            continue
        path = str(item.get('path') or '')
        if item.get('kind') not in {'公开公告正文', '公告正文'} or not re.fullmatch(r'bodies/[a-f0-9]{64}\.json', path):
            continue
        try:
            body = json.loads((directory / path).read_text())
        except (OSError, ValueError):
            continue
        if isinstance(body, dict) and item.get('url') and body.get('url') == item['url']:
            yield body.get('text') or ''


def _infer(row, directory):
    if row.get('intelligenceType') in ('政策/应用观察', '新闻', '政策'):
        return None
    title = re.sub(r'\s+', '', row.get('title') or '')
    buyer = re.sub(r'\s+', '', row.get('buyer') or '')
    title = _DECOR.sub('', title)
    if _FOREIGN.match(buyer) or _FOREIGN.match(title) or re.search(r'政策解读|工作动态|新闻报道|我校成功|印发', title):
        return None
    clues = []
    if buyer and not _AGENT.search(buyer) and not _BRANCH.search(buyer):
        clues.append(('采购人名称', buyer))
    if '｜' in title and row.get('diaryDates'):
        area = title.split('｜', 1)[0]
        if re.fullmatch(r'[\u4e00-\u9fff]{2,10}', area):
            clues.append(('巡检标题地区', area))
    subject = re.split(r'(?<=公告)[-—｜]|(?<=公示)[-—｜]|｜', title, 1)[0]
    if _UNIT.search(subject[:26]) and not _AGENT.search(subject) and not re.search(r'公司|集团', subject[:24]):
        clues.append(('标题采购单位', subject))
    for text in _texts(row, directory):
        clues.extend(_fields(text))
    matches = {}
    for source, raw in clues:
        if _FOREIGN.match(raw):
            return None
        result = _match(raw, label=source == '巡检标题地区', address=source == '采购人地址')
        if result and source != '巡检标题地区' and result[1] in _places()[1] and (
            _BRANCH.search(title) or (title.startswith(raw) and not _match(title))
        ):
            continue
        if result:
            province, word = result
            # Never expose personal addresses or contact details.
            if source == '采购人地址' or province not in matches:
                matches[province] = f'{source}含“{word}”'
    return next(iter(matches.items())) if len(matches) == 1 else None


def enrich_provinces(rows, *, directory=None):
    """Fill missing province and a public-safe explanation. Return changed count."""
    directory = Path(directory) if directory is not None else public_dir(ROOT)
    changed = 0
    for row in rows:
        if not row.get('province') and (result := _infer(row, directory)):
            row['province'], row['provinceEvidence'] = result
            changed += 1
    return changed
