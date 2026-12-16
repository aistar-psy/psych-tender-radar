"""Publish only individually reviewed notice facts. Never export the lookup queue."""
from datetime import datetime
from html import escape
import json
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from radar.origin_proof import RESULTS,review_source
from radar.fetch import canonical_url
from radar.paths import public_dir
from radar.public_safety import redact_public


def render(watch,evidence,day):
    docs={canonical_url(r['url']):r for r in evidence}
    cards=[]
    for s in watch:
        receipt=s.get('originReview') or {}
        doc=review_source(s,docs)
        if not doc:continue
        f=redact_public(receipt['facts'])
        phase=f['phase']
        result=phase in RESULTS
        moment=f.get('published')
        supplier=f.get('winner')
        links=f.get('official') or []
        if not links or links[0]['source']!=receipt['source']:continue
        def a(url,title):
            return '<a target="_blank" rel="noopener noreferrer" href="'+escape(url)+'">'+escape(title)+' ↗</a>'
        name=a(receipt['source'],f['title'])
        badges=''.join(a(l['source'],l['label']) for l in links)
        tags=' · '.join(escape(x) for x in [f.get('buyer'),f.get('number')] if x)
        details=escape(f['note'])
        price=''
        if f.get('yuan') is not None:
            price=('中标' if phase=='中标公告' else '成交' if result else '预算')+' '+format(f['yuan'],',')+' 元'
        if supplier:price+=' · '+escape(supplier)
        group='award' if result else 'notice'
        html=f'''<article data-stage="{group}">
        <header><span>{escape(phase)}</span>　{escape(moment or '发布日期待核')}</header>
        <h2>{name}</h2><div class="sub">{tags}</div><strong>{price}</strong>
        <p>{details}</p><footer>{badges}</footer></article>'''
        cards.append((moment or '',result,html))
    cards.sort(reverse=True)
    total=len(cards);awards=sum(r[1] for r in cards)
    body=''.join(r[2] for r in cards)
    return rf'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>原始公告追补 · 心育采购观察</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;color:#183139;background:#f6f5f0;font:16px/1.75 system-ui,sans-serif}}
main,nav{{max-width:1050px;margin:auto;padding:22px 4%}}nav,section,footer{{display:flex;flex-wrap:wrap;gap:12px 22px}}
nav{{border-bottom:1px solid #c8d4cc}}a{{color:#075f52;text-underline-offset:.25em}}nav a{{text-decoration:none}}
small,.sub,header{{font-size:14px;color:#536869}}h1,h2{{font-family:Georgia,"Songti SC",serif;line-height:1.45;margin:10px 0}}h1{{font-size:clamp(29px,5vw,44px)}}
h2{{font-size:21px}}input,select{{font:inherit;max-width:100%;min-width:0;color:inherit;padding:8px;border:1px solid #95a8a3;background:white;border-radius:5px}}input{{flex:1 1 240px}}
section{{margin:26px 0 12px;align-items:center}}article{{border-top:1px solid #bdcfc9;padding:24px 0;overflow-wrap:anywhere}}strong{{color:#885221}}header span{{color:#075f52;background:#e1eee6;padding:3px 8px}}
footer{{font-size:14px}}#count{{font-size:14px}}p{{margin:10px 0}}[hidden]{{display:none}}
</style>
<nav><a href="index.html">心育采购观察</a><a href="recovery-report.html">市场周报</a><a href="annual-projects.html">近一年明细</a><a href="insights.html">专项分析</a></nav>
<main><small>原件复核更新于 {escape(day)}</small><h1>原始公告追补</h1>
<p>已核对 {total} 条历史线索的公开原件，其中 {awards} 条有中标或成交结果，另 {total-awards} 条核到采购需求、征集或公告等阶段。</p>
<p class="sub">按原公告发布日期排列。点击项目名称打开原件，相关轮次的链接在每条记录下方。这里单列追补进展，金额未追加到已发布周报的合计。</p>
<section><input id="q" type="search" placeholder="输入项目名、编号、单位或设备" aria-label="搜索项目"><select id="stage" aria-label="阶段">
<option value="">全部阶段</option><option value="award">中标或成交</option><option value="notice">其他已核阶段</option></select>
<output id="count" aria-live="polite">{total} / {total} 条</output></section>
<div id="list">{body}</div><p hidden id="empty">没有匹配的公告，可换一个关键词或重置阶段。</p></main>
<script>
const q=document.getElementById('q'),stage=document.getElementById('stage'),rows=[...document.querySelectorAll('article')];
function norm(v){{return v.normalize('NFKC').replace(/\s+/g,'').toLowerCase()}}
function apply(){{let n=0;for(const row of rows){{
 row.hidden=!!((stage.value&&stage.value!==row.dataset.stage)||!norm(row.textContent).includes(norm(q.value)));
 if(!row.hidden)n++
}}document.getElementById('count').textContent=n+' / '+rows.length+' 条';document.getElementById('empty').hidden=n>0}}
q.addEventListener('input',apply);stage.addEventListener('change',apply)
</script></html>'''


if __name__=='__main__':
    data=ROOT/'data/intelligence'
    text=render(json.loads((data/'watchlist.json').read_text()),json.loads((data/'evidence.json').read_text()),
                datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat())
    target=public_dir(ROOT)/'origin-updates.html'
    if not text.count('<article '):raise ValueError('No reviewed notices with matching originals')
    target.with_suffix('.tmp').write_text(text)
    target.with_suffix('.tmp').replace(target)
    print('Published view generated',text.count('<article '))
