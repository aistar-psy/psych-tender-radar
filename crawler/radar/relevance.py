"""Separate broad search recall from evidence of a psychology purchase.

A vocabulary hit is a discovery clue. This gate uses retained notice/attachment
text, never search snippets, to decide whether it belongs in the project list.
Missing evidence is quarantined for review; it does not prove market absence.
"""
import re
from .search_recipes import keyword_text

VERSION = '2026-12-21.1'
TARGET = re.compile(
    r'心理|心育|精神卫生|精神健康|精神障碍|精神测评|抑郁|焦虑|孤独症|自闭症|多动症|'
    r'情绪(?:调节|识别|训练|管理|疏导|宣泄|问题|监测)|无感式情感分析|压力管理|危机干预|'
    r'心灵驿站|舒心小屋|苏康驿站|心灵灯塔|阳光心灵|宣泄室|沙盘(?:游戏|治疗|咨询|辅导)|沙具|'
    r'生物反馈|正念|音乐放松|放松训练|减压(?:室|舱|训练|服务)|'
    r'团体辅导|认知神经|认知(?:训练|评估)|注意力(?:训练|测评|评估)|'
    r'自杀|自伤|校园欺凌|防欺凌|防霸凌'
)
# Keep the leading hotline assertion separate so TARGET retains its character
# prefix optimization on the many blocks without psychology terms.
HOTLINE_TARGET = re.compile(r'(?<![\d.])(?:12355|12356)(?![\d.]|(?:万|亿)?元)')

# A qualified device name can mean a physical therapy instrument. Strip
# only that occurrence, retaining separately specified psychology items.
SPECIALTY = re.compile(
    r'(?:盆底(?:肌|肌肉)?(?:康复|电刺激)?|胃肠(?:动力)?|肛肠|(?:功能性)?便秘|排便障碍)(?:电刺激与|电刺激及)?生物反馈'
    r'|生物反馈(?:胃(?:肠)?动力|胃肠道|神经肌肉刺激|神经功能重建|盆底(?:肌|康复)|及低频电刺激)'
    r'|生物反馈[,，](?=恢复盆底肌力)|生物反馈及Kegel训练'
    r'|吞咽(?:障碍)?(?:肌电)?生物反馈(?:刺激|治疗|训练)?仪'
    r'|肌电生物反馈仪(?=(?:PT治疗床|[^。|]{0,20}四肢联动))')
DRILL_SAND = re.compile(r'沙盘(?:推演|演练|作战|应急指挥)|(?:应急预案|战术|防汛|实战演练)沙盘')

# Each rule consumes only the incidental span, never a full sentence or
# document. A separate purchased service, even on the same line, can win.
INCIDENTAL = (
    ('任职健康要求', re.compile(
        r'(?:相貌端正|外貌端正|身体健康|身心健康|五官端正|仪表端庄)[，,、\s]*心理健康'
        r'(?=[，,、\s]*(?:无精神病|仪表|无传染|品行端正|无不良|无犯罪|品行良好|遵纪守法))')),
    ('评审证书', re.compile(
        r'心理咨询师(?:资格|职业资格|职业技能等级)?证书?(?=[的，,、\s]*(?:每有|满足|得|可得|加\d|每提供|有\d))'
        r'|心理咨询师(?=(?:、[\u4e00-\u9fff]{2,10}){1,4}证书的?[,，]\s*(?:有|得|满足|加|每))')),
    ('供应商名称', re.compile(
        r'(?:^|\|)[^\n|]{0,40}心理[^\n|]{0,14}(?:中心|有限公司|服务部|工作室|协会)\s*\|\s*[A-Z0-9]{18}(?=\s*\|)', re.M)),
    ('明确排除项', re.compile(r'不(?:含|包括|包含|采购)(?:定制)?心理沙盘(?:套装|设备)?')),
    ('空间设计表述', re.compile(r'(?:功能需求[和与及]|建筑形态(?:主动)?响应学习[和与])心理需求(?=[，。；,;])')),
)
_PROPERTY_SITE = re.compile(
    r'心理(?:健康|咨询|服务|辅导)(?:中心|室)(?=(?:[及和与、,，]?(?:司法鉴定所|卫生所|快递中心|行政楼|教学楼|办公楼|宿舍楼|食堂|图书馆)|的?(?:保洁|物业|清洁|清扫|卫生打扫)))')
