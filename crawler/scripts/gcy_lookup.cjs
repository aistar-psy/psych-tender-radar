/* 国采云公开检索。只读取列表与详情中的附件地址，不代表已核验附件正文。
 * node scripts/gcy_lookup.cjs --query '项目全名' --out data/origin-lookup/gcy/batch.json
 */
'use strict';
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { parseArgs } = require('node:util');
const origin = 'https://www.gcygov.com';
const entry = origin + '/webpage/web/publicInfo.jsp?index=1';
const normalize = text => text.normalize('NFKC').replace(/\s+/g,'').toLowerCase();

function chromium() {
  for (const mod of [process.env.PLAYWRIGHT_MODULE, 'playwright',
    path.join(os.homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright')]) {
    if (!mod) continue;
    try { return require(mod).chromium; } catch (e) { if (e.code !== 'MODULE_NOT_FOUND') throw e; }
  }
  throw Error('playwright_unavailable');
}

function publicLink(link, isPdf=false) {
  let u;
  try { u = new URL(link); } catch { return false; }
  if (u.username || u.password || u.port || u.protocol !== 'https:') return false;
  if (isPdf) {
    return (u.origin === origin || (u.hostname === 'xinan1.zos.ctyun.cn' && u.pathname.startsWith('/bucket-dzfw/')))
      && /\.pdf$/i.test(u.pathname);
  }
  return u.origin === origin && u.pathname === '/a/website/annogoodstype/getAnnoDetailById'
    && /^\d+$/.test(u.searchParams.get('id') || '');
}

function checkDetail(row, detail) {
  if (!publicLink(row.url) || !publicLink(detail.url) ||
      new URL(row.url).searchParams.get('id') !== new URL(detail.url).searchParams.get('id'))
    throw Error('detail_redirect_mismatch');
  if (!row.title || normalize(row.title) !== normalize(detail.title)) throw Error('title_mismatch');
  if (!/^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$/.test(row.publishedAt) || detail.publishedAt !== row.publishedAt)
    throw Error('date_mismatch');
  const pdfs = [...new Set(detail.embeds.filter(u => publicLink(u,true)))];
  if (!pdfs.length) throw Error('missing_public_pdf');
  if (pdfs.length !== 1) throw Error('ambiguous_pdf');
  return {...row,pdf:pdfs[0]};
}

function checkPage(view, number, priorCount, seen) {
  if (!Number.isSafeInteger(view.total) || view.total < 0) throw Error('list_not_loaded');
  if (priorCount != null && view.total !== priorCount) throw Error('total_changed');
  if (view.total === 0 && !view.rows.length && !view.next && number === 1) return;
  if (view.rows.some(r=>seen.has(r.url)) || new Set(view.rows.map(r=>r.url)).size !== view.rows.length)
    throw Error('repeated_rows');
  if (!view.rows.length || view.page !== number) throw Error('wrong_or_empty_page');
  if (!view.rows.every(r=>r.title && publicLink(r.url))) throw Error('invalid_list_record');
  const received = seen.size + view.rows.length;
  if (received > view.total || (received < view.total) !== view.next) throw Error('incomplete_pagination');
}

function failure(e) {
  return e.name === 'TimeoutError' ? 'load_timeout' :
    String(e.message).match(/net::ERR_[A-Z_]+|^[a-z][a-z0-9_]*$/)?.[0] || 'browser_error';
}

async function blocked(page) {
  return await page.evaluate(() => {
    const visible = n => n.getClientRects().length && getComputedStyle(n).visibility !== 'hidden';
    return [...document.querySelectorAll('input[type=password], iframe[src*="captcha"], input[placeholder*="验证码"]')].some(visible)
      || /安全验证|人机验证|验证码验证|请输入验证码|请先登录|登录后(?:查看|访问)|拒绝访问|访问受限|405- Method Not Allowed/.test(document.body?.innerText || '');
  });
}

async function open(page,url) {
  const response = await page.goto(url,{waitUntil:'domcontentloaded'});
  if (!response || [401,403,405,429].includes(response.status()) ||
      new URL(page.url()).origin !== origin || await blocked(page)) throw Error('access_required');
  if (!response.ok()) throw Error('http_'+response.status());
}

async function listPage(page,previous) {
  // Wait for a freshly rendered pager. A pre-search list or bare table is not evidence.
  try {
    await page.waitForFunction(old=>{
      const count=document.querySelector('.layui-laypage-count');
      return count && count!==old && count.offsetWidth && /共\s*\d+\s*条/.test(count.innerText)
        && document.querySelector('#myBody') && document.querySelector('.layui-laypage-next');
    },previous);
  } finally {
    if (previous) await previous.dispose();
    if (await blocked(page)) throw Error('access_required');
  }
  return page.evaluate(()=>({
    total:Number(document.querySelector('.layui-laypage-count').innerText.match(/\d+/)[0]),
    page:Number(document.querySelector('.layui-laypage-curr')?.innerText||0),
    next:!document.querySelector('.layui-laypage-next').classList.contains('layui-disabled'),
    rows:[...document.querySelectorAll('#myBody tr')].filter(n=>n.offsetWidth).map(tr=>{
      const a=tr.querySelector('a[href]');
      return {title:(a?.innerText||'').replace(/^【(?:投标结束|正在投标|项目终止|正在报名|已截止)】/,'').trim(),
        url:a?.href||'',publishedAt:tr.cells[2]?.innerText.trim()||''};
    })
  }));
}

async function detail(page,row) {
  await open(page,row.url);
  try {
    await page.locator('.detailsInfo .detailsTitle').waitFor();
    await page.locator('.detailsInfo iframe[src],.detailsInfo embed[src],.detailsInfo object[data]').first()
      .waitFor({state:'attached',timeout:5000}).catch(e=>{if(e.name!=='TimeoutError')throw e;});
  } finally { if (await blocked(page)) throw Error('access_required'); }
  return checkDetail(row, await page.evaluate(()=>({
    url:location.href,
    title:document.querySelector('.detailsInfo .detailsTitle').innerText.trim(),
    publishedAt:document.querySelector('.detailsInfo .detailsUp')?.innerText.match(/发布时间[：:]\s*(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)/)?.[1],
    embeds:[...document.querySelectorAll('.detailsInfo iframe[src],.detailsInfo embed[src],.detailsInfo object[data]')]
      .filter(n=>n.offsetWidth).map(n=>n.src||n.data)
  })));
}

async function lookup({query,out,maxPages=3,maxDetails=20,direct=false}) {
  const report={query,source:entry,startedAt:new Date().toISOString(),maxPages,maxDetails,status:'partial',
    pages:[],reportedTotal:null,nextPage:1,paginationComplete:false,errors:[],pending:[],results:[]};
  fs.mkdirSync(path.dirname(out),{recursive:true});
  const save=()=>{
    const tmp=out+'.'+process.pid+'.tmp';
    fs.writeFileSync(tmp,JSON.stringify(report,null,2)+'\n',{mode:0o600});
    fs.renameSync(tmp,out);
  };
  const seen=new Set();
  let browser,stage='launch';
  try {
    browser=await chromium().launch({headless:true,channel:'chrome',args:direct?['--no-proxy-server']:[]});
    const ctx=await browser.newContext({locale:'zh-CN',acceptDownloads:false});
    ctx.setDefaultTimeout(20000);
    const p=await ctx.newPage();
    stage='list';
    await open(p,entry);
    await listPage(p,null);
    await p.locator('#serachKey').fill(query);
    for(let i=1;i<=maxPages;i++){
      const old=await p.locator('.layui-laypage-count').elementHandle();
      await p.locator(i===1?'#serachKey + button':'.layui-laypage-next').click();
      const view=await listPage(p,old);
      checkPage(view,i,report.reportedTotal,seen);
      report.reportedTotal=view.total;
      const hits=view.rows.filter(r=>normalize(r.title).includes(normalize(query)));
      if(view.rows.length && !hits.length) throw Error('search_not_confirmed');
      for(const r of view.rows)seen.add(r.url);
      report.pages.push({page:i,rows:view.rows.length,matched:hits.length,hasNext:view.next});
      report.pending.push(...hits);
      report.nextPage=view.next?i+1:null;
      report.paginationComplete=!view.next;
      save();
      if(!view.next)break;
      await p.waitForTimeout(600);
    }
    if(report.nextPage)report.errors.push({stage,reason:'page_limit',page:report.nextPage});
    stage='detail';
    for(let i=0;i<maxDetails && report.pending.length;i++){
      const row=report.pending[0],page=await ctx.newPage();
      try {report.results.push(await detail(page,row));}
      catch(e){
        if(failure(e)==='access_required')throw e;
        report.errors.push({stage,reason:failure(e),...row});
      } finally {await page.close();}
      report.pending.shift();
      save();
      if(report.pending.length)await p.waitForTimeout(600);
    }
    if(report.pending.length) report.errors.push({stage,reason:'detail_limit'});
    report.status=report.errors.length?'partial':report.results.length?'ok':'no_visible_match';
  }catch(e){
    const reason=failure(e);
    report.errors.push({stage,reason,page:report.nextPage});
    report.status=reason==='access_required'?'blocked':report.results.length||report.pages.length?'partial':'error';
  }finally{
    report.finishedAt=new Date().toISOString();save();
    if(browser)await browser.close();
  }
  return report;
}
function options() {
  const {values:v}=parseArgs({options:{
    query:{type:'string'},out:{type:'string'},'max-pages':{type:'string',default:'3'},
    'max-details':{type:'string',default:'20'},direct:{type:'boolean'}
  }});
  const maxPages=Number(v['max-pages']),maxDetails=Number(v['max-details']);
  if(!v.query?.trim() || !v.out || ![maxPages,maxDetails].every(n=>Number.isSafeInteger(n)&&n>0))
    throw Error('invalid_arguments');
  return {query:v.query.trim(),out:v.out,maxPages,maxDetails,direct:v.direct||process.env.RADAR_BROWSER_DIRECT==='1'};
}
module.exports={checkDetail,checkPage,publicLink,lookup};
if(require.main===module)Promise.resolve().then(()=>lookup(options())).then(report=>{
  console.log(JSON.stringify({status:report.status,pages:report.pages.length,results:report.results.length,
    errors:report.errors.map(e=>e.reason),nextPage:report.nextPage}));
  if(report.status==='error'||report.status==='blocked')process.exitCode=1;
}).catch(e=>{console.error(failure(e));process.exitCode=1;});
