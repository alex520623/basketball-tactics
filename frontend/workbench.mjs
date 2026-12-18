// Presentation-only adapters. Source analysis and timestamps remain unchanged.
import {outcomeCard} from "./model.mjs";
export const gameKey = entry => entry.source_kind === "video" ? "video" : /^(\d{10})-/.exec(entry.clip_id)?.[1] ?? "other";

// Historical export labels stay intact; use plain language in lists and tooltips.
export const displayClipLabel = label => label.replace(/具名戰術候選|具名配合候選/g,'疑似戰術')
  .replace(/動作量測/g,'移動數據').replace(/S2 疑似持球掩護/g,'疑似持球掩護')
  .replace(/S2 規則未找到候選（非負例標註）/g,'未辨識到掩護（仍可能存在）')
  .replace(/軌跡樣本（本視窗規則未命中）/g,'球員移動片段（未辨識到戰術）');

export function catalogEntries(entries, game = "all", kind = "all", pattern = "all") {
  return entries.filter(e => (game === "all" || gameKey(e) === game) && (pattern === "all" || e.named_play_names?.includes(pattern)) && (
    kind === "all" || kind === "named" && e.named_play_names?.length > 0 ||
    kind === "tactics" && !!e.tactics_path || kind === "evidence" && !!e.analysis_path ||
    kind === "review" && !!(e.review_path || e.tactical_review_path || e.named_review_path)));
}

export function playTitle({name,variant}) {
  const detail = variant.startsWith(name + " ") ? variant.slice(name.length).trim() : variant;
  return detail && detail !== name ? name + "｜" + detail : name;
}

export function namedStepFrames({stages,measurements,range}){
  const groups=stages.map(()=>[]);
  for(const metric of measurements){
    const i=metric.key==='handoff_gap'?stages.length-1:Math.max(0,stages.findLastIndex(step=>step.frame_index<=metric.end_frame_index));
    groups[i]?.push(metric);
  }
  return stages.map((stage,i)=>{
    const primary=groups[i].find(metric=>metric.kind==='distance')??groups[i][0];
    return {label:stage.label,sourceFrame:stage.frame_index,start:primary?.end_frame_index??stage.frame_index,
      measurements:groups[i],end:range.end_frame_index};
  }).map((step,i,all)=>({...step,end:all[i+1]?Math.max(step.start,all[i+1].start-1):step.end}));
}

export function analysisIntervals(clip, kind, result) {
  if (!clip || !result) return [];
  const last = clip.frames.length - 1;
  const valid = (a, b) => Number.isInteger(a) && Number.isInteger(b) && a >= 0 && b >= a && b <= last;
  let spans = [];
  if (kind === "named") spans = namedStepFrames(result).map((step,i)=>({...step,displayName:shortStageName(result.pattern,step.label,i)}));
  if (kind === "tactics") spans = result.phases.map(p => ({ label: ({preparation:"接近",interaction:"交會",aftermath:"後續"})[p.label] ?? p.label,
    start:p.start_frame_index, end:p.end_frame_index }));
  if (kind === "evidence") spans = [{ label:result.annotation.label === "DRIVE" ? "突破數據" : result.annotation.label === "CUT" ? "空切數據" : result.annotation.label,
    start:result.range.start_frame_index, end:result.range.end_frame_index, playerId:result.player_id }];
  return spans.filter(s => valid(s.start, s.end)).map(s => ({...s,startMs:clip.frames[s.start].t_ms,endMs:clip.frames[s.end].t_ms}));
}

export function speedSegments(clip, action) {
  const paths = []; let previousEnd = null;
  for (const interval of action?.motion_intervals ?? []) {
    const a = clip.frames[interval.start_frame_index], b = clip.frames[interval.end_frame_index];
    if (!a || !b || b.t_ms <= a.t_ms || !Number.isFinite(interval.speed_ft_s)) { previousEnd = null; continue; }
    if (previousEnd !== interval.start_frame_index) paths.push([]);
    paths.at(-1).push({ startMs:a.t_ms, endMs:b.t_ms, speed:interval.speed_ft_s, frame:interval.end_frame_index });
    previousEnd = interval.end_frame_index;
  }
  return paths;
}

