import test from 'node:test';
import assert from 'node:assert/strict';
import {validateFullRoster,isFullVideoSegment} from '../frontend/video-full-roster.mjs';
const SLOTS=["A","B"].flatMap(t=>[1,2,3,4,5].map(n=>t+"0"+n));
function fixture(){
  const hash=c=>c.repeat(64), digest=hash("a");
  const coord={unit:"ft",court_length:94,court_width:50,origin:"top_left",x_direction:"right",y_direction:"down"};
  const pp=(x)=>({player_id:"A11",team_id:"A",x,y:20,break_before:true});
  const clip={clip_id:"video-segment-y-E_xample123-0-200",coordinate_system:coord,
    provenance:{source_kind:"video_tracking",video_source:{kind:"youtube_video_segment"},
      video_sha256:hash("b"),source_file_sha256:hash("c"),video_start_ms:0},
    frames:[0,100,200].map((t_ms,i)=>({frame_index:i,t_ms,players:i===0?[pp(20)]:i===2?[pp(24)]:[],ball:null}))};
  const ref=i=>({frame_index:i,raw_player_id:"A11",tracklet_id:"S001-T00001"});
  const static_placeholder_slots=Object.fromEntries(SLOTS.slice(1).map((sid,j)=>[sid,{x:8+j*8,y:8}]));
  const doc={kind:"video-full-roster-display-1.0.0",scope:"display_only_not_tactical_evidence",
     clip_id:clip.clip_id,coordinate_system:{...coord},video_start_ms:0,base_reconstruction_sha256:hash("e"),
     source_hashes:{viewer_clip_sha256:digest,video_sha256:hash("b"),tracking_sha256:hash("c"),
       quality_report_sha256:hash("d"),original_video_sha256:hash("f")},
     policy:{accuracy_validated:false,use_for_tactical_evidence:false,unanchored_policy:"static_neutral_maximin_grid_per_shot",
       ball_policy:"static_center_icon_no_ball_observation"},
     roster:SLOTS.map(id=>({player_id:id,team_id:id[0]})),
     shots:[{shot_id:1,start_frame_index:0,end_frame_index:2,unanchored_slots:SLOTS.slice(1),static_placeholder_slots}],
     summary:{frame_count:3,accuracy_validated:false,raw_player_observations:2,assigned_observations:2,
       unassigned_observations:0,total_player_slots:30,numeric_player_slots:30,numeric_player_slot_fraction:1,
       fully_positioned_player_frames:3,numeric_ball_frames:3,placeholder_ball_frames:3,ball_observed_frames:0,
       fully_positioned_10plus1_frames:3,observed_player_slot_fraction:2/30,
       position_source_counts:{observed:2,linear_interpolation:1,backward_fill:0,forward_fill:0,blocked_gap_hold:0,hypothetical_unanchored:27}},
     frames:clip.frames.map((f,i)=>({frame_index:i,t_ms:f.t_ms,shot_id:1,
       ball:{x:47,y:25,z:null,break_before:true,position_source:"hypothetical_ball",anchor_refs:[]},
       ball_status:"unobserved_display_placeholder",
       players:SLOTS.map((sid,j)=>j===0?{player_id:sid,team_id:"A",x:20+2*i,y:20,
         position_source:i===1?"linear_interpolation":"observed",anchor_refs:i===1?[ref(0),ref(2)]:[ref(i)],
         break_before:i!==1,source_break_before:i===1?null:true,long_gap_hypothesis:false}:
        {player_id:sid,team_id:sid[0],...static_placeholder_slots[sid],position_source:"hypothetical_unanchored",
         anchor_refs:[],break_before:true,long_gap_hypothesis:false})}))};
  return {doc,clip,digest};
}
test('verified display-only 10+1, no source mutation',()=>{
  const {doc,clip,digest}=fixture(),before=JSON.stringify(clip);
  assert.equal(validateFullRoster(doc,clip,digest),doc);
  assert.equal(JSON.stringify(clip),before);
  assert.ok(isFullVideoSegment(clip));
});
for(const [name,change] of [
  ['source digest', f=>f.doc.source_hashes.viewer_clip_sha256='c'.repeat(64)],
  ['evidence policy', f=>f.doc.policy.use_for_tactical_evidence=true],
  ['wrong time', f=>f.doc.frames[1].t_ms=101],
  ['missing slot', f=>f.doc.frames[1].players.pop()],
  ['duplicate slot', f=>f.doc.frames[1].players[1].player_id="A01"],
  ['unmarked hypothetical ball', f=>f.doc.frames[1].ball.position_source="observed"],
  ['invented observed point',f=>f.doc.frames[0].players[0].x=21],
  ['wrong interpolation',f=>f.doc.frames[1].players[0].x=25],
  ['moving placeholder',f=>f.doc.frames[1].players[1].x=99],
  ['wrong placeholder coordinate',f=>f.doc.frames[1].players[1].x=9],
  ['count mismatch',f=>f.doc.summary.position_source_counts.observed=3],
])test('reject '+name,()=>{const f=fixture();change(f);assert.throws(()=>validateFullRoster(f.doc,f.clip,f.digest));});
