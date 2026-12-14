from .search_recipes import keyword_text
from .relevance import assess_relevance, purchase_context
"""Conservative rule extraction: every candidate retains its source evidence."""
import re
from datetime import datetime
from decimal import Decimal

PSYCH = r'心理|心育|情绪|精神卫生|精神健康|抑郁|焦虑'
EDU = r'义务教育|职业教育中心|教师发展中心|学校|校园|学生|中小学|中学|小学|幼儿园|教育(?:和|与)?(?:科技|科学技术)?(?:和)?(?:体育)?局|教体局|教育厅|教育委员会|教委|大学|高校|学院'
MEDICAL = r'医院|诊疗|病房|医疗|临床'
PRODUCT = re.compile(r'[^，。；：:|\n]{0,25}(?:系统|平台|设备|软件|量表|仪器|机器人|训练仪|测评工具|咨询室|课程|培训|服务|终端)')
DATE = r'(\d{4})\s*[年./-]\s*(\d{1,2})\s*[月./-]\s*(\d{1,2})\s*日?(?:[ T\s]*(\d{1,2})\s*[:：点时]\s*(\d(?:\s*\d)?)\s*分?(?:(?:[:：]|分)\s*(\d{2})\s*秒?)?)?'
BUYER_LABEL = r'(?:采购人(?:名称)?(?:[（(]甲方[）)])?|采购单位(?:名称)?)'


def _buyer(blocks,url):
    headers={}
    def valid(value):
        return len(value)>=2 and bool(re.search(r'[\u4e00-\u9fffA-Za-z]',value)) and not re.fullmatch(r'(?:采购项目名称|采购需求概况|名称|采购人信息)',value) and not re.search(r'QQ|服务群|联系电话',value,re.I)
    for index,block in enumerate(blocks):
        line=block['text']; candidates=[]; evidence_text=line
        narrative=re.match(r'^([^，。；|\n]{2,60}医院)于20\d{2}年\d{1,2}月\d{1,2}日进行了(?:公开)?采购',line)
        if narrative:candidates.append(narrative.group(1))
        if block.get('kind')=='table_row':
            key=(block.get('source_url',url),block.get('locator','').rsplit('/row:',1)[0])
            cells=[c.strip() for c in line.split('|')]
            named=[i for i,c in enumerate(cells) if re.fullmatch(BUYER_LABEL,c)]
            # Multiple column labels indicate a header, not a label/value row.
            if named and any(re.fullmatch(r'采购项目名称|项目名称|采购需求概况',c) for c in cells): headers[key]=named
            elif key in headers:
                candidates.extend(cells[i] for i in headers[key] if i<len(cells))
        candidates.extend(m.group(1).strip() for m in re.finditer(BUYER_LABEL+r'\s*[:：|]\s*([^\n|；;]{2,100})',line))
        if block.get('kind')!='table_row' and re.fullmatch(r'\s*(?:\d+[.、]\s*)?'+BUYER_LABEL+r'\s*[:：]\s*',line) and index+1<len(blocks):
            following=blocks[index+1]
            value=following['text'].strip()
            if following.get('source_url',url)==block.get('source_url',url) and following.get('kind')!='table_row' and not re.search(r'[:：|\n]',value):
                candidates.append(value)
                evidence_text=line+' '+value
        if re.search(r'采购人信息',line):
            section=line
            for following in blocks[index+1:index+4]:
                if following.get('source_url',url)!=block.get('source_url',url) or re.search(r'采购代理',following['text']): break
                section+='\n'+following['text']
            match=re.search(r'采购人信息\s*(?:单位)?名\s*称\s*[:：|]\s*([^\n|；;]{2,100})',section)
            if match:
                candidates.append(match.group(1).strip())
                evidence_text=section
        for name in candidates:
            if valid(name):
                return name,{'text':evidence_text,'locator':block.get('locator','document'),'url':block.get('source_url',url)}
    return None,None