export function createWorkbench({state, loadClip, seek, render, refilter, readClip, runs, patternNames, workstation}) {
  const $ = id => document.getElementById(id);
  const node = (tag, cls, text) => { const n = document.createElement(tag); n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  let kind = "named", trackKey = "", spans = [], listEntries = [], limit = 60;
  let metadataToken = 0, isLoading = false;
  const gameTitles = new Map();
  const result = () => kind === "named" ? state.namedPlays?.candidates.find(c => c.candidate_id === state.namedPlayId)
    : kind === "tactics" ? state.tactics?.candidates.find(c => c.candidate_id === state.tacticId)
      : kind === "evidence" ? state.evidence?.actions.find(a => a.evidence_id === state.evidenceId) : null;

  for (const name of ['help']) {
    $(`open-${name}`).addEventListener('click', () => $(`${name}-dialog`).showModal());
    $(`close-${name}`).addEventListener('click', () => $(`${name}-dialog`).close());
  }
  $('archive-dialog').addEventListener('click', e => {
    if (e.target.closest('[data-frame-index],.saved-reference,.tactical-review-reference,.llm-reference')) $('archive-dialog').close();
  });
  $('focus-court').addEventListener('click', () => {
    const focused = document.body.classList.toggle('focus-mode');
    $('focus-court').setAttribute('aria-pressed',String(focused)); $('focus-court').textContent = focused ? '還原工作區 ⤡' : '展開球場 ⤢';
    render();
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && document.body.classList.contains('focus-mode')) $('focus-court').click();
    if (e.target === $('court') && ['ArrowLeft','ArrowRight'].includes(e.key) && state.clip) {
      e.preventDefault(); $(e.key === 'ArrowLeft' ? 'previous' : 'next').click();
    }
  });
  $('show-names').addEventListener('change',render);
  for (const id of ['game-select','clip-kind','pattern-filter']) $(id).addEventListener('change',() => {
    if(id==='pattern-filter' && $('pattern-filter').value!=='all') $('clip-kind').value='named';
    if(id==='clip-kind' && $('clip-kind').value!=='named') $('pattern-filter').value='all';
    limit = 60; const selected = refilter();
    if (selected && (selected !== state.clip?.clip_id || id==='pattern-filter' && $('pattern-filter').value!=='all')) loadClip(selected);
  });
  $('more-events').addEventListener('click',() => {limit += 60; drawList();});
  $('analysis-kind').addEventListener('change',() => {
    kind = $('analysis-kind').value; displayAnalysis();
    const value=result();
    if(value) {
      state.selected=kind==='evidence'?value.player_id:null;
      seek(value.anchor?.t_ms ?? value.range.start_t_ms);
    } else if(kind==='research' && state.clip?.research_annotations) {
      seek(state.clip.frames[state.clip.research_annotations.window.start_frame_index].t_ms);
    } else render();
  });
  // Existing controls continue to own candidate selection; refresh the presentation afterwards.
  for (const id of ['named-play-select','tactics-select','evidence-options','research-runs']) {
    $(id).addEventListener(id.endsWith('select') ? 'change' : 'click',() => {trackKey = ''; render();});
  }

  function drawList() {
    const root = $('event-list'); root.replaceChildren();
    if (!listEntries.length) root.append(node('p','event-empty','沒有符合條件的片段。試著清除搜尋或切換篩選；目前回放仍會保留。'));
    for (const e of listEntries.slice(0,limit)) {
      const button = node('button','event-item'); button.type = 'button'; button.dataset.clipId = e.clip_id;
      button.setAttribute('aria-current',String(e.clip_id === state.clip?.clip_id));
      const top = node('span','event-top');
      const segment = /-s(\d+)$/.exec(e.clip_id)?.[1];
      top.append(node('span','',e.source_kind === 'video' ? e.label : `事件 ${/-e(\d+)-/.exec(e.clip_id)?.[1] ?? e.clip_id}${segment && Number(segment)>1 ? ` · ${Number(segment)}` : ''}`),node('span','',`${(e.duration_ms/1000).toFixed(1)} s`));
      const period = /\b(?:Q[1-4]|OT\d+)\b/.exec(e.label)?.[0];
      button.append(top,node('span','event-meta',e.source_kind === 'video' ? '本機影片' : `${period ? period+' · ' : ''}${gameTitles.get(gameKey(e)) ?? gameKey(e)}`));
      const tags = node('span','event-tags');
      for (const name of e.named_play_names ?? []) tags.append(node('span','event-tag named',name));
      if(e.named_review_path||e.tactical_review_path||e.review_path)tags.append(node('span','event-tag','有解讀'));
      if(e.tactics_path) tags.append(node('span','event-tag','掩護分析'));
      if(e.analysis_path) tags.append(node('span','event-tag','移動數據'));
      if(!tags.children.length) tags.append(node('span','event-tag','軌跡回放'));
      button.append(tags); button.title = displayClipLabel(e.label);
      button.addEventListener('click',() => { $('clip-select').value = e.clip_id; loadClip(e.clip_id); }); root.append(button);
    }
    $('more-events').hidden = listEntries.length <= limit;
    $('more-events').textContent = `顯示更多片段（${Math.min(limit,listEntries.length)} / ${listEntries.length}）`;
  }

  async function catalog() {
    const token = ++metadataToken, groups = new Map();
    for(const [key,count] of Object.entries(state.manifest.named_play_summary?.candidates_by_pattern ?? {})) {
      const option=node('option','',`${patternNames[key] ?? key} · ${count} 處可能配合`); option.value=patternNames[key] ?? key;
      $('pattern-filter').append(option);
    }
    for (const entry of state.manifest.clips) if(!groups.has(gameKey(entry))) groups.set(gameKey(entry),entry);
    for (const [key] of groups) {
      if (key === 'video') continue;
      const option = node('option','',key === 'other' ? '其他片段' : `比賽 ${key}`); option.value = key; $('game-select').append(option);
    }
    await Promise.allSettled([...groups].map(async ([key,entry]) => {
      if (key === 'video') return;
      const clip = await readClip(entry);
      if (token !== metadataToken || String(clip.game?.game_id) !== key) return;
      const home = clip.teams.find(t=>t.side==='home'),away=clip.teams.find(t=>t.side==='visitor');
      gameTitles.set(key,`${away?.abbreviation ?? '客隊'} @ ${home?.abbreviation ?? '主隊'}`);
      const option = [...$('game-select').options].find(o=>o.value===key);
      option.textContent = `${away?.abbreviation ?? '客隊'} @ ${home?.abbreviation ?? '主隊'} · ${clip.game.game_date ?? key}`;
      drawList();
    }));
  }

  function displayAnalysis() {
    $('analysis-kind').value = kind;
    const available = {named:!!state.namedPlays || !!state.namedPlayError,tactics:!!state.tactics || !!state.tacticsError,evidence:!!state.evidence || !!state.evidenceError,research:!!state.clip?.research_annotations};
    for (const name of ['named','tactics','evidence','research']) $(({named:'named-play-panel',tactics:'tactics-panel',evidence:'evidence-panel',research:'research-panel'})[name]).hidden = name !== kind || !available[name];
    $('analysis-empty').hidden = !!available[kind];
    $('show-named-play').checked = kind === 'named'; $('show-tactics').checked = kind === 'tactics';
    trackKey = '';
  }

  function chart(action) {
    const root = $('speed-chart'); root.replaceChildren();
    const paths = speedSegments(state.clip,action), points = paths.flat();
    if(!points.length) {root.append(node('p','research-note','沒有可顯示的有效速度區間。'));return;}
    const ns='http://www.w3.org/2000/svg', svg=document.createElementNS(ns,'svg');
    svg.setAttribute('viewBox','0 0 300 130');svg.classList.add('speed-svg');svg.setAttribute('role','group');svg.setAttribute('aria-label',`${action.player_name} 的來源速度區間，含定位按鈕`);
    const start=action.range.start_t_ms,end=action.range.end_t_ms,max=Math.max(1,...points.map(p=>p.speed));
    const x=t=>30+(t-start)/Math.max(1,end-start)*260,y=v=>100-v/max*84;
    const add=(tag,attrs,text) => {const el=document.createElementNS(ns,tag); for(const [k,v] of Object.entries(attrs))el.setAttribute(k,String(v));if(text!==undefined)el.textContent=text;svg.append(el);return el;};
    for(const v of [0,max/2,max]) {add('line',{x1:30,x2:290,y1:y(v),y2:y(v),class:'speed-grid'});add('text',{x:25,y:y(v)+3,'text-anchor':'end'},v.toFixed(1));}
    add('text',{x:30,y:119},`${(start/1000).toFixed(1)}s`);add('text',{x:290,y:119,'text-anchor':'end'},`${(end/1000).toFixed(1)}s`);
    for(const path of paths) add('path',{d:path.map((p,i)=>`${i?'L':'M'}${x(p.startMs)},${y(p.speed)} L${x(p.endMs)},${y(p.speed)}`).join(' '),class:'speed-line'});
    // A small, keyboard accessible set of exact source intervals, never interpolated values.
    const step=Math.max(1,Math.ceil(points.length/24));
    points.forEach((p,i)=> {if(i%step && i!==points.length-1)return;
      const hit=add('circle',{cx:x(p.endMs),cy:y(p.speed),r:6,class:'chart-hit',tabindex:0,role:'button','aria-label':`${(p.endMs/1000).toFixed(2)} 秒，${p.speed.toFixed(2)} ft/s，影格 ${p.frame+1}`});
      const title=document.createElementNS(ns,'title'); title.textContent=hit.getAttribute('aria-label');hit.append(title);
      const activate=()=>{state.selected=action.player_id;seek(state.clip.frames[p.frame].t_ms);};
      hit.addEventListener('click',activate);hit.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();activate();}});
    });
    add('line',{id:'speed-playhead',class:'chart-playhead',x1:30,x2:30,y1:8,y2:101});
    svg.dataset.start=String(start);svg.dataset.end=String(end);root.append(svg);
  }

  function track() {
    const value=result(), key=[state.clip?.clip_id,kind,state.namedPlayId,state.tacticId,state.evidenceId].join('|');
    if(key===trackKey)return;trackKey=key;
    spans=analysisIntervals(state.clip,kind,value);
    if(kind==='research' && state.clip?.research_annotations) spans=runs(state.clip).filter(r=>r.kind==='action').map(r=>({label:r.label,start:r.start_frame_index,end:r.end_frame_index,startMs:state.clip.frames[r.start_frame_index].t_ms,endMs:state.clip.frames[r.end_frame_index].t_ms,playerId:r.player_id}));
    const root=$('analysis-track');root.replaceChildren();
    const sequence=$('stage-sequence');sequence.replaceChildren();
    $('timeline-ruler').replaceChildren(...Array.from({length:Math.floor(state.clip.timeline.duration_ms/5000)+1},(_,i)=>{const tick=node('span','',i*5+'s');tick.style.left=(i*5000/Math.max(1,state.clip.timeline.duration_ms)*100)+'%';return tick;}));
    $('track-title').textContent=({named:'戰術配合步驟',tactics:'掩護配合階段',evidence:'移動數據範圍',research:'研究動作範圍'})[kind];
    $('track-hint').textContent=spans.length?'點選階段跳轉':'此分析項目沒有分段資料';
    if(!spans.length)root.append(node('span','track-no-data','完整軌跡可回放 · 尚無對應分析區間'));
    for(const [i,s] of spans.entries()) {
      const step=node('button','sequence-step');step.type='button';step.dataset.frameIndex=String(s.start);step.setAttribute('aria-pressed','false');
      const title=node('span','step-label',(s.displayName??s.label).replace(/^[①②③④⑤]/u,""));
      const timestamp=node('span','step-time',`${(s.startMs/1000).toFixed(2)}s`);
      step.append(node('span','step-number',String(i+1)),title,timestamp);
      if(kind==="named"){
        const description=stepPlainText(state.clip,value,s);
        if(description)step.append(node("span","step-description",description));
      }
      step.addEventListener('click',()=>{state.selected=s.playerId??null;state.animateStep=true;seek(s.startMs);});sequence.append(step);
      const b=node('span','track-segment');
      const geometry=timelineChip(s.startMs,spans[i+1]?.startMs,Math.max(1,state.clip.timeline.duration_ms));
      b.style.left=geometry.left+"%";b.style.width=geometry.width+"%";
      root.append(b);
    }
    if(kind==='evidence' && value)chart(value);
    outcome(kind==='named'?value:null);
  }

  // Possession result from play-by-play, after the steps. Hidden when the clip has no outcome file.
  function outcome(candidate) {
    const box=$('stage-outcome');if(!box)return;
    const card=candidate&&outcomeCard(state.outcomes,candidate.candidate_id);
    box.replaceChildren();box.hidden=!card;if(!card)return;
    const button=node('button','outcome-card');button.type='button';button.disabled=card.seekMs===null;
    button.append(node('span','outcome-label','回合結果'),node('span','outcome-summary',card.summary));
    if(card.time)button.append(node('span','outcome-time',card.time));
    if(card.detail)button.append(node('span','outcome-detail',card.detail));
    button.append(node('span','outcome-source','NBA 逐球紀錄 · 時間精度約 1 秒'));
    if(card.seekMs!==null)button.addEventListener('click',()=>{state.selected=null;seek(card.seekMs);});
    box.append(button);
  }

  function loaded() {
    isLoading=false;
    const counts={named:state.namedPlays?.candidates.length ?? 0,tactics:state.tactics?.candidates.length ?? 0,evidence:state.evidence?.actions.length ?? 0,research:state.clip?.research_annotations?.samples.length ?? 0};
    const labels={named:'戰術辨識',tactics:'持球掩護配合',evidence:'移動數據',research:'研究者動作標註'};
    for(const option of $('analysis-kind').options)option.textContent=`${labels[option.value]} · ${counts[option.value]}`;
    kind=counts.named?'named':counts.tactics?'tactics':counts.evidence?'evidence':counts.research?'research':'named';
    $('analysis-kind').disabled=!state.clip;
    document.querySelector('.inspector').scrollTop=0;
    displayAnalysis();
    workstation?.loaded();
    if(!state.clip) $('analysis-track').replaceChildren(node('span','track-no-data','片段未載入，請從片段庫重新選擇'));
    $('archive-empty').hidden=!!(state.savedReview || state.tacticalReviews);
    $('clip-download').hidden=!state.entry;
    if(state.entry)$('clip-download').href=new URL(state.entry.path,new URL('/data/manifest.json',location.href)).href;
    drawList();
  }

  function frame(index) {
    if(!state.clip || isLoading)return;
    track();
    $('timeline').style.setProperty('--progress',state.cursor/Math.max(1,state.clip.timeline.duration_ms)*100+'%');
    [...$('stage-sequence').children].forEach((b,i)=>{const on=index>=spans[i].start&&index<=spans[i].end;b.setAttribute('aria-pressed',String(on));b.setAttribute('aria-current',String(on));});
    $('current-stage').textContent=spans.find(s=>index>=s.start&&index<=s.end)?.label??'配合區間外';
    $('previous-stage').disabled=!spans.some(s=>s.startMs<state.cursor-1);$('next-stage').disabled=!spans.some(s=>s.startMs>state.cursor+1);
    const selected=state.clip.players.find(p=>p.player_id===state.selected), location=state.clip.frames[index].players.find(p=>p.player_id===state.selected);
    const box=$('selected-player');box.replaceChildren();
    if(selected){box.append(node('strong','',`#${selected.jersey ?? '?'} ${[selected.first_name,selected.last_name].filter(Boolean).join(' ')}`),node('span','',location?`來源位置 x ${location.x.toFixed(1)} · y ${location.y.toFixed(1)} ft`:'此影格缺少球員位置'));}
    else box.textContent='未選取球員';
    const svg=$('speed-chart').querySelector('svg'),line=$('speed-playhead');
    if(svg&&line){const start=Number(svg.dataset.start),end=Number(svg.dataset.end),inside=state.cursor>=start&&state.cursor<=end;line.style.display=inside?'':'none';if(inside){const x=30+(state.cursor-start)/Math.max(1,end-start)*260;line.setAttribute('x1',String(x));line.setAttribute('x2',String(x));}}
  }
  function loading() {
    isLoading=true;
    workstation?.loading();
    trackKey='';spans=[];
    $('analysis-track').replaceChildren(node('span','track-no-data','正在載入片段…'));
    $('stage-sequence').replaceChildren();$('timeline-ruler').replaceChildren();$('current-stage').textContent='';
    if($('stage-outcome')){$('stage-outcome').replaceChildren();$('stage-outcome').hidden=true;}
    $('previous-stage').disabled=true;$('next-stage').disabled=true;
    $('speed-chart').replaceChildren();$('clip-download').hidden=true;$('analysis-kind').disabled=true;
    for(const id of ['named-play-panel','tactics-panel','evidence-panel','research-panel','analysis-empty']) $(id).hidden=true;
  }
  for(const direction of ['previous','next'])$(`${direction}-stage`).addEventListener('click',()=>{const s=direction==='previous'?[...spans].reverse().find(s=>s.startMs<state.cursor-1):spans.find(s=>s.startMs>state.cursor+1);if(s)seek(s.startMs);});
  return {catalog,loaded,loading,frame,filter:entries=>catalogEntries(entries,$('game-select').value,$('clip-kind').value,$('pattern-filter').value),list(entries){listEntries=entries;drawList();}};
}
const namedRoleText = { initiator: "發起者", receiver: "接應者", post_a: "高位 A", post_b: "高位 B", corner_a: "底角 A", corner_b: "底角 B",
  screen_1: "掩護配置 A", screen_2: "掩護配置 B", screen_3: "掩護配置 C", gate_a: "門柱 A", gate_b: "門柱 B", spacer: "其他隊友",
  high_post:"高位策應",low_post:"低位接應",corner:"底角接應",screener:"掩護者",roller:"順下者",back_screener:"第二掩護",
  low_screener:"低位掩護",down_screener:"掩護者",filler:"補位接應",spacer_a:"拉開空間",spacer_b:"拉開空間",spacer_c:"拉開空間" };

