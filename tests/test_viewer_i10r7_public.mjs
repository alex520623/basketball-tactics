import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {createHash} from 'node:crypto';
import {publicTacticalReview,publicTacticalText,publicCloudReview} from '../frontend/video-tactical-local.mjs';
import {createVideoAnalysis} from '../frontend/video-analysis.mjs';

const dir=process.env.VIDEO_I10R7_ARTIFACT_DIR;
assert.ok(dir);
const raw=readFileSync(join(dir,'segment_raw_viewer.json')),clip=JSON.parse(raw);
const body=JSON.parse(readFileSync(join(dir,'segment_hypothesis_packet.json')));
const mockReview=JSON.parse(readFileSync(join(dir,'mock_review.json')));
const digest=createHash('sha256').update(raw).digest('hex');
const forbidden=/觀測完整度|品質與資料缺失|資料品質|未驗證|補全|座標|Level|Gemini|API|可能|待核對|免責|證據/;
const content=r=>r.items.map(x=>x.label+' '+x.text).join('\n');
test('public local 10+1 board gives basketball-only commentary',()=>{
  const local=publicTacticalReview(body.packet);
  assert.ok(local.items.length>=2);
  assert.match(content(local),/開局站位/);
  assert.match(content(local),/側翼|外圍|禁區|弧頂|高位/);
  assert.doesNotMatch(content(local),forbidden);
  assert.ok(local.items.every(x=>x.label&&x.text));
});
test('model technical sentences and limitations are not rendered',()=>{
  assert.equal(publicTacticalText('觀測完整度不足。攻方弧頂持球，弱側拉開。定位未驗證。'),'攻方弧頂持球，弱側拉開。');
  const report=publicCloudReview(mockReview.review,body.packet);
  assert.match(content(report),/攻方弧頂組織/);
  assert.match(content(report),/球側協防向高位收縮/);
  assert.doesNotMatch(content(report),forbidden);
  for(const v of mockReview.review.limitations)assert.ok(!content(report).includes(v));
  const fallback=publicCloudReview({summary:'資料不足。',observations:[],interpretations:[]},body.packet);
  assert.deepEqual(fallback,publicTacticalReview(body.packet));
});
class Node{
  constructor(){this.hidden=false;this.checked=false;this.children=[];this.handlers={};this.textContent='';}
  addEventListener(type,fn){this.handlers[type]=fn;}
  replaceChildren(...c){this.children=c;}
  append(...c){this.children.push(...c);}
  prepend(...c){this.children.unshift(...c);}
  closest(){return this;}
  removeAttribute(k){delete this[k];}
  click(){return this.handlers.click?.();}
}
const flatten=n=>[n.textContent,...n.children.flatMap(c=>[flatten(c)])].join(' ');
test('right panel immediately uses local basketball text and updates after consented mock response',async()=>{
  const oldDocument=globalThis.document,oldFetch=globalThis.fetch;
  const nodes=new Map(),calls=[];
  const get=id=>{if(!nodes.has(id))nodes.set(id,new Node());return nodes.get(id);};
  globalThis.document={getElementById:get,createElement:()=>new Node(),body:{classList:{contains:()=>false}}};
  globalThis.fetch=async(url,opts)=>{
    calls.push([url,opts?.method??'GET']);
    return {ok:true,json:async()=>opts?.method==='POST'?mockReview:{...body,llm:{configured:true,model:'mock'}}};
  };
  let viewer;
  try{
    viewer=createVideoAnalysis({seek:()=>{}});
    await viewer.load({clip_id:clip.clip_id},digest,clip);
    assert.equal(calls.length,1);
    assert.equal(get('video-tactical-title').textContent,'戰術推演');
    assert.equal(get('video-tactical-status').hidden,true);
    const right=get('video-tactical-result');
    assert.match(flatten(right),/開局站位/);
    assert.doesNotMatch(flatten(right),forbidden);
    get('video-llm-consent').checked=true;
    await get('video-llm-submit').handlers.click();
    assert.deepEqual(calls.map(c=>c[1]),['GET','POST']);
    assert.match(flatten(right),/攻方弧頂組織/);
    assert.doesNotMatch(flatten(right),forbidden);
    assert.match(flatten(get('video-llm-result')),/球側協防向高位收縮/);
  }finally{viewer?.clear();globalThis.document=oldDocument;globalThis.fetch=oldFetch;}
});
