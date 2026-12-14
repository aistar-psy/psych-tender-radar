"""Evidence-backed display fields; never turn snippets into acquired bodies."""
import hashlib,json,re,os
from pathlib import Path
from functools import lru_cache
from urllib.parse import urlsplit
from .search_recipes import load_recipes,keyword_text,match_recipes,clauses
from .documents import content_issue
from .public_safety import redact_public
from .relevance import assess_relevance

PARSE_CACHE_DIR=Path(__file__).resolve().parents[1]/'data/html-parse-cache'

@lru_cache(maxsize=1)
def parser_signature():
 import bs4
 return hashlib.sha256(Path(__file__).with_name('documents.py').read_bytes()+bs4.__version__.encode()).hexdigest()

def cached_html_parse(raw,url,content_type='text/html'):
 from .documents import parse_document
 signature=parser_signature();raw_sha=hashlib.sha256(raw).hexdigest()
 key=hashlib.sha256((signature+'|'+raw_sha+'|'+url+'|'+content_type).encode()).hexdigest();path=PARSE_CACHE_DIR/(key+'.json')
 try:
  saved=json.loads(path.read_text());encoded=json.dumps(saved['parsed'],ensure_ascii=False,sort_keys=True)
  if saved.get('input_sha256')==raw_sha and saved.get('parser_signature')==signature and saved.get('url')==url and saved.get('parsed_sha256')==hashlib.sha256(encoded.encode()).hexdigest():return saved['parsed']
 except (OSError,ValueError,KeyError,TypeError):pass
 parsed=parse_document(raw,url,content_type);encoded=json.dumps(parsed,ensure_ascii=False,sort_keys=True)
 try:
  PARSE_CACHE_DIR.mkdir(parents=True,exist_ok=True);temp=path.with_suffix('.'+str(os.getpid())+'.tmp')
  temp.write_text(json.dumps({'input_sha256':raw_sha,'parser_signature':signature,'url':url,'parsed_sha256':hashlib.sha256(encoded.encode()).hexdigest(),'parsed':parsed},ensure_ascii=False));temp.replace(path)
 except OSError:pass
 return parsed

def match_evidence(title,blocks,url,body_label='正文'):
 sources=[{'text':title,'locator':'title','source_url':url,'field':'标题'}]+[{**b,'field':body_label} for b in blocks]
 for b in sources:
  b['_normalized']=keyword_text(b.get('text',''));b['_folded']=b['_normalized'].casefold()
 out=[]
 for family in load_recipes()['families']:
  for term in family['terms']:
   for b in sources:
    text=b['_normalized'];i=b['_folded'].find(term.casefold())
    if i>=0:
     out.append({'term':term,'point':family['name'],'field':b['field'],'locator':b.get('locator','document'),'url':b.get('source_url',url),'text':text[max(0,i-50):i+len(term)+90]});break
 # Include explicit A/D/E/F aliases absent from the family table, e.g. 防霸凌.
 family_terms={t for f in load_recipes()['families'] for t in f['terms']}
 points={'A':'心理直接词','D':'场景与建设词','E':'服务与师资词','F':'风险与干预词'}
 for recipe in load_recipes()['recipes']:
  if recipe['id'] not in points:continue
  selected=sources[:1] if recipe['field']=='title' else sources
  for clause in clauses(recipe['syntax']):
   for term in clause:
    if term in family_terms:continue
    for b in selected:
     text=b['_normalized'];i=b['_folded'].find(term.casefold())
     if i>=0:
      out.append({'term':term,'point':points[recipe['id']],'field':b['field'],'locator':b.get('locator','document'),'url':b.get('source_url',url),'text':text[max(0,i-50):i+len(term)+90]});break
 return list({(h['term'],h['field'],h['url']):h for h in out}.values())

