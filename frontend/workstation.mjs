// Workstation layout and interaction only. No changes to tracking or analysis data.
export function panelBounds(viewportWidth, libraryOpen) {
  const library = libraryOpen ? 264 : 0;
  return {min:320,max:Math.max(320,Math.min(620,viewportWidth-library-526))};
}

export function createWorkstation({state,render}) {
  const $=id=>document.getElementById(id);
  const make=(tag,cls,html='')=>{const e=document.createElement(tag);e.className=cls;e.innerHTML=html;return e;};
  const root=document.querySelector('.workbench'),inspector=document.querySelector('.inspector');
  let width=390,libraryOpen=false;
  try{width=Number(localStorage.getItem('courtside-inspector-width'))||390;}catch{}
  document.body.classList.add('workstation');
  const debug=new URLSearchParams(location.search).get('debug')==='1';
  document.body.classList.toggle('developer-mode',debug);
  document.querySelector('meta[name="color-scheme"]').content='dark';
  const toggle=make('button','library-toggle','<span aria-hidden="true">☰</span> 片段庫');toggle.id='toggle-library';toggle.type='button';toggle.setAttribute('aria-controls','clip-library');
  document.querySelector('.brand').after(toggle);
  const libraryPanel=document.querySelector('.library');
  libraryPanel.id='clip-library';
  const close=make('button','icon-button','‹');close.id='close-library';close.type='button';close.setAttribute('aria-label','收合片段庫');document.querySelector('.library-heading').append(close);
  document.querySelector('.library-heading>p:last-of-type').textContent='選擇比賽與分析片段';
  const controls=document.querySelector('.library-controls'),filters=make('details','library-filters','<summary>篩選與快速跳轉</summary>');
  for(const id of ['clip-kind','pattern-filter']){filters.append(document.querySelector(`label[for="${id}"]`),$(id));}
  filters.append(document.querySelector('.quick-jump'));controls.insertBefore(filters,$('clip-filter-count'));
  const kinds=make('div','library-kinds','<button type="button" data-kind="all">全部</button><button type="button" data-kind="named">戰術片段</button><button type="button" data-kind="review">有解讀</button>');controls.insertBefore(kinds,filters);
  kinds.addEventListener('click',e=>{const b=e.target.closest('[data-kind]');if(b){$('clip-kind').value=b.dataset.kind;$('clip-kind').dispatchEvent(new Event('change'));}});
  $('clip-kind').addEventListener('change',syncFilters);
  function syncFilters(){for(const b of kinds.children)b.setAttribute('aria-pressed',String(b.dataset.kind===$('clip-kind').value));}
  syncFilters();
  const spacer=make('span','header-spacer');toggle.after(spacer);
  const source=make('span','workspace-source','<span class="source-dot"></span> SPORTVU <span>／ 本機工作區</span>');spacer.after(source);
  const frameInfo=make('span','source-frames');frameInfo.append($('frame-counter'));
  const quality=$('inspector-quality');
  const advanced=make('details','advanced-data','<summary>進階資料與匯出</summary><p>原始格式與開發資訊，供查核或交給其他分析工具。</p><div id="advanced-links" class="advanced-links"></div>');
  quality.prepend(advanced);
  $('advanced-links').append(frameInfo);
  for(const id of ['clip-download','named-play-download','tactics-download','evidence-download','tactical-review-download','tactical-packet-download','saved-review-download']){const a=$(id);a.hidden=true;$('advanced-links').append(a);}
  // Keep the existing clocks, controls and canvas; change their placement.
  document.querySelector('.match-bar').append(document.querySelector('.game-clock'));
  document.querySelector('.court-panel>.panel-heading').classList.add('sr-only');
  const viewOptions=make('details','view-options','<summary>檢視設定 <span aria-hidden="true">⌄</span></summary><div class="view-options-body"></div>');
  const flip=$('flip-y').closest('label'),trail=$('trail-window').closest('label');viewOptions.lastElementChild.append(flip,trail);
  document.querySelector('.view-toolbar').append(viewOptions);
  document.querySelector('.court-caption').classList.add('sr-only');
  $('inspector-analysis').prepend($('named-llm-dialog'));
  const developerTools=$('ai-developer-tools');
  advanced.append(developerTools);developerTools.hidden=!debug;
  $('advanced-links').append($('download-named-prompt'),$('download-named-packet'),$('named-input-size'));
  for(const id of ['download-named-prompt','download-named-packet','named-input-size'])$(id).hidden=true;
  const archive=$('archive-dialog'),legacy=make('details','legacy-reports','<summary>其他已儲存解讀與選用服務</summary>');
  for(const id of ['archive-empty','tactical-review-panel','saved-review-panel'])legacy.append($(id));
  legacy.append(archive.querySelector('.cloud-review'));quality.append(legacy);
  $('open-archive').textContent='分析報告';
  $('open-archive').addEventListener('click',()=>{
    legacy.closest('.round8-advanced').open=true;legacy.open=true;legacy.scrollIntoView({block:'nearest'});
  });
  const resize=make('div','panel-resizer','');resize.id='inspector-resizer';resize.setAttribute('role','separator');resize.setAttribute('aria-orientation','vertical');resize.setAttribute('aria-label','調整分析面板寬度');resize.tabIndex=0;inspector.before(resize);
  function applyWidth(value=width){const bounds=panelBounds(window.innerWidth,libraryOpen);width=Math.min(bounds.max,Math.max(bounds.min,value));root.style.setProperty('--inspector-width',`${width}px`);resize.setAttribute('aria-valuemin',String(bounds.min));resize.setAttribute('aria-valuemax',String(bounds.max));resize.setAttribute('aria-valuenow',String(Math.round(width)));}
  function persist(){try{localStorage.setItem('courtside-inspector-width',String(width));}catch{}}
  function library(enabled){libraryOpen=enabled;document.body.classList.toggle('library-open',enabled);toggle.setAttribute('aria-expanded',String(enabled));toggle.setAttribute('aria-pressed',String(enabled));libraryPanel.inert=!enabled;libraryPanel.hidden=!enabled;applyWidth();render();}
  toggle.addEventListener('click',()=>library(!libraryOpen));close.addEventListener('click',()=>{library(false);toggle.focus();});
  document.addEventListener('click',event=>{
    if(!libraryOpen)return;
    const path=event.composedPath();
    if(path.includes(libraryPanel)||path.includes(toggle))return;
    const restoreFocus=libraryPanel.contains(document.activeElement);
    library(false);
    if(restoreFocus)toggle.focus();
  });
  let dragging=false;
  resize.addEventListener('pointerdown',e=>{if(e.button!==0)return;dragging=true;resize.setPointerCapture(e.pointerId);document.body.classList.add('resizing');e.preventDefault();});
  resize.addEventListener('pointermove',e=>{if(dragging)applyWidth(window.innerWidth-e.clientX);});
  const stop=()=>{dragging=false;document.body.classList.remove('resizing');persist();};resize.addEventListener('pointerup',stop);resize.addEventListener('pointercancel',stop);resize.addEventListener('lostpointercapture',stop);
  resize.addEventListener('keydown',e=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();applyWidth(e.key==='Home'?390:e.key==='End'?panelBounds(innerWidth,libraryOpen).max:width+(e.key==='ArrowLeft'?24:-24));persist();}});
  resize.addEventListener('dblclick',()=>{applyWidth(390);persist();});window.addEventListener('resize',()=>applyWidth());
  const transport=document.querySelector('.transport');
  const clocks=document.querySelector('.timeline-labels');document.querySelector('.transport-controls').append(clocks);
  const sequence=make('div','stage-sequence');sequence.id='stage-sequence';sequence.setAttribute('aria-label','依順序選擇配合步驟');document.querySelector('.scrubber').before(sequence);
  const ruler=make('div','timeline-ruler');ruler.id='timeline-ruler';document.querySelector('.scrubber').before(ruler);
  const navigation=make('div','stage-navigation','<button type="button" id="previous-stage" aria-label="上一個配合步驟">‹ 上一步</button><button type="button" id="next-stage" aria-label="下一個配合步驟">下一步 ›</button>');transport.querySelector('.transport-controls').append(navigation);
  const follow=make('span','current-stage');follow.id='current-stage';document.querySelector('.track-heading').append(follow);
  $('frame-counter').hidden=false;
  const help=$('help-dialog');help.querySelector('h2').textContent='開始分析一段配合';
  help.querySelector('.help-steps').innerHTML='<li><strong>選片段</strong><p>點「片段庫」選比賽或搜尋事件。點片段庫外側即可收合。</p></li><li><strong>看配合</strong><p>點步驟卡或拖曳時間軸跳轉。空白鍵播放，左右方向鍵逐格移動。</p></li><li><strong>使用 AI 解讀</strong><p>點快捷問題或輸入自訂問題。點回答裡的秒數可跳回對應畫面。</p></li>';
  library(innerWidth>=1700);
  return {syncFilters,loading(){for(const a of $('advanced-links').querySelectorAll('a')){a.hidden=true;a.removeAttribute('href');}},loaded(){for(const a of $('advanced-links').querySelectorAll('a'))a.hidden=!a.getAttribute('href');syncFilters();},frame(index){
    for(const b of document.querySelectorAll('#named-review-content [data-frame-index]'))b.setAttribute('aria-current',String(Number(b.dataset.frameIndex)===index));
  }};
}
import {courtStep, playRoles, analysisIntervals, placeCourtLabels} from "./workbench.mjs";
import {trailSegments} from "./model.mjs";

