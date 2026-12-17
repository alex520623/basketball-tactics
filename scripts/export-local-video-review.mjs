// Operator-only offline QA/export using a previously verified I5B packet.
import {readFileSync,writeFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {createHash} from 'node:crypto';
import {validateManifest,validateClip} from '../frontend/model.mjs';
import {validateVideoEvidence} from '../frontend/video-analysis.mjs';
import {localTacticalReview,localReplayReview} from '../frontend/video-tactical-local.mjs';

const [root,packetFile,out]=process.argv.slice(2);
if(!root||!packetFile||!out||process.argv.length!==5)throw new Error('Usage: node scripts/export-local-video-review.mjs I5B_ROOT EVIDENCE_JSON OUTPUT_JSON');
const read=(p)=>JSON.parse(readFileSync(p,'utf8').replace(/^\uFEFF/,''));
const receipt=read(resolve(root,'import_manifest.json'));
if(receipt.status!=='passed'||receipt.phase!=='I5B')throw new Error('Expected passed I5B result');
const manifest=validateManifest(read(resolve(root,'screened/export/manifest.json')));
if(manifest.clips.length!==1)throw new Error('Expected a single video clip');
const entry=manifest.clips[0],relative='screened/export/'+entry.path;
if(receipt.outputs.viewer_clip.path!==relative)throw new Error('Receipt clip path mismatch');
const bytes=readFileSync(resolve(root,relative)),sha=createHash('sha256').update(bytes).digest('hex');
if(sha!==receipt.outputs.viewer_clip.sha256)throw new Error('Receipt clip hash mismatch');
const clip=validateClip(JSON.parse(bytes.toString('utf8').replace(/^\uFEFF/,'')),entry);
const body=read(packetFile),packet=validateVideoEvidence(body,entry.clip_id,sha,clip);
const report=localTacticalReview(packet),fallback=localReplayReview(clip,'evidence_unavailable');
const valid=r=>r.items.length>0&&r.items.every(item=>typeof item.text==='string'&&item.text.trim());
if(report.source!=='verified_evidence'||!valid(report)||fallback.source!=='replay_unverified'||!valid(fallback))
  throw new Error('Local report is missing or did not retain correct provenance');
const frames=clip.frames.filter(f=>f.players.length>0).length;
if(report.level!==(frames>0?1:0)||fallback.level!==report.level)throw new Error('Level/coverage mismatch');
writeFileSync(out,JSON.stringify({phase:'I10T1',clip_id:entry.clip_id,
  viewer_clip_sha256:sha,input_evidence_sha256:body.input_evidence_sha256,live_llm_calls:0,
  accuracy_validated:false,report,simulated_evidence_unavailable:fallback},null,2)+'\n',{encoding:'utf8',flag:'wx'});
console.log('Local text report exported for '+entry.clip_id+'; no Gemini call');
