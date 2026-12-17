// Experimental overlay only. Never mutate the replay clip or its evidence.
const METHODS = ["linear", "kalman_rts"];
const HORIZONS = [120, 200, 400];
const finite = Number.isFinite;
const fail = () => { throw new Error("補值假設與已載入的原始片段不一致。"); };
const sha = value => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
const pointFor = (frame, id) => frame?.players.find(p => p.player_id === id);
export function validateRepairDocument(doc, clip, viewerSha) {
  const policy=doc?.policy, r=doc?.real_gap_hypotheses, coord=doc?.coordinate_system;
  if (doc?.phase !== "I9B" || doc.classification !== "experimental_imputed_hypotheses_not_observations"
      || clip.provenance?.source_kind !== "video_tracking" || doc.clip_id !== clip.clip_id
      || !sha(viewerSha) || doc.viewer_clip_sha256 !== viewerSha
      || doc.tracking_sha256 !== clip.provenance.source_file_sha256
      || doc.video_sha256 !== clip.provenance.video_sha256
      || doc.tracking_clip_id !== clip.provenance.source_clip_id
      || doc.video_start_ms !== clip.provenance.video_start_ms
      || !sha(doc.quality_sha256) || !sha(doc.raw_analysis_sha256)
      || ["unit","court_length","court_width","origin","x_direction","y_direction"].some(k=>coord?.[k]!==clip.coordinate_system[k])
      || coord?.unit!=="ft" || coord.court_length!==94 || coord.court_width!==50
      || doc.input_summary?.frames!==clip.frames.length
      || doc.input_summary.observed_points!==clip.frames.reduce((n,f)=>n+f.players.length,0)
      || JSON.stringify(doc.methods)!==JSON.stringify(METHODS)
      || JSON.stringify(policy?.endpoint_span_ms)!==JSON.stringify(HORIZONS)
      || policy.max_speed_ft_s!==35 || policy.no_extrapolation!==true || policy.ball_policy!=="unchanged_null"
      || doc.default_preview?.method!=="linear" || doc.default_preview.endpoint_span_ms!==120
      || !Array.isArray(r?.gaps) || r.tested_gaps!==r.gaps.length
      || !Number.isInteger(r.internal_gaps) || r.internal_gaps<r.tested_gaps
      || !Array.isArray(doc.warnings)) fail();
  const seen=new Set();
  const byMethod=new Map(METHODS.map(m=>[m,[]]));
  for (const g of r.gaps) {
    const a=g.left_frame,b=g.right_frame;
    if (!Number.isInteger(a)||!Number.isInteger(b)||a<0||b>=clip.frames.length||b-a<2
        || g.missing_frames!==b-a-1 || !g.player_id || !g.team_id
        || g.endpoint_span_ms!==clip.frames[b].t_ms-clip.frames[a].t_ms
        || g.endpoint_span_ms>400 || g.endpoint_span_ms<=0
        || !g.methods || Object.keys(g.methods).sort().join(",")!==METHODS.slice().sort().join(",")) fail();
    const left=pointFor(clip.frames[a],g.player_id),right=pointFor(clip.frames[b],g.player_id);
    if (!left || !right || left.team_id!==g.team_id || right.team_id!==g.team_id) fail();
    for(let i=a+1;i<b;i++){
      const key=JSON.stringify([g.player_id,i]);
      if(seen.has(key)||pointFor(clip.frames[i],g.player_id))fail();
      seen.add(key);
    }
    for (const m of METHODS) {
      const choice=g.methods[m];
      if(!choice || !Array.isArray(choice.points)
          || !["candidate","rejected_plausibility"].includes(choice.status)
          || choice.points.length!==(choice.status==="candidate"?g.missing_frames:0))fail();
      let prev=left,prevTime=clip.frames[a].t_ms;
      for(const [offset,p] of choice.points.entries()){
        const i=a+1+offset;
        if(p.frame_index!==i || p.t_ms!==clip.frames[i].t_ms || p.observation_status!=="imputed_hypothesis"
            || !finite(p.x)||!finite(p.y)||p.x<0||p.x>94||p.y<0||p.y>50
            || Math.hypot(p.x-prev.x,p.y-prev.y)*1000/(p.t_ms-prevTime)>35+1e-7)fail();
        prev=p;prevTime=p.t_ms;
        byMethod.get(m).push({...p,player_id:g.player_id,team_id:g.team_id,endpoint_span_ms:g.endpoint_span_ms});
      }
      if(choice.status==="candidate" && Math.hypot(right.x-prev.x,right.y-prev.y)*1000/(clip.frames[b].t_ms-prevTime)>35+1e-7)fail();
    }
  }
  for(const h of HORIZONS) {
    if(r.candidate_gap_count_by_horizon?.[h]!==r.gaps.filter(g=>g.endpoint_span_ms<=h).length) fail();
    for(const m of METHODS) if(r.accepted_candidate_points_by_horizon?.[h]?.[m]!==byMethod.get(m).filter(p=>p.endpoint_span_ms<=h).length)fail();
  }
  return {document:doc,byMethod};
}