const MIN_STEP_TRAIL_MS=1500;

export function s2View(point, side) {
  return {x: point.y + 2, y: 39 - (side === "right" ? 94 - point.x : point.x)};
}

export function s2Focus(clip,candidate,index) {
  const step=courtStep(clip,candidate,index);
  return {step, ids:new Set(step?.metrics.flatMap(({metric})=>[metric.player_id,metric.other_player_id]).filter(Boolean) ?? [])};
}

export function renderS2(state,index,seek) {
  const $=id=>document.getElementById(id);
  const c=state.namedPlays?.candidates.find(v=>v.candidate_id===state.namedPlayId);
  const root=$("s2-svg");
  if(!root)return false;
  root.toggleAttribute("hidden",!c);$("court").hidden=!!c;
  $("stage-pending").hidden=!c;
  if(!c){
    $("stage-kicker").textContent=state.clip?.source_video?"影片軌跡回放":"球場回放";
    $("stage-title").textContent=$("match-title").textContent;
    $("stage-subtitle").textContent=state.clip?.source_video?"匿名追蹤 · 進攻方向未確認":"";
    $("s2-breadcrumb").textContent=$("match-title").textContent;
    $("s2-date").textContent=state.clip?.source_video?"影片 · Exporter V2":"SportVU 追蹤";
    return false;
  }
  const clip=state.clip, frame=clip.frames[index],roles=playRoles(c);
  const {step,ids}=s2Focus(clip,c,index), spans=analysisIntervals(clip,"named",c);
  const stageIndex=spans.findIndex(s=>s.start===step?.start),next=spans[stageIndex+1];
  const half=$("half-court").checked, side=c.direction.basket_side;
  const viewport=root.getBoundingClientRect();
  const pixelsPerFoot=Math.max(1,Math.min(viewport.width/(half?54:98),viewport.height/(half?41:54)));
  const markerRadius=Math.max(.85,(half?14:10)/pixelsPerFoot),labelSize=Math.max(.8,12/pixelsPerFoot);
  root.style.setProperty("--svg-label-size",labelSize+"px");
  root.style.setProperty("--svg-number-size",Math.max(.65,11/pixelsPerFoot)+"px");
  const map=p=>half?s2View(p,side):{x:p.x+2,y:p.y+2};
  root.setAttribute("preserveAspectRatio","xMidYMid meet");
  root.setAttribute("viewBox",half?"0 0 54 41":"0 0 98 54");
  root.setAttribute("aria-label",c.name+" · "+(step?.label ?? "配合區間外")+" · "+(frame.t_ms/1000).toFixed(2)+" 秒");
  root.replaceChildren();
  const add=(tag,attrs={},text,parent=root)=>{
    const e=document.createElementNS("http://www.w3.org/2000/svg",tag);
    for(const [k,v] of Object.entries(attrs))e.setAttribute(k,String(v));
    if(text!==undefined)e.textContent=text;parent.append(e);return e;
  };
  const group=add("g",{class:"s2-annotations"});
  const courtGroup=add("g",{class:"court-lines",transform:half?(side==="right"?"matrix(0 1 1 0 2 -55)":"matrix(0 -1 1 0 2 39)"):"translate(2 2)"});
  for(const item of courtGeometry()){
    const parent=item.mirror?add("g",{transform:"translate(94 0) scale(-1 1)"},undefined,courtGroup):courtGroup;
    add(item.tag,{fill:"none",stroke:"var(--court-line)","stroke-width":.18,"stroke-opacity":1,...item.attrs,"data-court-feature":item.kind,"data-side":item.side??"center"},undefined,parent);
  }
  root.append(group);
  const layers={};
  for(const name of S2_LAYER_ORDER)layers[name]=add("g",{"data-layer":name},undefined,group);
  const displayPoints=displayPlayerPoints(frame,c.offense_team_id,markerRadius);

  const at=id=>frame.players.find(p=>p.player_id===id);
  const visible=displayPoints.filter(p=>!$("hide-defense").checked||p.team_id===c.offense_team_id);
  const activePoints=visible.map(p=>({...map(p),id:p.player_id}));
  const showNames=$("show-names").checked, showTrails=$("show-trails").checked;
  const layout=s2LabelLayout(clip,c,index,{width:viewport.width,height:viewport.height,half,showNames,
    hideDefense:$("hide-defense").checked,selected:state.selected,showTrails});
  const tooltip=$("court-distance-tooltip");
  tooltip.hidden=true;
  const defs=add("defs"),mask=add("mask",{id:"trail-label-mask",maskUnits:"userSpaceOnUse"},undefined,defs);
  add("rect",{x:0,y:0,width:98,height:54,fill:"white"},undefined,mask);
  for(const box of layout.labels)add("rect",{x:box.x-.2,y:box.y-.2,width:box.w+.4,height:box.h+.4,fill:"black"},undefined,mask);
  const trailGroup=add("g",{mask:"url(#trail-label-mask)"},undefined,layers.trails);
  for(const line of layout.trailLines){
    add("line",{"data-trail-player":line.playerId,x1:line.a.x,y1:line.a.y,x2:line.b.x,y2:line.b.y,
      stroke:"var(--accent)","stroke-width":.2,opacity:line.opacity},undefined,trailGroup);
  }
  for(const line of courtScreenLines(clip,c,index,map,markerRadius))add("line",{class:"screen-mark",x1:line.a.x,y1:line.a.y,x2:line.b.x,y2:line.b.y,stroke:"var(--accent)","stroke-width":.35,"stroke-linecap":"round"},undefined,layers.geometry);
  for(const {metric} of step?.metrics??[]){
    if(!at(metric.player_id)||!at(metric.other_player_id))continue;
    const a=map(at(metric.player_id)), b=map(at(metric.other_player_id));
    const caption=metric.value.toFixed(2)+" "+metric.unit+" · "+(clip.frames[metric.end_frame_index].t_ms/1000).toFixed(2)+"s";
    const endpoints={x1:a.x,y1:a.y,x2:b.x,y2:b.y};
    add("line",{...endpoints,stroke:"var(--accent)","stroke-width":.12,"stroke-dasharray":".25 .25"},undefined,layers.geometry);
    const hit=add("line",{...endpoints,class:"distance-hit",stroke:"transparent","stroke-width":12/pixelsPerFoot,
      "pointer-events":"stroke",tabindex:0,"aria-label":caption},undefined,layers.labels);
    const show=()=>{
      const anchor=hit.getBoundingClientRect(),wrap=root.getBoundingClientRect();
      tooltip.textContent=caption;
      tooltip.style.left=(anchor.left+anchor.width/2-wrap.left)+"px";
      tooltip.style.top=(anchor.top-wrap.top-8)+"px";
      tooltip.hidden=false;
    };
    hit.onpointerenter=hit.onfocus=show;
    hit.onpointerleave=hit.onblur=()=>{tooltip.hidden=true;};
    hit.onclick=e=>e.stopPropagation();
  }
  if(next&&stageIndex>=0){
    const targetMetric=courtStep(clip,c,next.start)?.metrics[0]?.metric;
    const source=step?.metrics[0]?.runner;
    const target=targetMetric&&[targetMetric.player_id,targetMetric.other_player_id].find(id=>id!==source);
    if(source&&at(source)&&at(target)){
      const a=map(at(source)),b=map(clip.frames[next.start].players.find(p=>p.player_id===target)??at(target));
      add("path",{d:`M ${a.x} ${a.y} L ${b.x} ${b.y}`,stroke:"var(--accent)",fill:"none","stroke-width":.14,"stroke-dasharray":".45 .35"},undefined,layers.geometry);
      const angle=Math.atan2(b.y-a.y,b.x-a.x);
      add("path",{d:`M ${b.x} ${b.y} l ${-Math.cos(angle-.5)} ${-Math.sin(angle-.5)} M ${b.x} ${b.y} l ${-Math.cos(angle+.5)} ${-Math.sin(angle+.5)}`,stroke:"var(--accent)","stroke-width":.14},undefined,layers.geometry);
      add("path",{class:"next-target",d:`M ${b.x} ${b.y-.7} l .7 .7 -.7 .7 -.7 -.7 Z`,fill:"var(--accent)",opacity:.25,stroke:"var(--accent)","stroke-width":.1},undefined,layers.geometry);

    }
  }
  for(const p of visible){
    const q=map(p);
    if(half&&(q.y<0||q.y>41))continue;
    const offense=p.team_id===c.offense_team_id,active=ids.has(p.player_id);
    const selected=state.selected===p.player_id;
    const playerLayer=offense?(active||selected?layers.actors:layers.offense):layers.defense;
    const radius=offense?markerRadius:markerRadius*.65;
    const player=add("g",{class:offense?"offense-player":"defense-player"},undefined,playerLayer);
    if(active||selected)add("circle",{cx:q.x,cy:q.y,r:radius+.4,fill:"var(--accent)",opacity:.2},undefined,player);
    if(selected)add("circle",{cx:q.x,cy:q.y,r:radius+.55,fill:"none",stroke:"var(--accent)","stroke-width":.14},undefined,player);
    add("circle",{class:"player-marker","data-player-id":p.player_id,cx:q.x,cy:q.y,r:radius,
      fill:offense?(active?"var(--accent)":"var(--text)"):"none",stroke:offense?"none":"var(--muted)",
      "stroke-width":1.2/pixelsPerFoot,opacity:offense||selected?1:.35},undefined,player);
    const meta=clip.players.find(v=>v.player_id===p.player_id);
    add("text",{x:q.x,y:q.y+3.6/pixelsPerFoot,"text-anchor":"middle",
      class:offense?"jersey-text":"jersey-text defense-number",fill:offense?"var(--on-accent)":"var(--text)"},
      meta?.jersey??"",player);
  }
  for(const box of layout.labels){
    const name=add("text",{x:box.x+box.w/2,y:box.y+box.h*.7,"text-anchor":"middle",class:"actor-label",
      "data-player-id":box.playerId},box.text,layers.labels);
    name.style.setProperty("font-size",box.fontSize+"px");
  }
  const ball=ballDisplayPoint(frame,displayPoints,markerRadius,Math.max(.31,4/pixelsPerFoot));
  if(ball){const p=map(ball);add("circle",{class:"ball-marker","data-owner-id":ball.ownerId??"",cx:p.x,cy:p.y,r:ball.r,fill:"var(--ball)",stroke:"var(--bg)","stroke-width":1/pixelsPerFoot},undefined,layers.ball);}
  root.onclick=e=>{
    const rect=root.getBoundingClientRect(),width=half?54:98,height=half?41:54,scale=Math.min(rect.width/width,rect.height/height);
    const x=(e.clientX-rect.left-(rect.width-width*scale)/2)/scale,y=(e.clientY-rect.top-(rect.height-height*scale)/2)/scale;
    const nearest=activePoints.sort((a,b)=>Math.hypot(a.x-x,a.y-y)-Math.hypot(b.x-x,b.y-y))[0];
    state.selected=nearest&&Math.hypot(nearest.x-x,nearest.y-y)<1.5?nearest.id:null;
    root.focus();
    renderS2(state,index,seek);
  };
  $("stage-kicker").textContent="戰術辨識 · "+(state.namedPlays.candidates.indexOf(c)+1)+" / "+state.namedPlays.candidates.length;
  $("stage-title").textContent=c.name;
  $("stage-subtitle").textContent=c.variant.startsWith(c.name)?c.variant.slice(c.name.length).trim():c.variant;
  const badge=$("stage-pending"),chicago=c.pattern==="chicago";
  const badgeText=chicago?"掩護與交接需核對":"需影片核對";
  if(badge.textContent!==badgeText){
    badge.textContent=badgeText;
    badge.title=chicago?"跑位和間距可由追蹤資料核對。掩護有沒有擋到人、球是不是手遞手交接，需看原片。":"依球員的跑位和間距比對，完整動作需看影片核對。";
  }

  $("s2-breadcrumb").textContent=$("match-title").textContent+" · event "+clip.source_event.event_id;
  $("s2-date").textContent=$("match-description").textContent.split(" · ")[0]+" · SportVU 追蹤";
  for(const b of $("named-play-roles").children){b.classList.toggle("is-actor",ids.has(b.dataset.playerId));b.setAttribute("aria-pressed",String(b.dataset.playerId===state.selected));}
  for(const selection of viewSelection(half))document.querySelector(`[data-view-half="${selection.half}"]`).setAttribute("aria-pressed",String(selection.pressed));
  return true;
}
export function setupS2({state,render}) {
  const $=id=>document.getElementById(id),node=(tag,cls,text)=>{const e=document.createElement(tag);e.className=cls;if(text)e.textContent=text;return e;};
  document.body.classList.add("s2-design");
  $("analysis-track").removeAttribute("aria-hidden");
  const workspace=document.querySelector(".replay-workspace"),panel=document.querySelector(".court-panel"),wrap=document.querySelector(".court-wrap");
  const heading=node("div","s2-title-row");
  const title=node("div","");title.innerHTML='<p id="stage-kicker"></p><div class="s2-title"><h1 id="stage-title"></h1><span id="stage-pending" class="pending-badge" tabindex="0"></span></div><p id="stage-subtitle"></p>';
  heading.append(title);workspace.prepend(heading);
  const tools=node("div","s2-tools");
  const display=node("details","s2-display");
  const options=node("div","s2-display-options");
  display.append(node("summary","","顯示"),options);
  $("show-names").checked=true;
  options.append($("show-trails").closest("label"),$("show-names").closest("label"));
  const defense=node("input","");defense.type="checkbox";defense.id="hide-defense";defense.onchange=render;
  const defenseOption=node("label","","隱藏防守");defenseOption.prepend(defense);
  const range=$("trail-window").closest("label");
  range.firstChild.textContent="軌跡範圍 ";
  options.append(defenseOption,range);
  tools.append(display);
  const views=node("div","segmented");
  for(const [value,label] of [[true,"半場"],[false,"全場"]]){
    const b=node("button","",label);b.type="button";b.dataset.viewHalf=String(value);b.onclick=()=>{$("half-court").checked=value;render();};views.append(b);
  }
  tools.append(views);heading.append(tools);
  const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");svg.id="s2-svg";svg.setAttribute("role","img");svg.setAttribute("aria-label","球場與戰術步驟");svg.setAttribute("hidden","");svg.setAttribute("tabindex","0");
  svg.addEventListener("keydown",e=>{if(e.code==="Space"){e.preventDefault();$("play").click();}if(e.key==="ArrowLeft"||e.key==="ArrowRight"){e.preventDefault();$(e.key==="ArrowLeft"?"previous":"next").click();}});wrap.append(svg);
  const tip=node("div","court-distance-tooltip");tip.id="court-distance-tooltip";tip.hidden=true;
  tip.setAttribute("role","tooltip");
  const key=node("details","court-key");
  const keyButton=node("summary","","?");keyButton.setAttribute("aria-label","球場圖例");
  const legend=node("div","s2-legend");
  legend.innerHTML='<span><i class="attack"></i>進攻</span><span><i class="defense"></i>防守</span><span><i class="ball"></i>球</span><span><i class="screen"></i>掩護</span><span><i class="route"></i>下一步路線</span>';
  key.append(keyButton,legend);
  wrap.append(tip,key);
  workspace.append(panel,document.querySelector(".transport"));
  const crumb=node("span","s2-crumb");crumb.id="s2-breadcrumb";$("toggle-library").after(crumb);
  const date=node("span","s2-date");date.id="s2-date";
  const top=document.querySelector(".topbar");top.append(date,document.querySelector(".game-clock"));
  const analysis=$("inspector-analysis");
  const roles=node("details","role-disclosure");
  const roleSummary=node("summary","","五人角色");
  roles.append(roleSummary,$("named-play-roles"));
  const roster=$("inspector-players");
  roster.removeAttribute("role");roster.removeAttribute("aria-labelledby");roster.hidden=false;
  const rosterDetails=node("details","roster-disclosure");
  rosterDetails.append(node("summary","","場上球員"),roster);
  roles.append(rosterDetails);
  const advanced=node("details","round8-advanced");
  const quality=$("inspector-quality");
  quality.removeAttribute("role");quality.removeAttribute("aria-labelledby");quality.hidden=false;
  quality.prepend(document.querySelector(".analysis-picker"),$("named-play-select").closest("label"));
  advanced.append(node("summary","","進階資料"),quality);
  analysis.append(roles,advanced);
  const speeds=node("div","segmented speed-segments");
  for(const value of [.5,1,2]){const b=node("button","",value+"×");b.type="button";b.setAttribute("aria-pressed",String(Number($("speed").value)===value));b.onclick=()=>{$("speed").value=String(value);$("speed").dispatchEvent(new Event("change"));for(const v of speeds.children)v.setAttribute("aria-pressed",String(v===b));};speeds.append(b);}
  document.querySelector(".scrubber").after($("timeline-ruler"));
  const transport=document.querySelector(".transport-controls");
  const controls=node("div","s2-play-controls");controls.append($("reset"),$("previous-stage"),$("play"),$("next-stage"),document.querySelector(".timeline-labels"));transport.prepend(controls);transport.append(speeds);
  $("reset").setAttribute("aria-label","從頭播放");$("reset").onclick=()=>{document.querySelector("#timeline").value="0";$("timeline").dispatchEvent(new Event("input"));if(!state.playing)$("play").click();};
}
export function s2LabelLayout(clip,c,index,{width,height,half=true,showNames=true,hideDefense=false,selected=null,showTrails=true}) {
  const {step,ids}=s2Focus(clip,c,index),roles=playRoles(c),frame=clip.frames[index];
  const map=p=>half?s2View(p,c.direction.basket_side):{x:p.x+2,y:p.y+2};
  const scale=Math.max(1,Math.min(width/(half?54:98),height/(half?41:54)));
  const radius=Math.max(.85,(half?14:10)/scale),fontSize=Math.max(.8,12/scale);
  const displayed=displayPlayerPoints(frame,c.offense_team_id,radius);
  const visible=displayed.filter(p=>(!hideDefense||p.team_id===c.offense_team_id)&&(!half||map(p).y>=0&&map(p).y<=41));
  const markers=visible.map(p=>{
    const q=map(p),r=(p.team_id===c.offense_team_id?radius:radius*.65)+(p.player_id===selected?.5:ids.has(p.player_id)?.35:0)+.1;
    return {x:q.x-r,y:q.y-r,w:2*r,h:2*r,playerId:p.player_id};
  });
  const trailLines=showTrails?courtTrailLines(clip,c,index,map):[];
  const routes=[...courtScreenLines(clip,c,index,map,radius),...trailLines],requests=[];
  const spans=analysisIntervals(clip,"named",c),i=spans.findIndex(s=>s.start===step?.start),next=spans[i+1];
  const at=id=>frame.players.find(p=>p.player_id===id);
  if(next&&i>=0){
    const metric=courtStep(clip,c,next.start)?.metrics[0]?.metric,source=step?.metrics[0]?.runner;
    const target=metric&&[metric.player_id,metric.other_player_id].find(id=>id!==source);
    if(at(source)&&at(target)){
      const a=map(at(source)),b=map(clip.frames[next.start].players.find(p=>p.player_id===target)??at(target));
      routes.push({a,b});
    }
  }
  for(const p of visible){
    if(!showNames||!ids.has(p.player_id)||requests.length===2)continue;
    const meta=clip.players.find(v=>v.player_id===p.player_id);
    requests.push({text:courtPlayerName(meta,roles.get(p.player_id)?.player_name??""),cls:"actor-label",
      isName:true,fontSize:meta?.last_name?.length>8?10.5/scale:fontSize,maxDistance:28/scale,
      otherPoints:visible.filter(v=>v.player_id!==p.player_id).map(map),radius,playerId:p.player_id,anchor:map(p)});
  }
  const viewWidth=half?54:98,padding=Math.max(0,(width/scale-viewWidth)/2);
  return {labels:placeCourtLabels(requests,markers,routes,{minX:-padding+.1,w:viewWidth+padding,h:half?41:54}),markers,routes,requests,trailLines};
}

