// Display hypotheses are separate from the loaded clip and its evidence.
const SLOTS=["A","B"].flatMap(t=>[1,2,3,4,5].map(n=>t+"0"+n));
const SOURCES=["observed","linear_interpolation","backward_fill","forward_fill","blocked_gap_hold","hypothetical_unanchored"];
const sha=s=>typeof s==="string"&&/^[a-f0-9]{64}$/.test(s);
const within=p=>p&&Number.isFinite(p.x)&&Number.isFinite(p.y)&&p.x>=0&&p.x<=94&&p.y>=0&&p.y<=50;
const same=(a,b)=>Math.abs(a.x-b.x)<1e-7&&Math.abs(a.y-b.y)<1e-7;
const fail=()=>{throw new Error("完整陣容假設與已載入的原始片段不一致。");};
export const isFullVideoSegment=clip=>clip?.provenance?.source_kind==="video_tracking"&&
  ["youtube_video_segment","local_video_segment"].includes(clip.provenance.video_source?.kind);

export function validateFullRoster(doc,clip,digest){
  const h=doc?.source_hashes, s=doc?.summary, c=doc?.coordinate_system;
  if(!isFullVideoSegment(clip)||doc?.kind!=="video-full-roster-display-1.0.0"||
     doc.scope!=="display_only_not_tactical_evidence"||doc.clip_id!==clip.clip_id||
     !sha(digest)||h?.viewer_clip_sha256!==digest||
     h?.tracking_sha256!==clip.provenance.source_file_sha256||h?.video_sha256!==clip.provenance.video_sha256||
     !sha(h.quality_report_sha256)||!sha(h.original_video_sha256)||!sha(doc.base_reconstruction_sha256)||
     doc.video_start_ms!==clip.provenance.video_start_ms||
     doc.policy?.use_for_tactical_evidence!==false||doc.policy?.accuracy_validated!==false||
     doc.policy?.unanchored_policy!=="static_neutral_maximin_grid_per_shot"||
     doc.policy?.ball_policy!=="static_center_icon_no_ball_observation"||
     ["unit","court_length","court_width","origin","x_direction","y_direction"].some(k=>c?.[k]!==clip.coordinate_system[k])||
     c?.unit!=="ft"||c.court_length!==94||c.court_width!==50||
     !Array.isArray(doc.roster)||doc.roster.length!==10||
     doc.roster.some((p,j)=>p.player_id!==SLOTS[j]||p.team_id!==SLOTS[j][0])||
     !Array.isArray(doc.frames)||doc.frames.length!==clip.frames.length||
     !doc.frames.length||s?.frame_count!==clip.frames.length||s.accuracy_validated!==false||
     !Array.isArray(doc.shots)||!doc.shots.length)fail();

  const raw=clip.frames.map(f=>new Map(f.players.map(p=>[p.player_id,p])));
  const counts=Object.fromEntries(SOURCES.map(k=>[k,0]));
  let prev=-1;
  for(const [k,shot] of doc.shots.entries()){
    const a=shot.start_frame_index,b=shot.end_frame_index;
    if(!Number.isInteger(a)||!Number.isInteger(b)||a!==prev+1||b<a||b>=doc.frames.length||shot.shot_id!==k+1||
       !Array.isArray(shot.unanchored_slots)||shot.unanchored_slots.some(id=>!SLOTS.includes(id))||
       new Set(shot.unanchored_slots).size!==shot.unanchored_slots.length||
       !shot.static_placeholder_slots||Object.keys(shot.static_placeholder_slots).sort().join()!==shot.unanchored_slots.slice().sort().join())fail();
    const missing=new Set(shot.unanchored_slots);
    const used=new Set();
    for(let i=a;i<=b;i++){
      const f=doc.frames[i],orig=clip.frames[i];
      if(f.frame_index!==i||f.t_ms!==orig.t_ms||f.shot_id!==shot.shot_id||
         !Array.isArray(f.players)||f.players.length!==10||orig.ball!==null||
         f.ball_status!=="unobserved_display_placeholder"||!within(f.ball)||f.ball.x!==47||f.ball.y!==25||
         f.ball.z!==null||f.ball.break_before!==true||f.ball.position_source!=="hypothetical_ball"||
         !Array.isArray(f.ball.anchor_refs)||f.ball.anchor_refs.length)fail();
      used.clear();
      for(const [j,p] of f.players.entries()){
        if(p.player_id!==SLOTS[j]||p.team_id!==SLOTS[j][0]||!within(p)||
           !SOURCES.includes(p.position_source)||typeof p.break_before!=="boolean"||
           typeof p.long_gap_hypothesis!=="boolean"||!Array.isArray(p.anchor_refs))fail();
        const src=p.position_source;counts[src]++;
        if(src==="hypothetical_unanchored"){
          if(!missing.has(p.player_id)||p.anchor_refs.length||!within(shot.static_placeholder_slots[p.player_id])||
             !same(p,shot.static_placeholder_slots[p.player_id])||p.break_before!==true)fail();
          continue;
        }
        if(missing.has(p.player_id)||p.anchor_refs.length!==(src==="linear_interpolation"?2:1))fail();
        const refs=p.anchor_refs.map(r=>{
          const n=r.frame_index;
          if(!Number.isInteger(n)||n<a||n>b||typeof r.raw_player_id!=="string"||typeof r.tracklet_id!=="string")fail();
          const q=raw[n].get(r.raw_player_id), anchor=doc.frames[n]?.players?.[j];
          if(!q||q.team_id!==p.team_id||anchor?.position_source!=="observed"||
             anchor.anchor_refs?.length!==1||anchor.anchor_refs[0].raw_player_id!==r.raw_player_id||
             anchor.anchor_refs[0].tracklet_id!==r.tracklet_id||!same(anchor,q))fail();
          return {n,q};
        });
        if(src==="observed"){
          if(refs[0].n!==i||!same(p,refs[0].q)||used.has(p.anchor_refs[0].raw_player_id)||
             p.source_break_before!==refs[0].q.break_before)fail();
          used.add(p.anchor_refs[0].raw_player_id);
        }else if(src==="linear_interpolation"){
          const [l,r]=refs;
          if(!(l.n<i&&i<r.n))fail();
          const t=(f.t_ms-clip.frames[l.n].t_ms)/(clip.frames[r.n].t_ms-clip.frames[l.n].t_ms);
          if(!same(p,{x:l.q.x+(r.q.x-l.q.x)*t,y:l.q.y+(r.q.y-l.q.y)*t}))fail();
        }else{
          if(!same(p,refs[0].q)||refs[0].n===i||
             (src==="backward_fill"&&refs[0].n<=i)||(src==="forward_fill"&&refs[0].n>=i))fail();
        }
      }
    }
    prev=b;
  }
  const n=doc.frames.length,rawCount=clip.frames.reduce((sum,f)=>sum+f.players.length,0);
  if(prev!==n-1||s.raw_player_observations!==rawCount||s.assigned_observations!==counts.observed||
     s.unassigned_observations!==rawCount-counts.observed||s.total_player_slots!==n*10||
     s.numeric_player_slots!==n*10||s.numeric_player_slot_fraction!==1||s.fully_positioned_player_frames!==n||
     s.numeric_ball_frames!==n||s.placeholder_ball_frames!==n||s.ball_observed_frames!==0||
     s.fully_positioned_10plus1_frames!==n||SOURCES.some(k=>s.position_source_counts?.[k]!==counts[k])||
     !Number.isFinite(s.observed_player_slot_fraction)||Math.abs(s.observed_player_slot_fraction-counts.observed/(n*10))>1e-9)fail();
  return doc;
}

