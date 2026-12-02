import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {validateManifest,validateClip,validateNamedPlays,validateNamedPackets,validateNamedReviews} from '../frontend/model.mjs';
import {buildNamedPrompt} from '../frontend/named-llm.mjs';

const root=new URL('../outputs/named-llm-reviews-20261130/',import.meta.url);
const sha=b=>createHash('sha256').update(b).digest('hex');
const json=async path=>JSON.parse(await readFile(new URL(path,root),'utf8'));
let manifest;
try{manifest=validateManifest(await json('manifest.json'));}catch(e){if(e.code!=='ENOENT')throw e;}
const rows=[];
test('all real named packets and six partial conversation reviews validate',{skip:!manifest},async()=>{
  let count=0,reviews=0;const assessments={};
  for(const entry of manifest.clips.filter(e=>e.named_packet_path)){
    const bytes=await readFile(new URL(entry.path,root)),namedBytes=await readFile(new URL(entry.named_play_path,root));
    const clip=validateClip(JSON.parse(bytes),entry),named=validateNamedPlays(JSON.parse(namedBytes),clip,sha(bytes),entry);
    const packetBytes=await readFile(new URL(entry.named_packet_path,root));
    const packets=validateNamedPackets(JSON.parse(packetBytes),clip,named,sha(bytes),sha(namedBytes));
    const saved=entry.named_review_path?validateNamedReviews(await json(entry.named_review_path),packets,sha(packetBytes)):null;
    rows.push({entry,clip,named,packets,saved,clipSha:sha(bytes),namedSha:sha(namedBytes),packetSha:sha(packetBytes)});
    count+=packets.packets.length;
    for(const row of saved?.reviews??[]){reviews++;assessments[row.review.assessment]=(assessments[row.review.assessment]??0)+1;}
  }
  assert.equal(count,20);assert.equal(reviews,6);
  assert.deepEqual(assessments,{supported_candidate:4,insufficient_evidence:2});
});

test('reject stale hashes, altered trajectories, measurements, and unsafe manifest paths',{skip:!manifest},()=>{
  assert.ok(rows.length);
  const row=rows[0],check=p=>validateNamedPackets(p,row.clip,row.named,row.clipSha,row.namedSha);
  for(const mutate of [p=>p.source.input_named_sha256='0'.repeat(64),p=>p.packets[0].trajectory[0].xy[0][0]+=1,
    p=>p.packets[0].snapshots[0].players[0].x+=1,p=>Object.values(p.packets[0].measurements)[0].value+=1]){
    const p=structuredClone(row.packets);mutate(p);assert.throws(()=>check(p));
  }
  const bad=structuredClone(manifest);bad.clips[0].named_packet_path='../private.json';assert.throws(()=>validateManifest(bad));
});

test('reject foreign citations, changed provenance, unsupported numbers and advice without conditions',{skip:!manifest},()=>{
  const row=rows.find(r=>r.saved),check=r=>validateNamedReviews(r,row.packets,row.packetSha);
  for(const mutate of [r=>r.provenance.api_called=true,r=>r.reviews[0].packet_fingerprint='0'.repeat(64),
    r=>r.reviews[0].review.observations[0].evidence_ids=['other-game'],r=>r.reviews[0].review.summary='成功率 90%',
    r=>r.reviews[0].review.conditional_suggestions[0].condition='']){
    const r=structuredClone(row.saved);mutate(r);assert.throws(()=>check(r));
  }
});

test('question export includes bounded source evidence and makes no network request',{skip:!manifest},()=>{
  const packet=rows[0].packets.packets[0],question='弱側提前接應需要確認什麼？';
  const text=buildNamedPrompt(packet,question),data=JSON.parse(text.slice(text.indexOf('{')));
  assert.equal(data.user_question,question);assert.deepEqual(data.evidence_packet,packet);
  assert.match(text,/未取樣時段保留未知/);assert.throws(()=>buildNamedPrompt(packet,'長'.repeat(2001)));
});