export function courtPlayerName(meta,fallback) {
  return meta?.last_name??fallback;
}
export function courtGeometry() {
  const join=5.25+Math.sqrt(23.75**2-22**2);
  const geometry=[
    {kind:"boundary",tag:"rect",attrs:{x:0,y:0,width:94,height:50,fill:"var(--court)"},bounds:{x:0,y:0,w:94,h:50}},
    {kind:"midline",tag:"path",attrs:{d:"M 47 0 V 50"},bounds:{x:47,y:0,w:0,h:50}},
    {kind:"center-circle",tag:"circle",attrs:{cx:47,cy:25,r:6},bounds:{x:41,y:19,w:12,h:12}},
    {kind:"center-circle",tag:"circle",attrs:{cx:47,cy:25,r:2},bounds:{x:45,y:23,w:4,h:4}}
  ];
  for(const side of ["left","right"]){
    const mirror=side==="right";
    for(const item of [
      {kind:"three-point",tag:"path",attrs:{d:`M 0 3 L ${join} 3 A 23.75 23.75 0 0 1 ${join} 47 L 0 47`},bounds:{x:0,y:3,w:29,h:44}},
      {kind:"paint",tag:"rect",attrs:{x:0,y:17,width:19,height:16,fill:"var(--paint)"},bounds:{x:0,y:17,w:19,h:16}},
      {kind:"free-throw",tag:"circle",attrs:{cx:19,cy:25,r:6},bounds:{x:13,y:19,w:12,h:12}},
      {kind:"restricted",tag:"path",attrs:{d:"M 5.25 21 A 4 4 0 0 1 5.25 29"},bounds:{x:5.25,y:21,w:4,h:8}},
      {kind:"backboard",tag:"path",attrs:{d:"M 4 22 V 28"},bounds:{x:4,y:22,w:0,h:6}},
      {kind:"rim",tag:"circle",attrs:{cx:5.25,cy:25,r:.75,stroke:"var(--rim)"},bounds:{x:4.5,y:24.25,w:1.5,h:1.5}}
    ])geometry.push({...item,side,mirror,displayBounds:mirror?{...item.bounds,x:94-item.bounds.x-item.bounds.w}:item.bounds});
  }
  return geometry;
}