const BALL_SOURCES=["ball_plane_projection","ball_linear_interpolation","ball_backward_hold",
  "ball_forward_hold","ball_blocked_gap_hold","hypothetical_ball"];
const ballFail=()=>{throw new Error("籃球投影與來源或時間軸不一致。");};
const supportedBall=p=>BALL_SOURCES.slice(0,2).includes(p?.position_source);
export const ballSourceLabel=p=>({
  smoothed_holder_ground_proxy:"持球軌跡",smoothed_unresolved_proxy:"球位推演",synthetic_shot_flight:"出手",post_shot_target_marker:"球位未定",
  ball_plane_projection:"球平面投影",ball_linear_interpolation:"球插值",
  ball_backward_hold:"球前段補全",ball_forward_hold:"球後段補全",
  ball_blocked_gap_hold:"球缺口保留",hypothetical_ball:"球未觀測"
})[p?.position_source]??"球未觀測";

// Validate the unchanged player layer using the existing R4 checks, then
// independently reconstruct the expected ball interpolation/hold semantics.
export function validateBallProxy(doc,clip,digest){
  const p=doc?.policy,s=doc?.summary,h=doc?.source_hashes;
  if(doc?.kind!=="video-ball-plane-proxy-1.0.0"||
     !sha(doc.base_full_roster_sha256)||!sha(h?.ball_image_sha256)||
     !sha(h?.raw_calibration_sha256)||!sha(h?.raw_ball_sha256)||
     p?.ball_policy!=="screened_image_center_to_court_plane_proxy"||
     p.min_detector_confidence!==.30||p.max_anchor_span_ms!==450||
     p.max_proxy_speed_ft_s!==120||p.min_chain_anchors!==2||
     p.height_assumption!=="z_unknown_not_ground_truth"||
     !Array.isArray(doc.frames)||!doc.base_display_summary||!Array.isArray(doc.ball_image_audit))ballFail();
  const base={...doc,kind:"video-full-roster-display-1.0.0",
    policy:{...p,ball_policy:"static_center_icon_no_ball_observation"},
    summary:doc.base_display_summary,
    frames:doc.frames.map(f=>({...f,ball_status:"unobserved_display_placeholder",
      ball:{x:47,y:25,z:null,break_before:true,position_source:"hypothetical_ball",anchor_refs:[]}}))};
  validateFullRoster(base,clip,digest);
  const n=doc.frames.length, audit=new Map(), rejected=new Map(), chains=new Map();
  let last=-1, inBounds=0;
  for(const a of doc.ball_image_audit){
    const i=a.frame_index;
    if(!Number.isInteger(i)||i<=last||!doc.frames[i]||a.t_ms!==doc.frames[i].t_ms||
       !Array.isArray(a.image_xy_px)||a.image_xy_px.length!==2||
       a.image_xy_px.some(v=>!Number.isFinite(v)||v<0))ballFail();
    last=i;
    if(a.projected_xy_ft!==null){
      if(!Array.isArray(a.projected_xy_ft)||a.projected_xy_ft.length!==2||
        !within({x:a.projected_xy_ft[0],y:a.projected_xy_ft[1]}))ballFail();
      inBounds++;
    }
    if(a.status==="rejected"){
      if(typeof a.rejection_reason!=="string"||a.chain_id!==null)ballFail();
      rejected.set(a.rejection_reason,(rejected.get(a.rejection_reason)??0)+1);continue;
    }
    if(a.status!=="selected_proxy_anchor"||a.rejection_reason!==null||
       !Array.isArray(a.projected_xy_ft)||!Number.isFinite(a.detector_confidence)||
       a.detector_confidence<.3||a.detector_confidence>1||
       !Number.isInteger(a.chain_id)||a.chain_id<1)ballFail();
    audit.set(i,a);
    const members=chains.get(a.chain_id)??[];
    if(members.length){
      const prev=members.at(-1),dt=a.t_ms-prev.t_ms;
      if(doc.frames[prev.frame_index].shot_id!==doc.frames[i].shot_id||
         dt<=0||dt>450||Math.hypot(a.projected_xy_ft[0]-prev.projected_xy_ft[0],
              a.projected_xy_ft[1]-prev.projected_xy_ft[1])*1000/dt>120+1e-7)ballFail();
    }
    members.push(a);chains.set(a.chain_id,members);
  }
  if([...chains.values()].some(a=>a.length<2))ballFail();
  const counts=Object.fromEntries(BALL_SOURCES.map(k=>[k,0]));
  const matches=(v,a)=>same(v,{x:a.projected_xy_ft[0],y:a.projected_xy_ft[1]});
  const shotStats=[];
  for(const shot of doc.shots){
    const first=shot.start_frame_index,last=shot.end_frame_index;
    const anchors=[];
    for(let i=first;i<=last;i++)if(audit.has(i))anchors.push(audit.get(i));
    let j=0,lastChain=null;
    const sc=Object.fromEntries(BALL_SOURCES.map(k=>[k,0]));
    for(let i=first;i<=last;i++){
      const f=doc.frames[i],b=f.ball;
      if(!within(b)||b.z!==null||b.accuracy_validated!==false||
         typeof b.break_before!=="boolean"||!Array.isArray(b.anchor_refs))ballFail();
      while(j<anchors.length&&anchors[j].frame_index<i)j++;
      const l=anchors[j-1],r=anchors[j];let expected,refs=[],chain=null;
      if(!anchors.length){
        expected="hypothetical_ball";if(b.x!==47||b.y!==25)ballFail();
      }else if(r?.frame_index===i){
        expected="ball_plane_projection";refs=[r];chain=r.chain_id;
        if(!matches(b,r))ballFail();
      }else if(!l||!r){
        expected=l?"ball_forward_hold":"ball_backward_hold";refs=[l??r];
        if(!matches(b,refs[0]))ballFail();
      }else if(l.chain_id===r.chain_id){
        expected="ball_linear_interpolation";refs=[l,r];chain=l.chain_id;
        const t=(f.t_ms-l.t_ms)/(r.t_ms-l.t_ms);
        if(!same(b,{x:l.projected_xy_ft[0]+(r.projected_xy_ft[0]-l.projected_xy_ft[0])*t,
          y:l.projected_xy_ft[1]+(r.projected_xy_ft[1]-l.projected_xy_ft[1])*t}))ballFail();
      }else{
        expected="ball_blocked_gap_hold";refs=[f.t_ms-l.t_ms<=r.t_ms-f.t_ms?l:r];
        if(!matches(b,refs[0]))ballFail();
      }
      if(b.position_source!==expected||b.chain_id!==chain||
         b.break_before!==(chain===null||chain!==lastChain||i===first)||
         b.anchor_refs.length!==refs.length||refs.some((a,k)=>b.anchor_refs[k]?.frame_index!==a.frame_index||
            b.anchor_refs[k]?.chain_id!==a.chain_id)||
         f.ball_status!==(expected==="hypothetical_ball"?"unobserved_display_placeholder":"estimated_plane_proxy_not_ball_truth"))ballFail();
      sc[expected]++;counts[expected]++;lastChain=chain;
    }
    shotStats.push({shot_id:shot.shot_id,start_frame_index:first,end_frame_index:last,
      selected_proxy_anchors:anchors.length,ball_position_sources:sc});
  }
  const d=doc.ball_diagnostics;
  const checkCounts=o=>BALL_SOURCES.every(k=>o?.[k]===counts[k]);
  const baseKeys=["frame_count","shot_count","raw_player_observations","assigned_observations",
    "unassigned_observations","observation_retention_fraction","total_player_slots",
    "observed_player_slot_fraction","numeric_player_slots","numeric_player_slot_fraction",
    "fully_positioned_player_frames","fully_positioned_10plus1_frames"];
  if(baseKeys.some(k=>s?.[k]!==base.summary[k])||
     SOURCES.some(k=>s?.position_source_counts?.[k]!==base.summary.position_source_counts[k])||
     s?.accuracy_validated!==false||s.ball_observed_frames!==0||s.numeric_ball_frames!==n||
     s.placeholder_ball_frames!==counts.hypothetical_ball||
     s.ball_plane_proxy_anchor_frames!==audit.size||
     s.ball_proxy_or_interpolated_frames!==counts.ball_plane_projection+counts.ball_linear_interpolation||
     s.ball_held_frames!==BALL_SOURCES.slice(2,5).reduce((v,k)=>v+counts[k],0)||
     !checkCounts(s.ball_position_source_counts)||!checkCounts(d?.ball_position_sources)||
     d.pixel_observations!==doc.ball_image_audit.length||d.selected_proxy_anchors!==audit.size||
     d.rejected_pixel_observations!==doc.ball_image_audit.length-audit.size||
     d.projection_candidates_in_bounds!==inBounds||d.coherent_chains!==chains.size||
     Object.keys(d.rejection_reasons??{}).length!==rejected.size||
     [...rejected].some(([k,v])=>d.rejection_reasons[k]!==v)||
     !Array.isArray(d.by_shot)||d.by_shot.length!==shotStats.length||
     shotStats.some((a,i)=>{const b=d.by_shot[i];return !b||
        ["shot_id","start_frame_index","end_frame_index","selected_proxy_anchors"].some(k=>a[k]!==b[k])||
        BALL_SOURCES.some(k=>a.ball_position_sources[k]!==b.ball_position_sources?.[k]);}))ballFail();
  return doc;
}