_ADJACENT_ONLY = re.compile(r'生理(?:特征)?[、,，]心理特点|心理咨询师等配合工作人员定期开展相关的特色活动')
# Only consume an incidental subject or duty when both the procurement
# context and neighbouring terms match. Keep other items on the same line.
_CONTEXTUAL = (
    ('综合数据库学科列举', re.compile(r'期刊|数据库'),
     re.compile(r'(?:生命科学\s*[、，,]\s*心理学?(?=\s*[、，,]\s*(?:商业|经济))'
                r'|计量经济学和金融\s*[、，,]\s*心理学(?=\s*[、，,]\s*社会科学)'
                r'|学科包含教育\s*[、，,]\s*心理学?(?=\s*[、，,]\s*社会[、，,]经济管理))')),
    ('适应性培训课程列举', re.compile(r'退役(?:军人|士兵).*适应性培训'),
     re.compile(r'社情\s*[、，,]\s*心理学(?=\s*[、，,]\s*国家政策)')),
    ('教练临场职责', re.compile(r'教练(?:团队|员)?服务'),
     re.compile(r'临场指挥\s*[及与和、]\s*心理调控指导(?=\s*[，,]\s*赛后)')),
)
_MIXED_SCHOOL = re.compile(r'(?:教学楼|校舍|公寓楼|综合楼).*(?:建设|施工|工程)')
_ROOM_IN_PLAN = re.compile(
    r'教室[，,、](?:1|一)间心理(?:咨询|辅导)室(?=[，,、][一二三四五六七八九十\d]+间[^。；，、|\n]{0,10}教室)')
BIOFEEDBACK_NAME = re.compile(r'(?:脑电|团体)生物反馈(?:治疗|训练)?(?:仪|系统|设备)')
_DEVICE_USE = re.compile(r'情绪|情感调节|减压|压力调节|身心放松|认知能力评估|注意力缺陷|精神科')
PEOPLE_ONLY = '仅见服务对象心理特点或人员配备，未明确采购心理服务'
ROOM_ONLY = '仅见教学楼房间清单中的心理咨询室，未见独立心理服务或设备需求'
DEVICE_ONLY = '仅见团体或脑电生物反馈设备品名，心理用途尚待核实'
ADJACENT_SCOPES = {
    PEOPLE_ONLY: '仅有人员或服务背景线索，不计已核实心理采购金额',
    ROOM_ONLY: '未披露独立心理采购项目，不计整项工程金额',
    DEVICE_ONLY: '设备用途待核，不计已核实心理采购金额',
}
INCIDENTAL_HINT = re.compile(r'心理(?:学|[、，,](?:商业|经济|社会)|调控|健康|服务|咨询|辅导|特点|沙盘|需求)|心理[^|\n]{0,14}(?:中心|有限公司|服务部|工作室|协会)\s*\|')


def incidental_context(title, text):
    if '心理' not in text:
        return text, []
    reasons = []
    for label, rule in INCIDENTAL:
        text, n = rule.subn(' ', text)
        if n:
            reasons.append(label)
    for label, context, rule in _CONTEXTUAL:
        if context.search(title or ''):
            text, n = rule.subn(' ', text)
            if n:
                reasons.append(label)
    if re.search('物业|保洁|清洁', title or ''):
        text, n = _PROPERTY_SITE.subn(' ', text)
        if n:
            reasons.append('物业保洁地点')
    return text, reasons