export function courtScreenLines(clip,c,index,map,radius) {
  const {step}=s2Focus(clip,c,index),frame=clip.frames[index],lines=[];
  const at=id=>frame.players.find(p=>p.player_id===id);
  for(const {metric,action,screener} of step?.metrics??[]){
    if(action!=="screen"||!at(screener)||!at(metric.player_id))continue;
    const p=map(at(screener)),other=map(at(metric.player_id));
    const defender=frame.players.filter(v=>v.team_id!==c.offense_team_id).sort((a,b)=>Math.hypot(a.x-at(screener).x,a.y-at(screener).y)-Math.hypot(b.x-at(screener).x,b.y-at(screener).y))[0];
    const target=defender?map(defender):other,base=Math.atan2(target.y-p.y,target.x-p.x);
    const options=[0,Math.PI/4,-Math.PI/4,Math.PI/2,-Math.PI/2,3*Math.PI/4,-3*Math.PI/4,Math.PI].map(offset=>{
      const angle=base+offset,center={x:p.x+Math.cos(angle)*(radius+2.2),y:p.y+Math.sin(angle)*(radius+2.2)};
      return [
        {a:{x:center.x-Math.sin(angle)*.8,y:center.y+Math.cos(angle)*.8},b:{x:center.x+Math.sin(angle)*.8,y:center.y-Math.cos(angle)*.8}},
        {a:center,b:{x:center.x-Math.cos(angle)*.6,y:center.y-Math.sin(angle)*.6}}
      ];
    });
    const clear=options.find(segments=>segments.every(({a,b})=>frame.players.every(player=>{
      const q=map(player),dx=b.x-a.x,dy=b.y-a.y,t=Math.max(0,Math.min(1,((q.x-a.x)*dx+(q.y-a.y)*dy)/(dx*dx+dy*dy)));
      return Math.hypot(q.x-a.x-t*dx,q.y-a.y-t*dy)>radius+.55;
    })));
    if(clear)lines.push(...clear);
  }
  return lines;
}
export function courtTrailLines(clip,c,index,map) {
  const {step,ids}=s2Focus(clip,c,index),lines=[];
  if(!step||!ids.size)return lines;
  const now=clip.frames[index].t_ms;
  const start=Math.max(clip.frames[0].t_ms,Math.min(step.startMs,now-MIN_STEP_TRAIL_MS));
  const duration=now-start;
  if(!duration)return lines;
  for(const track of clip.trajectories){
    if(track.entity_type!=="player"||!ids.has(track.entity_id))continue;
    const paths=trailSegments(clip,track,index,duration).filter(path=>path.length>1);
    if(!paths.length)continue;
    const oldest=clip.frames[paths[0][1].frame_index].t_ms;
    for(const path of paths){
      for(let i=1;i<path.length;i++){
        const previous=path[i-1],point=path[i];
        const time=clip.frames[point.frame_index].t_ms;
        const opacity=time===now?1:.15+.85*(time-oldest)/(now-oldest);
        lines.push({isTrail:true,a:map(previous),b:map(point),opacity,
          playerId:track.entity_id,startFrame:previous.frame_index,endFrame:point.frame_index});
      }
    }
  }
  return lines;
}
export const S2_LAYER_ORDER=["trails","geometry","defense","offense","actors","ball","labels"];
export function displayPlayerPoints(frame,offenseTeamId,radius) {
  const offense=frame.players.filter(p=>p.team_id===offenseTeamId);
  return frame.players.map(p=>{
    if(p.team_id===offenseTeamId)return {...p};
    const nearest=[...offense].sort((a,b)=>Math.hypot(a.x-p.x,a.y-p.y)-Math.hypot(b.x-p.x,b.y-p.y))[0];
    if(!nearest)return {...p};
    const dx=p.x-nearest.x,dy=p.y-nearest.y,d=Math.hypot(dx,dy);
    const move=Math.min(.3,Math.max(0,radius*2-d));
    return {...p,x:p.x+(d?dx/d:1)*move,y:p.y+(d?dy/d:0)*move};
  });
}
export function ballDisplayPoint(frame,points,markerRadius,ballRadius) {
  if(!frame.ball)return null;
  const nearest=[...frame.players].sort((a,b)=>Math.hypot(a.x-frame.ball.x,a.y-frame.ball.y)-Math.hypot(b.x-frame.ball.x,b.y-frame.ball.y))[0];
  if(!nearest)return {...frame.ball,r:ballRadius};
  const owner=points.find(p=>p.player_id===nearest.player_id);
  const dx=frame.ball.x-nearest.x,dy=frame.ball.y-nearest.y,d=Math.hypot(dx,dy);
  return {x:owner.x+(d?dx/d:1)*(markerRadius+ballRadius),y:owner.y+(d?dy/d:0)*(markerRadius+ballRadius),r:ballRadius,ownerId:owner.player_id};
}
export function viewSelection(half) {return [{half:true,pressed:half},{half:false,pressed:!half}];}