def supplier_name(value):
 """Normalize explicit award names, rejecting form labels and blank stamps."""
 name=value.strip(' ：:　').split('供应商地址')[0].strip()
 name=re.sub(r'\s*[（(](?:加盖|盖)?(?:供应商)?(?:单位)?公?章[）)]\s*$','',name).strip()
 if not 3<=len(name)<=100 or re.search(r'详见|填写|名称|联系人|地址|资格|不得|应当|应具备|^/|^无$|项目编号|招标编号',name):return None
 compact=re.sub(r'\s+','',name)
 if re.fullmatch(r'(?:供应商)?(?:统一)?社会信用代码(?:号)?|[A-Z0-9]{18}',compact):return None
 if re.fullmatch(r'(?:供应商|中标单位|成交供应商)?(?:联系)?地址|所在地',compact):return None
 if re.fullmatch(r'(?:成交价|成交金额|中标价|中标金额)(?:[（(](?:万|亿)?元[）)])?',compact):return None
 if re.fullmatch(r'[_*＊×—-]+|[（(]?(?:(?:加盖|盖)?(?:供应商)?(?:单位)?(?:公章|章)|全称及公章|供应商全称并加盖公章|单位性质|签字)[）)]?',compact):return None
 if re.fullmatch(r'(?:磋商)?(?:响应|投标)?文件(?:格式|签字[、，和及或]*盖章)|(?:法定代表人|授权代表|被授权人|法定代表人或被授权代表)(?:[（(].*[）)])?|签(?:字|名)[、，和及或]*盖章(?:要求)?',compact):return None
 if re.fullmatch(r'(?:联系方式|统一社会信用代码|组织机构代码|信用代码号|电子邮箱|税务登记机关|投标资质|中标价|建造师(?:姓名)?|招标人|招标代理机构|监管机构|监督机构|企业资质|供应商报价|供应商特殊性质|上年营业收入|营业执照(?:号)?|注册号码?|发证机关|资产总额|营业范围(?:[（(](?:主营|兼营)[）)])?|基本开户行|基本账户开户银行|基本账户银行账号|时[间]|技术负责人|成立时间|注册资金|经营范围|最高限价|合同条款响应|合同履行期限|磋商有效期|投标有效期|投标报价|响应文件报价|响应文件有效性|响应有效期|服务期(?:限)?|服务内容及要求|交货期(?:、质保期)?|质保期|其他实质性要求|单位)(?:[（(]万元[）)]|[:：]万元)?',compact):return None
 if re.fullmatch(r'[二〇零一两三四五六七八九十\d]+年(?:月|\d+月)?',compact):return None
 return name

def awarded_suppliers(title,blocks,url,notice_type=None):
 contract='合同公告' in title or notice_type=='合同公告'
 selected_result='中选结果' in title and any(re.search(r'中选机构名称\s*[:：|]',b.get('text','')) for b in blocks)
 explicit_result='结果公示' in title and any(re.search(r'成交结果信息|中标[（(]成交[）)]信息|中标单位为\s*[:：]', b.get('text','')) for b in blocks)
 if not (contract or selected_result or explicit_result or re.search(r'采购(?:项目)?结果公告',title) or re.search(r'(?:中标|成交).*?(?:公告|公示|结果|通知书)',title)) or re.search(r'候选|废标|终止|更正',title):return []
 out=[];seen=set();headers={}
 def add(value,b):
  name=supplier_name(value)
  if not name:return
  if name not in seen:seen.add(name);out.append({'name':name,'role':'合同供应商' if contract else '中选机构' if selected_result else '中标单位','url':b.get('source_url',url),'locator':b.get('locator','document'),'text':b['text']})
 for bi,b in enumerate(blocks):
  line=b.get('text','');cells=[s.strip() for s in line.split('|')];key=(b.get('source_url',url),b.get('locator','').rsplit('/row:',1)[0])
  if selected_result:
   for m in re.finditer(r'中选机构名称\s*[:：|]\s*([^\n|；;，。,]{3,100})',line):add(m[1],b)
  for m in re.finditer(r'中标单位为\s*[:：]\s*([^\n|；;，。,]{3,100})',line):add(m[1],b)
  if contract:
   for m in re.finditer(r'供应商\s*[（(]乙方[）)]\s*[:：]\s*([^\n|；;]{3,100})',line):add(m[1],b)
  for m in re.finditer(r'(?:供应商名称|中标(?:单位|人)(?:名称)?|成交(?:供应商|单位)(?:名称)?)\s*[:：]\s*([^\n|；;]{3,100})',line):add(m[1],b)
  if b.get('kind')!='table_row' and re.fullmatch(r'\s*(?:\d+[.、]\s*)?(?:供应商名称|中标(?:单位|人)(?:名称)?|成交(?:供应商|单位)(?:名称)?)\s*[:：]\s*',line) and bi+1<len(blocks):
   following=blocks[bi+1]
   if following.get('source_url',url)==b.get('source_url',url) and following.get('kind')!='table_row' and not re.search(r'[:：|\n]',following.get('text','')):add(following.get('text',''),{**b,'text':line+' '+following.get('text','')})
  if b.get('kind')=='table_row':
   indices=[i for i,c in enumerate(cells) if re.fullmatch(r'供应商名称|中标单位(?:名称)?|成交供应商(?:名称)?',c)]
   if indices and any(re.search(r'排序|排名|最终报价|投标报价|评审报价',c) for c in cells) and not any(re.search(r'(?:中标|成交).*金额',c) for c in cells):
    headers[key]=[];continue
   if indices:
    # Summary tables use alternating labels/values, not column headers.
    pairs=[i for i in indices if i+1<len(cells) and supplier_name(cells[i+1]) and not re.search(r'金额|报价|得分|排序|排名|序号',cells[i+1])]
    if pairs:
     for i in pairs:add(cells[i+1],b)
     headers.pop(key,None)
    else:headers[key]=indices
   elif key in headers:
    for i in headers[key]:
     if i<len(cells):add(cells[i],b)
 return out