def project_number_text(value):
    if value is None:
        return None
    compact=re.sub(r'\s+', '', str(value))
    if re.search(r'点击查看|登录(?:后)?查看|开通会员|仅会员|[＊*×]{2,}',compact) or re.fullmatch(r'[#＊*×_-]+|暂无|未公开|未提供|无',compact):
        return None
    if re.fullmatch(r'公告类型|发布时间|产品名称|申报学院|所属领域|采购条目名称|(?:采购)?项目名称|采购单位|采购人|项目编号|预算金额|合同名称', re.sub(r'[\s:：]', '', value)):
        return None
    depth = 0
    for index, character in enumerate(value):
        if character in ('(', '（'):
            depth += 1
        elif character in (')', '）'):
            if depth == 0:
                return value[:index].strip()
            depth -= 1
    return re.sub(r'[（(][^）)]*$', '', value).strip()


def _dated(text,label,tz,warnings):
    def clock(match):
        part,hour=match.group(1),int(match.group(2))
        if hour>12:return match.group(0)
        if part in ('下午','晚上') and hour<12:hour+=12
        elif part in ('上午','凌晨') and hour==12:hour=0
        elif part=='中午' and hour<11:hour+=12
        return str(hour)
    text=re.sub(r'(上午|下午|晚上|凌晨|中午)\s*(\d{1,2})(?=[:：点时])',clock,text)
    match=re.search(label+r'\s*[:：|]?\s*'+DATE,text)
    if not match: return None
    try:
        parts=tuple(re.sub(r'\s+','',x) if x else x for x in match.groups())
        dt=datetime(int(parts[0]),int(parts[1]),int(parts[2]),int(parts[3] or 0),int(parts[4] or 0),int(parts[5] or 0),tzinfo=tz)
        return dt.isoformat() if parts[3] is not None else dt.date().isoformat()
    except ValueError:
        warnings.append('invalid labeled date ignored'); return None