def incidental_reason(title, texts):
    """Re-evaluate saved notices against all available evidence, not stale hits."""
    lines = [re.sub(r'[ \u3000\t]+', '', s) for s in texts if s]
    remaining, reasons = incidental_context(title, '\n'.join(lines))
    adjacent = bool(_ADJACENT_ONLY.search(remaining))
    rooms = devices = 0
    if _MIXED_SCHOOL.search(title or ''):
        remaining, rooms = _ROOM_IN_PLAN.subn(' ', remaining)
    if '生物反馈' in remaining and not _DEVICE_USE.search(remaining):
        remaining, devices = BIOFEEDBACK_NAME.subn(' ', remaining)
    if not (reasons or adjacent or rooms or devices):
        return None
    remaining = purchase_context(_ADJACENT_ONLY.sub(' ', remaining))
    if TARGET.search(remaining) or HOTLINE_TARGET.search(remaining):
        return None
    if devices:
        return DEVICE_ONLY
    if rooms:
        return ROOM_ONLY
    if adjacent and not reasons:
        return PEOPLE_ONLY
    return '仅命中' + '、'.join(reasons) + '，未定位独立的心理采购需求'


def specialty_reason(texts):
    """An independent positive anywhere in the notice/attachments vetoes exclusion."""
    combined = '\n'.join(re.sub(r'\s+', '', s) for s in texts if s)
    if not combined:
        return None
    disease, drill = SPECIALTY.search(combined), DRILL_SAND.search(combined)
    if not (disease or drill):
        return None
    remaining = purchase_context(combined)
    if TARGET.search(remaining) or HOTLINE_TARGET.search(remaining):
        return None
    return ('仅见专病治疗或躯体康复设备，未定位独立心理采购用途' if disease
            else '仅见演练推演类沙盘，未定位心理沙盘或心理服务用途')

def purchase_context(text):
    """Remove observed non-purchase senses without erasing actual training."""
    text = keyword_text(text)
    if '生物反馈' in text:
        text = SPECIALTY.sub(' ', text)
    # General employer liability in a tender is not a purchased service.
    text = re.sub(r'(?:工资|福利|食宿)[^。；\n]{0,36}人身安全[、，,及和与 ]+心理健康(?=等事项|等问题|等责任)', '', text)
    text = re.sub(r'核\s*心\s*理\s*念', '核心 理念', text)
    text = re.sub(r'中心理(?=化|论计算|$)', '中心 理', text)
    text = re.sub(r'研究中心\s*理(?=论)', '研究中心 理', text)
    text = re.sub(r'(?:急切|急躁|消费|从众|投机|侥幸)心理(?!\s*(?:测评|测试|评估|实验|研究|课程|教学|培训|咨询|辅导|学))|心理(?:价位|预期|准备)(?!\s*(?:测评|测试|评估|实验|研究|课程|教学|培训|咨询|辅导))', '', text)
    text = re.sub(r'(?:具备|具有|应有|拥有|强大|良好|较强|较好)(?:良好|强大|较强|较好)?的?(?:心理素质|情绪管理能力)(?!\s*(?:培训|课程|训练|提升))', '', text)
    # A comma-separated general-library genre is not an identified mental-health subpackage.
    text = re.sub(r'(?<=[、，])美育心理(?=[、，])', '', text)
    # Supplier identity alone says nothing about the purchased goods/services.
    text = re.sub(r'(?:供应商(?:名称)?(?:\s*[（(]乙方[）)])?|中标单位(?:为)?|中选机构名称|成交供应商)\s*[:：|]\s*[^\n|；;。，,:：]+', '', text)
    return text

