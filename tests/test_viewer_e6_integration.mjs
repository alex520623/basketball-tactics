import test from 'node:test';
import assert from 'node:assert/strict';
import {validateE6,ballTrailEdges} from '../frontend/video-full-roster.mjs';
import {publicTacticalReview} from '../frontend/video-tactical-local.mjs';
const sha='a'.repeat(64), coords={unit:'ft',court_length:94,court_width:50,origin:'top_left',x_direction:'right',y_direction:'down'};
const slots=['A','B'].flatMap(t=>[1,2,3,4,5].map(i=>t+'0'+i));
function fixture(){
 const players=slots.map((id,i)=>({player_id:id,team_id:id[0],x:20+i,y:20,position_source:'observed',break_before:false}));
 const frames=[0,40,80].map((t,i)=>({frame_index:i,t_ms:t,shot_id:1,players:structuredClone(players),
  ball:{x:i===0?20:10-i,y:20,z:null,position_source:i===0?'smoothed_holder_ground_proxy':'synthetic_shot_flight',holder_slot_hypothesis:i===0?'A01':null,break_before:i<2}}));
 const clip={clip_id:'video-segment-test',coordinate_system:coords,provenance:{source_kind:'video_tracking',video_source:{kind:'youtube_video_segment'},source_file_sha256:sha,video_sha256:sha,video_start_ms:8000},frames:frames.map(f=>({t_ms:f.t_ms}))};
 const doc={kind:'video-ball-shot-stabilized-e6-1.0',scope:'experimental_smoothed_and_synthetic_hypotheses_not_validated',variant:'display',clip_id:clip.clip_id,video_start_ms:8000,coordinate_system:coords,policy:{accuracy_validated:false,use_for_tactical_evidence:false},source_hashes:{viewer_clip_sha256:sha,tracking_sha256:sha,video_sha256:sha,quality_report_sha256:sha,ball_image_sha256:sha,original_video_sha256:sha},frames};
 return {doc,clip};
}
test('E6 validates and draws only contiguous modeled flight',()=>{const {doc,clip}=fixture();assert.equal(validateE6(doc,clip,sha),doc);assert.equal(ballTrailEdges(doc,2,1000).length,1);});
test('reject detached holder, altered hash, invalid roster',()=>{for(const bad of [d=>d.frames[0].ball.x=30,d=>d.source_hashes.viewer_clip_sha256='b'.repeat(64),d=>d.frames[0].players.pop()]){const {doc,clip}=fixture();bad(doc);assert.throws(()=>validateE6(doc,clip,sha));}});
test('local text uses E6 shot evidence without scoring claim',()=>{const {doc}=fixture();const f=doc.frames[0];const r={start_frame_index:0,end_frame_index:2,start_t_ms:0,end_t_ms:80};const sample={...f,players:f.players.map(p=>({...p,slot_id:p.player_id,source:p.position_source})),ball:{...f.ball,source:'e5_carrier_proxy'}};const p={actions:[{kind:'reconstructed_window',evidence_id:'H-WINDOW-1',range:r,metrics:{samples:[sample]}},{kind:'terminal_shot_hypothesis',evidence_id:'H-SHOT',range:r,metrics:{shooter_slot:'A01'}}]};assert.ok(publicTacticalReview(p).items.some(i=>i.label==='終段出手'&&!i.text.includes('命中')));});
