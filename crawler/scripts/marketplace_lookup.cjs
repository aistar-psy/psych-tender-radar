/* Read-only regional procurement search. Do not promote any candidate to a public
   record until the requested stage, publisher, subject and amounts are reviewed.
   node scripts/marketplace_lookup.cjs cases.json data/origin-lookup/batch/market
   Input: radar.origin_lookup.build cases or private outcomes. */
'use strict';
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const root=path.resolve(__dirname,'..');
const hash=s=>crypto.createHash('sha256').update(s).digest('hex');
const clean=s=>String(s||'').normalize('NFKC').replace(/[\s“”「」]/g,'');
const limit=(n,d,cap)=>Math.max(1,Math.min(cap,parseInt(n,10)||d));
const marketId=/^620\d{14}$/;
const textGate=/当前访问请求已被拦截|WAF 防护|请完成验证|请输入验证码|请先登录|安全验证|人机验证|滑动验证|登录后查看|访问被拒绝|验证码错误/;
function plan(rows){
 return rows.flatMap(c=>{
  const title=c.old_title||c.title;
  if(!title||typeof title!=='string'||c.review?.status==='verified'||(c.status&&!['仍待反查','待核','pending','partial','部分核实'].includes(c.status)))return [];
  const region=title.slice(0,2);
  const rawIds=c.ids||c.number||[];
  const ids=[...new Set((Array.isArray(rawIds)?rawIds:[rawIds]).map(clean).filter(x=>x.length>=6&&x.length<=70))];
  if(region!=='浙江'&&(!['江西','贵州','重庆'].includes(region)||!ids.some(x=>marketId.test(x))))return [];
  const subject=clean(title.split('｜').slice(1).join('')||title).replace(/（.*?）|[(][^)]*待核[^)]*[)]|重发$/g,'');
  const key=c.key||hash(title).slice(0,24);
  return [{title,region,key,ids,query:ids.find(x=>marketId.test(x))||ids[0]||subject,subject}];
 }).sort((a,b)=>Number(b.region==='浙江')-Number(a.region==='浙江')||Number(marketId.test(b.query))-Number(marketId.test(a.query)));
}
function bodyCheck(t,row){
 const s=clean(t),id=row.ids.find(x=>new RegExp('(?:^|[^A-Za-z0-9])'+x.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+'(?![A-Za-z0-9])').test(s));
 if(textGate.test(t))return 'verification_required';
 if(s.length<120||!/(项目编号|采购编号|采购项目|招标编号|竞价编号|成交信息)/.test(s))return 'incomplete_body';
 if(row.ids.length&&!id)return 'number_mismatch';
 if(!row.ids.length&&(!row.subject||!s.replace(/[(]暂命名[)]/g,'').includes(clean(row.subject))))return 'title_needs_review';
 if(!/心理|心育|益心|浙心晴/.test(s))return 'subject_needs_review';
 return 'candidate';
}
const save=(file,data)=>{fs.mkdirSync(path.dirname(file),{recursive:true,mode:0o700});fs.writeFileSync(file+'.tmp',typeof data==='string'?data:JSON.stringify(data,null,2),{mode:0o600});fs.renameSync(file+'.tmp',file)};
async function browserText(p){return await p.locator('body').innerText({timeout:1600}).catch(()=>'')}
async function readDetail(ctx,entry,row,out){
 const p=await ctx.newPage(),r={...entry,read_at:new Date().toISOString()};
 try{
  const resp=await p.goto(entry.source,{waitUntil:'domcontentloaded',timeout:16000});
  if(!resp?.ok())return {...r,status:'http_'+resp?.status()};
  let longest='',frame;
  for(let i=0;i<18;i++){
   if(i)await p.waitForTimeout(520);
   for(const f of p.frames()){
    const t=await browserText(f);
    if(textGate.test(t))return {...r,status:'verification_required'};
    if(t.length>longest.length)longest=t;
    if(bodyCheck(t,row)==='candidate'||(f!==p.mainFrame()&&t.length>280&&/项目编号|采购编号|采购项目|招标编号|竞价编号|成交信息/.test(t))){frame=f;longest=t;break}
   }
   if(frame)break;
  }
  r.status=bodyCheck(longest,row);r.characters=longest.length;
  if(!longest)return r;
  r.frame=frame&&frame!==p.mainFrame()?'embedded':'main_or_unverified';
  const file=path.join(out,'evidence',hash(entry.source)+'-'+hash(longest).slice(0,12)+'.txt');
  save(file,longest);r.sha256=hash(longest);r.path=path.relative(root,file);
  if(frame)r.attachments=await frame.locator('a[href]').evaluateAll(links=>links.filter(a=>/^https?:/.test(a.href)&&/\.(pdf|docx?|xlsx?|zip)(?:\?|$)|附件|清单|下载/i.test(a.href+a.innerText)&&!/[?&](?:token|signature|accesscode)=/i.test(a.href)).map(a=>({title:a.innerText,source:a.href})));
  return r;
 }catch(err){return {...r,status:'detail_unavailable',error:err.message.split('\n')[0].slice(0,130)}}finally{await p.close()}
}
async function zhejiang(ctx,row,out){
 const p=await ctx.newPage(),r={...row,start:new Date().toISOString(),engine:'zhejiang_fulltext',pages:[],records:[],complete:false};
 try{
  r.url='https://zfcg.czt.zj.gov.cn/site/search?k='+encodeURIComponent(row.query)+'&type=0';
  const resp=await p.goto(r.url,{waitUntil:'domcontentloaded',timeout:19000});
  if(!resp?.ok())return {...r,status:'http_'+resp?.status()};
  const seen=new Set(),maxPages=limit(process.env.MARKET_MAX_PAGES,2,8),maxDocs=limit(process.env.MARKET_MAX_DETAILS,6,12);
  for(let pn=1;pn<=maxPages;pn++){
   const prior=Array.from(seen);
   await p.waitForFunction(({prior,term})=>{let t=document.body.innerText;
    return /访问请求已被拦截|请输入验证码|访问被拒绝|安全验证/.test(t) ||
     t.includes(term)&&/共找到\s*\d+\s*条内容/.test(t)&&(/共找到\s*0\s*条内容/.test(t)||Array.from(document.querySelectorAll('a.searchResList-content-itemHref')).some(a=>!prior.includes(a.href)))},
    {prior,term:row.query},{timeout:11500}).catch(()=>{});
   const text=await browserText(p);
   if(textGate.test(text))return {...r,status:'verification_required'};
   const count=text.match(/共找到\s*(\d+)\s*条内容/);
   if(!count||!clean(text).includes(clean(row.query)))return {...r,status:'search_unconfirmed'};
   r.total=Number(count[1]);
   const entries=await p.locator('a.searchResList-content-itemHref').evaluateAll(as=>as.map(a=>({source:a.href,title:a.querySelector('.content-itemHref-title')?.innerText||a.innerText.slice(0,128)})).filter(x=>x.source.startsWith('https://zfcg.czt.zj.gov.cn/site/detail?')));
   r.pages.push({page:pn,total:r.total,entries,sha256:hash(text)});
   if(!r.total)return {...r,status:'index_no_hit',complete:true};
   if(!entries.length||entries.every(x=>seen.has(x.source)))return {...r,status:'repeated_or_empty_page'};
   for(const entry of entries){
    if(seen.has(entry.source))continue;
    seen.add(entry.source);
    if(r.records.length>=maxDocs){r.detailsTruncated=true;continue;}
    let detail=await readDetail(ctx,entry,row,out);r.records.push(detail);
    if(detail.status==='verification_required')return {...r,status:detail.status};
   }
   r.next_page=pn+1;
   if(seen.size>=r.total){r.complete=true;delete r.next_page;break}
   const next=p.locator('button.btn-next:not([disabled])').first();
   if(pn===maxPages||!(await next.count()))break;
   await next.click({timeout:2200});
  }
  r.status=r.records.some(x=>x.status==='candidate')?'needs_review':'no_verified_detail';
  return r;
 }catch(err){return {...r,status:'connection_failed',error:err.message.split('\n')[0].slice(0,140)}}finally{await p.close()}
}
async function other(ctx,rows,out){
 // Public resource exchanges are secondary discovery channels. The provincial
 // electronic market and these exchanges have different coverage.
 const endpoints={
  江西:['https://www.jxsggzy.cn/','#wd','#znss'],
  贵州:['https://ggzy.guizhou.gov.cn/','#keyword','.toSearch'],
  重庆:['https://www.cqggzy.com/','input[type="search"]',null]
 };
 const selected=Object.keys(endpoints).filter(region=>rows.some(r=>r.region===region));
 return (await Promise.all(selected.map(async region=>{
  let list=[],halt=false;
  const [base,input,button]=endpoints[region];
  // Isolate tab events across provinces; only one search per host at a time.
  const c=await ctx.browser().newContext({locale:'zh-CN'}),page=await c.newPage();
  try{
   let unavailable;
   try{
    await page.goto(base,{waitUntil:'commit',timeout:18000});
    await page.locator(input+':visible').first().waitFor({timeout:16000});
   }catch{unavailable='controls_unavailable'}
   for(const row of rows.filter(x=>x.region===region)){
    let r={...row,start:new Date().toISOString(),engine:'exchange_fallback',url:base,records:[],complete:false};
    list.push(r);
    if(halt||unavailable){r.status=unavailable||'source_paused';continue;}
    try{
     if(page.url()!==base&&!await page.locator(input+':visible').count())await page.goto(base,{waitUntil:'commit',timeout:18000});
     const field=page.locator(input+':visible').first();
     await field.fill(row.query,{timeout:6000});
     const tab=c.waitForEvent('page',{timeout:2600}).catch(()=>null);
     if(button)await page.locator(button+':visible').first().click({timeout:5400});
     else await field.press('Enter',{timeout:12000});
     const p=(await tab)||page;
     await p.waitForLoadState('domcontentloaded',{timeout:11000}).catch(()=>{});
     await p.waitForFunction(()=>/为您找到约|共\s*\d+\s*条|未找到.*相关|没有找到|没有搜索|暂未搜索到|无搜索结果|检索结果|搜索结果|无相关数据|暂无数据|请输入验证码|请先登录/.test(document.body.innerText),null,{timeout:8400}).catch(()=>{});
     await p.waitForTimeout(1200);
     const t=await browserText(p);
     const url=new URL(p.url()),exact=Array.from(url.searchParams.values()).includes(row.query)||t.includes(row.query)||await p.locator('input').evaluateAll((nodes,q)=>nodes.some(n=>n.value===q),row.query);
     const match=clean(t).match(/(?:共找到|共检索到|为您找到约?|共计|共有|共搜索到|共)([0-9]+)(?:条|个相关内容)/);
     r.attempted=true;r.sha256=hash(t);r.fieldEcho=exact;r.page=1;r.total=match&&exact?Number(match[1]):exact&&/没有找到相关结果|未找到相关结果/.test(t)?0:null;
     if(t&&!textGate.test(t)){
      const file=path.join(out,'indices',hash(row.key+row.query+t).slice(0,26)+'.txt');save(file,t);r.index=path.relative(root,file);
     }
     if(textGate.test(t)){halt=true;r.status='verification_required'}
     else if(!exact||t.length<20)r.status='search_unconfirmed';
     else {
      let candidates=await p.locator('a[href]').evaluateAll((nodes,origin)=>nodes.filter(x=>x.href.startsWith(origin+'/')&&/心理|辅导室/.test(x.textContent)).map(x=>({title:x.innerText.trim().slice(0,180),source:x.href})),new URL(base).origin);
      r.records=candidates.slice(0,20);
      r.status=candidates.length?'index_candidates':r.total===0?'index_no_hit':'result_needs_review';
     }
     if(p!==page)await p.close();
    }catch(e){r.status='search_failed';r.error=e.message.split('\n')[0].slice(0,110)}
    finally{r.end=new Date().toISOString();await page.waitForTimeout(550)}
   }
   return list;
  }finally{await c.close()}
 }))).flat();
}