def assess_relevance(title, blocks, *, body_available):
    sources = [{'text': title or '', 'locator': 'title', 'field': '标题'}]
    if body_available:
        sources += [dict(b, field='正文/公开附件') for b in blocks]
    evidence = []
    facility_purchase = bool(re.search(r'电梯(?:更换|维保|保养|维修|采购)', title or ''))
    supplier_next = False
    previous_url = None
    for block in sources:
        raw = block.get('text', '')
        source_url = block.get('source_url') or block.get('url') or ''
        name_only = supplier_next and source_url == previous_url and re.fullmatch(r'[^:：|\n]{2,100}(?:公司|学会|协会|学校|中心|研究院|工作室)', raw.strip())
        normalized = '' if name_only else purchase_context(incidental_context(title, raw)[0])
        if facility_purchase:
            normalized = re.sub(r'(?:精神心理|心理|精神)(?:科|门诊)|精神卫生中心', '', normalized)
        supplier_next = bool(re.fullmatch(r'(?:供应商(?:名称)?(?:[（(]乙方[）)])?|中标单位(?:为)?|中选机构名称|成交供应商)\s*[:：|]?\s*', raw))
        previous_url = source_url
        match = TARGET.search(normalized)
        hotline = HOTLINE_TARGET.search(normalized)
        if hotline is not None and (match is None or hotline.start() < match.start()):
            match = hotline
        if match:
            evidence.append({'term': match[0], 'field': block['field'],
                             'locator': block.get('locator', 'document'),
                             'url': block.get('source_url') or block.get('url') or '',
                             'text': normalized[max(0, match.start()-80):match.end()+160]})
    if evidence:
        status = 'related' if body_available else 'unconfirmed'
        reason = '标题或已取得采购正文/附件含心理用途证据' if body_available else '标题有心理线索，正文用途尚待核验'
    elif body_available:
        status, reason = 'review_required', '已取得文本未发现心理采购用途；宽泛母包、文化口号及服务礼仪用语不能作为入库依据'
    else:
        status, reason = 'unconfirmed', '正文尚未取得，不能确认或排除心理子包'
    return {'version': VERSION, 'status': status, 'reason': reason, 'evidence': evidence[:8]}


def attach_relevance_audit(data, quarantined, audit_dir, public):
    """Persist the same review receipt for normal exports and saved-text refreshes."""
    import collections
    import json
    import shutil
    from pathlib import Path
    audit_dir, public = Path(audit_dir), Path(public)
    audit_dir.mkdir(parents=True, exist_ok=True)
    records = [q for q in quarantined if q['reason']=='psychology_evidence_missing']
    removed = [q['project'] for q in records if q['scope']=='archive']
    annual = lambda p: any(data['yearRange']['start']<=str(d)[:10]<=data['yearRange']['end'] for d in [p.get('publishedAt')]+[e.get('publishedAt') for e in p.get('events', [])] if d)
    reasons = {scope:dict(collections.Counter(q['reason'] for q in records if q['scope']==scope)) for scope in ('archive','historicalRunRows')}
    receipt = {'builtAt':data['builtAt'], 'ruleVersion':VERSION,
               'archiveBefore':len(data['archiveProjects'])+len(removed),
               'archiveAfter':len(data['archiveProjects']), 'archiveRemoved':len(removed),
               'annualRemoved':sum(annual(p) for p in removed),
               'historicalRowsRemoved':sum(q['scope']=='historicalRunRows' for q in records),
               'reasons':reasons,
               'method':'基于已保存公告/附件文本核验心理用途；相关性复核不等于新增正文抓取',
               'limitation':'缺少心理用途证据的记录移出项目列表并保留待复核，不据此断言原项目绝无心理子包；正文未取得的线索仍待核验。'}
    data['relevanceAudit'] = {**receipt, 'reviewRows':[{'title':p['title'], 'sourceUrl':p['sourceUrl'], 'reason':p['relevance']['reason']} for p in removed]}
    (audit_dir/'quarantined.json').write_text(json.dumps(records, ensure_ascii=False, indent=2))
    (audit_dir/'receipt.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
    for q in records:
        for ref in q['project'].get('fullTexts', []):
            path = ref['path']
            if not path.startswith('bodies/') or '..' in Path(path).parts:
                raise ValueError('Invalid public body path')
            dest = audit_dir/path; dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists():shutil.copy2(public/path, dest)
    return receipt
