'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict');
const {plan,bodyCheck}=require('../scripts/marketplace_lookup.cjs');
const id='62026112672116881',award='义乌市宾王学校阳光益心公益项目心理设备竞价成交公告\n项目编号：'+id+'\n三、成交信息\n'+'心理咨询室设备与数量'.repeat(20);
test('route only supported provinces and unresolved cards, accepting outcome and queue formats',()=>{
 const plans=plan([{title:'浙江义乌｜某学校设备',number:[id],status:'仍待反查'},{title:'江西九江｜学校心理辅导室',ids:[id]},{title:'重庆｜心理服务',ids:['ABC20261201']},{title:'贵州贵阳｜某学校心理设备',ids:[id],review:{status:'verified'}},{title:'福建｜心理服务',ids:[id]}]);
 assert.deepEqual(plans.map(x=>x.region),['浙江','江西']);
 assert.equal(plans[0].query,id);
});
test('exact project number, stage fields and actual article content are required',()=>{
 assert.equal(bodyCheck(award,{ids:[id]}),'candidate');
 assert.equal(bodyCheck(award,{ids:[id.slice(0,-1)+'2']}),'number_mismatch');
 assert.equal(bodyCheck('请输入验证码'+award,{ids:[id]}),'verification_required');
 assert.equal(bodyCheck('关键词 '+id,{ids:[id]}),'incomplete_body');
 assert.equal(bodyCheck(award,{ids:[],subject:'另一所学校'}),'title_needs_review');
});
test('title is a discovery aid only, not an approval of the source',()=>{
 const named=plan([{title:'浙江宁波｜学生成长促进中心心理设备重发',ids:[]}])[0];
 assert.equal(named.query,'学生成长促进中心心理设备');
 assert.equal(bodyCheck(award,named),'title_needs_review');
});
test('reject a longer numeric identifier and accept literal parentheses',()=>{
 assert.equal(bodyCheck(award.replace(id,id+'5'),{ids:[id]}),'number_mismatch');
 assert.equal(bodyCheck(award.replace(id,'NB(JS)2026-109'),{ids:['NB(JS)2026-109']}),'candidate');
 assert.equal(plan([{title:'贵州｜学校心理服务',number:id}])[0].query,id);
});
