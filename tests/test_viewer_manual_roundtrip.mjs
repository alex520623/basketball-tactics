import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {buildManualRequest,formatManualPrompt,validateManualReply,manualDisplayPacket,canonicalJSON,MAX_REPLY_BYTES} from '../frontend/manual-review.mjs';

const root=new URL('../outputs/named-llm-reviews-20261130/',import.meta.url);
const json=async name=>JSON.parse(await readFile(new URL(name,root),'utf8'));
let manifest,packets=[];
try{manifest=await json('manifest.json');for(const e of manifest.clips.filter(e=>e.named_packet_path))packets.push(...(await json(e.named_packet_path)).packets);}
catch(e){if(e.code!=='ENOENT')throw e;}
const available=packets.length>0;
const request=available?await buildManualRequest(packets[0],'弱側提早接應有哪些取捨？'):null;
// Contract fixtures refer to real evidence but contain explicit test prose, never demo analysis.
function response(req=request){return {schema_version:'1.0.0',kind:'courtside_manual_tactical_review',request_id:req.request_id,binding:structuredClone(req.binding),review:{tactic_name:null,assessment:'insufficient_evidence',summary:'格式測試用文字，並非實際戰術分析。',observations:[{text:'格式測試：引用來源影格。',evidence_ids:[req.evidence.frames[0].evidence_id],measurement_keys:[]}],interpretations:[],defensive_response:[],conditional_suggestions:[],limitations:['本物件只測試格式與引用，不作為實際分析成果。']}};}

test('twenty neutral exports preserve real positions and remove classifier names, roles and stage labels',{skip:!available},async()=>{
  assert.equal(packets.length,20);
  for(const p of packets){
    const before=canonicalJSON(p),r=await buildManualRequest(p),e=r.evidence;
    assert.equal(canonicalJSON(p),before);assert.deepEqual(e.player_order,p.player_order);
    assert.deepEqual(e.frames.map(f=>f.xy),p.trajectory.map(f=>f.xy));
    assert.deepEqual(e.frames.map(f=>f.ball_xy),p.trajectory.map(f=>f.ball_xy));
    assert.deepEqual(e.frames.map(f=>f.t_ms),p.trajectory.map(f=>f.t_ms));
    for(const key of ['name','pattern','variant','definition','roles','stages','anchor'])assert.equal(key in e,false);
    const body=JSON.stringify(e);for(const stage of p.stages)assert.ok(!body.includes(stage.label));
    assert.deepEqual(e.measurements.map(m=>m.value),Object.values(p.measurements).map(m=>m.value));
    assert.deepEqual(r.binding,{clip_id:p.clip_id,candidate_id:p.candidate_id,packet_fingerprint:p.fingerprint,input_clip_sha256:p.source.input_clip_sha256,input_named_sha256:p.source.input_named_sha256});
  }
});

test('request fingerprint binds the question, data and protocol version',{skip:!available},async()=>{
  const same=await buildManualRequest(packets[0],'弱側提早接應有哪些取捨？');assert.equal(same.request_id,request.request_id);
  const changed=await buildManualRequest(packets[0],'不同問題');assert.notEqual(changed.request_id,request.request_id);
  const unsigned=structuredClone(request);delete unsigned.request_id;
  assert.equal(createHash('sha256').update(canonicalJSON(unsigned)).digest('hex'),request.request_id);
  await assert.rejects(buildManualRequest(packets[0],'長'.repeat(2001)));
  const facts={candidate:{name:'格式測試'},steps:[]};
  const text=formatManualPrompt(request,facts);assert.match(text,/指定的待確認戰術/);assert.match(text,/不宣稱因果改善/);
  const {request_id,binding,user_question}=request;
  assert.deepEqual(JSON.parse(text.slice(text.indexOf('\n{'))),{request_id,binding,user_question,facts});
  assert.doesNotMatch(text,/game_clock_s|player_id|ball_xy/);
});

test('accept complete JSON, BOM and one fenced JSON block without requiring invented suggestions',{skip:!available},()=>{
  const r=response(),raw=JSON.stringify(r);
  assert.deepEqual(validateManualReply(raw,request),r);
  assert.deepEqual(validateManualReply('\uFEFF'+raw,request),r);
  assert.deepEqual(validateManualReply('```json\n'+raw+'\n```',request),r);
  assert.equal(validateManualReply(r,request).review.conditional_suggestions.length,0);
});

test('reject another question, clip, source version and stale evidence bindings',{skip:!available},()=>{
  for(const mutate of [r=>r.request_id='0'.repeat(64),r=>r.binding.clip_id='other-game',r=>r.binding.packet_fingerprint='0'.repeat(64),r=>r.binding.input_clip_sha256='0'.repeat(64)]){
    const r=response();mutate(r);assert.throws(()=>validateManualReply(r,request));
  }
});

test('reject absent or duplicate evidence and measurements not cited by their actual IDs',{skip:!available},()=>{
  for(const mutate of [r=>r.review.observations[0].evidence_ids=['foreign-ref'],r=>r.review.observations[0].evidence_ids=[],
    r=>r.review.observations[0].evidence_ids.push(r.review.observations[0].evidence_ids[0]),r=>r.review.observations[0].measurement_keys=['m01'],r=>r.review.observations[0].measurement_keys=['unknown']]){
    const r=response();mutate(r);assert.throws(()=>validateManualReply(r,request));
  }
  const m=request.evidence.measurements[0],r=response();r.review.observations[0].evidence_ids=[m.evidence_id];r.review.observations[0].measurement_keys=[m.key];validateManualReply(r,request);
});

test('allow independent tactic names including numeric formations while rejecting invented confidence fields',{skip:!available},()=>{
  const r=response();r.review.tactic_name='5-out（格式測試，非實際辨識）';r.review.assessment='identified_pattern';validateManualReply(r,request);
  r.review.confidence=0.99;assert.throws(()=>validateManualReply(r,request));delete r.review.confidence;
  r.review.assessment='no_clear_pattern';assert.throws(()=>validateManualReply(r,request));r.review.tactic_name=null;validateManualReply(r,request);
});

test('suggestions require conditions and output remains bounded and strictly structured',{skip:!available},()=>{
  const r=response();r.review.conditional_suggestions=[{...r.review.observations[0],condition:''}];assert.throws(()=>validateManualReply(r,request));
  r.review.conditional_suggestions[0].condition='格式測試的前提';validateManualReply(r,request);
  r.review.summary='長'.repeat(1801);assert.throws(()=>validateManualReply(r,request));
  assert.throws(()=>validateManualReply('x'.repeat(MAX_REPLY_BYTES+1),request),/過大/);
  assert.throws(()=>validateManualReply('前言'+JSON.stringify(response()),request),/JSON/);
  const proto=JSON.stringify(response()).replace('"review":','"__proto__":{},"review":');assert.throws(()=>validateManualReply(proto,request));
});

test('display references map every imported citation to original source frame and measurement',{skip:!available},()=>{
  const p=manualDisplayPacket(request);
  assert.deepEqual(p.snapshots.map(f=>f.frame_index),packets[0].trajectory.map(f=>f.frame_index));
  for(const m of Object.values(p.measurements)){
    const source=Object.values(packets[0].measurements).find(s=>s.player_id===m.player_id&&s.start_frame_index===m.start_frame_index&&s.end_frame_index===m.end_frame_index&&s.kind===m.kind);
    assert.equal(m.value,source.value);assert.equal(m.frame_index,source.end_frame_index);
  }
});
