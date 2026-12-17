import {localTacticalReview,publicTacticalReview,publicReplayTacticalReview,publicCloudReview} from "./video-tactical-local.mjs";
import {validateReviewContents} from "./model.mjs";

// Video-only observations and opt-in LLM evidence review. Existing S2/S3 routes remain separate.
export function validateVideoEvidence(body,cid,clipSha,clip=null){
  const p=body?.packet;
  if(p?.kind!=='video-observation-evidence-1.0.0'||p.clip_id!==cid||p.source?.viewer_clip_sha256!==clipSha
      ||!['blocked','hypothesis_only'].includes(p.tactical_gate?.status)||!Array.isArray(p.actions)||!p.actions.length
      ||!/^[a-f0-9]{64}$/.test(body.input_evidence_sha256??''))throw new Error('影片分析證據與回放片段不一致。');
  const ids=new Set(p.actions.map(a=>a.evidence_id));
  if(ids.size!==p.actions.length||p.actions.some(a=>typeof a.evidence_id!=='string'||!a.evidence_id||!a.range||!Number.isFinite(a.range.start_t_ms)||!a.metrics))
    throw new Error('影片證據格式不一致。');
  if(clip){
    const frames=clip.frames,c=p.actions.filter(a=>a.kind==='coverage');
    if(!Array.isArray(frames)||clip.clip_id!==cid||c.length!==1||
        c[0].metrics.frame_count!==frames.length||c[0].metrics.frames_with_players!==frames.filter(f=>f.players.length>0).length||
        c[0].metrics.player_observations!==frames.reduce((n,f)=>n+f.players.length,0)||
        c[0].metrics.court_ball_observed_frames!==frames.filter(f=>f.ball!==null).length||
        p.actions.some(a=>{
          const r=a.range;
          return !Number.isInteger(r.start_frame_index)||!Number.isInteger(r.end_frame_index)||
            r.start_frame_index>r.end_frame_index||!frames[r.start_frame_index]||!frames[r.end_frame_index]||
            r.start_t_ms!==frames[r.start_frame_index].t_ms||r.end_t_ms!==frames[r.end_frame_index].t_ms;
        }))throw new Error('證據觀測數或時間範圍與已載入回放不一致。');
  }
  if(p.tactical_gate.status==='hypothesis_only'){
    if(p.scope!=='screened_video_observations_and_reconstructed_hypotheses'||
      p.tactical_gate.confirmed_tactic_identification!==false||
      !/^[a-f0-9]{64}$/.test(p.source?.reconstruction_sha256??''))throw new Error('重建假設來源無效。');
    const cover=p.actions.filter(a=>a.kind==='reconstruction_coverage');
    const windows=p.actions.filter(a=>a.kind==='reconstructed_window');
    const c=cover[0]?.metrics;
    const points=windows.flatMap(a=>a.metrics?.samples??[]);
    const slots=['A','B'].flatMap(t=>[1,2,3,4,5].map(i=>t+'0'+i));
    const within=v=>v&&Number.isFinite(v.x)&&Number.isFinite(v.y)&&v.x>=0&&v.x<=94&&v.y>=0&&v.y<=50;
    const ps=['observed','linear_interpolation','backward_fill','forward_fill','blocked_gap_hold','hypothetical_unanchored','carrier_person_detection','carrier_backward_fill','carrier_forward_fill','carrier_linear_interpolation'];
    const bs=['ball_plane_projection','ball_linear_interpolation','ball_backward_hold','ball_forward_hold','ball_blocked_gap_hold','hypothetical_ball','e5_carrier_proxy','e5_unresolved_proxy','smoothed_holder_ground_proxy','smoothed_unresolved_proxy','synthetic_shot_flight','post_shot_target_marker'];
    if(cover.length!==1||cover[0].evidence_id!=='H-COVERAGE'||!c||c.accuracy_validated!==false||
        !Number.isInteger(c.frame_count)||c.frame_count<=0||c.numeric_player_slots!==10*c.frame_count||
        c.ball_observed_frames!==0||!Number.isFinite(c.observed_player_fraction)||c.observed_player_fraction<0||c.observed_player_fraction>1||
        !c.player_source_counts||!c.ball_source_counts||!points.length||points.length>18||
        windows.some(a=>!a.evidence_id.startsWith('H-')||a.metrics.hypothesis_only!==true||
          !Array.isArray(a.metrics.samples)||!a.metrics.samples.length||a.metrics.samples.length>3||
          a.metrics.samples.some(f=>f.shot_id!==a.metrics.samples[0].shot_id||
            f.frame_index<a.range.start_frame_index||f.frame_index>a.range.end_frame_index))||
        points.some((f,i)=>!Number.isInteger(f.frame_index)||f.frame_index<0||f.frame_index>=c.frame_count||
         (i>0&&f.frame_index<=points[i-1].frame_index)||!Number.isInteger(f.shot_id)||
         !Number.isFinite(f.t_ms)||(clip&&f.t_ms!==clip.frames[f.frame_index]?.t_ms)||
         !Array.isArray(f.players)||f.players.length!==10||
         f.players.some((v,j)=>!within(v)||v.slot_id!==slots[j]||v.team_id!==slots[j][0]||
            !ps.includes(v.source)||typeof v.continuous_from_previous_sample!=='boolean')||
         !within(f.ball)||f.ball.z!==null||!bs.includes(f.ball.source)))
      throw new Error('10+1 假設取樣與時間軸不一致。');
  }else if(p.actions.some(a=>a.evidence_id.startsWith('H-'))){
    throw new Error('未標記的重建假設。');
  }
  return p;
}
const displayNum=v=>v===null?'—':typeof v==='number'?String(Math.round(v*1000)/1000):String(v);
export function evidenceLine(a){
  const m=a.metrics;
  switch(a.kind){
    case 'coverage':return `可觀測影格 ${m.frames_with_players}/${m.frame_count}；最多 ${m.max_players_observed} 人；完整 5+5 影格 ${m.frames_with_exactly_five_per_group}；球場籃球 ${m.court_ball_observed_frames} 幀`;
    case 'quality':return `觀測保留 ${(m.retained_observation_fraction*100).toFixed(1)}%；拒絕 ${m.screen_rejected_frames} 幀；疑似切鏡 ${m.unverified_cut_candidates_count} 處`;
    case 'team_observations':return `${m.frames_with_any_observation} 幀觀測到該組；至少兩個位置 ${m.frames_with_two_or_more_observations} 幀；條件式平均 x/y 範圍 ${displayNum(m.mean_observed_x_span_ft)} / ${displayNum(m.mean_observed_y_span_ft)} ft`;
    case 'continuous_segment':return `${m.observations} 連續觀測 · ${(m.duration_ms/1000).toFixed(2)} 秒 · 估測軌跡長 ${displayNum(m.estimated_path_ft)} ft（不是已驗證跑動距離）`;
    case 'reconstruction_coverage':return `完整 10+1 數值覆蓋 ${m.frame_count} 幀；球員觀測槽位 ${(m.observed_player_fraction*100).toFixed(1)}%；其餘為推估。真實球場球位 0 幀。`;
    case 'reconstructed_window':return `${m.samples.length} 個匿名重建站位與球位時間點；各位置有來源標記，不是新增觀測。`;
    case 'high_coverage_window':return `${m.frame_count} 幀；平均觀測 ${displayNum(m.mean_observed_players)} 人、最多 ${m.max_observed_players} 人`;
    default:return '請下載 JSON 查看數值。';
  }
}
// The existing "解讀" tab hosts either the legacy named-play review OR
// the imported-video local evidence review. Keep legacy inner nodes intact.
export function setVideoReviewMode(get, enabled){
  get('video-tactical-panel').hidden=!enabled;
  for(const id of ['named-saved-review','named-question-composer','named-tab-input','named-active-evidence']){
    get(id).hidden=enabled;
  }
}

