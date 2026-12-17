import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {localTacticalReview,localReplayReview,diagnosticTacticalReview} from '../frontend/video-tactical-local.mjs';
import {setVideoReviewMode,createVideoAnalysis} from '../frontend/video-analysis.mjs';
import {importFailureReport} from '../frontend/video-import.mjs';

const sha='a'.repeat(64), evidenceSha='b'.repeat(64),cid='video-shorts-test';
function fixture(id=cid,empty=false){
  const clip={clip_id:id,provenance:{source_kind:'video_tracking'},frames:[0,1,2].map(i=>({
    frame_index:i,t_ms:i*40,players:!empty&&i<2?[{player_id:'A01',team_id:'A'}]:[],ball:null}))};
  const range={start_t_ms:0,end_t_ms:80,start_frame_index:0,end_frame_index:2};
  const p={kind:'video-observation-evidence-1.0.0',clip_id:id,source:{viewer_clip_sha256:sha},tactical_gate:{status:'blocked'},
    limitations:['測試限制'],actions:[{kind:'coverage',label:'觀測',evidence_id:'E-COVERAGE',range,
      metrics:{frames_with_players:empty?0:2,frame_count:3,player_observations:empty?0:2,max_players_observed:empty?0:1,
        frames_with_exactly_five_per_group:0,court_ball_observed_frames:0,mean_observed_players_per_frame:empty?0:.667}},
    {kind:'quality',label:'品質',evidence_id:'E-QUALITY',range,metrics:{screen_rejected_frames:1,retained_observation_fraction:.5}}]};
  return {clip,p};
}
function body(p,configured=false){return {packet:p,input_evidence_sha256:evidenceSha,llm:{configured,model:'mock-gemini'}};}
const ok=value=>({ok:true,json:async()=>value});
const err=(status,message)=>({ok:false,status,json:async()=>({error:{message}})});

test('missing and zero observations produce nonempty diagnostic, never enable tactics',()=>{
  const r=localTacticalReview({actions:[]});
  assert.equal(r.level,0);assert.ok(r.items.length>1);assert.equal(r.source,'diagnostic');
  assert.ok(r.items.every(i=>i.evidence_ids.length===0));
  const zero=localTacticalReview(fixture(cid,true).p);
  assert.equal(zero.level,0);assert.match(zero.items[0].text,/0\/3/);
  assert.ok(zero.items.some(i=>i.text.includes('不')&&i.text.includes('戰術')));
});
test('partial evidence produces cited local review without mutating input',()=>{
 const {p}=fixture();
 const range=p.actions[0].range;
 p.actions.push({kind:'team_observations',evidence_id:'A',range,metrics:{team_id:'A',frames_with_two_or_more_observations:1,mean_observed_x_span_ft:10,mean_observed_y_span_ft:5}},
  {kind:'high_coverage_window',evidence_id:'W',range,metrics:{mean_observed_players:1}});
 const before=JSON.stringify(p),r=localTacticalReview(p);
 assert.equal(r.level,1);assert.deepEqual(r.items.map(x=>x.evidence_ids[0]),['E-COVERAGE','E-QUALITY','A','W','E-COVERAGE']);
 assert.equal(JSON.stringify(p),before);assert.match(r.status,/blocked/);
 assert.match(r.items.at(-1).text,/球場籃球位置為 0/);
});
test('replay fallback is explicitly unverified, nonempty and uncited; failed clip has no numeric claims',()=>{
 const {clip}=fixture();
 const r=localReplayReview(clip,'evidence_unavailable');
 assert.equal(r.level,1);assert.equal(r.source,'replay_unverified');assert.match(r.status,/非已核對證據/);
 assert.match(r.items[0].text,/2 幀含球員位置/);
 assert.ok(r.items.every(i=>i.evidence_ids.length===0));
 assert.equal(localReplayReview(fixture(cid,true).clip,'evidence_unavailable').level,0);
 assert.equal(localReplayReview(null,'evidence_unavailable').source,'diagnostic');
 assert.ok(diagnosticTacticalReview('clip_unavailable').items.length>1);
 assert.match(importFailureReport({state:'failed',stages:{i4a:'failed'}}),/Level 0.*品質篩選.*不能判斷戰術/);
 assert.match(importFailureReport({state:'failed',stages:{i3:'failed'},i3_stages:{segment_trim:'failed'}}),/FFmpeg/);
});