export function validateE6(doc,clip,digest){
  const h=doc?.source_hashes, frames=doc?.frames;
  if(!isFullVideoSegment(clip)||doc?.kind!=="video-ball-shot-stabilized-e6-1.0"||
     doc.scope!=="experimental_smoothed_and_synthetic_hypotheses_not_validated"||doc.variant!=="display"||
     doc.clip_id!==clip.clip_id||h?.viewer_clip_sha256!==digest||
     h?.tracking_sha256!==clip.provenance.source_file_sha256||h?.video_sha256!==clip.provenance.video_sha256||
     !sha(h?.ball_image_sha256)||!sha(h?.original_video_sha256)||!sha(h?.quality_report_sha256)||
     doc.policy?.accuracy_validated!==false||doc.policy?.use_for_tactical_evidence!==false||
     doc.video_start_ms!==clip.provenance.video_start_ms||
     ["unit","court_length","court_width","origin","x_direction","y_direction"].some(k=>doc.coordinate_system?.[k]!==clip.coordinate_system[k])||
     !Array.isArray(frames)||frames.length!==clip.frames.length||!frames.length)ballFail();
  const sources=[...SOURCES,"carrier_person_detection","carrier_backward_fill","carrier_forward_fill","carrier_linear_interpolation"];
  const bs=["smoothed_holder_ground_proxy","smoothed_unresolved_proxy","synthetic_shot_flight","post_shot_target_marker"];
  for(const [i,f] of frames.entries()){
    if(f.frame_index!==i||f.t_ms!==clip.frames[i].t_ms||!Number.isInteger(f.shot_id)||
       !Array.isArray(f.players)||f.players.length!==10||
       f.players.some((p,j)=>p.player_id!==SLOTS[j]||p.team_id!==SLOTS[j][0]||!within(p)||!sources.includes(p.position_source)||typeof p.break_before!=="boolean")||
       !within(f.ball)||f.ball.z!==null||!bs.includes(f.ball.position_source)||typeof f.ball.break_before!=="boolean")ballFail();
    if(f.ball.position_source==="smoothed_holder_ground_proxy"){
      const p=f.players.find(p=>p.player_id===f.ball.holder_slot_hypothesis);
      if(!p||!same(p,f.ball))ballFail();
    }
  }
  return doc;
}

