import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {createHash} from 'node:crypto';
import {validateVideoEvidence,evidenceLine} from '../frontend/video-analysis.mjs';
import {localTacticalReview} from '../frontend/video-tactical-local.mjs';

const dir=process.env.VIDEO_I10R7_ARTIFACT_DIR;
assert.ok(dir);
const raw=readFileSync(join(dir,'segment_raw_viewer.json'));
const body=JSON.parse(readFileSync(join(dir,'segment_hypothesis_packet.json')));
const clip=JSON.parse(raw);
const digest=createHash('sha256').update(raw).digest('hex');
test('10+1 packet approved; local hypothesis text exists without Gemini',()=>{
 const p=validateVideoEvidence(body,clip.clip_id,digest,clip);
 assert.equal(p.tactical_gate.status,'hypothesis_only');
 const report=localTacticalReview(p);
 assert.equal(report.level,2);
 assert.match(report.status,/未呼叫 Gemini/);
 assert.ok(report.items.some(i=>i.label==='站位與空間假設'));
 assert.ok(report.items.some(i=>i.evidence_ids.includes('H-COVERAGE')));
 assert.ok(p.actions.filter(a=>a.kind==='reconstructed_window').every(a=>evidenceLine(a).includes('不是新增觀測')));
});
for(const [name,mutate] of [
 ['missing slot',p=>p.actions.find(a=>a.kind==='reconstructed_window').metrics.samples[0].players.pop()],
 ['wrong timestamp',p=>p.actions.find(a=>a.kind==='reconstructed_window').metrics.samples[0].t_ms+=1],
 ['unmarked hypothesis',p=>p.tactical_gate.status='blocked'],
 ['confirmed tactical identity',p=>p.tactical_gate.confirmed_tactic_identification=true],
 ['invalid ball',p=>p.actions.find(a=>a.kind==='reconstructed_window').metrics.samples[0].ball.source='observed'],
 ['wrong digest',p=>p.source.viewer_clip_sha256='0'.repeat(64)]
])test('reject '+name,()=>{
 const b=structuredClone(body);mutate(b.packet);
 assert.throws(()=>validateVideoEvidence(b,clip.clip_id,digest,clip));
});
