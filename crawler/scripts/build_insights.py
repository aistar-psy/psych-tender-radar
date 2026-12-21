"""Publish a weekly review derived from the same public snapshot as the main site."""
import json
import sys
import re
from collections import Counter
from pathlib import Path
from urllib.parse import quote, urlsplit
from html import escape as esc

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from radar.fetch import canonical_url
from radar.market_focus import market_focus
from radar.paths import public_dir
from radar.public_safety import protected_url, redact_public
from scripts.recovery_report import read_snapshot, selected
from scripts.build_weekly_audit import reconcile


def read(path):
    return json.loads(path.read_text())


def compare(rows, seeds, prior, daily, day):
    """Compare with the frozen previous publication, before this week's import."""
    current = {r['id']:r for r in rows}
    previous = reconcile(prior or [], seeds)
    links = []
    for seed, now, old in zip(seeds, daily, previous, strict=True):
        if seed['id'] != now['seed_id']:
            raise ValueError('daily IDs out of sync')
        r = current.get(now['project_id'])
        if r is None:
            continue
        status = '上期已对应' if old['project_id'] else '上期未对应'
        if prior is None:
            status = '缺上期快照'
        # Public rows only. Never export private diary notes, alternate URLs or raw IDs.
        links.append(dict(id=r['id'], title=r['title'], sourceUrl=r['sourceUrl'], status=status,
                          change='首次登记' if (seed.get('firstDiscoveredAt') or '')[:10]==day else
                          '重要更新' if (seed.get('importantUpdatedAt') or '')[:10]==day else '已登记',
                          quality='已取得正文' if r.get('sourceQuality')=='正文已取得' else '正文待补',
                          kind=r.get('intelligenceType') or '待核线索'))
    return sorted(links,key=lambda x:('首次登记','重要更新','已登记').index(x['change']))


def href(u, label):
    if not u or urlsplit(u).scheme not in ('http','https') or not urlsplit(u).hostname or protected_url(u):
        raise ValueError('unsafe public link')
    return '<a target="_blank" rel="noopener noreferrer" href="'+esc(u,quote=True)+'">'+esc(label)+' ↗</a>'


def detail(row):
    return '<a class="detail" href="index.html?project='+quote(str(row['id']),safe='')+'#projects">档案</a>'


def table(headings, body, name=''):
    headings=''.join('<th scope="col">'+esc(s)+'</th>' for s in headings)
    return f'<div class="scroll" tabindex="0"><table id="{name}"><thead><tr>{headings}</tr></thead><tbody>'+''.join(body)+'</tbody></table></div>'


def tr(*cells):
    return '<tr>'+''.join('<td>'+str(cell)+'</td>' for cell in cells)+'</tr>'


def rank(items, name):
    if not items:
        return '<p>当前没有满足条件的样本。</p>'
    return table([name,'项目','教育类','样例'], [tr(href(r['sourceUrl'],r['name']),r['count'],r['education'],detail(r)) for r in items])


def lot_line(item, out):
    p = item['evidencePath']
    if not re.fullmatch(r'bodies/[0-9a-f]{64}\.json',p):
        raise ValueError('invalid lot evidence path')
    doc = read(out/p)
    lines = doc['text'].splitlines()
    start,end = item['line'], item.get('endLine',item['line'])
    if not (1<=start<=end<=len(lines)):
        raise ValueError('invalid evidence lines')
    excerpt = '\n'.join(lines[start-1:end])
    where=esc(item['evidenceKind'])+' 第 '+str(start)+('–'+str(end) if end!=start else '')+' 行'
    note='<details><summary>'+where+'</summary><pre>'+esc(excerpt[:1600])+('…' if len(excerpt)>1600 else '')+'</pre></details>'
    name=esc(item['item'])+'<small>'+esc(' · '.join(str(item.get(f) or '') for f in ('lot','quantity','spec') if item.get(f)))+'</small>'
    price=f"¥{item['amountYuan']:,.2f}" if item.get('amountYuan') else '—'
    return tr(href(item['sourceUrl'], item['title'])+' '+detail(item),name,esc(item['kind']),price,note+href(item['evidenceUrl'],'证据来源'))