const roleColors = ["#305caa", "#007569", "#a54033", "#75479a", "#825610"];
export const ballColor = "#FF7A3D";

export function playRoles(candidate) {
  return new Map(Object.entries(candidate?.roles ?? {}).map(([key, role], i) =>
    [role.player_id, { ...role, label: namedRoleText[key] ?? "隊友", tag: `P${i + 1}`, color: roleColors[i] }]));
}

const screenMetrics = new Set(["screen_gap", "screen_separation", "cross_gap", "down_gap", "ball_screen", "back_screen"]);

export function courtStep(clip, candidate, index) {
  const spans = analysisIntervals(clip, "named", candidate);
  const step = spans.findIndex(span => index >= span.start && index <= span.end);
  if (step < 0) return null;
  const span = spans[step];
  const metrics = span.measurements.filter(metric => metric.kind === "distance");
  return { ...span, metrics: metrics.map(metric => ({
    metric, action: screenMetrics.has(metric.key) ? "screen" : metric.key === "handoff_gap" ? "handoff" : "distance",
    screener: metric.key === "back_screen" ? metric.player_id : metric.other_player_id,
    runner: metric.key === "back_screen" ? null : metric.player_id
  })) };
}
export function shortStageName(pattern, label, index) {
  const chicago = ["低位接應", "下掩護繞出", "手遞手"];
  const short = pattern === "chicago" ? chicago[index] : label.replace(/線索|起始配置|起始/g,"");
  return (["①","②","③","④","⑤"][index] ?? String(index+1)) + short;
}

