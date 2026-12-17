import test from 'node:test';
import assert from 'node:assert/strict';
import {validateRepairDocument,selectRepairPoints} from '../frontend/video-repair.mjs';
function fixture(){
  const sha='a'.repeat(64),tracking='b'.repeat(64),video='c'.repeat(64);
  const coordinate_system={unit:'ft',court_length:94,court_width:50,origin:'top_left',x_direction:'right',y_direction:'down'};
  const point=(x)=>({player_id:'A01',team_id:'A',x,y:20});
  const clip={clip_id:'video-shorts-E_xample123',coordinate_system,provenance:{source_kind:'video_tracking',
    source_file_sha256:tracking,video_sha256:video,source_clip_id:'shorts-E_xample123',video_start_ms:0},
    frames:[0,33,67,100,133].map((t_ms,i)=>({frame_index:i,t_ms,players:i===0?[point(20)]:i===4?[point(21.33)]:[],ball:null}))};
  const pts=[1,2,3].map(i=>({frame_index:i,t_ms:clip.frames[i].t_ms,x:20+clip.frames[i].t_ms/100,y:20,observation_status:'imputed_hypothesis'}));
  const doc={phase:'I9B',classification:'experimental_imputed_hypotheses_not_observations',clip_id:clip.clip_id,
    tracking_clip_id:clip.provenance.source_clip_id,viewer_clip_sha256:sha,tracking_sha256:tracking,video_sha256:video,
    quality_sha256:'d'.repeat(64),raw_analysis_sha256:'e'.repeat(64),video_start_ms:0,coordinate_system:{...coordinate_system},
    methods:['linear','kalman_rts'],default_preview:{method:'linear',endpoint_span_ms:120},
    policy:{endpoint_span_ms:[120,200,400],max_speed_ft_s:35,no_extrapolation:true,ball_policy:'unchanged_null'},
    input_summary:{frames:5,observed_points:2},warnings:['not observed'],
    real_gap_hypotheses:{internal_gaps:1,tested_gaps:1,
      candidate_gap_count_by_horizon:{120:0,200:1,400:1},
      accepted_candidate_points_by_horizon:{120:{linear:0,kalman_rts:0},200:{linear:3,kalman_rts:0},400:{linear:3,kalman_rts:0}},
      gaps:[{player_id:'A01',team_id:'A',left_frame:0,right_frame:4,endpoint_span_ms:133,missing_frames:3,
        methods:{linear:{status:'candidate',points:pts},kalman_rts:{status:'rejected_plausibility',points:[]}}}]}};
  return {doc,clip,sha};
}
test('repair sidecar validates and filters without altering original clip',()=>{
  const {doc,clip,sha}=fixture(),before=JSON.stringify(clip);
  const v=validateRepairDocument(doc,clip,sha);
  assert.equal(selectRepairPoints(v,'linear',120).size,0);
  assert.equal(selectRepairPoints(v,'linear',200).size,3);
  assert.equal(selectRepairPoints(v,'kalman_rts',400).size,0);
  assert.equal(selectRepairPoints(v,'linear',200).get(1)[0].observation_status,'imputed_hypothesis');
  assert.equal(JSON.stringify(clip),before);
  assert.throws(()=>selectRepairPoints(v,'kalman',400));
});
for(const [name,change] of [
  ['wrong clip hash',({doc})=>doc.viewer_clip_sha256='f'.repeat(64)],
  ['wrong source hash',({doc})=>doc.tracking_sha256='f'.repeat(64)],
  ['wrong time',({doc})=>doc.real_gap_hypotheses.gaps[0].methods.linear.points[0].t_ms=99],
  ['out of bounds',({doc})=>doc.real_gap_hypotheses.gaps[0].methods.linear.points[0].x=100],
  ['wrong status',({doc})=>doc.real_gap_hypotheses.gaps[0].methods.linear.points[0].observation_status='observed'],
  ['existing observation',({doc,clip})=>{clip.frames[1].players.push({player_id:'A01',team_id:'A',x:20,y:20});doc.input_summary.observed_points++;}],
  ['inflated counts',({doc})=>doc.real_gap_hypotheses.accepted_candidate_points_by_horizon[200].linear=10],
  ['partial gap',({doc})=>doc.real_gap_hypotheses.gaps[0].methods.linear.points.pop()],
  ['implausible step',({doc})=>doc.real_gap_hypotheses.gaps[0].methods.linear.points[0].x=93],
  ['wrong team',({doc})=>doc.real_gap_hypotheses.gaps[0].team_id='B'],
])test('repair rejects '+name,()=>{const f=fixture();change(f);assert.throws(()=>validateRepairDocument(f.doc,f.clip,f.sha));});