def reviewed_examples(folder, annual):
    """Show only a public receipt with its matching body, never private card text."""
    samples = []
    file = folder/'ai-checked.json'
    if file.exists():
        for check in read(file).get('checking', []):
            if check.get('suggested') != '清单或需求' or check.get('level') != '原公告及结果':
                continue
            for item in check.get('evidence', []):
                excerpt = item.get('excerpt', '')
                if not (re.search('智能视觉|人工智能|大模型|AI',excerpt) and
                        re.search('心理|情绪',excerpt) and re.search('监测|预警|评估|干预|辅导|咨询',excerpt)):
                    continue
                for r in annual:
                    if r.get('intelligenceType') != '心理采购' or r.get('sourceQuality')!='正文已取得':
                        continue
                    ref = next((f for f in r.get('fullTexts', []) if f.get('url')==item.get('url')
                                and f.get('sha256') and f['sha256']==item.get('sha256')),None)
                    if not ref or not re.fullmatch('bodies/[a-f0-9]{64}[.]json',ref.get('path','')):
                        continue
                    text = read(public_dir(ROOT)/ref['path']).get('text','')
                    if not all(re.sub(r'\s+','',part) in re.sub(r'\s+','',text) for part in re.split('[；，]',excerpt)):
                        continue
                    samples.append(tr(href(item['url'],r['title']),esc(excerpt),esc(item['locator']),detail(r)))
                    break
    result = ''
    if samples:
        result = '<h3>本轮核到的 AI 心理需求</h3><p>技术和心理任务出现在同一项采购要求中。此处只确认需求，实际交付情况另查验收公告。</p>'
        result += table(['采购原文','同一分项的依据','条款位置','档案'],samples,'confirmed-ai')
    contracts = folder/'contract-review.json'
    if contracts.exists():
        from radar.origin_links import public_target
        edges = {(e['from_url'],e['to_url'],e.get('attachment_sha256')) for e in
                 read(ROOT/'data/source-trace/verified_attachments.json') if e.get('kind')=='public_attachment'}
        rows = []
        for c in read(contracts):
            key = (c['source'].split('#')[0],c['url'],c['sha256'])
            if (key not in edges or not public_target(c['url']) or c['stage']!='采购合同'
                    or not re.fullmatch('[0-9a-f]{64}',c['sha256'])):
                raise ValueError('Missing or mismatched contract reference')
            rows.append(tr(href(c['source'],c['buyer']),esc(c['project']),href(c['url'],'包 '+str(c['lot'])+' · 合同 PDF'),
                          esc(c['supplier']),esc(c['contractDate']),esc(c['contract']),f"{float(c['contractAmount']):,.2f}"))
        if rows:
            result += '<h3>历史合同分包核对</h3><p>从采购合同栏目逐份读取，按项目编号和供应商对照中标公告的包号。影印文件保留原件链接，仅核对合同关键字段。各阶段分列，以下金额不另计入本周或年度合计。</p>'
            result += table(['采购单位与公告','项目编号','原件','合同供应商','签订日期','合同编号','合同金额（元）'],rows,'verified-contracts')
    return result


