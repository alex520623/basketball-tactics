import {test} from 'node:test';
import assert from 'node:assert/strict';
import {validateVideoEvidence,evidenceLine} from '../frontend/video-analysis.mjs';
const sha='a'.repeat(64);
const cid='video-shorts-E_xample123';
const evidence={packet:{kind:'video-observation-evidence-1.0.0',clip_id:cid,source:{viewer_clip_sha256:sha},tactical_gate:{status:'blocked'},
 actions:[{evidence_id:'E-COVERAGE',kind:'coverage',range:{start_t_ms:0},metrics:{frames_with_players:440,frame_count:724,max_players_observed:7,
 frames_with_exactly_five_per_group:0,court_ball_observed_frames:0}}]},input_evidence_sha256:'b'.repeat(64)};
test('video evidence is bound to the loaded viewer clip',()=>{
 assert.equal(validateVideoEvidence(evidence,cid,sha),evidence.packet);
 assert.throws(()=>validateVideoEvidence(evidence,cid,'c'.repeat(64)));
 assert.throws(()=>validateVideoEvidence(evidence,'another',sha));
});
test('incomplete coverage is presented without inferred complete formations',()=>{
 const line=evidenceLine(evidence.packet.actions[0]);
 assert.match(line,/440\/724/);assert.match(line,/最多 7 人/);assert.match(line,/完整 5\+5 影格 0/);
});
