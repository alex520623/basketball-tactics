// Deterministic local text: observed data or explicit diagnosis; never a model call.
const count=v=>Number.isSafeInteger(v)&&v>=0;
const nonnegative=v=>Number.isFinite(v)&&v>=0;
const show=v=>Math.round(v*1000)/1000;
const card=(label,text,action)=>({label,text,evidence_ids:typeof action?.evidence_id==='string'?[action.evidence_id]:[]});

const DIAGNOSES={
  loading:['正在載入選定片段，尚未取得可分析的球員位置。','待片段格式檢查完成後，系統會自動更新本機文字報告。'],
  clip_unavailable:['選定片段無法通過回放載入或格式檢查，目前沒有可信的觀測數據。','請確認匯入是否完成、片段 JSON 是否可讀；重新選擇片段或重新匯入指定時間區間。'],
  evidence_unavailable:['無法取得或核對此片段的觀測證據，目前沒有可安全引用的證據。','請確認本機服務及匯入結果完整性，重新選擇片段；不能據此認定場上沒有球員。'],
  no_data:['現有資料中沒有可用的球員位置，不能判斷跑位、站位或攻防。','建議選擇能看見較多球員及球場線條、切鏡較少的橫向影片片段，再進行追蹤與投影。']
};

export function diagnosticTacticalReview(code='no_data'){
  const [diagnosis,next]=DIAGNOSES[code]??DIAGNOSES.no_data;
  return {level:0,source:'diagnostic',status:'Level 0 · 資料診斷（本機，不呼叫 Gemini）。',
    items:[card('目前能確認的資訊',diagnosis),card('改善與核對建議',next),
      card('戰術判讀限制','缺少充分觀測並不代表沒有戰術；不得推斷持球、傳球、投籃、球員身份或特定戰術。')]};
}

// This fallback counts only records in the already format-checked replay passed
// by app.mjs. It does not claim server-side evidence/receipt verification.
export function localReplayReview(clip,reason='loading'){
  const frames=clip?.frames;
  if(clip?.provenance?.source_kind!=='video_tracking'||!Array.isArray(frames)||!frames.length||
      frames.some((f,i)=>f?.frame_index!==i||!Array.isArray(f.players)||!Number.isFinite(f.t_ms)))
    return diagnosticTacticalReview(reason==='loading'?'loading':'evidence_unavailable');
  const n=frames.length, occupied=frames.filter(f=>f.players.length>0).length;
  const total=frames.reduce((sum,f)=>sum+f.players.length,0);
  const ball=frames.filter(f=>f.ball!==null&&f.ball!==undefined).length;
  const state=reason==='loading'?'觀測證據核對中':'觀測證據未能核對';
  const observed=frames.filter(f=>f.players.length>0);
  const timeWindow=observed.length?'有位置的首個和末個影格位於片段內 '+show(observed[0].t_ms/1000)+'–'+show(observed.at(-1).t_ms/1000)+' 秒；其間不一定連續。':'目前無法指出有位置的時間窗。';
  const items=[card('回放資料概況',`已載入的回放 JSON 有 ${n} 幀，${occupied} 幀含球員位置（${(occupied/n*100).toFixed(1)}%），平均每幀 ${show(total/n)} 筆位置。這是回放記錄數，不是真實在場人數。`),
    card('可解讀範圍',occupied>0?timeWindow+' 未進行位置精度或完整性驗證，不以此推論攻守或球員互動。':'回放中沒有球員位置；無法推斷跑位、站位或球員不在場。'),
    card('球與後續核對',`回放球場球位置：${ball}/${n} 幀。${ball===0?'缺球時不能判斷持球、傳球或投籃。':'球位置仍待核對，不能確認持球或戰術。'} ${state}；若持續失敗，檢查本機服務及匯入資料，或重新匯入較清楚的橫向片段。`)];
  return {level:occupied>0?1:0,source:'replay_unverified',status:`Level ${occupied>0?1:0} · 回放資料描述（${state}；非已核對證據，不呼叫 Gemini）。`,items};
}