def analyze_document(doc: dict, url: str, now: str) -> dict:
    warnings=list(doc.get('warnings',[]))
    try:
        current=datetime.fromisoformat(now.replace('Z','+00:00'))
        if current.tzinfo is None: raise ValueError('now must include timezone')
    except ValueError as exc:
        raise ValueError('now must be an ISO timestamp with timezone') from exc
    blocks=doc.get('blocks') or [{'text':doc.get('text',''),'locator':'document','kind':'text'}]
    text=doc.get('text','') or '\n'.join(b['text'] for b in blocks)
    corpus=keyword_text(doc.get('title','')+'\n'+text)
    classification_corpus=purchase_context(corpus)
    if re.search(r'物业|保洁|安保|保安|后勤',doc.get('title','')) and not re.search(PSYCH,keyword_text(doc.get('title',''))):
        # Remove explicit staff qualifications only; purchased courses remain relevant.
        staff_quality=r'(?:具备|具有|应有|拥有|强大|良好|较强|较好)(?:良好|强大|较强|较好)?的?(?:心理素质|情绪管理能力)(?!\s*(?:培训|课程|训练|提升))'
        classification_corpus=re.sub(staff_quality,'',classification_corpus)
    psych=bool(re.search(PSYCH,classification_corpus)); edu=bool(re.search(EDU,corpus))
    medical=bool(re.search(MEDICAL,corpus))
    ordinary=bool(re.search(r'普通椅|轮椅|病床|办公家具|保洁|物业|空调',corpus))
    specific=bool(re.search(r'心理(?:测评|评估|咨询|辅导|干预|健康教育)|心育|情绪(?:调节|识别|训练)|抑郁(?:评估|筛查)',corpus))
    title=doc.get('title','')
    title_psych=bool(re.search(PSYCH+r'|脑电生物反馈(?:治疗|训练)',keyword_text(title)))
    school_audience=bool(re.search(r'中小学|幼儿园|师生心理|心理教学|教学实训|面向.{0,10}学生',title))
    hospital_package=psych and bool(re.search(r'附属医院.*(?:医疗设备|病区|病房)',title))
    if not school_audience and (hospital_package or (title_psych and re.search(MEDICAL,title))):
        category='其他心理'
    elif title_psych and re.search(EDU,title) and re.search(r'平台|系统|心理健康|心育|心理测评',title):
        category='教育核心'
    elif medical and ordinary and not specific:
        category='排除'
    elif psych and edu and not (medical and re.search(r'诊疗|临床',corpus)):
        category='教育相关' if re.search(r'教师.*(?:培训|咨询)|家长.*(?:培训|咨询)',corpus) and not re.search(r'校园|学生|心育',corpus) else '教育核心'
    elif psych and re.search(r'未成年人|未保|青少年|家庭教育|家长教育',corpus) and not medical:
        category='教育相关'
    elif psych:
        category='其他心理'
    else:
        category='待核验'
    evidence=[{'text':b['text'],'locator':b.get('locator','document'),'url':b.get('source_url',url)} for b in blocks if re.search(PSYCH+'|'+EDU+'|健康画像',b['text'])][:8]
    result={'title':doc.get('title',''),'project_number':None,'published_at':None,'deadline':None,'category':category,'category_evidence':evidence,'products':[],'parameters':[],'amounts':[],'warnings':warnings}
    result['buyer'],result['buyer_evidence']=_buyer(blocks,url)
    notice_types=('更正公告','终止公告','废标公告','中标（成交）结果公告','成交结果公告','中标结果公告','成交公告','中标公告','中标公示','中标通知书','合同公告','采购意向','招标计划','竞争性磋商公告','竞争性谈判公告','询价公告','招标公告','招标通告','采购信息公告','采购公告','采购通告','采购公示')
    # Links to related notices and tender boilerplate often mention an
    # amendment or failed bid. Prefer the document's own heading.
    result['notice_type']=next((kind for kind in notice_types if kind in title),None)
    if not result['notice_type']:
        result['notice_type']=next((kind for kind in ('流标公告','磋商公告','谈判公告','竞价公告','比选公告','遴选公告') if kind in title),None)
    if not result['notice_type'] and '结果公告' in title and not re.search(r'候选|流标|废标|终止|更正|变更',title):
        if re.search(r'(?:成交|中标)供应商|供应商名称|中标[（(]成交[）)]信息|中标金额|成交金额',corpus):
            result['notice_type']='成交结果公告'
    if not result['notice_type']:
        result['notice_type']=next((kind for kind in notice_types if kind in corpus),None)
    if '结果公示' in title and not re.search(r'候选|废标|终止|更正',title) and re.search(r'成交结果信息|中标[（(]成交[）)]信息|中标单位为\s*[:：]',corpus): result['notice_type']='成交结果公告'
    if not result['notice_type'] and '采购项目结果公告' in title and not re.search(r'候选|废标|终止|更正',title) and re.search(r'成交供应商(?:名称)?\s*[:：]',corpus):
        result['notice_type']='成交结果公告'
    if '中选结果' in title and not re.search(r'候选|废标|终止|更正',title) and re.search(r'中选机构名称\s*[:：|]',corpus):
        result['notice_type']='成交结果公告'
    result['is_procurement']=bool(re.search(r'采购(?:信息)?公告|采购通告|采购公示|招标(?:公告|通告)|磋商公告|谈判公告|询价公告|采购意向|(?:成交|中标)(?:[（(]成交[）)])?(?:结果)?(?:公告|公示|明细)|中标通知书|合同公告|招标计划|采购项目|采购需求|采购预算|预算金额|项目编号|采购编号|招标编号',corpus))
    if re.search(r'更正公告|终止公告|废标公告',corpus) and re.search(r'响应|投标|采购|招标|供应商|成交|中标|磋商',corpus):
        result['is_procurement']=True
    if re.search(r'比选公告|遴选公告',corpus) and re.search(r'供应商|报价文件|采购|招标',corpus):
        result['is_procurement']=True
    if result['notice_type']=='成交结果公告' and re.search(r'结果公示|中选结果',title):
        result['is_procurement']=True
    result['procurement_hint']=result['is_procurement']
    result['content_status']=doc.get('content_status','available')
    result['relevance']=assess_relevance(title,blocks,body_available=result['content_status']!='unavailable')
    if result['content_status']=='unavailable': result['is_procurement']=None
    number=re.search(r'(?:项目编号|项目号|采购编号|招标编号|采购计划编号)\s*[:：|]\s*([A-Za-z0-9\u4e00-\u9fff][A-Za-z0-9\u4e00-\u9fff_.()（）\[\]〔〕【】/—-]{2,79})',text)
    if not number:
        own='\n'.join(b['text'] for b in blocks if b.get('source_url',url)==url)
        number=re.search(r'(?m)^[ \t]*(?:\d+[.、][ \t]*)?采购[ \t]*\n[ \t]*编号\s*[:：]\s*([A-Za-z0-9\u4e00-\u9fff][A-Za-z0-9\u4e00-\u9fff_.()（）\[\]〔〕【】/—-]{2,79})',own)
    if number: result['project_number']=project_number_text(number.group(1))
    date_label=r'(?:发布日期|发布时间|公告日期|公告发布时间|信息提供日期|信息时间)'
    primary_blocks=[b for b in blocks if b.get('source_url',url)==url]
    for selected in ([b for b in primary_blocks if b.get('kind')=='metadata'], [b for b in primary_blocks if b.get('kind')!='table_row'], primary_blocks):
        date_text='\n'.join(b['text'] for b in selected)
        result['published_at']=_dated(date_text,date_label,current.tzinfo,warnings)
        if not result['published_at'] and selected and all(b.get('kind')=='metadata' for b in selected):
            result['published_at']=_dated(date_text,r'(?:时间|日期)',current.tzinfo,warnings)
        if result['published_at']: break
    if not result['published_at']:
        for block in blocks:
            if block.get('kind')=='metadata':
                result['published_at']=_dated(block['text'],r'(?:时间|日期)',current.tzinfo,warnings)
                if result['published_at']: break
    if not result['published_at']:
        from .intelligence import header_publication_date
        result['published_at']=header_publication_date({**doc,'blocks':primary_blocks})
    result['bid_at']=result['published_at']
    result['bid_at_semantics']='公开发布日期'
    result['opening_at']=_dated(text,r'(?:(?:开标|开启)(?:\s*[（(]\s*谈判\s*[）)])?\s*(?:时间|日期)|(?:开标|开启)\s*[:：]?\s*时间|询价\s*开始\s*(?:时间|日期))',current.tzinfo,warnings)
    buyer_name=result['buyer'] or ''
    result['buyer_type']='B/企业' if re.search(r'公司|集团|企业',buyer_name) else ('G/事业单位' if re.search(r'职业教育中心|教师发展中心|大学|学院|学校|小学|中学|幼儿园|教育(?:和|与)?(?:科技|科学技术)?(?:和)?(?:体育)?局|教体局|教育厅|委员会|政府|管理局|管理中心|事业单位',buyer_name) else '未知')
    result['buyer_type_evidence']={'method':'根据采购人名称规则推断，待核验','text':buyer_name,'url':url} if buyer_name else {'method':'采购人未识别，未知'}
    primary_text=re.split(r'采购代理(?:机构)?(?:信息)?',text,maxsplit=1)[0]
    candidates=[]
    buyer_section=re.search(r'采购人(?:信息|名称)?[\s\S]{0,600}',primary_text)
    if buyer_section:
        address=re.search(r'地\s*址\s*[:：|]\s*([^\n|]{2,150})',buyer_section.group(0))
        if address: candidates.append(address.group(1))
    candidates.extend(m.group(1) for m in re.finditer(r'(?:项目实施地点|项目所在地|所属地区|项目地点|采购人地址)\s*[:：|]\s*([^\n|]{2,150})',primary_text))
    if buyer_name: candidates.append(buyer_name)
    provinces='北京市 天津市 上海市 重庆市 河北省 山西省 辽宁省 吉林省 黑龙江省 江苏省 浙江省 安徽省 福建省 江西省 山东省 河南省 湖北省 湖南省 广东省 海南省 四川省 贵州省 云南省 陕西省 甘肃省 青海省 台湾省 内蒙古自治区 广西壮族自治区 西藏自治区 宁夏回族自治区 新疆维吾尔自治区 香港特别行政区 澳门特别行政区'.split()
    matched={province for candidate in candidates for province in provinces if province in candidate}
    result['province']=next(iter(matched)) if len(matched)==1 else None
    if len(matched)>1: warnings.append('采购方地区证据冲突，省份待核验')
    result['deadline']=_dated(text,r'(?:(?:响应|投标)(?:\s*[（(]\s*响应\s*[）)])?\s*(?:截止\s*时间|截止\s*日期)|(?:提交|递交)(?:响应|投标)文件\s*[:：]?\s*(?:截止时间|截止日期)|(?:响应|投标)文件(?:提交|递交)\s*(?:截止时间|截止日期))',current.tzinfo,warnings)
    amount_re=re.compile(r'(?P<label>预算金额(?:（亦是最高限价）)?|采购预算|项目预算|最高限价|最高投标限价|中标[（(]成交[）)]金额|成交金额|成交价|中选金额|中标金额|中标价格|合同金额|预算)\s*(?:更正为|为)?\s*[:：|]?\s*(?:人民币)?\s*(?P<symbol>[¥￥]?)\s*(?P<value>\d[\d,]*(?:\.\d+)?)\s*(?P<unit_open>[（(])?\s*(?P<unit>亿元|万元|元)?(?(unit_open)\s*[）)])')
    total_price_sources = {
        b.get('source_url', url) for b in blocks
        if re.search(r'中标类型\s*[:：|]\s*总价中标', b['text'])
    }
    seen=set()
    table_headers={}
    amount_headers={}
    for bi,b in enumerate(blocks):
        line=b['text']; loc=b.get('locator','document')
        ev={'text':line,'locator':loc,'url':b.get('source_url',url)}
        amount_line=line
        amount_blocks=[b]
        # Some publishers put the currency unit before the amount. Their shared
        # yuan/percentage label needs an explicit total-price award declaration.
        field_amount = re.fullmatch(
            r'\s*(?P<label>预算金额|采购预算|项目预算|最高限价|中标[（(]成交[）)]金额|'
            r'成交金额|中标金额|合同金额)\s*[（(]\s*(?P<unit>亿元|万元|元)\s*[）)]\s*'
            r'(?P<percent>\\?\s*[（(]\s*%\s*[）)])?\s*[:：|]\s*'
            r'(?P<value>\d[\d,]*(?:\.\d+)?)\s*(?P<value_unit>亿元|万元|元)?\s*',
            line)
        if field_amount:
            same_unit = not field_amount['value_unit'] or field_amount['value_unit'] == field_amount['unit']
            total_price = b.get('source_url', url) in total_price_sources
            if same_unit and (not field_amount['percent'] or total_price):
                label = field_amount['label']
                kind = '合同' if '合同' in label else '预算' if '预算' in label else '限价' if '限价' in label else '成交'
                value = Decimal(field_amount['value'].replace(',', '')) * {
                    '亿元': Decimal(100000000), '万元': Decimal(10000), '元': Decimal(1)
                }[field_amount['unit']]
                result['amounts'].append(dict(ev, type=kind, value=float(value), currency='CNY', raw=line))
        def valid(m):
            tail=amount_line[m.end():].lstrip()
            return bool(m['unit'] or m['symbol']) and not re.match(r'[/／每]',tail) and not (not m['unit'] and tail.startswith(('（','(')))
        matches=[m for m in amount_re.finditer(amount_line) if valid(m)]
        if not matches and re.search(r'预算|限价|中标[（(]成交[）)]金额|成交金额|成交价|中选金额|中标金额|中标价格|合同金额',line) and b.get('kind')!='table_row':
            for following in blocks[bi+1:bi+4]:
                if following.get('source_url',url)!=b.get('source_url',url) or following.get('kind')=='table_row': break
                amount_blocks.append(following)
                amount_line+=' '+following['text']
                matches=[m for m in amount_re.finditer(amount_line) if valid(m) and m.start()<len(line)]
                if matches: break
        for m in matches:
            kind='合同' if '合同' in m['label'] else ('预算' if '预算' in m['label'] else ('限价' if '限价' in m['label'] else '成交'))
            value=Decimal(m['value'].replace(',',''))*{'亿元':Decimal(100000000),'万元':Decimal(10000),'元':Decimal(1)}[m['unit'] or '元']
            kinds=[kind,'限价'] if '亦是最高限价' in m['label'] else [kind]
            for kind in kinds:
                key=(kind,str(value),loc)
                if key not in seen:
                    result['amounts'].append(dict(ev,text=amount_line,type=kind,value=float(value),currency='CNY',raw=m.group(0),source_locators=[item.get('locator','document') for item in amount_blocks])); seen.add(key)
        if re.search(r'预算金额|采购预算|最高限价|中标[（(]成交[）)]金额|成交金额|成交价|中选金额|中标金额',line) and re.search(r'¥|￥|人民币',line) and not amount_re.search(line):
            warnings.append('金额待核验：'+loc+' '+line[:180])
        tabular_product=False
        if b.get('kind')=='table_row':
            table_key=(b.get('source_url',url),loc.rsplit('/row:',1)[0])
            cells=[c.strip() for c in line.split('|')]
            monetary=[(i,c) for i,c in enumerate(cells) if re.search(r'预算(?:金额)?|最高限价|中标[（(]成交[）)]金额|成交金额|成交价|中选金额|中标金额',c) and not re.search(r'\d',c)]
            if monetary:
                amount_headers[table_key]=[(i,c,i+1 if i+1<len(cells) and cells[i+1] in ('单位','金额单位','币种单位') else None) for i,c in monetary]
            elif table_key in amount_headers:
                for index,header,unit_index in amount_headers[table_key]:
                    if re.search(r'(?:亿元|万元|元)\s*[/／每]',header): continue
                    if index>=len(cells): continue
                    unit=re.search(r'亿元|万元|元',header)
                    number_cell=re.fullmatch(r'[¥￥]?\s*(\d[\d,]*(?:\.\d+)?)\s*(亿元|万元|元)?(?:人民币)?',cells[index])
                    if not number_cell:continue
                    separate=cells[unit_index] if unit_index is not None and unit_index<len(cells) else ''
                    if re.search(r'(?:亿元|万元|元)\s*[/／每]',separate):continue
                    currency_cell=separate if separate in ('亿元','万元','元') else ''
                    units={x for x in (number_cell.group(2),unit.group(0) if unit else None,currency_cell) if x}
                    if len(units)!=1:continue
                    unit_name=units.pop()
                    kind='预算' if '预算' in header else ('限价' if '限价' in header else '成交')
                    value=Decimal(number_cell.group(1).replace(',',''))*{'亿元':Decimal(100000000),'万元':Decimal(10000),'元':Decimal(1)}[unit_name]
                    result['amounts'].append(dict(ev,type=kind,value=float(value),currency='CNY',raw=header+'：'+cells[index]+(' '+currency_cell if currency_cell else '')))
            if any(re.search(r'标的名称|产品名称|货物名称|设备名称|服务名称',c) for c in cells):
                table_headers[table_key]=cells
            elif psych and table_key in table_headers:
                headers=table_headers[table_key]
                for index,header in enumerate(headers):
                    if re.search(r'标的名称|产品名称|货物名称|设备名称|服务名称',header) and index<len(cells) and cells[index]:
                        result['products'].append(dict(ev,name=cells[index],review_status='候选，待业务复核'))
                        tabular_product=True
                quantity_indices=[i for i,h in enumerate(headers) if '数量' in h]
                if tabular_product and any(i<len(cells) and re.search(r'\d',cells[i]) for i in quantity_indices):
                    result['parameters'].append(dict(ev,review_status='候选，待业务复核'))
        if re.search(PSYCH,line) and not tabular_product:
            for match in PRODUCT.finditer(line):
                result['products'].append(dict(ev,name=match.group(0).strip(),review_status='候选，待业务复核'))
        fulfillment = psych and re.search(r'部署|交付|实施周期|服务期|云服务|软件服务|质保|维保|技术支持|履约|验收|系统配置|存储容量',line) and re.search(r'\d+\s*(?:个)?(?:工作日|日|天|月|年|GB|TB)|≥|≤|不少于|不低于|不超过',line,re.I)
        if not tabular_product and (fulfillment or (re.search(PSYCH,line) or b.get('kind')=='table_row') and re.search(r'≥|≤|不少于|不低于|不超过|支持|规格|参数|并发|数量\s*[:：]?\s*\d|\d+\s*(?:套|台|个|人|秒|寸|GB|TB)',line,re.I)):
            result['parameters'].append(dict(ev,review_status='候选，待业务复核'))
    warnings.append('规则提取，待业务复核；仅保留原文候选，不代表完整参数清单')
    return result
