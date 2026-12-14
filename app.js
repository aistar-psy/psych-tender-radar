(() => {
  'use strict';
  const data = window.RADAR_DATA || {};
  const runs = Array.isArray(data.runs) ? data.runs : [];
  const $ = s => document.querySelector(s);
  const array = a => Array.isArray(a) ? a : [];
  const str = v => v == null || v === '' ? '未披露' : String(v);
  const el = (tag, text, cls) => { const n = document.createElement(tag); if (text != null) n.textContent = String(text); if (cls) n.className = cls; return n; };
  const safeLink = (url, text, cls = 'source-link') => { try { const u = new URL(url); if (!['http:', 'https:'].includes(u.protocol)) return el('span', text + '（链接未提供）', 'muted'); const a = el('a', text, cls); a.href = u.href; a.target = '_blank'; a.rel = 'noopener noreferrer'; a.title = '在新标签页打开：' + text; return a; } catch { return el('span', text + '（链接未提供）', 'muted'); } };
  const unique = list => { const map = new Map(); for (const p of list) { const key = p.id || [p.number, p.buyer, p.title].join('|'); if (!map.has(key)) map.set(key, p); } return [...map.values()]; };
  const archive = unique(Array.isArray(data.archiveProjects) ? data.archiveProjects : [...runs].sort((a,b) => String(b.executedAt || '').localeCompare(String(a.executedAt || ''))).flatMap(r => array(r.projects)));
  let run = runs[0] || { projects: [], coverage: {} };
  let scope = 'week';
  let currentProjects = [];
  let filtered = [];
  let activeView = 'overview';
  const signal = p => p.intelligenceType || (p.sourceQuality === '正文已取得' ? '心理采购' : '待核线索');
  const dates = p => [p.publishedAt, p.published_at, ...array(p.events).map(e => e.publishedAt)].filter(Boolean).map(v => String(v).slice(0, 10));
  function scopeProjects() { if (scope === 'all') return archive; if (scope === 'undated') return archive.filter(p=>!dates(p).length); if (scope === 'run') return unique(array(run.projects)); const range = scope === 'week' ? data.weekRange : scope === 'previousWeek' ? data.previousWeekRange : data.yearRange; if (!range?.start || !range?.end) return []; return archive.filter(p => [...dates(p),p.firstDiscoveredAt,p.importantUpdatedAt].filter(Boolean).map(d=>String(d).slice(0,10)).some(d => d >= range.start.slice(0, 10) && d <= range.end.slice(0, 10))); }
  function empty(target, title, note) { const d = el('div', null, 'empty'); d.append(el('strong', title), el('span', note)); target.append(d); }
  const num = n => new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 }).format(n);
  function amountNumber(a) { if (a.value === null || a.value === undefined || a.value === '') return null; const n = Number(a.value); if (!Number.isFinite(n)) return null; if (a.currency && !['CNY', 'RMB', '人民币', '元', '万元'].includes(a.currency)) return null; return a.currency === '万元' ? n : n / 10000; }
  function amountText(p) { const values = array(array(p.amounts).length ? p.amounts : p.reportedAmounts).map(a => { const n = amountNumber(a); return n === null ? (a.raw ? str(a.type) + ' ' + a.raw : null) : str(a.type) + ' ' + num(n) + ' 万元'; }).filter(Boolean); return values.length ? values.join(' / ') : p.sourceQuality==='正文已取得'?'未提取到金额':'金额未取得'; }
  const amountScopeText = p => { if(p.amountScope) return p.amountScope; if(p.amountEligible === false) return '金额口径待核验，不纳入汇总'; const ambiguous = [/预算/, /限价|最高/, /成交|中标/].some(m => new Set(array(p.amounts).filter(a => m.test(a.type || '') && amountNumber(a) !== null).map(amountNumber)).size > 1); return ambiguous ? '同类金额存在多个值，该类不纳入汇总' : '以公告披露口径为准'; };
  const gapCount = p => array(p.gaps).filter(g => !['已补齐', 'resolved', 'complete', 'completed'].includes(g.status)).length;
  function metric(target, label, value, note) { const d = el('div', null, 'metric'); d.append(el('div', label, 'metric-label'), el('div', value, 'metric-value'), el('div', note, 'metric-note')); target.append(d); }
  function renderSummary() {
    const root = $('#metrics'); root.replaceChildren();
    const education = currentProjects.filter(p => ['教育核心', '教育相关'].includes(p.category)).length;
    metric(root, '采购情报事项', num(currentProjects.length), '正文已取得 ' + currentProjects.filter(p => p.sourceQuality === '正文已取得').length + ' / 正文待补 ' + currentProjects.filter(p => p.sourceQuality !== '正文已取得').length + ' · 教育类 ' + education + ' · 待核线索 ' + currentProjects.filter(p=>signal(p)==='待核线索').length + ' · 相邻/政策应用 ' + currentProjects.filter(p=>['相邻需求','政策/应用观察'].includes(signal(p))).length);
    const stats = scope === 'run' ? run.marketMetrics : data.marketMetrics?.[scope];
    const school = scope === 'run' ? run.educationMetrics : data.educationMetrics?.[scope];
    const basis = stats?.reasons;
    if (basis) $('#scope-caption').textContent = '按公告事件纳入 ' + basis.event + ' 条 · 首次发现补入 ' + basis.discovery + ' 条 · 重要更新补入 ' + basis.update + ' 条';
    metric(root, '心理采购项目样本', stats ? num(stats.projects) : '待重算', (school ? '其中教育类 ' + num(school.projects) + ' 项。' : '')+'仅统计有正文的心理采购');
    metric(root, '心理采购单位', stats ? num(stats.buyers) : '待重算', (school ? '其中教育类 ' + num(school.buyers) + ' 家。' : '') + '按正文披露的单位名称去重');
    const amountBox = el('div', null, 'metric amount-metric');
    amountBox.append(el('div', '样本金额（万元）', 'metric-label'));
    if (school) amountBox.append(el('div', '全部心理采购 / 其中教育类', 'metric-note'));
    for (const label of ['预算', '限价', '成交', '合同']) {
      const amount = stats?.amounts?.[label];
      const line = el('div', null, 'amount-line');
      const ed = school?.amounts?.[label];
      const money = a => a?.records ? num(a.yuan / 10000) : '—';
      line.append(el('span', label), el('strong', money(amount) + (school ? ' / ' + money(ed) : '')));
      amountBox.append(line);
    }
    amountBox.append(el('div', stats ? stats.eligibleProjects + ' 个项目可计价 · 横线表示暂无样本' : '当前快照尚未重算金额', 'metric-note'));
    root.append(amountBox);
    const regions = new Map(); currentProjects.forEach(p => { const r = p.province || '地区未披露'; regions.set(r, (regions.get(r) || 0) + 1); });
    const regionBox = $('#region-distribution'); regionBox.replaceChildren(el('span', '地区分布', 'region-label'));
    if (!regions.size) regionBox.append(el('span', '当前范围暂无可统计项目', 'muted'));
    [...regions].sort((a, b) => b[1] - a[1]).forEach(([r, n]) => { const chip = el('button', null, 'region-chip');
      chip.type='button';chip.title='筛选'+r+'的情报';
      chip.addEventListener('click',()=>{
        for(const id of ['category','keyword','point','quality','signal','deadline'])$('#'+id+'-filter').value='all';
        $('#project-search').value='';$('#province-filter').value=r;
        renderProjects();navigate('projects',{focus:true});
      }); chip.append(el('span', r), el('b', n)); regionBox.append(chip); });
    const overview = $('#overview-projects'); overview.replaceChildren();
    if (!currentProjects.length) empty(overview, '这个观察范围，暂无项目。', scope === 'week' ? '可切换到“最近完整周”或“近一年”查看已有记录。' : '当前没有符合日期范围的项目记录。');
    currentProjects.slice(0, 5).forEach((p, i) => overview.append(projectRow(p, i)));
  }
  function projectRow(p, i) { const row = el('article', null, 'project-row'); row.dataset.projectId = p.id || ''; row.append(el('span', String(i + 1).padStart(2, '0'), 'project-index')); const body = el('div'); const flags = el('div', null, 'row-flags'); flags.append(el('span', signal(p), 'tag')); flags.append(el('span', p.category === '待核验' ? '分类待确认' : (p.category || '分类待确认'), 'tag')); flags.append(el('span', p.acquisition?.label || p.sourceQuality || '来源待核验', 'source-quality')); if (gapCount(p)) flags.append(el('span', gapCount(p) + ' 项证据待补', 'gap-mark')); body.append(flags); const title = safeLink(p.sourceUrl, (p.title || '未命名项目') + ' ↗', 'project-title'); body.append(title); const meta = el('div', null, 'project-meta'); meta.append(el('span', str(p.buyer)), el('span', str(p.province)), el('span', '发布 ' + str(p.publishedAt)), el('span','发现 '+str(p.firstDiscoveredAt ? p.firstDiscoveredAt.slice(0,10) : null))); body.append(meta); row.append(body); const finance = el('div', null, 'project-finance'); finance.append(el('strong', amountText(p)), el('small', amountScopeText(p))); row.append(finance); const arrow = el('button', '详情', 'row-arrow'); arrow.setAttribute('aria-label', '查看 ' + (p.title || '项目') + ' 的证据详情'); arrow.addEventListener('click', () => showProject(p)); row.append(arrow); return row; }
  function renderMatchFilters() {
    const region=$('#province-filter'),oldRegion=region.value;
    region.replaceChildren(new Option('全部地区','all'));
    const names=new Set(currentProjects.map(p=>p.province||'地区未披露'));
    [...names].sort((a,b)=>a.localeCompare(b,'zh-CN')).forEach(v=>region.append(new Option(v,v)));
    region.value=names.has(oldRegion)?oldRegion:'all';
    for (const [id, field, label] of [['keyword-filter','matchedTerms','全部命中词'],['point-filter','matchPoints','全部对位点']]) {
      const select = $('#'+id), selected = select.value, counts = new Map();
      currentProjects.forEach(p => array(p[field]).forEach(v => counts.set(v,(counts.get(v)||0)+1)));
      select.replaceChildren(); const all = el('option',label); all.value='all'; select.append(all);
      [...counts].sort((a,b)=>b[1]-a[1] || a[0].localeCompare(b[0],'zh-CN')).forEach(([value,n]) => { const opt=el('option',value+' · '+n);opt.value=value;select.append(opt); });
      select.value = counts.has(selected) ? selected : 'all';
    }
  }
  function deadlineLabel(p) {
    const date = p.deadline || '';
    const day = data.builtAt?.slice(0, 10);
    const unknown = '截止时间待核';
    if (!day || !/^\d{4}-\d{2}-\d{2}/.test(date) || p.sourceQuality !== '正文已取得') return unknown;
    if (date.slice(0, 10) < day) return '已过响应截止';
    if (!/(Z|[+-]\d{2}:?\d{2})$/.test(date) || !Number.isFinite(Date.parse(date))) return unknown;
    if (Date.parse(date) <= Date.parse(data.builtAt)) return '已过响应截止';
    if (signal(p) !== '心理采购' || /结果|中标|成交|意向|更正|终止|废标|合同|验收/.test([p.title,...array(p.events).map(e=>e.type)].join(' '))) return unknown;
    return '按原公告未截止';
  }
  function renderProjects() {
    const q=$('#project-search').value.trim().toLocaleLowerCase(), category=$('#category-filter').value, term=$('#keyword-filter').value, point=$('#point-filter').value, quality=$('#quality-filter').value;
    const deadlineFilter=$('#deadline-filter').value;
    const region=$('#province-filter').value;
    filtered=currentProjects.filter(p => (region==='all'||(p.province||'地区未披露')===region) && (deadlineFilter==='all'||deadlineLabel(p)===deadlineFilter) && (($('#signal-filter')?.value||'all')==='all'||signal(p)===$('#signal-filter').value) && (category==='all'||p.category===category) && (term==='all'||array(p.matchedTerms).includes(term)) && (point==='all'||array(p.matchPoints).includes(point)) && (quality==='all'||(quality==='搜索线索待核验'&&p.sourceQuality!=='正文已取得')||p.sourceQuality===quality||p.acquisition?.code===quality) && (!q||[p.title,p.buyer,p.number,p.province,...array(p.winners).map(x=>x.name),...array(p.matchedTerms),...array(p.matchPoints),...array(p.products).flatMap(x=>[x.name,x.text]),...array(p.parameters).map(x=>x.text)].filter(Boolean).join(' ').toLocaleLowerCase().includes(q)));
    $('#project-count').textContent='当前观察范围 · '+filtered.length+' 条 · 正文已取得 '+filtered.filter(p=>p.sourceQuality==='正文已取得').length;
    const root=$('#projects-list'); root.replaceChildren(); if(!filtered.length)return empty(root,'暂无匹配项目','请调整观察范围、命中词、对位点或分类。');
    const wrap=el('div',null,'table-wrap');wrap.tabIndex=0;wrap.setAttribute('aria-label','项目汇总表，可横向滚动');
    const table=el('table',null,'project-table'),head=el('thead'),tr=el('tr');
    ['项目名称 / 分类','金额','采购单位','采购时间','中标单位','数据来源','命中词 / 对位点','来源网站链接','主体性质 / 省份','响应截止','开标时间','正文与详情'].forEach(t=>{const th=el('th',t);th.scope='col';tr.append(th)});head.append(tr);table.append(head);
    const tbody=el('tbody');
    filtered.forEach(p=>{
      const row=el('tr');row.dataset.projectId=p.id||'';
      const title=el('td');title.append(safeLink(p.sourceUrl,(p.title||'未命名项目')+' ↗','table-project-link'),el('span',signal(p)+' · '+(p.category==='待核验'?'分类待确认':(p.category||'分类待确认'))+' · '+(p.acquisition?.label||p.sourceQuality||'来源待核验'),'table-category'));row.append(title);
      const amount=el('td');amount.append(el('div',amountText(p)),el('small',amountScopeText(p),'muted'));row.append(amount);
      row.append(el('td',p.buyer||'未取得'));
      const time=el('td');time.append(el('div',p.procurementTime?.value||p.publishedAt||'未取得'),el('small',p.procurementTime?.label||(p.publishedAt?'公告发布':'公告日期待核'),'muted'));if (p.firstDiscoveredAt) time.append(el('div','首次发现 '+p.firstDiscoveredAt.slice(0,10),'muted'));if (p.importantUpdatedAt && p.importantUpdatedAt!==p.firstDiscoveredAt) time.append(el('div','重要更新 '+p.importantUpdatedAt.slice(0,10),'muted'));row.append(time);
      const award=el('td');award.append(el('div',array(p.winners).length?[...new Set(p.winners.map(w=>w.name+(w.role==='合同供应商'?'（合同供应商）':w.role==='中选机构'?'（中选机构）':'')))].join('；'):'未取得中标信息'));if(array(p.winners).length)award.append(el('small','正文提取，按各公告复核','muted'));row.append(award);
      const source=el('td');source.append(el('div',array(p.sourceNames).join('、')||'来源待核验'),el('small',p.acquisition?.label||p.sourceQuality||'来源待核验','muted'));row.append(source);
      const matches=el('td',null,'match-cell'),chips=el('div',null,'match-chips');array(p.matchedTerms).slice(0,5).forEach(t=>{const chip=el('button',t,'match-chip');chip.title='筛选命中词：'+t;chip.addEventListener('click',()=>{$('#keyword-filter').value=t;renderProjects()});chips.append(chip)});matches.append(chips);if(array(p.matchedTerms).length>5)matches.append(el('small','另 '+(p.matchedTerms.length-5)+' 个词，见详情','muted'));matches.append(el('div',array(p.matchPoints).join(' · ')||'词库未命中，待复核','match-points'));row.append(matches);
      const links=el('td');(array(p.sourceLinks).length?p.sourceLinks:[{url:p.sourceUrl,name:'来源网站'}]).slice(0,3).forEach(x=>{const line=el('div');line.append(safeLink(x.url,x.name+' ↗'));links.append(line)});row.append(links);
      const location=el('td',[p.buyerType||'未识别',p.province||'未披露'].join(' / '));
      if(p.provinceEvidence)location.append(el('div',p.provinceEvidence,'muted'));row.append(location);const deadline=el('td',p.deadline||'未取得'); deadline.append(el('div',deadlineLabel(p),'muted')); row.append(deadline,el('td',p.openingAt||'未取得'));
      const detail=el('td'),btn=el('button','详情 ↗','detail-button');btn.addEventListener('click',()=>showProject(p));btn.setAttribute('aria-label','查看 '+p.title+' 的详情');detail.append(btn,el('small',array(p.fullTexts).length+' 份已取正文 / 附件','table-category'));row.append(detail);tbody.append(row);
    });table.append(tbody);wrap.append(table);root.append(wrap);
  }
  function renderCoverage() {
    const single = scope === 'run';
    $('#run-select').closest('label').hidden = !single;
    $('#snapshot-time').hidden = single;
    $('#snapshot-time').textContent = '数据更新至 ' + (data.builtAt || '').slice(0,16).replace('T',' ') + '（北京时间）';
    const tableWrap = $('#coverage-table').closest('.table-wrap');
    tableWrap.hidden = !single;
    tableWrap.previousElementSibling.hidden = !single;
    const sm = data.sourceCoverage?.summary;
    if (!single && sm) {
      const root = $('#coverage-summary'); root.replaceChildren();
      metric(root, '来源入口', sm.registered, '其中 ' + sm.accessible + ' 个入口读到页面');
      metric(root, '站内检索来源', sm.nativeSources, '本轮读取 ' + sm.nativePages + ' 页，分页与全文另核');
      metric(root, '累计取得部分正文', sm.withDocuments, '按实际公告来源统计');
      metric(root, '核实完整覆盖', sm.complete, '要求同时验证全部检索分支、日期、字段和分页');
      $('#coverage-note').textContent = data.sourceCoverage.limitation;
      return;
    }
    const c = run.coverage || {}; const root = $('#coverage-summary'); root.replaceChildren(); const value = k => Number.isFinite(Number(c[k])) && c[k] != null ? Number(c[k]) : null; const planned = value('planned'), executed = value('executed'), failed = value('failed'); metric(root, '计划任务', planned ?? '未记录', '当前运行记录'); metric(root, '已执行', executed ?? '未记录', '包括执行失败的任务'); metric(root, '成功完成', executed != null && failed != null ? Math.max(0, executed - failed) : '未记录', '已执行减去失败'); metric(root, '未执行', value('unexecuted') ?? '未记录', '尚未发起的计划任务'); $('#coverage-note').textContent = planned === 0 ? '本轮仅补抓详情 / 未执行新发现。此记录不计算任务覆盖率。' : planned > 0 ? '本轮执行 ' + (executed ?? '未记录') + ' / ' + planned + ' 项计划任务，失败 ' + (failed ?? '未记录') + ' 项。全国查询计划不等于全网覆盖。' : '当前运行记录未提供任务覆盖数据，不能据此判断采集范围。'; const table = $('#coverage-table'); table.replaceChildren(); array(c.byRegion).forEach(r => { const row = el('tr'); [r.region, r.planned, r.executed, r.failed, r.unexecuted].forEach(v => row.append(el('td', str(v)))); table.append(row); }); if (!array(c.byRegion).length) { const row = el('tr'), td = el('td', '暂无地区任务明细', 'muted'); td.colSpan = 5; row.append(td); table.append(row); } }
  function detailSection(root, title, items, render) { const section = el('section', null, 'detail-section'); section.append(el('h3', title)); if (!items.length) section.append(el('p', '暂未提取到可核验信息。', 'muted')); items.forEach(item => { const card = el('article', null, 'evidence-item'); render(card, item); section.append(card); }); root.append(section); }
  function showProject(p) { const root = $('#dialog-content'); root.replaceChildren(); const heading = el('h2', null, 'dialog-title'); heading.id = 'dialog-title'; heading.append(safeLink(p.sourceUrl, (p.title || '未命名项目') + ' ↗', 'dialog-title-link')); root.append(heading, el('span', p.category === '待核验' ? '分类待确认' : (p.category || '分类待确认'), 'tag'), safeLink(p.sourceUrl, signal(p)==='心理采购' ? '打开原始招标公告 ↗' : '打开来源网页 ↗', 'original-notice-link')); const meta = el('dl', null, 'detail-meta'); for (const [k,v] of [['情报类型',signal(p)],['纳入原因',p.scopeReason],['首次发现',p.firstDiscoveredAt],['重要更新/巡检变更',p.importantUpdatedAt],['最近观察',p.lastObservedAt],['巡检披露时点（待核）',array(p.reportedTimingNotes).join('；')],['巡检金额说明',p.reportedAmountNote],['采购单位', p.buyer], ...(p.reconciledContractNumber ? [['归并依据', '同采购人及合同编号 ' + p.reconciledContractNumber + '，关联项目 ' + p.reconciledProjectNumber]] : []), ['采购时间', (p.procurementTime?.value||'未取得')+'（'+(p.procurementTime?.label||'公告发布')+'）'], ['中标单位', array(p.winners).map(w=>w.name+(w.role==='合同供应商'?'（合同供应商）':w.role==='中选机构'?'（中选机构）':'')).join('；')||'未取得中标信息'], ['数据来源', array(p.sourceNames).join('、')], ['主体性质 / 省份', [p.buyerType || '未知', p.province || '未知'].join(' / ')], ['项目编号', p.number], ['发布日期', p.publishedAt], ['响应截止', p.deadline], ['开标时间', p.openingAt], ['日期依据',p.dateEvidence], ['来源质量', p.sourceQuality], ['正文读取方式',p.fetchMode], ['响应状态（截至数据更新）',deadlineLabel(p)], ['公告状态', p.status], ['详情状态', p.detailStatus], ['最近读取时间', p.acquisition?.attemptedAt], ['页面响应', p.acquisition?.httpStatus], ['金额', amountText(p)], ['金额口径', amountScopeText(p)]]) { const pair = el('div'); pair.append(el('dt', k), el('dd', str(v))); meta.append(pair); } root.append(meta);
    if(p.provinceEvidence)root.append(el('p','采购地区 · '+p.province+'　依据 · '+p.provinceEvidence,'muted'));
    detailSection(root, '发布源头与附件追溯', array(p.sourceTrace), (card,item)=>{card.append(el('strong',item.kind+' · '+item.status),safeLink(item.url,' '+item.label+' ↗'))});
    detailSection(root, '本次匹配词与对位点 · '+(p.keywordVersion||'待更新'), array(p.matchEvidence), (card,item)=>{card.append(el('strong',item.term+' · '+item.point),el('p',item.text),el('small',item.field+' / '+item.locator,'muted'),safeLink(item.url,' 查看命中原文 ↗'))});
    const bodies=el('section',null,'detail-section');bodies.append(el('h3','已取得的公告正文与公开附件'),el('p','以下保留已读取文本。公告正文与完整采购文件分别取证，扫描图片或未下载附件仍需补齐。','muted'));
    if(!array(p.fullTexts).length)bodies.append(el('p','正文尚未取得，当前仅有线索。','muted'));
    array(p.fullTexts).forEach(item=>{const box=el('details',null,'fulltext-item'),summary=el('summary',item.kind+(item.extractionVersion ? ' · 提取版本 '+item.extractionVersion : '')+' · '+item.title+' · '+num(item.characters)+' 字符'),content=el('div');box.append(summary,content);let loaded=false;box.addEventListener('toggle',async()=>{if(!box.open||loaded)return;loaded=true;content.replaceChildren(el('p','正在读取保存的正文…'));try{if(!/^bodies\/[a-f0-9]{64}\.json$/.test(item.path))throw Error('invalid_path');const response=await fetch(item.path);if(!response.ok)throw Error('HTTP '+response.status);const body=await response.json();content.replaceChildren(el('p','读取时间：'+str(body.readAt),'muted'),safeLink(body.url,'打开来源网站 ↗'),el('pre',body.text,'fulltext-content'));}catch{loaded=false;content.replaceChildren(el('p','保存正文暂时未能加载，请稍后重试。','muted'),safeLink(item.url,'打开来源网站 ↗'));}});bodies.append(box)});root.append(bodies);
    detailSection(root, '01 / 产品与采购内容', array(p.products), (card, item) => { if (item.name) card.append(el('strong', item.name)); card.append(el('p', item.text || '未提供正文')); const loc = el('div', null, 'evidence-locator'); loc.append(el('span', '证据定位：' + str(item.locator)), safeLink(item.url, '查看证据原文 ↗')); card.append(loc); });
    detailSection(root, '02 / 技术参数', array(p.parameters), (card, item) => { card.append(el('p', item.text || '未提供正文')); const loc = el('div', null, 'evidence-locator'); loc.append(el('span', '证据定位：' + str(item.locator)), safeLink(item.url, '查看参数原文 ↗')); card.append(loc); });
    detailSection(root, '03 / 公告事件', array(p.events), (card, item) => { card.append(el('strong', item.title || item.type || '公告事件'), el('p', '类型：' + str(item.type) + ' · 发布：' + str(item.publishedAt) + ' · 截止：' + str(item.deadline)), safeLink(item.url, '查看事件原文 ↗')); });
    detailSection(root, '04 / 信息缺口', array(p.gaps), (card, item) => { card.append(el('strong', str(item.name) + ' · ' + str(item.status)), el('p', str(item.reason))); if (item.url) card.append(safeLink(item.url, '查看相关来源 ↗')); });
    $('#project-dialog').showModal(); $('#close-dialog').focus(); }
  function render() { currentProjects = scopeProjects().sort((a,b) => String(b.importantUpdatedAt || b.firstDiscoveredAt || b.publishedAt || '').localeCompare(String(a.importantUpdatedAt || a.firstDiscoveredAt || a.publishedAt || ''))); const range = scope === 'week' ? data.weekRange : scope === 'previousWeek' ? data.previousWeekRange : scope === 'year' ? data.yearRange : scope === 'run' ? run : null; const label = scope === 'week' ? '本周' : scope === 'previousWeek' ? '最近完整周' : scope === 'year' ? '近一年' : scope === 'undated' ? '日期待核验' : scope === 'all' ? '全部情报' : '单次运行'; $('#run-period').textContent = label + (range?.start && range?.end ? ' / ' + range.start + ' — ' + range.end : ''); $('#run-status').textContent = scope === 'run' ? run.status || '状态未提供' : '公告日期 + 首次发现 / 重要更新'; $('#scope-caption').textContent = scope === 'run' ? '仅当前选中的运行记录' : '待核、相邻及已截止均纳入；日期未知时按发现/更新进入情报范围'; renderSummary(); renderMatchFilters(); renderProjects(); renderCoverage(); const ac = data.archiveCoverage; const note = $('#archive-coverage'); note.replaceChildren(); if (ac) { note.append(el('strong', '年度回溯范围'), el('p', '查询 ' + str(ac.queries) + ' · 候选 ' + str(ac.candidates) + ' · 已抓取 ' + str(ac.fetched) + ' · 读取失败 ' + str(ac.failed) + ' · 待处理 ' + str(ac.pending) + ' · 非采购排除 ' + str(ac.excluded) + ' · 有记录月份 ' + (Array.isArray(ac.monthsCovered) ? ac.monthsCovered.join('、') : str(ac.monthsCovered))), el('p', ac.limitation || '年度回溯记录不代表全网完整覆盖。')); } }
  const viewLabels = { overview: '首页', projects: '项目库', coverage: '覆盖情况', method: '实施方案' };
  function navigate(view, { updateHistory = true, focus = false } = {}) {
    view = Object.hasOwn(viewLabels, view) ? view : 'overview';
    activeView = view;
    if (updateHistory && location.hash !== '#' + view) history.pushState(null, '', '#' + view);
    document.querySelectorAll('.view').forEach(n => n.hidden = n.id !== 'view-' + view);
    document.querySelectorAll('.nav-item').forEach(n => {
      const active = n.dataset.view === view;
      n.classList.toggle('active', active);
      if (active) n.setAttribute('aria-current', 'page'); else n.removeAttribute('aria-current');
    });
    document.title = viewLabels[view] + ' · 心育采购观察';
    $('#current-page').textContent = viewLabels[view];
    if (view === 'projects') $('#view-projects .compact-intro').after($('.scope-bar'));
    else if (view === 'overview') $('#metrics').before($('.scope-bar'));
    if (focus) {
      const heading = $('#view-' + view + ' h1');
      heading.tabIndex = -1;
      heading.focus({ preventScroll: true });
      window.scrollTo(0, 0);
    }
  }
  async function selectObservation() {
    const chosen = runs.find(r => r.id === $('#run-select').value) || run;
    const nextScope = $('#scope-select').value;
    const controls = [$('#run-select'), $('#scope-select'), $('#export-json')];
    if (nextScope === 'run' && !Array.isArray(chosen.projects) && chosen.projectsRef) {
      controls.forEach(control => control.disabled = true);
      $('#run-status').textContent = '正在加载运行记录…';
      try {
        if (!/^runs\/[a-f0-9]{64}\.json$/.test(chosen.projectsRef)) throw Error('invalid run reference');
        const response = await fetch(chosen.projectsRef);
        if (!response.ok) throw Error('HTTP ' + response.status);
        const projects = await response.json();
        if (!Array.isArray(projects)) throw Error('invalid run projects');
        chosen.projects = projects;
      } catch {
        $('#run-select').value = run.id || '';
        $('#scope-select').value = scope;
        $('#run-status').textContent = '运行记录加载失败，请重新选择以重试';
        return;
      } finally { controls.forEach(control => control.disabled = false); }
    }
    run = chosen; scope = nextScope; render();
  }
  window.addEventListener('hashchange', () => navigate(location.hash.slice(1), { updateHistory: false }));
  runs.forEach(r => { const opt = el('option', r.label || r.id); opt.value = r.id; $('#run-select').append(opt); }); if (!runs.length) $('#run-select').append(el('option', '暂无运行记录')); $('#run-select').value = run.id || ''; $('#run-select').addEventListener('change', selectObservation); $('#scope-select').addEventListener('change', selectObservation); document.querySelectorAll('[data-view]').forEach(n => n.addEventListener('click', e => { if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return; e.preventDefault(); navigate(n.dataset.view, { focus: true }); })); document.querySelectorAll('[data-go]').forEach(n => n.addEventListener('click', () => navigate(n.dataset.go, { focus: true }))); $('#project-search').addEventListener('input', renderProjects); $('#category-filter').addEventListener('change', renderProjects); ['province-filter','keyword-filter','point-filter','quality-filter','signal-filter','deadline-filter'].forEach(id=>$('#'+id).addEventListener('change',renderProjects)); $('#close-dialog').addEventListener('click', () => $('#project-dialog').close()); $('#project-dialog').addEventListener('click', e => { if(e.target === e.currentTarget) { const r = e.currentTarget.getBoundingClientRect(); if(e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) e.currentTarget.close(); } }); $('#export-json').addEventListener('click', () => { const blob = new Blob([JSON.stringify({title:data.title || '心育采购观察', scope, runId:scope === 'run' ? run.id : null, exportedAt:new Date().toISOString(), projects:filtered}, null, 2)], {type:'application/json;charset=utf-8'}); const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href=url; a.download='心育采购观察-'+scope+'.json'; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); }); $('#build-time').textContent = data.builtAt ? '数据更新 ' + data.builtAt : '尚未载入数据'; navigate(location.hash.slice(1), { updateHistory: false }); render();
  const requested = new URLSearchParams(location.search).get('project');
  if (requested) {
    const project = archive.find(p => p.id === requested);
    if (project) {
      scope = 'year';
      if (!scopeProjects().includes(project)) scope = 'all';
      $('#scope-select').value = scope;
      render();
      showProject(project);
      $('#project-dialog').addEventListener('close', () => history.replaceState(null, '', location.pathname + '#projects'), {once:true});
    } else {
      $('#run-status').textContent = '该项目已更新或归并，请用原公告名称查询';
    }
  }
})();