// Only supported pairs within the same chain and shot are drawable;
// no fabricated pass between held/placeholder positions or camera cuts.
export function ballTrailEdges(doc,frameIndex,windowMs){
  const f=doc.frames[frameIndex],edges=[];
  if(doc.kind==="video-ball-3d-replay-1.0.0"){
    for(let k=frameIndex;k>0;k--){const a=doc.frames[k-1],b=doc.frames[k];if(f.t_ms-a.t_ms>windowMs||a.shot_id!==f.shot_id||b.shot_id!==f.shot_id)break;if(b.ball.break_before)continue;edges.push({a:a.ball,b:b.ball,interpolated:a.ball.low_confidence||b.ball.low_confidence});}return edges.reverse();
  }
  for(let k=frameIndex;k>0;k--){
    const a=doc.frames[k-1],b=doc.frames[k],x=a.ball,y=b.ball;
    if(f.t_ms-a.t_ms>windowMs||a.shot_id!==f.shot_id||b.shot_id!==f.shot_id)break;
    if(doc.kind==="video-ball-shot-stabilized-e6-1.0"){
      if(y.break_before||x.position_source!==y.position_source||!["synthetic_shot_flight","smoothed_holder_ground_proxy"].includes(y.position_source)||
         x.holder_slot_hypothesis!==y.holder_slot_hypothesis)continue;
    }else if(!supportedBall(x)||!supportedBall(y)||y.break_before||x.chain_id!==y.chain_id||x.chain_id===null)continue;
    edges.push({a:x,b:y,interpolated:x.position_source!=="ball_plane_projection"||y.position_source!=="ball_plane_projection"});
  }
  return edges.reverse();
}