def purchase_time(blocks,published):
 values=[];headers={}
 for b in blocks:
  text=b.get('text','');cells=[s.strip() for s in text.split('|')];key=(b.get('source_url',''),b.get('locator','').rsplit('/row:',1)[0])
  if b.get('kind')=='table_row':
   indices=[i for i,c in enumerate(cells) if re.search(r'预计采购时间|计划采购时间',c)]
   if indices:headers[key]=indices
   elif key in headers:
    for i in headers[key]:
     if i<len(cells):
      m=re.search(r'(20\d{2})[年/-](\d{1,2})',cells[i])
      if m:values.append(f'{m[1]}-{int(m[2]):02}')
  m=re.search(r'(?:预计采购时间|计划采购时间)\s*[:：]\s*(20\d{2})[年/-](\d{1,2})',text)
  if m:values.append(f'{m[1]}-{int(m[2]):02}')
 if values:return {'value':'、'.join(dict.fromkeys(values)),'label':'预计采购月份'}
 text='\n'.join(b.get('text','') for b in blocks)
 signed=re.search(r'合同签订日期\s*[:：]?\s*(20\d{2})[年/-](\d{1,2})[月/-](\d{1,2})',text)
 if signed:return {'value':f'{signed[1]}-{int(signed[2]):02}-{int(signed[3]):02}','label':'合同签订'}
 return {'value':published,'label':'公告发布'}

@lru_cache(maxsize=3000)
def parsed_evidence(path):
 try:
  parsed=json.loads(Path(path).with_suffix('.json').read_text()).get('parsed',{})
  raw=Path(path).read_bytes()
  if b'<html' in raw[:2000].lower() or b'<!doctype html' in raw[:2000].lower():
   # Recheck historical HTML with current body/summary rules.
   ev=json.loads(Path(path).with_suffix('.json').read_text()).get('evidence',{})
   return cached_html_parse(raw,ev.get('url','https://invalid.example/'),'text/html')
  return parsed
 except (OSError,ValueError):return {}

def document_parts(d):
 from .candidate_urls import is_listing_url
 out=[];allowed=None
 if d.get('evidence'):
  first=d['evidence'][0]
  if 'html' in first.get('content_type','').lower():
   main=parsed_evidence(first.get('path',''))
   if 'links' in main:allowed={row['url'] for row in main['links'] if row.get('kind')=='attachment'}
 for i,ev in enumerate(d.get('evidence',[])):
  if is_listing_url(ev.get('url','')):continue
  if i and allowed is not None and ev.get('url') not in allowed:continue
  if i==0 and d.get('main_content_status')=='unavailable':continue
  parsed=parsed_evidence(ev.get('path',''))
  if parsed.get('status') not in ('ok','parsed','partial') or parsed.get('content_status')=='unavailable':continue
  blocks=[{**b,'source_url':ev.get('url') or d['url']} for b in parsed.get('blocks',[])];text=parsed.get('text') or '\n'.join(b['text'] for b in blocks)
  if content_issue(text,ev.get('content_type','')):continue
  out.append({'title':parsed.get('title') or d['analysis'].get('title'),'url':ev.get('url') or d['url'],'readAt':ev.get('fetched_at'),'sha256':ev.get('sha256'),'kind':'公告正文' if i==0 else '公开附件','text':text,'blocks':blocks,'contentType':ev.get('content_type'),'provider':ev.get('provider')})
 return out