export function boxesIntersect(a,b) {
  return a.x < b.x+b.w && a.x+a.w > b.x && a.y < b.y+b.h && a.y+a.h > b.y;
}
export function boxCrossesLine(box,{a,b}) {
  let low=0, high=1;
  const dx=b.x-a.x,dy=b.y-a.y;
  for(const [p,q] of [[-dx,a.x-box.x],[dx,box.x+box.w-a.x],[-dy,a.y-box.y],[dy,box.y+box.h-a.y]]){
    if(p===0){if(q<0)return false;continue;}
    const ratio=q/p;
    if(p<0)low=Math.max(low,ratio);else high=Math.min(high,ratio);
    if(low>high)return false;
  }
  return true;
}

export function timelineChip(startMs,nextMs,durationMs) {
  return {left:100*startMs/durationMs,width:100*((nextMs??durationMs)-startMs)/durationMs};
}
export const unmeasuredStepDescriptions = {
  "低位無球接應配置": "{receiver} 在低位站位。",
  "雙高位與雙底角成形": "{post_a} 與 {post_b} 站在高位，{corner_a} 與 {corner_b} 分站底角。",
  "高位接應線索": "{post} 在高位接應。",
  "接應後": "{post} 在高位接應後繼續配合。",
  "發起者離開交會點": "{initiator} 離開高位交會點。",
  "籃下接應與兩側單雙掩護配置": "{receiver} 從籃下準備繞出。",
  "外側接應線索": "{receiver} 移向外側接應。",
  "接應者位於雙人門籃框側": "{receiver} 在 {gate_a} 與 {gate_b} 的靠籃一側。",
  "接應者穿過雙人門": "{receiver} 從 {gate_a} 與 {gate_b} 之間穿過。",
  "底線橫切起始": "{receiver} 在底線附近準備橫切。",
  "原掩護者向外接應": "{low_screener} 移向外側接應。",
  "強側三角與弱側雙人成形": "{initiator}、{corner} 與 {low_post} 在一側形成三角站位。",
  "底角傳入低位線索": "{low_post} 在低位接應 {corner}。",
  "外圍傳切起始配置": "{initiator} 與 {receiver} 在外圍站位，{filler} 準備補位。",
  "第一傳與傳球者切入": "{receiver} 接應，{initiator} 開始切入。",
  "隊友補位接第二傳": "{filler} 補到 {initiator} 先前的位置接應。",
  "第二名傳球者切入": "{receiver} 接著向籃框切入。",
  "外圍發起與高位配置": "{high_post} 在高位站位，{receiver} 留在外圍。",
  "外圍隊友向籃框背切": "{receiver} 從外圍向籃框背切。",
  "近籃接應線索": "{receiver} 到籃框附近接應。",
  "持球掩護接近線索": "{initiator} 與 {roller} 開始靠近。",
  "原掩護者順下": "{roller} 向籃框順下。",
};

