// Presentation-only adapters. Source analysis and timestamps remain unchanged.
export const gameKey = entry => entry.source_kind === "video_tracking" ? "video" : /^(\d{10})-/.exec(entry.clip_id)?.[1] ?? "other";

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

export function analysisIntervals(clip, kind, result) {
  if (!clip || !result) return [];
  const last = clip.frames.length - 1;
  const valid = (a, b) => Number.isInteger(a) && Number.isInteger(b) && a >= 0 && b >= a && b <= last;
  let spans = [];
  if (kind === "named") spans = result.stages.map((s, i) => ({ label: s.label,
    start: s.frame_index, end: result.stages[i + 1] ? Math.max(s.frame_index,result.stages[i+1].frame_index-1) : result.range.end_frame_index }));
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
  const gameTitles = new Map([["video","影片追蹤"]]);
  const result = () => kind === "named" ? state.namedPlays?.candidates.find(c => c.candidate_id === state.namedPlayId)
    : kind === "tactics" ? state.tactics?.candidates.find(c => c.candidate_id === state.tacticId)
      : kind === "evidence" ? state.evidence?.actions.find(a => a.evidence_id === state.evidenceId) : null;

  function tab(name, focus = false) {
    for (const b of document.querySelectorAll('[data-tab]')) {
      const selected = b.dataset.tab === name;
      b.setAttribute('aria-selected',String(selected)); b.tabIndex = selected ? 0 : -1;
      $(`inspector-${b.dataset.tab}`).hidden = !selected;
      if (selected && focus) b.focus();
    }
  }
  for (const b of document.querySelectorAll('[data-tab]')) {
    b.addEventListener('click', () => tab(b.dataset.tab));
    b.addEventListener('keydown', e => {
      const names = ['analysis','review','players','quality'], i = names.indexOf(b.dataset.tab);
      if (['ArrowLeft','ArrowRight','Home','End'].includes(e.key)) {
        e.preventDefault(); tab(e.key === 'Home' ? names[0] : e.key === 'End' ? names.at(-1) : names[(i + (e.key === 'ArrowRight' ? 1 : 2)) % 3], true);
      }
    });
  }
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
      top.append(node('span','',e.source_kind === 'video_tracking' ? `影片 ${e.clip_id}` : `事件 ${/-e(\d+)-/.exec(e.clip_id)?.[1] ?? e.clip_id}${segment && Number(segment)>1 ? ` · ${Number(segment)}` : ''}`),node('span','',`${(e.duration_ms/1000).toFixed(1)} s`));
      const period = /\b(?:Q[1-4]|OT\d+)\b/.exec(e.label)?.[0];
      button.append(top,node('span','event-meta',`${period ? period+' · ' : ''}${gameTitles.get(gameKey(e)) ?? gameKey(e)}`));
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
    for (const id of ['pattern-filter','game-select']) {
      const select = $(id), first = select.options[0];
      select.replaceChildren(first);
    }
    for(const [key,count] of Object.entries(state.manifest.named_play_summary?.candidates_by_pattern ?? {})) {
      const option=node('option','',`${patternNames[key] ?? key} · ${count} 處可能配合`); option.value=patternNames[key] ?? key;
      $('pattern-filter').append(option);
    }
    for (const entry of state.manifest.clips) if(!groups.has(gameKey(entry))) groups.set(gameKey(entry),entry);
    for (const [key] of groups) {
      const option = node('option','',key === 'video' ? '影片追蹤' : key === 'other' ? '其他片段' : `比賽 ${key}`); option.value = key; $('game-select').append(option);
    }
    await Promise.allSettled([...groups].map(async ([key,entry]) => {
      if (key === "video") return;
      const clip = await readClip(entry);
      if (token !== metadataToken || String(clip.game?.game_id) !== key) return;
      const home = clip.teams.find(t=>t.side==='home'),away=clip.teams.find(t=>t.side==='visitor');
      gameTitles.set(key,`${away?.abbreviation ?? '客隊'} @ ${home?.abbreviation ?? '主隊'}`);
      const option = [...$('game-select').options].find(o=>o.value===key);
      if (!option) return;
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
    $('timeline-ruler').replaceChildren(...Array.from({length:6},(_,i)=>node('span','',`${(i*state.clip.timeline.duration_ms/5000).toFixed(1)}s`)));
    $('track-title').textContent=({named:'戰術配合步驟',tactics:'掩護配合階段',evidence:'移動數據範圍',research:'研究動作範圍'})[kind];
    $('track-hint').textContent=spans.length?'點選階段跳轉':'此分析項目沒有分段資料';
    if(!spans.length)root.append(node('span','track-no-data','完整軌跡可回放 · 尚無對應分析區間'));
    for(const [i,s] of spans.entries()) {
      const step=node('button','sequence-step');step.type='button';step.title=s.label;step.dataset.frameIndex=String(s.start);
      step.append(node('span','step-number',String(i+1)),node('span','step-label',s.label),node('span','step-time',`${(s.startMs/1000).toFixed(2)}s`));
      step.addEventListener('click',()=>{state.selected=s.playerId??null;seek(s.startMs);});sequence.append(step);
      const b=node('button','track-segment',String(i+1));b.type='button';b.title=`${s.label} · ${(s.startMs/1000).toFixed(2)}–${(s.endMs/1000).toFixed(2)} 秒`;b.setAttribute('aria-label',b.title);b.dataset.frameIndex=String(s.start);
      b.style.left=`${s.startMs/Math.max(1,state.clip.timeline.duration_ms)*100}%`;b.style.width=`${(s.endMs-s.startMs)/Math.max(1,state.clip.timeline.duration_ms)*100}%`;
      b.addEventListener('click',()=>{state.selected=s.playerId ?? null;seek(s.startMs);});root.append(b);
    }
    root.append(node('span','track-playhead'));
    if(kind==='evidence' && value)chart(value);
  }

  function loaded() {
    isLoading=false;
    const counts={named:state.namedPlays?.candidates.length ?? 0,tactics:state.tactics?.candidates.length ?? 0,evidence:state.evidence?.actions.length ?? 0,research:state.clip?.research_annotations?.samples.length ?? 0};
    const labels={named:'戰術辨識',tactics:'持球掩護配合',evidence:'移動數據',research:'研究者動作標註'};
    for(const option of $('analysis-kind').options)option.textContent=`${labels[option.value]} · ${counts[option.value]}`;
    kind=counts.named?'named':counts.tactics?'tactics':counts.evidence?'evidence':counts.research?'research':'named';
    $('analysis-kind').disabled=!state.clip;
    document.querySelector('.inspector-scroll').scrollTop=0;
    displayAnalysis();
    workstation?.loaded();
    if(state.namedReviews || state.tacticalReviews || state.savedReview)tab('review');
    if(!state.clip) $('analysis-track').replaceChildren(node('span','track-no-data','片段未載入，請從片段庫重新選擇'));
    $('archive-empty').hidden=!!(state.savedReview || state.tacticalReviews);
    $('clip-download').hidden=!state.entry;
    if(state.entry)$('clip-download').href=new URL(state.entry.path,new URL('/data/manifest.json',location.href)).href;
    drawList();
  }

  function frame(index) {
    if(!state.clip || isLoading)return;
    track();
    const head=$('analysis-track').querySelector('.track-playhead');if(head)head.style.left=`${state.cursor/Math.max(1,state.clip.timeline.duration_ms)*100}%`;
    [...$('analysis-track').querySelectorAll('button')].forEach((b,i)=>b.setAttribute('aria-current',String(index>=spans[i].start && index<=spans[i].end)));
    [...$('stage-sequence').children].forEach((b,i)=>b.setAttribute('aria-current',String(index>=spans[i].start&&index<=spans[i].end)));
    $('current-stage').textContent=spans.find(s=>index>=s.start&&index<=s.end)?.label??'配合區間外';
    $('previous-stage').disabled=!spans.some(s=>s.startMs<state.cursor-1);$('next-stage').disabled=!spans.some(s=>s.startMs>state.cursor+1);
    const stageButtons=$(kind==='named'?'named-play-stages':'tactics-phases').querySelectorAll('button');
    stageButtons.forEach((b,i)=>b.setAttribute('aria-current',String(!!spans[i] && index>=spans[i].start && index<=spans[i].end)));
    const selected=state.clip.players.find(p=>p.player_id===state.selected), location=state.clip.frames[index].players.find(p=>p.player_id===state.selected);
    const box=$('selected-player');box.replaceChildren();
    if(selected){box.append(node('strong','',selected.identity_kind === 'anonymous_track' ? `ID ${selected.player_id}` : `#${selected.jersey ?? '?'} ${[selected.first_name,selected.last_name].filter(Boolean).join(' ')}`),node('span','',location?`來源位置 x ${location.x.toFixed(1)} · y ${location.y.toFixed(1)} ft`:'此影格缺少球員位置'));}
    else box.textContent='點選球場或名單中的球員，聚焦移動軌跡。';
    const svg=$('speed-chart').querySelector('svg'),line=$('speed-playhead');
    if(svg&&line){const start=Number(svg.dataset.start),end=Number(svg.dataset.end),inside=state.cursor>=start&&state.cursor<=end;line.style.display=inside?'':'none';if(inside){const x=30+(state.cursor-start)/Math.max(1,end-start)*260;line.setAttribute('x1',String(x));line.setAttribute('x2',String(x));}}
  }
  function loading() {
    isLoading=true;
    workstation?.loading();
    trackKey='';spans=[];
    $('analysis-track').replaceChildren(node('span','track-no-data','正在載入片段…'));
    $('stage-sequence').replaceChildren();$('timeline-ruler').replaceChildren();$('current-stage').textContent='';
    $('previous-stage').disabled=true;$('next-stage').disabled=true;
    $('speed-chart').replaceChildren();$('clip-download').hidden=true;$('analysis-kind').disabled=true;
    for(const id of ['named-play-panel','tactics-panel','evidence-panel','research-panel','analysis-empty']) $(id).hidden=true;
  }
  for(const direction of ['previous','next'])$(`${direction}-stage`).addEventListener('click',()=>{const s=direction==='previous'?[...spans].reverse().find(s=>s.startMs<state.cursor-1):spans.find(s=>s.startMs>state.cursor+1);if(s)seek(s.startMs);});
  $('analysis-track').addEventListener('click',e=>{if(e.target.closest('button')||!state.clip)return;const bounds=e.currentTarget.getBoundingClientRect();seek(Math.max(0,Math.min(1,(e.clientX-bounds.left)/bounds.width))*state.clip.timeline.duration_ms);});
  return {catalog,loaded,loading,frame,filter:entries=>catalogEntries(entries,$('game-select').value,$('clip-kind').value,$('pattern-filter').value),list(entries){listEntries=entries;drawList();}};
}