export function createVideoAnalysis({seek,getTime=()=>0}){
  const $=id=>document.getElementById(id);
  const panel=$('video-analysis-panel'),content=$('video-analysis-content'),message=$('video-analysis-status');
  const picker=$('analysis-kind').closest('.analysis-picker'),empty=$('analysis-empty'),submit=$('video-llm-submit');
  const result=$('video-llm-result'),llmStatus=$('video-llm-status'),consent=$('video-llm-consent');
  let current=null,token=0,controller=null,blobUrl=null,reviewUrl=null,busy=false,localReport=null,latestConfig=null;
  const text=(tag,value,cls)=>{const n=document.createElement(tag);n.textContent=value;if(cls)n.className=cls;return n;};
  const qaPanel=$('video-qa'),qaQuestion=$('video-qa-question'),qaSend=$('video-qa-send'),qaStatus=$('video-qa-status'),qaHistory=$('video-qa-history');
  const qaConsent=$('video-qa-consent');
  const conversations=new Map();let qaBusy=false;
  const qaKey=()=>current?current.packet.clip_id+':'+current.input_evidence_sha256:null;
  function syncQA(){
    if(!qaPanel)return;
    $('video-qa-config').textContent=!current?"請選擇影片，等待 E6 證據載入。":current.llm?.configured?`${current.llm.provider} · ${current.llm.model}`:"請先設定 LLM。";
    qaSend.disabled=!current?.packet?.actions?.some(a=>a.kind==='reconstruction_coverage'&&a.metrics?.source_kind==='video-ball-shot-stabilized-e6-1.0')||!current?.llm?.configured||!qaConsent.checked||busy||qaBusy||!String(qaQuestion.value??"").trim();
    $('video-qa-clear').disabled=qaBusy;
    qaSend.textContent=qaBusy?'回答中…':'送出問題';
  }
  function renderQA(){
    if(!qaHistory)return;
    qaHistory.replaceChildren();
    for(const turn of conversations.get(qaKey())??[]){
      const card=text('article','','video-analysis-card');
      card.append(text('strong','你 · '+(turn.cursor/1000).toFixed(2)+' 秒'),text('p',turn.question),text('strong',turn.model),text('p',turn.answer));qaHistory.append(card);
    }
    qaHistory.scrollTop=qaHistory.scrollHeight;
  }
  if(qaPanel){
  $('open-video-qa').addEventListener('click',()=>{qaPanel.hidden=false;renderQA();syncQA();});
  $('video-qa-close').addEventListener('click',()=>{qaPanel.hidden=true;});
  $('video-qa-settings').addEventListener('click',()=>$('open-llm-settings').click());
  qaConsent.addEventListener('change',syncQA);
  qaQuestion.addEventListener('input',syncQA);
  $('video-qa-clear').addEventListener('click',()=>{if(!qaBusy){conversations.delete(qaKey());renderQA();qaStatus.textContent='已清除對話。';}});
  qaSend.addEventListener('click',async()=>{
    if(qaSend.disabled)return;
    const req=current,k=qaKey(),t=token,question=qaQuestion.value.trim(),cursor=Math.max(0,Math.round(getTime()||0));
    const turns=conversations.get(k)??[];qaBusy=true;sync();qaStatus.textContent='正在回答…';
    try{
      const r=await fetch('/api/video-analysis/ask',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'basketball-tactics'},body:JSON.stringify({clip_id:req.packet.clip_id,input_evidence_sha256:req.input_evidence_sha256,consent:true,revision:req.llm.revision??0,question,cursor_ms:cursor,history:turns.slice(-5).map(({question,answer})=>({question,answer}))})});
      const b=await r.json();if(!r.ok)throw new Error('HTTP '+r.status+' · '+(b.error?.message??'問答失敗'));
      if(b.kind!=='video_tactical_qa'||b.clip_id!==req.packet.clip_id||b.input_evidence_sha256!==req.input_evidence_sha256||b.provider!==req.llm.provider||b.model!==req.llm.model||b.revision!==(req.llm.revision??0)||typeof b.answer!=='string'||!b.answer.trim())throw new Error('回答與片段或模型不一致');
      conversations.set(k,[...(conversations.get(k)??[]),{question,answer:b.answer,model:b.provider+' · '+b.model,cursor}].slice(-30));
      if(t===token){qaQuestion.value='';renderQA();qaStatus.textContent='回答完成。';}
    }catch(e){if(t===token)qaStatus.textContent=e.message+'；保留既有對話，未自動重試。';}
    finally{if(t===token){qaBusy=false;qaConsent.checked=false;sync();}}
  });
  }

  const revoke=()=>{if(blobUrl){URL.revokeObjectURL(blobUrl);blobUrl=null;}};
  const revokeReview=()=>{if(reviewUrl){URL.revokeObjectURL(reviewUrl);reviewUrl=null;}const a=$('video-llm-download');a.hidden=true;a.removeAttribute('href');};
  const sync=()=>{
    const config=current?.llm;
    $('video-llm-config').textContent=!current?'正在等待可分析的片段。':config?.configured?`${config.label??config.provider} · ${config.model}`:(config?.reason??'請先設定 LLM。');
    consent.disabled=busy||qaBusy||!current||!config?.configured;
    submit.disabled=busy||qaBusy||!current||!config?.configured||!consent.checked;
    syncQA();
    submit.textContent=busy?'正在生成…':'生成 LLM 講評';
  };
  function clear(){
    token++;qaBusy=false;if(qaQuestion){qaQuestion.value="";qaStatus.textContent="";qaConsent.checked=false;qaHistory.replaceChildren();}controller?.abort();controller=null;current=null;localReport=null;panel.hidden=true;content.hidden=true;picker.hidden=false;setVideoReviewMode($,false);
    result.replaceChildren();$('video-llm-source').textContent='本機戰術推演';$('video-tactical-result').replaceChildren();$('video-tactical-status').textContent='選擇片段，開始戰術推演。';$('video-tactical-status').hidden=false;revokeReview();consent.checked=false;llmStatus.textContent='';llmStatus.removeAttribute('title');busy=false;revoke();sync();
  }
  function anchor(action,label,returnToCourt=false){
    const b=text('button',label,'text-button');b.type='button';b.addEventListener('click',()=>{
      if(returnToCourt && document.body.classList.contains('report-mode'))$('exit-full-report').click();
      seek(action.range.start_t_ms);
    });return b;
  }
  function renderReport(target,report,packet=null,returnToCourt=false){
    target.replaceChildren();
    for(const item of report.items){
      const card=text('article','','video-analysis-card');
      card.append(text('strong',item.label),text('p',item.text));
      for(const id of item.evidence_ids){
        const a=packet?.actions.find(a=>a.evidence_id===id);
        if(a)card.append(anchor(a,report.consumer?(a.range.start_t_ms/1000).toFixed(2)+' 秒 ↗':id+' · '+(a.range.start_t_ms/1000).toFixed(2)+'s ↗',returnToCourt));
      }
      target.append(card);
    }
  }
  function showPublic(report,packet=null,emptyText='選擇片段，開始戰術推演。'){
    $('video-tactical-title').textContent='戰術推演';
    const status=$('video-tactical-status');
    status.textContent=report.items.length?'':emptyText;
    status.hidden=report.items.length>0;
    renderReport($('video-tactical-result'),report,packet,true);
  }
  function showLocal(report,packet=null,emptyText){
    localReport=report;
    $('video-llm-source').textContent='本機戰術推演';
    showPublic(report,packet,emptyText);
  }
  function showLocalAsCloudFallback(){
    $('video-llm-source').textContent='本機戰術推演';
    const report=localReport??publicTacticalReview(current?.packet);
    renderReport(result,report,current?.packet);
    // Keep the right panel usable without adding engineering or provider text.
    showPublic(report,current?.packet,'選擇片段，開始戰術推演。');
  }
  function activate(){
    clear();panel.hidden=false;picker.hidden=true;empty.hidden=true;
    setVideoReviewMode($,true);
    $('tab-review').click();
  }
  function pending(){
    activate();
    message.textContent='正在載入片段；本機診斷已可查看。';
    showLocal(publicTacticalReview(null),null,'正在整理戰術…');
  }
  function unavailable(){
    activate();
    message.textContent='回放未能載入，請查看本機資料診斷。';
    showLocal(publicTacticalReview(null),null,'請重新選擇影片片段。');
  }
  function render(p){
    const grid=$('video-analysis-metrics'),list=$('video-analysis-evidence'),limits=$('video-analysis-limits');
    grid.replaceChildren();list.replaceChildren();limits.replaceChildren();
    const c=p.actions.find(a=>a.kind==='coverage')?.metrics,q=p.actions.find(a=>a.kind==='quality')?.metrics;
    if(c&&q){
      for(const [label,value] of [['有球員資料影格',`${c.frames_with_players}/${c.frame_count}`],['最多觀測人數',c.max_players_observed],
            ['位置保留率',`${(q.retained_observation_fraction*100).toFixed(1)}%`],['球場球位置',`${c.court_ball_observed_frames} 幀`]]){
        const card=text('div','','video-analysis-metric');card.append(text('span',label),text('strong',String(value)));grid.append(card);
      }
    }
    for(const a of p.actions){
      const card=text('article','','video-analysis-card'),top=text('div','','video-analysis-card-title');
      top.append(text('strong',a.label),anchor(a,`前往 ${(a.range.start_t_ms/1000).toFixed(2)}s`));
      card.append(top,text('p',evidenceLine(a)),text('small',`${a.evidence_id} · 影格 ${a.range.start_frame_index+1}–${a.range.end_frame_index+1}`));
      list.append(card);
    }
    for(const l of p.limitations)limits.append(text('li',l));
    revoke();
    blobUrl=URL.createObjectURL(new Blob([JSON.stringify({packet:p,input_evidence_sha256:current.input_evidence_sha256},null,2)],{type:'application/json'}));
    const a=$('video-evidence-download');a.href=blobUrl;a.download=p.clip_id+'-evidence.json';
    $('video-llm-config').textContent=current.llm?.configured?`${current.llm.label??current.llm.provider} · ${current.llm.model} · 不自動呼叫`:current.llm?.reason??'未設定 API Key。';
    const tactical=localTacticalReview(p);
    if(tactical.source!=='verified_evidence')throw new Error('缺少可核對的觀測完整度資料。');
    showLocal(publicTacticalReview(p),p,'播放片段，查看球員站位。');
    content.hidden=false;renderQA();sync();
    if(!current.llm?.configured)showLocalAsCloudFallback();
  }
  async function load(entry,clipSha,clip=null){
    activate();const t=token;
    if(clip?.clip_id!==entry.clip_id)clip=null;
    message.textContent='正在驗證影片觀測資料…';
    showLocal(publicReplayTacticalReview(clip),null,'正在整理戰術…');
    const pendingController=new AbortController();
    controller=pendingController;
    try{
      const response=await fetch('/api/video-analysis/evidence/'+encodeURIComponent(entry.clip_id),{signal:pendingController.signal,cache:'no-store'});
      const body=await response.json();
      if(!response.ok)throw new Error(body.error?.message??'HTTP '+response.status);
      if(t!==token)return;
      const p=validateVideoEvidence(body,entry.clip_id,clipSha,clip);
      current={...body,packet:p};
      if(latestConfig && (latestConfig.revision??0)>(current.llm?.revision??0))current.llm=latestConfig;
      else latestConfig=current.llm;
      message.textContent=p.source_window?'原影片 '+p.source_window.requested_start_ms/1000+'–'+p.source_window.requested_end_ms/1000+'s；證據與回放時間自片段首格起算。':'由既有影片 JSON 直接量測；未執行具名戰術辨識。';
      render(p);
    }catch(e){
      if(t===token){
        // An unverified response must never replace replay-derived text.
        current=null;content.hidden=true;revoke();revokeReview();result.replaceChildren();sync();
        message.textContent='觀測證據未能載入或核對：'+e.message+'。已保留本機資料描述或診斷。';
        llmStatus.textContent='無法送出講評：'+e.message+'；請重新選擇片段。';
        showLocal(publicReplayTacticalReview(clip),null,'請重新選擇影片片段。');
      }
    }finally{if(t===token)controller=null;}
  }
  $('open-video-tactical').addEventListener('click',()=>$('tab-review').click());
  consent.addEventListener('change',sync);
  document.addEventListener('courtside-llm-settings',event=>{
    latestConfig=event.detail;
    if(!current)return;
    current={...current,llm:event.detail};consent.checked=false;if(qaConsent)qaConsent.checked=false;sync();
    if(!busy)llmStatus.textContent=event.detail.configured?'設定已套用。勾選同意後即可生成講評。':'本機模式，不呼叫外部 API。';
  });
  $('video-evidence-copy').addEventListener('click',async()=>{
    if(!current)return;
    const t=token;
    const prompt='請作為籃球教練，以繁體中文寫球迷可讀的戰術推演。依 E-* 原始摘要與 H-*（如有）的五人站位、時間及球路，使用弧頂、側翼、弱側、掩護、切入、協防、換防等籃球術語，直接描述攻守站位與配合，語氣簡潔肯定。只寫籃球內容，不列出電腦技術、觀測率、資料品質、缺失、辯解或免責。不編造球員姓名、比分或命中結果；只用球位有支持的區段描述球的移動，不跨切鏡。形狀不吻合具名戰術時用基本站位與跑位術語。引用 evidence_id 供定位。\n'+JSON.stringify(current.packet,null,2);
    try{await navigator.clipboard.writeText(prompt);if(t===token)llmStatus.textContent='已複製提示詞，未呼叫外部 API。';}catch{if(t===token)llmStatus.textContent='無法使用剪貼簿，請下載證據 JSON。';}
  });
  submit.addEventListener('click',async()=>{
    if(!current||busy||qaBusy||!consent.checked||!current.llm?.configured)return;
    const t=token,request=current;busy=true;sync();llmStatus.textContent='正在撰寫戰術講評…';showLocalAsCloudFallback();revokeReview();
    try{
      const response=await fetch('/api/video-analysis/review',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'basketball-tactics'},
        body:JSON.stringify({clip_id:request.packet.clip_id,input_evidence_sha256:request.input_evidence_sha256,consent:true,revision:request.llm.revision??0})});
      const body=await response.json();
      if(t!==token)return;
      if(!response.ok)throw new Error(`HTTP ${response.status} · ${body.error?.message??'服務未完成請求'}`);
      if(body.clip_id!==request.packet.clip_id||body.input_evidence_sha256!==request.input_evidence_sha256||
          body.kind!=='llm_video_observation_review'||body.provider!==request.llm.provider||typeof body.model!=='string'||
          (request.packet.tactical_gate.status==='hypothesis_only'&&body.interpretation_scope!=='hypothesis_only')||
          body.validation?.semantic_accuracy_verified!==false||body.validation?.schema_and_references!=='passed')throw new Error('模型解讀與證據不一致。');
      const review=body.review;
      validateReviewContents(review,request.packet);
      const publicReport=publicCloudReview(review,request.packet);
      if(publicReport.source!=='llm')throw new Error('模型未提供可顯示的籃球講評');
      // Same consumer-facing commentary in both the report and right sidebar.
      renderReport(result,publicReport,request.packet);
      showPublic(publicReport,request.packet,'播放片段，查看球員站位。');
      $('video-llm-source').textContent=`LLM · ${body.provider} · ${body.model}${body.cached?'（快取）':''}`;
      reviewUrl=URL.createObjectURL(new Blob([JSON.stringify(body,null,2)],{type:'application/json'}));
      const link=$('video-llm-download');link.href=reviewUrl;link.download=request.packet.clip_id+'-'+body.provider+'-review.json';link.hidden=false;
      llmStatus.textContent='LLM 戰術講評已完成。';
    }catch(e){if(t===token){revokeReview();showLocalAsCloudFallback();llmStatus.title=e.message;llmStatus.textContent='未能取得新的講評：'+e.message+'；可切換 LLM 服務，已保留本機講評。';}}
    finally{if(t===token){busy=false;consent.checked=false;sync();}}
  });
  return {clear,load,pending,unavailable};
}