test('the original review tab hosts one imported-video review panel and entry button remains visible during evidence failure',()=>{
 const html=readFileSync(new URL('../frontend/index.html',import.meta.url),'utf8');
 const view=html.indexOf('id="named-review-view"'),local=html.indexOf('id="video-tactical-panel"'),input=html.indexOf('id="named-input-view"');
 assert.ok(view>=0&&local>view&&input>local);
 assert.equal((html.match(/id="video-tactical-panel"/g)||[]).length,1);
 assert.ok(html.indexOf('id="open-video-tactical"')<html.indexOf('id="video-analysis-content"'));
});
test('switching between imported-video and named-play review hides only incompatible content',()=>{
 const ids=['video-tactical-panel','named-saved-review','named-question-composer','named-tab-input','named-active-evidence'];
 const nodes=new Map(ids.map(id=>[id,{hidden:false}]));const get=id=>nodes.get(id);
 setVideoReviewMode(get,true);
 assert.equal(get(ids[0]).hidden,false);
 for(const id of ids.slice(1))assert.equal(get(id).hidden,true);
 setVideoReviewMode(get,false);
 assert.equal(get(ids[0]).hidden,true);
 for(const id of ids.slice(1))assert.equal(get(id).hidden,false);
});

class Node {
 constructor(){this.hidden=false;this.checked=false;this.children=[];this.handlers={};this.textContent='';}
 addEventListener(type,fn){this.handlers[type]=fn;}
 replaceChildren(...children){this.children=children;}
 append(...children){this.children.push(...children);}
 prepend(...children){this.children.unshift(...children);}
 closest(){return this;}
 removeAttribute(name){delete this[name];}
 click(){this.clicked=true;return this.handlers.click?.();}
}
function allText(node){return [node.textContent,...node.children.map(allText)].join(' ');}
async function withUI(handler,run){
 const nodes=new Map(),get=id=>{if(!nodes.has(id))nodes.set(id,new Node());return nodes.get(id);};
 const oldDoc=globalThis.document,oldFetch=globalThis.fetch,calls=[],seeks=[];
 try{
   globalThis.document={getElementById:get,createElement:()=>new Node(),body:{classList:{contains:()=>false}}};
   globalThis.fetch=async(url,opts)=>{calls.push({url,method:opts?.method??'GET'});return handler(url,opts);};
   const viewer=createVideoAnalysis({seek:t=>seeks.push(t)});
   await run({get,calls,seeks,viewer});
 }finally{globalThis.document=oldDoc;globalThis.fetch=oldFetch;}
}
test('GET only: immediate replay text, verified review, missing key, evidence failure, bad digest, zero data, and clear',async()=>{
 const {p,clip}=fixture();let response=ok(body(p)),release;
 await withUI(()=>release?new Promise(resolve=>{release=resolve;}):response,async({get,calls,seeks,viewer})=>{
   // Pending request: report is already present before fetch settles.
   release=true;
   const loading=viewer.load({clip_id:cid},sha,clip);
   assert.match(get('video-tactical-status').textContent,/核對中/);
   assert.match(allText(get('video-tactical-result')),/2 幀含球員位置/);
   assert.equal(get('tab-review').clicked,true);
   release(response);release=null;await loading;
   assert.match(get('video-tactical-status').textContent,/Level 1/);
   assert.equal(get('video-tactical-panel').hidden,false);
   assert.equal(get('named-saved-review').hidden,true);
   get('video-tactical-result').children[0].children[2].click();
   assert.deepEqual(seeks,[0]);
   assert.equal(get('video-llm-submit').disabled,true);
   assert.match(allText(get('video-llm-result')),/本機備援文字分析/);
   await get('video-llm-submit').click(); // No key/consent: no POST.
   await viewer.load({clip_id:cid},'c'.repeat(64),clip);
   assert.match(get('video-tactical-status').textContent,/非已核對證據/);
   assert.ok(get('video-tactical-result').children.length>0);
   assert.equal(get('video-analysis-content').hidden,true);
   assert.equal(get('video-llm-submit').disabled,true);
   response=err(422,'invalid evidence');await viewer.load({clip_id:cid},sha,clip);
   assert.match(allText(get('video-tactical-result')),/2 幀含球員位置/);
   const zero=fixture(cid,true);response=err(422,'zero usable points');
   await viewer.load({clip_id:cid},sha,zero.clip);
   assert.match(get('video-tactical-status').textContent,/Level 0/);
   assert.match(allText(get('video-tactical-result')),/0 幀含球員位置/);
   viewer.unavailable();
   assert.match(allText(get('video-tactical-result')),/無法通過回放載入/);
   assert.doesNotMatch(allText(get('video-tactical-result')),/2 幀含球員位置/);
   viewer.clear();
   assert.equal(get('video-tactical-panel').hidden,true);
   assert.equal(get('named-saved-review').hidden,false);
   assert.equal(get('video-tactical-result').children.length,0);
   assert.ok(calls.every(c=>c.method==='GET'));
 });
});
test('GET network failure and observation totals mismatch retain only replay text',async()=>{
 const {p,clip}=fixture();let failure=true;
 await withUI(()=>{if(failure)throw new Error('offline');p.actions[0].metrics.frames_with_players=3;return ok(body(p));},
 async({get,viewer,calls})=>{
   await viewer.load({clip_id:cid},sha,clip);
   assert.match(allText(get('video-tactical-result')),/2 幀含球員位置/);
   failure=false;await viewer.load({clip_id:cid},sha,clip);
   assert.match(get('video-tactical-status').textContent,/非已核對證據/);
   assert.doesNotMatch(allText(get('video-tactical-result')),/3\/3/);
   assert.ok(calls.every(x=>x.method==='GET'));
 });
});
test('mocked Gemini quota, 502, invalid/incomplete JSON, and network failure show fallback without retry; valid result remains distinct',async()=>{
 const {p,clip}=fixture();
 const complete={kind:'llm_video_observation_review',provider:'gemini',model:'mock-gemini',clip_id:cid,input_evidence_sha256:evidenceSha,
   validation:{semantic_accuracy_verified:false,schema_and_references:'passed'},review:{clip_id:cid,summary:'測試摘要',
     observations:[{text:'已觀測兩幀',evidence_ids:['E-COVERAGE']}],interpretations:[],conditional_suggestions:[],limitations:['資料不完整']}};
 let post=()=>err(429,'quota');
 await withUI((url,opts)=>opts?.method==='POST'?post():ok(body(p,true)),async({get,viewer,calls})=>{
   await viewer.load({clip_id:cid},sha,clip);
   const original=allText(get('video-tactical-result'));
   await get('video-llm-submit').click(); // Without consent, no POST.
   assert.equal(calls.filter(c=>c.method==='POST').length,0);
   for(const f of [()=>err(429,'quota'),()=>err(502,'MAX_TOKENS'),()=>({ok:true,json:async()=>{throw new Error('invalid JSON');}}),
      ()=>ok({...complete,review:{clip_id:cid,summary:'部分回應'}}),
      ()=>{throw new Error('network failure');}]){
     post=f;get('video-llm-consent').checked=true;
     const n=calls.filter(c=>c.method==='POST').length;
     await get('video-llm-submit').click();
     assert.equal(calls.filter(c=>c.method==='POST').length,n+1);
     assert.match(allText(get('video-llm-result')),/本機備援文字分析.*有球員資料 2\/3/);
     assert.match(get('video-llm-status').textContent,/不自動重試/);
     assert.equal(get('video-llm-download').hidden,true);
     assert.equal(allText(get('video-tactical-result')),original);
     assert.equal(get('video-llm-consent').checked,false);
   }
   post=()=>ok(complete);get('video-llm-consent').checked=true;
   await get('video-llm-submit').click();
   assert.match(allText(get('video-llm-result')),/測試摘要/);
   assert.doesNotMatch(allText(get('video-llm-result')),/本機備援文字分析/);
   assert.equal(get('video-llm-download').hidden,false);
   assert.equal(allText(get('video-tactical-result')),original);
   viewer.clear();
 });
});
test('stale GET or Gemini POST cannot overwrite a newly selected clip',async()=>{
 const old=fixture(),next=fixture('video-shorts-new');let releaseGet,releasePost,deferGet=true;
 await withUI((url,opts)=>{
   if(opts?.method==='POST')return new Promise(r=>{releasePost=r;});
   if(url.endsWith(next.p.clip_id))return ok(body(next.p));
   if(deferGet)return new Promise(r=>{releaseGet=r;});
   return ok(body(old.p,true));
 },async({get,viewer})=>{
   const first=viewer.load({clip_id:cid},sha,old.clip);
   await viewer.load({clip_id:next.p.clip_id},sha,next.clip);
   const nextText=allText(get('video-tactical-result'));
   releaseGet(err(422,'stale'));await first;
   assert.equal(allText(get('video-tactical-result')),nextText);
   deferGet=false;await viewer.load({clip_id:cid},sha,old.clip);
   get('video-llm-consent').checked=true;
   const posting=get('video-llm-submit').click();
   await viewer.load({clip_id:next.p.clip_id},sha,next.clip);
   releasePost(err(502,'stale response'));await posting;
   assert.equal(allText(get('video-tactical-result')),nextText);
   assert.doesNotMatch(get('video-llm-status').textContent,/stale/);
   viewer.clear();
 });
});