export function selectRepairPoints(validated,method,horizon) {
  if(!METHODS.includes(method)||!HORIZONS.includes(horizon))fail();
  const map=new Map();
  for(const p of validated.byMethod.get(method)){
    if(p.endpoint_span_ms>horizon)continue;
    if(!map.has(p.frame_index))map.set(p.frame_index,[]);
    map.get(p.frame_index).push(p);
  }
  return map;
}

export function createVideoRepair({redraw,seek}) {
  const $=id=>document.getElementById(id);
  const panel=$("video-repair-panel"),compute=$("repair-compute"),status=$("repair-status"),controls=$("repair-controls");
  const method=$("repair-method"),horizon=$("repair-horizon"),show=$("repair-show"),jump=$("repair-jump");
  const download=$("repair-download"),indicator=$("repair-overlay-indicator");
  let current=null,validated=null,selected=new Map(),token=0,controller=null,blob=null;
  function revoke(){if(blob){URL.revokeObjectURL(blob);blob=null;}download.removeAttribute("href");}
  function clear(){
    token++;controller?.abort();controller=null;current=null;validated=null;selected=new Map();revoke();
    panel.hidden=true;controls.hidden=true;indicator.hidden=true;show.checked=false;compute.disabled=false;
    status.textContent="";method.value="linear";horizon.value="120";
  }
  function bind(clip,digest){
    clear();
    if(clip.provenance?.source_kind!=="video_tracking")return;
    current={clip,digest};panel.hidden=false;status.textContent="尚未計算。原始觀測資料不變。";
  }
  function updateSelection(){
    if(!validated)return;
    selected=selectRepairPoints(validated,method.value,Number(horizon.value));
    const count=[...selected.values()].reduce((n,a)=>n+a.length,0);
    status.textContent=`此設定有 ${count} 筆補值候選，分布於 ${selected.size} 幀；非新增觀測。`;
    jump.disabled=!count;
    redraw();
  }
  async function generate(){
    if(!current||compute.disabled)return;
    const t=token,loaded=current;compute.disabled=true;status.textContent="正在驗證既有原始追蹤資料並計算補值…";
    controller=new AbortController();
    try{
      const res=await fetch("/api/video-repair/"+encodeURIComponent(loaded.clip.clip_id),{
        headers:{"X-Requested-With":"basketball-tactics"},signal:controller.signal,cache:"no-store"});
      const doc=await res.json();
      if(t!==token)return;
      if(!res.ok)throw new Error(doc.error?.message??`HTTP ${res.status}`);
      validated=validateRepairDocument(doc,loaded.clip,loaded.digest);
      revoke();blob=URL.createObjectURL(new Blob([JSON.stringify(doc,null,2)],{type:"application/json"}));
      download.href=blob;download.download=doc.clip_id+"-imputed-hypotheses.json";
      controls.hidden=false;show.checked=true;updateSelection();
    }catch(e){
      if(t===token&&e.name!=="AbortError"){
        validated=null;selected=new Map();revoke();controls.hidden=true;show.checked=false;
        status.textContent=e.message;redraw();
      }
    }finally{if(t===token){controller=null;compute.disabled=false;}}
  }
  compute.addEventListener("click",generate);
  method.addEventListener("change",updateSelection);horizon.addEventListener("change",updateSelection);
  show.addEventListener("change",redraw);
  jump.addEventListener("click",()=>{
    if(!selected.size||!current)return;
    show.checked=true;seek(current.clip.frames[Math.min(...selected.keys())].t_ms);
  });
  function points(index){return show.checked&&validated?(selected.get(index)??[]):[];}
  function frame(index){
    indicator.hidden=!show.checked||!validated;
    if(!indicator.hidden)indicator.textContent=`補值預覽 · 此幀 ${points(index).length} 筆推估（虛線圈）`;
  }
  return {clear,bind,points,frame};
}