export function validate3D(doc,base){
  if(doc?.kind!=="video-ball-3d-replay-1.0.0"||doc.replay_3d?.available!==true||doc.replay_3d.accuracy_validated!==false||doc.scope!==base.scope||doc.clip_id!==base.clip_id||JSON.stringify(doc.source_hashes)!==JSON.stringify(base.source_hashes)||doc.frames?.length!==base.frames.length)ballFail();
  doc.frames.forEach((f,i)=>{const a=base.frames[i],b=f.ball;
    if(f.t_ms!==a.t_ms||f.frame_index!==a.frame_index||f.shot_id!==a.shot_id||JSON.stringify(f.players)!==JSON.stringify(a.players)||!within(b)||!Number.isFinite(b.z)||b.z<0||b.z>20||typeof b.low_confidence!=="boolean"||typeof b.break_before!=="boolean"||b.accuracy_validated!==false||b.tactical_event_confirmed!==false||!(b.risk_score===null||Number.isFinite(b.risk_score)))ballFail();
  });return doc;
}
export function createFullRoster({redraw}){
  const $=id=>document.getElementById(id),controls=$("full-roster-controls"),toggle=$("full-roster-toggle"),status=$("full-roster-status"),download=$("full-roster-download"),legend=$("full-roster-legend");
  let docs={},mode="original",token=0,controller=null,url=null,current=null;
  function revoke(){if(url)URL.revokeObjectURL(url);url=null;download.hidden=true;download.removeAttribute("href");}
  function select(m){mode=docs[m]?m:"original";toggle.value=mode;revoke();legend.hidden=mode==="original";const d=docs[mode];if(d){url=URL.createObjectURL(new Blob([JSON.stringify(d)],{type:"application/json"}));download.href=url;download.download=d.clip_id+"-"+mode+".json";download.hidden=false;}status.textContent=mode==="original"?"原始觀測":mode==="e6"?"E6 戰術回放":mode==="three"?"三維估計回放（未驗證真值）":"平面重建回放";redraw();}
  function clear(){token++;controller?.abort();controller=null;docs={};current=null;mode="original";revoke();controls.hidden=true;legend.hidden=true;toggle.value="original";}
  async function bind(clip,digest){clear();if(!isFullVideoSegment(clip))return;current=clip;controls.hidden=false;const t=token,c=new AbortController();controller=c;toggle.disabled=true;status.textContent="正在載入重建球路…";
    const load=async route=>{const r=await fetch(route+encodeURIComponent(clip.clip_id),{headers:{"X-Requested-With":"basketball-tactics"},signal:c.signal,cache:"no-store"});if(!r.ok)throw Error("HTTP "+r.status);return r.json();};
    try{try{docs.e6=validateE6(await load("/api/video-e6/"),clip,digest);}catch(e){if(t!==token)return;}if(t!==token)return;if(docs.e6)select("e6");let base;try{base=validateBallProxy(await load("/api/video-ball-proxy/"),clip,digest);}catch(e){if(t!==token)return;base=validateFullRoster(await load("/api/video-full-roster/"),clip,digest);}if(t!==token)return;docs.two=base;
      if(base.kind==="video-ball-plane-proxy-1.0.0")try{const d=await load("/api/video-ball-3d/");if(t!==token)return;docs.three=validate3D(d,base);}catch(e){if(t!==token)return;}
      if(t===token)select(docs.e6?"e6":"two");
    }catch(e){if(t===token&&!docs.e6)status.textContent="重建不可用；保留原始回放。";}finally{if(t===token){toggle.disabled=false;toggle.querySelector('[value="e6"]').disabled=!docs.e6;toggle.querySelector('[value="two"]').disabled=!docs.two;toggle.querySelector('[value="three"]').disabled=!docs.three;}}
  }
  toggle.addEventListener("change",()=>select(toggle.value));
  function frame(i){const b=docs[mode]?.frames[i]?.ball;if(b)status.textContent=mode==="three"?`10+1｜估計球高 ${b.z.toFixed(1)} ft｜${b.low_confidence?"較高風險":"較低風險"}`:"10+1｜"+ballSourceLabel(b);}
  return {clear,bind,frame,active:()=>!!docs[mode],document:()=>docs[mode]??null};
}