export function localTacticalReview(packet){
  const actions=Array.isArray(packet?.actions)?packet.actions:[],c=actions.find(a=>a?.kind==='coverage'),m=c?.metrics;
  if(!m||!count(m.frame_count)||m.frame_count===0||!count(m.frames_with_players)||m.frames_with_players>m.frame_count)
    return diagnosticTacticalReview('evidence_unavailable');
  const items=[];
  const add=(label,text,action)=>items.push(card(label,text,action));
  const avg=nonnegative(m.mean_observed_players_per_frame)?`；平均每幀 ${show(m.mean_observed_players_per_frame)} 筆球員位置`:'';
  const coverage=`有球員資料 ${m.frames_with_players}/${m.frame_count} 幀（${(m.frames_with_players/m.frame_count*100).toFixed(1)}%）${avg}。這不是實際在場人數。`;
  add('觀測完整度',coverage,c);
  const q=actions.find(a=>a?.kind==='quality'),qm=q?.metrics;
  if(qm&&count(qm.screen_rejected_frames)&&qm.screen_rejected_frames<=m.frame_count&&
      nonnegative(qm.retained_observation_fraction)&&qm.retained_observation_fraction<=1)
    add('品質與資料缺失',`品質篩選拒絕 ${qm.screen_rejected_frames}/${m.frame_count} 幀；位置保留 ${(qm.retained_observation_fraction*100).toFixed(1)}%。保留率不是定位準確率。`,q);
  if(m.frames_with_players===0){
    add('目前可判讀的範圍','該片段無可用球員位置，不可據此推斷場上沒有人或沒有戰術。',c);
    add('建議核對','選擇球場線條與球員較清楚、切鏡較少的橫向片段，重新執行追蹤與球場投影。',c);
    return {level:0,source:'verified_evidence',status:'Level 0 · 資料診斷（已核對觀測證據，本機，不呼叫 Gemini）。',items};
  }
  for(const a of actions.filter(a=>a?.kind==='team_observations')){
    const m=a.metrics;
    if(m&&count(m.frames_with_two_or_more_observations)&&m.frames_with_two_or_more_observations>0&&
        nonnegative(m.mean_observed_x_span_ft)&&nonnegative(m.mean_observed_y_span_ft)&&['A','B'].includes(m.team_id))
      add('局部空間分布',`匿名隊伍 ${m.team_id} 在至少有兩筆位置的影格，平均 X/Y 跨距為 ${show(m.mean_observed_x_span_ft)}/${show(m.mean_observed_y_span_ft)} ft；反映部分可觀測位置的分布，不代表全隊站位或攻守方向。`,a);
  }
  for(const a of actions.filter(a=>a?.kind==='continuous_segment')){
    const m=a.metrics;
    if(m&&typeof m.player_id==='string'&&nonnegative(m.duration_ms)&&nonnegative(m.estimated_path_ft))
      add('匿名移動觀測',`${m.player_id} 連續觀測 ${show(m.duration_ms/1000)} 秒，估測路徑 ${show(m.estimated_path_ft)} ft；不是已驗證跑動距離，也不確認真實球員身份。`,a);
  }
  for(const a of actions.filter(a=>a?.kind==='high_coverage_window').slice(0,2)){
    if(nonnegative(a.metrics?.mean_observed_players)&&a.metrics.mean_observed_players>0)
      add('待核對的時間窗',`此時間窗平均每幀觀測 ${show(a.metrics.mean_observed_players)} 筆球員位置。可回看原影片核對跑位配合；現有摘要不足以判定掩護、切入或防守。`,a);
  }
  if(packet.tactical_gate?.status==='hypothesis_only'){
    const h=actions.find(a=>a.kind==='reconstruction_coverage');
    const windows=actions.filter(a=>a.kind==='reconstructed_window');
    if(h?.metrics&&windows.length){
      const hs=h.metrics;
      const all=windows.flatMap(a=>a.metrics.samples.map(f=>({f,a})));
      const pct=(hs.observed_player_fraction*100).toFixed(1);
      add('完整陣容與限制',`重建 ${hs.frame_count} 幀皆有 5+5 與示意球；球員槽位 ${pct}% 來自觀測，其餘為補全。以下只提出戰術假設，不等於辨識成功。`,h);
      const ranked=[...all].sort((x,y)=>y.f.players.filter(p=>p.source==='observed').length-x.f.players.filter(p=>p.source==='observed').length);
      const {f,a}=ranked[0];
      const teamStats=['A','B'].map(t=>{
        const v=f.players.filter(p=>p.team_id===t);
        return {t,x:Math.max(...v.map(p=>p.x))-Math.min(...v.map(p=>p.x)),
          y:Math.max(...v.map(p=>p.y))-Math.min(...v.map(p=>p.y)),
          obs:v.filter(p=>p.source==='observed').length};
      });
      add('站位與空間假設',`在 ${show(f.t_ms/1000)} 秒，${teamStats.map(q=>q.t+' 隊重建 X/Y 跨距 '+show(q.x)+'/'+show(q.y)+' ft（觀測 '+q.obs+'/5）').join('；')}。若補全位置正確，可核對較開闊的一側是否形成拉開空間、接應或防守收縮；攻守方向尚未確認。`,a);
      const supported=p=>['observed','linear_interpolation'].includes(p.source);
      let nearest=null;
      for(const {f,a} of all){
        for(const u of f.players.filter(p=>p.team_id==='A'&&supported(p))){
          for(const v of f.players.filter(p=>p.team_id==='B'&&supported(p))){
            const dist=Math.hypot(u.x-v.x,u.y-v.y);
            if(!nearest||dist<nearest.dist)nearest={u,v,dist,f,a};
          }
        }
      }
      if(nearest&&nearest.dist<=7){
        const {u,v,dist,f,a}=nearest;
        add('局部對位／交會假設',`${show(f.t_ms/1000)} 秒的重建槽位 ${u.slot_id} 與 ${v.slot_id} 相距約 ${show(dist)} ft（${u.source} / ${v.source}）。可能是接近對位、切入交會或局部防守壓力；僅憑距離不能確認盯防或掩護，建議回看。`,a);
      }
      let ballNearest=null;
      for(const {f,a} of all){
        if(!['ball_plane_projection','ball_linear_interpolation'].includes(f.ball.source))continue;
        for(const u of f.players.filter(supported)){
          const dist=Math.hypot(u.x-f.ball.x,u.y-f.ball.y);
          if(!ballNearest||dist<ballNearest.dist)ballNearest={u,dist,f,a};
        }
      }
      if(ballNearest){
        const {u,dist,f,a}=ballNearest;
        add('球附近的配合假設',`${show(f.t_ms/1000)} 秒時，重建球平面位置距 ${u.slot_id} 約 ${show(dist)} ft。可優先查看此處的接應與防守互動；球高未知、距離不證明持球、接球或傳球。`,a);
      }else add('籃球戰術限制','重建沒有可支持的球投影取樣；不使用端點保留或中央示意球推論球路。仍可核對球員空間與交會。',h);
      add('下一步戰術核對','將以上空間與交會候選與原影片比對。可使用 Gemini（手動同意）進一步提出具名戰術候選，或複製提示詞而不消耗本系統 API。',h);
      return {level:2,source:'verified_evidence',status:'Level 2 · 10+1 條件式戰術推測（本機規則；非確認戰術，未呼叫 Gemini）。',items};
    }
  }
  add('戰術判讀與下一步',m.court_ball_observed_frames===0
    ?'球場籃球位置為 0 幀。可先核對已觀測的空間分布、移動與觀測較完整的時間窗，但目前不能可靠判定持球、傳球、投籃或具名戰術。'
    :'球場球位置、匿名身份及座標精度仍需核對；目前不能可靠判定持球、傳球、投籃或具名戰術。',c);
  return {level:1,source:'verified_evidence',status:'Level 1 · 有限空間分析（本機規則，未呼叫 Gemini）。Level 2 局部戰術與 Level 3 完整戰術仍需證據；具名戰術閘門維持 blocked。',items};
}