// Role map used by step sentences; Horns' high-post receiver comes from its entry measurement.
export function stepRoles(candidate) {
  return {...candidate.roles,post:{player_id:candidate.measurements.find(m=>m.key==="entry_separation")?.other_player_id}};
}

export function stepDescription(clip,candidate,span) {
  const detail=courtStep(clip,candidate,span.start)?.metrics[0];
  const name=id=>clip.players.find(player=>player.player_id===id)?.last_name || id;
  if(!detail){
    const template=unmeasuredStepDescriptions[span.label];
    if(!template)return "";
    const roles=stepRoles(candidate);
    const keys=[...template.matchAll(/\{(\w+)\}/g)].map(([,key])=>key);
    return keys.every(key=>roles[key]?.player_id)?template.replace(/\{(\w+)\}/g,(_,key)=>name(roles[key].player_id)):"";
  }
  const {metric,action}=detail;
  const first=name(metric.player_id),second=name(metric.other_player_id);
  const distance=metric.value.toFixed(2)+" "+metric.unit;
  if(candidate.pattern==="chicago"&&action==="screen")return `${first} 從 ${second} 身旁繞出（相距 ${distance}）`;
  if(action==="screen"&&detail.runner)return `${second} 掩護，${first} 繞出（相距 ${distance}）`;
  if(action==="handoff")return `${first} 與 ${second} 靠近（相距 ${distance}）`;
  return `${first} 與 ${second} 相距 ${distance}`;
}