async function main(){
 const [source,dir]=process.argv.slice(2);
 if(!source||!dir)throw Error('Usage: node scripts/marketplace_lookup.cjs cases.json data/origin-lookup/<batch>/market');
 const out=path.resolve(dir);
 if(!out.startsWith(path.join(root,'data')+path.sep))throw Error('private_data_folder_required');
 const raw=JSON.parse(fs.readFileSync(source,'utf8')), jobs=plan(raw);
 save(path.join(out,'market-plan.json'),jobs);
 if(!jobs.length){save(path.join(out,'market-log.json'),[]);return}
 const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
 const b=await chromium.launch({channel:'chrome',headless:true,args:process.env.RADAR_BROWSER_DIRECT==='1'?['--no-proxy-server']:[]});
 try{
  const ctx=await b.newContext({locale:'zh-CN'}),fn=path.join(out,'market-log.json');
  let log=(process.env.MARKET_RESUME==='1'&&fs.existsSync(fn))?JSON.parse(fs.readFileSync(fn)):[];
  let blocked=false;
  function add(r){r.end??=new Date().toISOString();log=log.filter(x=>x.key!==r.key);log.push(r);save(fn,log);console.log(r.region,r.key,r.status,r.total,r.records?.length||0)}
  for(const row of jobs.filter(x=>x.region==='浙江')){
   if(log.some(r=>r.key===row.key&&r.status==='needs_review'&&r.query===row.query))continue;
   let r=blocked?{...row,status:'source_paused',records:[]}:await zhejiang(ctx,row,out);
   if(r.status==='verification_required')blocked=true;
   if(!blocked && r.status==='index_no_hit' && row.query!==row.subject && row.subject.length>=6 && !marketId.test(row.query)){
    const retry=await zhejiang(ctx,{...row,query:row.subject},out);
    r.titleSearch=retry;
    if(retry.status==='verification_required')blocked=true;
   }
   add(r);
  }
  for(const r of await other(ctx,jobs.filter(x=>x.region!=='浙江'),out))add(r);
 }finally{await b.close()}
}
module.exports={plan,bodyCheck};
if(require.main===module)main().catch(e=>{console.error(e.message);process.exitCode=1});