// Public-facing tactical board commentary. The detailed measurement report above
// remains available for engineering QA/download, but is not the review panel.
const BALL_OK=new Set(['ball_plane_projection','ball_linear_interpolation','e5_carrier_proxy']);
const PLAYER_OK=new Set(['observed','linear_interpolation']);
const distance=(a,b)=>Math.hypot(a.x-b.x,a.y-b.y);
const sideDepth=(x,side)=>side==='left'?x:94-x;
const courtZone=(p,side)=>{
  const depth=sideDepth(p.x,side),lateral=Math.abs(p.y-25);
  if(depth>=43)return '中線附近';
  if(depth<=10&&lateral>=17)return '底角';
  if(depth<=19&&lateral<=8)return '禁區';
  if(depth<=23&&lateral<=11)return '高位肘區';
  if(depth<=17&&lateral>11)return '低位側翼';
  if(lateral>=13)return '側翼';
  if(depth>=25)return '弧頂外圍';
  return '罰球線高位';
};
const playerText=p=>p.slot_id+' 球員';
function teamGroup(f,id){return f.players.filter(p=>p.team_id===id);}
function nearestBall(f){
  if(f.ball.holder_slot_hypothesis)return f.players.find(p=>p.slot_id===f.ball.holder_slot_hypothesis)??null;
  if(!BALL_OK.has(f.ball.source))return null;
  const sorted=f.players.filter(p=>PLAYER_OK.has(p.source)).map(p=>({p,d:distance(p,f.ball)}))
    .sort((a,b)=>a.d-b.d);
  return sorted[0]?.d<=7?sorted[0].p:null;
}
function teamShape(f,team,side,ballY){
  const players=teamGroup(f,team),zones=players.map(p=>courtZone(p,side));
  const slots=players.map(p=>({p,depth:sideDepth(p.x,side)})).sort((a,b)=>a.depth-b.depth);
  const back=slots.slice(0,3),front=slots.slice(3);
  const span=rows=>Math.max(...rows.map(x=>x.p.y))-Math.min(...rows.map(x=>x.p.y));
  const zone23=front[0].depth-back[2].depth>=5&&span(back)>=18&&span(front)>=5&&front[1].depth<=40;
  const wide=Math.max(...players.map(p=>p.y))-Math.min(...players.map(p=>p.y))>=23;
  const paint=zones.filter(z=>z==='禁區').length;
  const weak=players.some(p=>Math.abs(ballY-25)>3&&((p.y<25)!==(ballY<25))&&Math.abs(p.y-25)>=11);
  return {players,zones,zone23,wide,paint,weak};
}
function entry(label,text,a){
  return {label,text,evidence_ids:a?[a.evidence_id]:[]};
}
function consumerBoard(items){return {consumer:true,status:'',items};}
const basketballWords=/球員|攻方|守方|進攻|防守|持球|傳球|投籃|掩護|擋拆|切入|跑位|站位|落位|弧頂|側翼|底角|高位|低位|禁區|肘區|弱側|球側|三分|快攻|轉換|聯防|對位|協防|輪轉|補位|空間|壓迫|外圍|籃下|籃框|籃板|接應|球路|分球|突破|輪廓|隊伍|前場|中線|配合|收縮|拉開|交會/;
const nonBasketball=/觀測|完整度|資料|數據|品質|缺失|座標|像素|影格|追蹤|置信|信心|模型|演算法|推估|估測|補全|插值|投影|匿名|證據|驗證|準確|可信|可靠|保留率|校正|定位|數值|限制|免責|辯解|不確定|無法|不足|僅供參考|未能|待核對|人工|可能|假設|Gemini|LLM|API|JSON|Level|token/i;
export function publicTacticalText(text){
  if(typeof text!=='string')return '';
  // Filter whole sentences, never rewrite their certainty or splice facts.
  return (text.match(/[^。！？；\n]+[。！？；]?/g)??[])
    .map(t=>t.trim()).filter(t=>t&&basketballWords.test(t)&&!nonBasketball.test(t)).join('');
}
export function publicTacticalReview(packet){
  if(!packet)return consumerBoard([]);
  const windows=(packet.actions??[]).filter(a=>a.kind==='reconstructed_window');
  const all=windows.flatMap(a=>(a.metrics?.samples??[]).map(f=>({f,a})));
  if(!all.length){
    const teams=(packet.actions??[]).filter(a=>a.kind==='team_observations'&&
       Number.isFinite(a.metrics.mean_observed_y_span_ft));
    const items=teams.map(a=>entry('場上站位',`${a.metrics.team_id} 隊在橫向${a.metrics.mean_observed_y_span_ft>=18?'拉開空間，外圍保持接應距離':'集中落位，球員間距較緊密'}。`,a));
    return consumerBoard(items);
  }
  const first=all[0];
  const active=all.find(({f})=>nearestBall(f))??all.find(({f})=>BALL_OK.has(f.ball.source))??first;
  const {f,a}=active, handler=nearestBall(f);
  const side=(BALL_OK.has(f.ball.source)?f.ball.x:f.players.reduce((s,p)=>s+p.x,0)/10)<47?'left':'right';
  const order=handler?[handler.team_id,handler.team_id==='A'?'B':'A']:['A','B'];
  const s1=teamShape(f,order[0],side,f.ball.y),s2=teamShape(f,order[1],side,f.ball.y);
  const who=handler?order[0]+' 隊攻方':order[0]+' 隊';
  const other=handler?order[1]+' 隊守方':order[1]+' 隊';
  const start=handler
    ?`${who}從${courtZone(handler,side)}展開，${playerText(handler)}在球側發動；${s1.wide?'外圍球員拉開間距': '隊友在高、低位形成接應'}${s1.weak?'，弱側保持接應空間':''}。`
    :`${who}${s1.wide?'外圍拉開站位':'集中落位'}，${other}${s2.wide?'橫向展開':'收縮站位'}。`;
  const items=[entry('開局站位',start,a)];

  // A 2-3-shaped spacing is a description of layout, not confirmed zone defense.
  const defense=handler&&s2.zone23
    ?`${other}採兩前、三後的 2-3 區域式落位，前排照應外圍，後排覆蓋禁區及兩側。`
    :`${other}${s2.paint>=2?'向禁區收縮，內線形成協防層次':s2.wide?'外圍橫向展開，兼顧球側與弱側接應點':'採緊密落位，側翼與高位保持協防距離'}。`;
  items.push(entry(handler?'防守站位':'雙隊站位',defense,a));
  const moving=all.filter(({f:g})=>g.shot_id===f.shot_id&&g.t_ms>=f.t_ms&&BALL_OK.has(g.ball.source));
  const end=moving.at(-1);
  if(end&&end.f.t_ms>f.t_ms&&distance(f.ball,end.f.ball)>=5){
    const z0=courtZone(f.ball,side),z1=courtZone(end.f.ball,side);
    const toward=sideDepth(f.ball.x,side)-sideDepth(end.f.ball.x,side);
    const action=z0!==z1?`球路由${z0}轉移至${z1}，${toward>=5?'進攻往前場內側推進':'攻擊重心轉向新的接應區'}。`
      :`球沿${z0}推進，外圍接應點隨球路調整。`;
    items.push(entry('進攻發展',action,end.a));
  }else{
    // Identify supported changes between sampled timepoints without inventing possession.
    let move=null;
    for(let i=1;i<all.length;i++){
      const prev=all[i-1].f,cur=all[i].f;
      if(prev.shot_id!==cur.shot_id)continue;
      for(const p of cur.players){
        const old=prev.players.find(x=>x.slot_id===p.slot_id);
        if(!old||!p.continuous_from_previous_sample)continue;
        const d=distance(old,p);
        if(!move||d>move.d)move={p,old,d,a:all[i].a};
      }
    }
    if(move&&move.d>=3)items.push(entry('無球跑位',`${playerText(move.p)}由${courtZone(move.old,side)}向${courtZone(move.p,side)}移動，隊友維持高低位接應。`,move.a));
  }
  const shot=(packet.actions??[]).find(a=>a.kind==='terminal_shot_hypothesis');
  if(shot)items.push(entry('終段出手',`${shot.metrics.shooter_slot} 完成進攻終段出手，球路朝籃框延伸。`,shot));
  if(handler){
    items.push(entry('戰術重點',s1.weak
      ?`${who}保持弱側接應，球側利用側翼與高位連結；防線收縮時將球轉向外圍，拉開禁區空間。`
      :`${who}以球側接應與高低位站位串聯進攻，外圍走位拉開防守間距，為切入創造空間。`,a));
  }
  return consumerBoard(items);
}
export function publicCloudReview(review,packet){
  const items=[];
  const ids=new Set((packet?.actions??[]).map(a=>a.evidence_id));
  const add=(label,raw,refs)=>{
    const text=publicTacticalText(raw);
    if(text&&!items.some(i=>i.text===text))items.push({label,text,evidence_ids:(refs??[]).filter(id=>ids.has(id))});
  };
  add('戰術主軸',review?.summary,[]);
  for(const v of review?.observations??[])add('開局站位',v.text,v.evidence_ids);
  for(const v of review?.interpretations??[])add('攻守發展',v.text,v.evidence_ids);
  for(const v of review?.conditional_suggestions??[])add('戰術調整',v.text,v.evidence_ids);
  // Inconsistent/technical responses never replace the usable local board.
  return items.length?{...consumerBoard(items.slice(0,6)),source:"llm"}:publicTacticalReview(packet);
}
export function publicReplayTacticalReview(clip){
  const f=clip?.frames?.find(f=>Array.isArray(f?.players)&&f.players.length);
  if(!f)return consumerBoard([]);
  const items=[];
  for(const team of ['A','B']){
    const ps=f.players.filter(p=>p.team_id===team&&Number.isFinite(p.x)&&Number.isFinite(p.y));
    if(ps.length>=2){
      const span=Math.max(...ps.map(p=>p.y))-Math.min(...ps.map(p=>p.y));
      items.push(entry('開局站位',`${team} 隊${span>=18?'外圍拉開，向側翼分布':'採緊密站位，保持局部接應距離'}。`));
    }
  }
  return consumerBoard(items);
}