// Step card sentence without measurement values; values are shown once elsewhere.
export function stepPlainText(clip,c,span) {
  const text=stepDescription(clip,c,span).replace(/（相距 [^）]*）/u,"");
  const plain=/^(.+?) 與 (.+?) 相距 \S+ \S+$/u.exec(text);
  return (plain?`${plain[1]} 與 ${plain[2]} 的相對位置`:text).replace(/[。．]$/u,"");
}

export function placeCourtLabels(requests, markers, routes, bounds) {
  const plans=requests.map(request=>{
    const {x,y}=request.anchor;
    const w=request.text.length*request.fontSize*.55+.3,h=request.fontSize*1.45;
    const offsets=[1,.85,1.2,1.45,1.75].flatMap(reach=>
      Array.from({length:16},(_,i)=>{
        const angle=-Math.PI/2+i*Math.PI/8,distance=request.maxDistance*reach;
        return [Math.cos(angle)*distance,Math.sin(angle)*distance];
      }));
    return offsets.map(([dx,dy])=>({...request,x:x+dx-w/2,y:y+dy-h/2,w,h}))
      .filter(box=>{
        const center={x:box.x+w/2,y:box.y+h/2};
        const ownDistance=Math.hypot(center.x-x,center.y-y);
        return box.x>=bounds.minX&&box.y>=.1&&box.x+w<=bounds.w-.1&&box.y+h<=bounds.h-.1
          &&!markers.some(marker=>boxesIntersect(box,marker))
          &&!routes.some(route=>!route.isTrail&&boxCrossesLine(box,route))
          &&!request.otherPoints.some(p=>Math.hypot(center.x-p.x,center.y-p.y)+.01<ownDistance);
      });
  });
  if(plans.length===2){
    for(const first of plans[0]){
      const second=plans[1].find(box=>!boxesIntersect(first,box));
      if(second)return [first,second];
    }
  }
  return plans.map(boxes=>boxes[0]).filter(Boolean).reduce((placed,box)=>{
    if(!placed.some(other=>boxesIntersect(box,other)))placed.push(box);
    return placed;
  },[]);
}