def build():
    out=public_dir(ROOT)
    data=read_snapshot(out/'data.js')
    stamp=data['builtAt']
    batch=stamp[:10].replace('-','')
    folder=ROOT/'data/weekly'/batch
    audit=read(folder/'execution_summary.json')
    daily=read(folder/'daily_matches.json')
    native=read(folder/'native_recall.json')['summary']
    lots=read(folder/'lot_review.json')
    if stamp!=lots['builtAt'] or stamp!=audit['final_snapshot']['builtAt'] or native['date']!=stamp[:10]:
        raise ValueError('Please rerun weekly checks for this snapshot')
    old=read_snapshot(ROOT/'data/intelligence/snapshots'/(batch+'-start')/'before.js')
    seeds=read(ROOT/'data/intelligence/watchlist.json')
    annual=selected(data,data['yearRange'])
    previous=selected(old,old['yearRange'])
    rows=compare(annual,seeds,previous,daily,stamp[:10])
    assert len(rows)==audit['matched'] and len(seeds)==len(daily)
    added=[r for r in rows if r['change']=='首次登记']
    prior=sum(r['status']=='上期已对应' for r in added)
    count=native['total']
    c=audit.get('classified')
    card_text='<p>本轮未取得完整的跨期项目分类页，以下仅展示按期台账对照。</p>'
    if c:
        card_text=f"""<h3>按跨期项目对照</h3><p>分类页共 {c['total']} 张卡片，{c['single']} 张按链接对应单条记录，{c['distinguished']} 张由标题区分共用链接。另有 {c['ambiguous']} 张关联多条待核，{c['directory']} 张仅有同名索引，{c['unmatched']} 张未关联。</p>"""
        by_seed={x['seed_id']:x['project_id'] for x in daily}
        by_id={r['id']:r for r in annual}
        card_links=[]
        for item in read(folder/'classified_matches.json')['details']:
            if item['status'] not in ('多条待核','同名索引待核'):continue
            labels={by_seed[sid]:by_id[by_seed[sid]] for sid in item['candidates'] if by_seed.get(sid) in by_id}
            card_links.append('<li>'+esc(item['status'])+' · '+esc(item['group'])+' · '+' / '.join(href(v['sourceUrl'],v['title']) for v in labels.values())+'</li>')
        if card_links:
            card_text+='<details><summary>查看待核卡片及对应线索</summary><ul>'+''.join(card_links)+'</ul></details>'
    s=lots['summary']
    focus=market_focus(annual)
    lot_rows=lots['lines']+lots['parameters']
    original=sum(bool(r.get('province')) and not r.get('provinceEvidence') for r in annual)
    supplied=sum(bool(r.get('provinceEvidence')) for r in annual)
    inferred=sum('巡检标题地区' in str(r.get('provinceEvidence')) for r in annual)
    body=table(['来源','正例','找回','单词未返回','待核','未测','回执说明'],[
        tr(esc(r['name']),r['known'],r['found'],r['missed'],r['unresolved'],r['not_tested'],esc(r['note'])) for r in native['sites']],'recall')
    lot_table=table(['项目与原公告','品目和参数','价格类型','分项金额（元）','查看证据'],[lot_line(r,out) for r in lot_rows],'lots')
    ai=table(['项目与原公告','采购人','分类','档案'],[tr(href(r['sourceUrl'],r['name']),esc(r['title']),'教育类' if r['education'] else '其他心理',detail(r)) for r in focus['ai']],'ai')
    comparison=table(['项目与来源','对照上期','本轮变化','证据','情报类型','档案'],[
        tr(href(r['sourceUrl'],r['title']),r['status'],r['change'],r['quality'],esc(r['kind']),detail(r)) for r in rows],'matches')
    nav='''<nav><a href="index.html">心育采购观察</a><a href="recovery-report.html">市场周报</a><a href="annual-projects.html">近一年明细</a><a href="index.html#coverage">来源覆盖</a></nav>'''
    html=f'''<!doctype html><html lang="zh-CN"><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>采购分析与复核 · 心育采购观察</title>
<style>{(ROOT/'scripts/insights.css').read_text()}</style>{nav}
<main><header><span class="tag">近一年　{data['yearRange']['start']} 至 {data['yearRange']['end']}</span><h1>采购分析与复核</h1>
<p>从公告定位心理分项，核对采购单位和中标结果。点击项目名查看来源，点击档案查阅留存正文。</p>
<small>数据更新 {esc(stamp)}</small></header>
<div class="links"><a href="#packages">01　心理分项</a><a href="#market">02　市场样本</a><a href="#daily">03　日报对照</a><a href="#native">04　站内复查</a></div>
<section id="packages"><h2>心理分项与技术要求</h2>
<div class="figures"><div><b>{s['documentsCheckedRecords']}</b>已查阅记录</div><div><b>{s['pricedRecords']}</b>找到分项金额的记录</div><div><b>{s['pricedLines']}</b>分项价格行</div><div><b>{s['parameterLines']}</b>技术要求行</div></div>
<p>筛选出 {s['reviewedRecords']} 条需要核对价格归属的记录，{s['pendingRecords']} 条尚未定位到单列价格。分项行可能跨采购阶段重复披露，均提供给业务复核，不额外计入市场金额。</p>
<div class="tools"><input aria-label="搜索分项" type="search" id="lot-search" placeholder="输入学校、设备或参数"><select aria-label="分项类型" id="lot-kind"><option value="">全部类型</option>{''.join('<option>'+esc(x)+'</option>' for x in sorted(set(r['kind'] for r in lot_rows)))}</select><output id="lot-count"></output></div>
{lot_table}</section>
<section id="market"><h2>采购单位与中标供应商</h2><p>按采购单位、项目编号和分包归并，各展示最多 10 家。仅计有正文、采购对象明确、可按编号归并的心理采购样本。中标方须见于明确结果公告，合同供应商和代理机构不计入。样本量相同按教育类数量及名称排序。</p>
<div class="cols">{rank(focus['buyers'],'采购单位')}{rank(focus['suppliers'],'中标供应商')}</div>
<p>年度 {len(annual):,} 条情报中，{original:,} 条已有地区，{supplied} 条依据采购人、地址或标题补充，其中 {inferred} 条使用巡检标题地区。另有 {len(annual)-original-supplied} 条缺少明确地区。可在<a href="index.html#projects">项目库按地区筛选</a>并查看补充依据。</p>
{reviewed_examples(folder,annual)}<h3>AI 心理品名线索 · 功能待核</h3><p>以下项目按公告标题筛选，校园项目优先。须在同一分项核实 AI 技术与心理任务后，才能确认具体应用。</p>{ai}</section>
<section id="daily"><h2>日报逐条对照</h2><p>本次核对 {audit['diary_editions']} 期巡检台账，已登记 {len(rows)} / {len(seeds)} 条，对应 {len(set(r['id'] for r in rows))} 份年度档案。其中 {audit['matched_with_body']} 条关联的档案已有正文，具体标段、公告阶段仍需核对。点击项目名打开来源，索引和转载仍标为待核。</p>
{card_text}
<p class="note">本轮首次登记 {len(added)} 条。其中 {prior} 条在 {esc(old['builtAt'][:10])} 的冻结快照已有标识或来源链接，另有 {len(added)-prior} 条当时未对应。跨站转载、后续公告、迟收录和新发布都可能产生差异。导入后能对应，不能证明周报独立检索到了全部项目。</p>
<div class="tools"><input id="diary-search" type="search" aria-label="搜索日报" placeholder="按项目、采购单位搜索"><select aria-label="上期对照" id="prior-filter"><option value="">全部对照</option><option>上期未对应</option><option>上期已对应</option></select>
<select aria-label="本轮变化" id="change-filter"><option value="">全部变化</option><option>首次登记</option><option>重要更新</option><option>已登记</option></select><select aria-label="正文取得" id="body-filter"><option value="">全部正文状态</option><option>已取得正文</option><option>正文待补</option></select><output id="diary-count"></output></div>
{comparison}</section>
<section id="native"><h2>已知公告能否再次搜到</h2>
<div class="figures"><div><b>{count['known']}</b>上期可对照正例</div><div><b>{count['found']}</b>本轮找回</div><div><b>{count['missed']}</b>对应检索词未返回</div><div><b>{count['unresolved']+count['not_tested']}</b>待核或未测</div></div>
<p>仅核对上期有可复核正文且日期仍在窗口内的原站公告，逐条比较网址、标题、发布日期和检索回执。历史样本偏向已采到的来源，无法据此推断全网覆盖率。</p>
{body}<p>本次有 {count['unverified_pages']} 页无法核对原始请求，未用作无结果的证据。未核实全部 A—F 原式、字段和全年分页的站点保留覆盖缺口。</p>
<a href="project-review.html">查看金额归并和误收案例 ↗</a></section>
</main><script>
function filterTable(table,search,output,columns){{
 const rows=Array.from(document.querySelectorAll('#'+table+' tbody tr'));
 const input=document.getElementById(search);
 const fields=columns.map(([id,c])=>[document.getElementById(id),c]);
 function apply(){{
   let n=0;
   const text=input.value.trim().toLowerCase();
   for(const r of rows){{r.hidden=!!((text&&!r.textContent.toLowerCase().includes(text))||fields.some(([el,i])=>el.value&&el.value!==r.cells[i].textContent.trim()));if(!r.hidden)n++;}}
   document.getElementById(output).textContent=n+' / '+rows.length+' 行';
 }}
 input.addEventListener('input',apply);for(const [el] of fields)el.addEventListener('change',apply);apply();
}}
filterTable('matches','diary-search','diary-count',[['prior-filter',1],['change-filter',2],['body-filter',3]]);
filterTable('lots','lot-search','lot-count',[['lot-kind',2]]);
</script></html>'''
    path=out/'insights.html'
    path.write_text('\n'.join(line.rstrip() for line in html.splitlines())+'\n')
    summary=dict(builtAt=stamp, lots=s, native=count, diary=dict(entries=len(rows),new=len(added),prior=prior),
                 regions=dict(supplied=supplied,fromLabel=inferred,missing=len(annual)-original-supplied),
                 focus={k:len(v) for k,v in focus.items()})
    (folder/'insights.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
    return summary


if __name__=='__main__':
    print(json.dumps(build(),ensure_ascii=False))