def enrich(projects,documents,out,*,match_cache=None):
 by_url={d['url']:d for d in documents};parts={};out=Path(out);bodydir=out/'bodies';bodydir.mkdir(exist_ok=True)
 from .source_scan import load_catalog
 catalog=load_catalog()
 tracefile=Path(__file__).resolve().parents[1]/'data/source-trace/links.json'
 traces=json.loads(tracefile.read_text()) if tracefile.exists() else []
 def source_name(url):
  host=urlsplit(url).hostname or ''
  return next((s['name'] for s in catalog if any(host==h or host.endswith('.'+h) for h in s['domains'])),host)
 for p in projects:
  urls=list(dict.fromkeys([p['sourceUrl']]+[e['url'] for e in p.get('events',[])]));allblocks=[];refs=[];winners=[]
  for url in urls:
   d=by_url.get(url)
   if not d:continue
   if url not in parts:parts[url]=document_parts(d)
   for ev in d.get('evidence',[]):
    parsed=parsed_evidence(ev.get('path',''));issue=content_issue(parsed.get('text',''),ev.get('content_type',''))
    if issue:
     reason={'needs_ocr':'文件仅有扫描水印或页码，正文需 OCR','access_page':'只取得验证、登录或付费提示页','empty':'页面仅有空壳或页脚，未取得正文'}[issue]
     gap={'name':'正文或公开附件','status':issue,'reason':reason,'url':ev.get('url') or url}
     if gap not in p.setdefault('gaps',[]):p['gaps'].append(gap)
   blocks=[b for part in parts[url] for b in part['blocks']];allblocks+=blocks
   winners+=awarded_suppliers(d['analysis']['title'],blocks,url,notice_type=d['analysis'].get('notice_type'))
   for part in parts[url]:
    # Text is stored separately to keep the searchable index small.
    content=redact_public({k:v for k,v in part.items() if k!='blocks'});encoded=json.dumps(content,ensure_ascii=False)
    name=hashlib.sha256(encoded.encode()).hexdigest()+'.json';target=bodydir/name
    if not target.exists():target.write_text(encoded)
    refs.append({k:v for k,v in part.items() if k not in ('text','blocks')}|{'path':'bodies/'+name,'characters':len(content['text'])})
  if p.get('sourceQuality')=='正文已取得' and not refs:
   p.update(sourceQuality='搜索线索待核验',amountEligible=False,detailStatus='历史页面仅有摘要或正文不可用，待追查原始发布源')
  body_obtained=p.get('sourceQuality')=='正文已取得'
  if body_obtained and not p.get('buyer') and winners:
   from .evidence_quality import result_buyers
   buyers=set()
   for part in parts.get(p['sourceUrl'],[]):
    if part['kind']=='公告正文':buyers.update(result_buyers(part['text']))
   if len(buyers)==1:
    p['buyer']=buyers.pop()
    if p['buyer'].endswith('教育局'):p['buyerType']='G/事业单位'
  matchblocks=allblocks if body_obtained else [{'text':x['text'],'locator':'search_snippet','source_url':x['url']} for x in p.get('parameters',[])]
  # The same public text can occur in dozens of historical weekly snapshots.
  # Memoize only within one export. Timestamps and amounts are still resolved per notice.
  key=None
  if match_cache is not None:
   key=hashlib.sha256(json.dumps([p['title'],p['sourceUrl'],body_obtained,bool(refs),
        load_recipes()['source_sha256'],matchblocks],ensure_ascii=False,sort_keys=True).encode()).digest()
  if key is not None and key in match_cache:
   from copy import deepcopy
   hits,recipe_ids,relevance=deepcopy(match_cache[key])
  else:
   hits=match_evidence(p['title'],matchblocks,p['sourceUrl'],'正文' if body_obtained else '搜索摘要待核验')
   recipe_ids=match_recipes(p['title'],'\n'.join(b['text'] for b in matchblocks))
   relevance=assess_relevance(p['title'],allblocks,body_available=bool(refs) and body_obtained)
   if key is not None:match_cache[key]=(hits,recipe_ids,relevance)
  p.update(keywordVersion=load_recipes()['version'],matchEvidence=hits,matchedTerms=list(dict.fromkeys(h['term'] for h in hits)),matchPoints=list(dict.fromkeys(h['point'] for h in hits)),recipeIds=recipe_ids,winners=list({(w['name'],w['url']):w for w in winners}.values()),fullTexts=list({ref['path']:ref for ref in refs}.values()),procurementTime=purchase_time(allblocks,p.get('publishedAt')),sourceNames=list(dict.fromkeys(source_name(u) for u in urls)),sourceLinks=[{'name':source_name(u),'url':u} for u in urls])
  p['relevance']=relevance
  if p['relevance']['status']!='related':p['amountEligible']=False
  read_links={x['url'] for x in refs}
  p['sourceTrace']=[{'fromUrl':t['from_url'],'url':t['to_url'],'label':t['link_text'],'kind':'公开附件' if t['kind']=='public_attachment' else '同名公告源头核实' if t['kind']=='verified_title_lookup' else '原文跳转链接','status':'已取得文本' if t['to_url'] in read_links else ('读取失败，待补抓' if t.get('status')=='read_failed' else '响应或跳转待核实')} for t in traces if t['from_url'] in urls]
  p['winnerStatus']='正文提取，按原公告复核' if winners else '未取得中标信息'
 return projects
