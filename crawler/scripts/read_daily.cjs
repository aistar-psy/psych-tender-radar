/* Read visible dated articles and project cards from an authorized diary.
   Private inputs and snapshots live outside the public source mirror. */
'use strict';
const fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const crypto=require('node:crypto');
const root=path.join(__dirname,'..','data','diary-intake');
const day=()=>new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai'}).format(new Date()).replaceAll('-','');
function origin(input){
 const u=new URL(input.trim());
 if (u.protocol!=='https:'||!u.hostname.endsWith('.chatgpt.site')||u.username||u.password||u.port||u.search||u.hash||
     !['/','/projects','/projects/'].includes(u.pathname))throw Error('invalid_diary_url');
 return u.origin;
}
function playwright(){
 const paths=[process.env.PLAYWRIGHT_MODULE,'playwright',path.join(os.homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright')];
 for (const loc of paths.filter(Boolean)){try{return require(loc)}catch(e){if(e.code!=='MODULE_NOT_FOUND')throw e}}
 throw Error('playwright_unavailable');
}
function save(dir,name,obj){
 const f=path.join(dir,name),tmp=f+'.'+process.pid+'.tmp';
 fs.writeFileSync(tmp,JSON.stringify(obj),{mode:0o600});
 if(fs.existsSync(f))fs.copyFileSync(f,f.replace('.json','-prior-'+Date.now()+'.json'));
 fs.renameSync(tmp,f);
}
async function navigate(page,url){
 const response=await page.goto(url,{waitUntil:'domcontentloaded',timeout:35000});
 if(!response||response.status()>=500)throw Error('temporary_site_failure');
 if(!response.ok()||new URL(page.url()).origin!==new URL(url).origin)throw Error('access_required');
 if(await page.locator('input[type=password],iframe[src*="captcha"]').count())throw Error('access_required');
}
async function days(page,site){
 await navigate(page,site+'/');
 await page.waitForFunction(()=>{
  const n=Number(document.body.innerText.match(/共\s*(\d+)\s*期/)?.[1]);
  return n>0&&document.querySelector('h1')?.textContent.includes('大陆心理采购日报')&&
   Array.from(document.querySelectorAll('button')).filter(b=>/^\d{4}-\d\d-\d\d/.test(b.innerText.trim())).length===n&&
   document.querySelector('main article.issue .entry');
 },null,{timeout:55000});
 const dates=await page.locator('button').evaluateAll(bs=>bs.map(b=>b.innerText.trim().match(/^\d{4}-\d\d-\d\d/)?.[0]).filter(Boolean));
 if(!dates.length||new Set(dates).size!==dates.length)throw Error('invalid_dates');
 const blocks=[];
 for(const iso of dates){
  const [year,m,d]=iso.split('-').map(Number);
  const label=year+'年'+m+'月'+d+'日';
  await page.getByRole('button',{name:new RegExp('^'+iso)}).first().click({timeout:5000});
  await page.waitForFunction(label=>{
   const article=document.querySelector('main article.issue');
   return article?.querySelector('h2')?.innerText.trim().replace(/([年月])0/g,'$1')===label&&article.querySelector('.entry');
  },label,{timeout:12000});
  const lines=await page.locator('main article.issue').evaluate(article=>{
    function format(n){
     if(n.nodeType===3)return n.textContent;
     if(n.nodeType!==1||n.matches('script,style,button,[hidden]'))return '';
     const inner=Array.from(n.childNodes,format).join('');
     if(n.tagName==='A'){
       if(!/^https?:\/\//i.test(n.href)||new URL(n.href).origin===location.origin)return inner;
       return '['+inner+']('+n.getAttribute('href')+')';
     }
     if(n.matches('b,strong'))return '**'+inner+'**';
     if(n.matches('code'))return String.fromCharCode(96)+inner+String.fromCharCode(96);
     if(n.matches('br'))return '\n';
     return inner;
    }
    const content=Array.from(article.querySelectorAll('h3,.entry')).map(n=>
      (n.tagName==='H3'?'### ':'')+format(n).trim());
    const links=Array.from(article.querySelectorAll('a[href]')).filter(n=>/^https?:\/\//i.test(n.href)&&new URL(n.href).origin!==location.origin);
    if(links.some(n=>!content.some(t=>t.includes(']('+n.getAttribute('href')+')'))))throw Error('unread_links');
    return content;
  });
  if(!lines.some(t=>t&&!t.startsWith('### ')))throw Error('empty_issue');
  for(const markdown of ['# '+label,...lines])blocks.push({kind:'markdown',markdown});
 }
 if(new URL(page.url()).origin!==site)throw Error('access_required');
 if(!blocks.some(b=>b.markdown.includes('](http')))throw Error('missing_sources');
 return {metadata:{title:'大陆心理采购日报',channel:'rendered_browser',checkedAt:new Date().toISOString(),dates},content:{blocks}};
}
async function cards(page,site){
 await navigate(page,site+'/projects');
 await page.waitForFunction(()=>{
   const n=Number(document.body.innerText.match(/显示\s*([0-9]+)\s*条/)?.[1]);
   return n>0&&document.querySelectorAll('article.record').length===n;
 },null,{timeout:55000});
 const data=await page.evaluate(()=>{
   const count=Number(document.body.innerText.match(/显示\s*([0-9]+)\s*条/)[1]);
   const records=[...document.querySelectorAll('h2.section-title')].flatMap(h=>
    [...h.parentNode.querySelectorAll('article.record')].map(a=>({
      status:a.querySelector('.meta .badge')?.textContent.trim()||'',
      summary:a.querySelector('.body')?.innerText.trim().slice(0,2500)||'',
      date:a.querySelector('.date-link')?.hash.slice(1)||'',
      primaryLinks:[...a.querySelectorAll('.body a[href]')].map(n=>n.href).filter(h=>/^https?:/.test(h)&&new URL(h).origin!==location.origin),
      aiVerdict:a.querySelector('.badge.verdict')?.textContent.trim()||'',
      aiBasis:a.querySelector('.rationale')?.textContent.trim()||'',
      title:a.querySelector('h3').textContent.trim(), group:h.textContent.split('·')[0].trim(),
      links:[...a.querySelectorAll('a[href]')].map(n=>n.href).filter(h=>/^https?:/.test(h)&&new URL(h).origin!==location.origin)
    })));
   const aiTotals=Object.fromEntries([...document.querySelectorAll('nav.filters.ai a')].map(a=>[
      new URL(a.href).searchParams.get('category'),Number(a.querySelector('small')?.textContent.trim())
   ]));
   return {checkedAt:new Date().toISOString(),count,records,aiTotals};
 });
 if(new URL(page.url()).origin!==site||data.count!==data.records.length||!data.count||
    data.records.some(r=>!r.title||!r.group))throw Error('incomplete_cards');
 return data;
}
function validate(diary,baseline){
 const dates=diary.metadata.dates;
 if(!dates.length||!diary.content.blocks.length)throw Error('incomplete_issues');
 const prior=(baseline?.content?.blocks||[]).map(b=>b.markdown?.match(/^#\s+(\d{4})年(\d{1,2})月(\d{1,2})日\s*$/)).filter(Boolean)
   .map(m=>m[1]+'-'+m[2].padStart(2,'0')+'-'+m[3].padStart(2,'0'));
 if(prior.some(d=>!dates.includes(d)))throw Error('missing_prior_dates');
}
async function read(url,onlyCards=false){
 const site=origin(url||fs.readFileSync(path.join(root,'site-url.txt'),'utf8'));
 const stamp=day(),dir=path.join(root,stamp);
 fs.mkdirSync(dir,{recursive:true});
 const attempts=[],startedAt=new Date().toISOString();
 const fail=e=>/^[a-z_]+$/.test(e.message)?e.message:e.name==='TimeoutError'?'content_timeout':'browser_error';
 const browser=await playwright().chromium.launch({channel:'chrome',headless:true});
 async function load(fn){
  for(let i=1;i<=2;i++){
   const ctx=await browser.newContext({locale:'zh-CN'});const start=Date.now();
   try{
    const data=await fn(await ctx.newPage(),site);
    attempts.push({page:fn.name,try:i,ms:Date.now()-start,status:'ok'});return data;
   }catch(e){
    const reason=fail(e);attempts.push({page:fn.name,try:i,ms:Date.now()-start,status:reason});
    if(i===2||reason==='access_required') throw e;
    await new Promise(resolve=>setTimeout(resolve,1200));
   }finally{await ctx.close()}
  }
 }
 const status={startedAt,attempts,complete:false};
 try{
  if(!onlyCards){
   const diary=await load(days);
   const past=fs.readdirSync(root).filter(k=>/^\d{8}$/.test(k)&&k<=stamp).sort().reverse()
    .flatMap(k=>['page-snapshot.json','browser-snapshot.json'].map(n=>path.join(root,k,n))).find(f=>fs.existsSync(f));
   validate(diary,past?JSON.parse(fs.readFileSync(past)):null);
   if(stamp!==day())throw Error('day_changed');
   status.editions=diary.metadata.dates.length;status.latest=diary.metadata.dates.slice().sort().pop();
   status.blocks=diary.content.blocks.length;
   status.contentSha256=crypto.createHash('sha256').update(JSON.stringify(diary.content)).digest('hex');
   save(dir,'browser-snapshot.json',diary);
  }
  const data=await load(cards);
  if(stamp!==day())throw Error('day_changed');
  status.cards=data.count;save(dir,'classified.json',data);status.complete=true;
 }catch(e){status.reason=fail(e);throw e}
 finally{
  status.finishedAt=new Date().toISOString();save(dir,onlyCards?'card-receipt.json':'browser-receipt.json',status);
  console.log(JSON.stringify(status));await browser.close();
 }
}
async function archive(){
 const site=origin(fs.readFileSync(path.join(root,'site-url.txt'),'utf8'));
 const browser=await playwright().chromium.launch({channel:'chrome',headless:true});
 try{
  const page=await browser.newPage({locale:'zh-CN'});
  await navigate(page,site+'/api/archive');
  if(page.url()!==site+'/api/archive')throw Error('access_required');
  const data=JSON.parse(await page.locator('body').innerText({timeout:12000}));
  if(!Number.isSafeInteger(data.revision)||!Array.isArray(data.blocks))throw Error('invalid_snapshot');
  return {revision:data.revision,blocks:data.blocks};
 }finally{await browser.close()}
}
module.exports={read,origin,validate,archive};
if(require.main===module)read(process.argv[2]).catch(e=>{console.error('日报读取未完成',e.name);process.exitCode=1});
