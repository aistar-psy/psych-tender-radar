'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const {checkDetail,checkPage,publicLink}=require('../scripts/gcy_lookup.cjs');
const url='https://www.gcygov.com/a/website/annogoodstype/getAnnoDetailById?index=1&id=100&annoType=1';
const pdf='https://xinan1.zos.ctyun.cn/bucket-dzfw/example.pdf';
const row={title:'心理健康系统设备采购（二次）比选公告',url,publishedAt:'2026-12-07 18:05:40'};
const detail={...row,title:'心理健康系统设备采购 (二次) 比选公告',embeds:[pdf]};
const view={total:1,page:1,next:false,rows:[row]};

test('公开详情须匹配列表的标题、日期、公告标识和唯一附件',()=>{
  assert.deepEqual(checkDetail(row,detail),{...row,pdf});
  assert.throws(()=>checkDetail(row,{...detail,title:'心理健康系统专利申报采购（二次）废标公告'}),/title_mismatch/);
  assert.throws(()=>checkDetail(row,{...detail,publishedAt:'2026-12-08 18:05:40'}),/date_mismatch/);
  assert.throws(()=>checkDetail(row,{...detail,url:url.replace('100','101')}),/detail_redirect/);
  assert.throws(()=>checkDetail(row,{...detail,embeds:[]}),/missing_public_pdf/);
  assert.throws(()=>checkDetail(row,{...detail,embeds:[pdf,pdf.replace('example','another')]}),/ambiguous_pdf/);
});
test('排除异站跳转、嵌入凭据、非 HTTPS 和伪后缀',()=>{
  for(const href of [url.replace('https:','http:'),url.replace('.com/','.com.invalid/'),url.replace('www','fake@www')])
    assert.equal(publicLink(href),false);
  for(const file of ['http://127.0.0.1/report.pdf',pdf+'.exe',pdf.replace('/bucket-dzfw/','/other/')])
    assert.equal(publicLink(file,true),false);
});
test('验证分页、重复和停止条件',()=>{
  const next={...view,rows:[{...row,url:url.replace('100','101')}],page:2,total:2};
  assert.doesNotThrow(()=>checkPage({...view,total:2,next:true},1,null,new Set()));
  assert.doesNotThrow(()=>checkPage(next,2,2,new Set([url])));
  assert.throws(()=>checkPage(view,2,1,new Set([url])),/repeated_rows/);
  assert.throws(()=>checkPage(next,2,3,new Set([url])),/total_changed/);
  assert.throws(()=>checkPage({...view,total:9},1,null,new Set()),/incomplete_pagination/);
  assert.throws(()=>checkPage({...view,total:0},1,null,new Set()),/incomplete_pagination/);
  assert.throws(()=>checkPage({...view,page:0,rows:[]},1,null,new Set()),/wrong_or_empty_page/);
  assert.doesNotThrow(()=>checkPage({...view,total:0,page:0,rows:[]},1,null,new Set()));
});
