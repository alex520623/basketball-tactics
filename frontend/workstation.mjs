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
  const outcome=make('div','stage-outcome');outcome.id='stage-outcome';outcome.hidden=true;sequence.after(outcome);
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
import {courtStep, playRoles, analysisIntervals, placeCourtLabels, stepPlainText} from "./workbench.mjs";
import {trailSegments} from "./model.mjs";
import {passOptions, nearestHolderFrame, optionFacts} from "./pass-options.mjs";

const MIN_STEP_TRAIL_MS=1500;

export function s2View(point, side) {
  return {x: point.y + 2, y: 39 - (side === "right" ? 94 - point.x : point.x)};
}

export function s2Focus(clip,candidate,index) {
  const step=courtStep(clip,candidate,index);
  return {step, ids:new Set(step?.metrics.flatMap(({metric})=>[metric.player_id,metric.other_player_id]).filter(Boolean) ?? [])};
}

const canAnimate=()=>typeof window!=="undefined"&&typeof window.setTimeout==="function"&&typeof window.requestAnimationFrame==="function";

function stepPair(detail) {
  const runner=detail.runner??detail.metric.player_id;
  return [runner,[detail.metric.player_id,detail.metric.other_player_id].find(id=>id!==runner)].filter(Boolean);
}

// Per-step court annotations derived only from source positions at the step key frames.
export function stepScene(clip,c,index) {
  const spans=analysisIntervals(clip,"named",c);
  const stepIndex=spans.findIndex(s=>index>=s.start&&index<=s.end);
  const scene={stepIndex,span:spans[stepIndex]??null,count:spans.length,actors:[],trails:[],marks:[]};
  if(stepIndex<0)return scene;
  const span=spans[stepIndex],next=spans[stepIndex+1];
  const pos=(frame,id)=>{const p=clip.frames[frame]?.players.find(v=>v.player_id===id);return p?{x:p.x,y:p.y}:null;};
  const middle=(frame,[a,b])=>{const p=pos(frame,a),q=pos(frame,b);return p&&q?{x:(p.x+q.x)/2,y:(p.y+q.y)/2}:null;};
  const detail=courtStep(clip,c,index)?.metrics[0];
  const upcoming=next?courtStep(clip,c,next.start)?.metrics[0]:null;
  if(!detail){
    if(!upcoming)return scene;
    const [lead,other]=stepPair(upcoming);
    scene.actors=[lead,other].filter(Boolean);
    for(const [id,tone] of [[lead,"accent"],[other,"light"]]){
      const from=pos(index,id),to=pos(next.start,id);
      if(from&&to)scene.marks.push({kind:"route",tone,player:id,from,to,end:"arrow"});
    }
    if(upcoming.action==="screen"){const spot=pos(next.start,upcoming.screener);if(spot)scene.marks.push({kind:"spot",at:spot});}
    return scene;
  }
  const pair=stepPair(detail);
  scene.actors=pair;
  scene.trails=detail.action==="screen"?pair.slice(0,1):pair;
  if(detail.action==="screen")scene.marks.push({kind:"screen"});
  const a=pos(index,pair[0]),b=pos(index,pair[1]);
  if(a&&b)scene.marks.push({kind:"link",from:a,to:b});
  if(detail.action==="screen"&&upcoming){
    const meet=middle(next.start,stepPair(upcoming));
    if(a&&meet)scene.marks.push({kind:"route",tone:"accent",player:pair[0],from:a,to:meet,end:"diamond"});
  }
  if(detail.action==="handoff"){const meet=middle(span.start,pair);if(meet)scene.marks.push({kind:"handoff",at:meet});}
  return scene;
}

export function playVariant(c) {
  const variant=c.variant.startsWith(c.name)?c.variant.slice(c.name.length).trim():c.variant;
  return variant.replace(/接續/gu," → ");
}

export function pendingNote(c) {
  const contact=c.measurements.some(m=>/screen|handoff|gap/u.test(m.key));
  return contact?"追蹤座標只能確認兩人靠近，是否實際發生掩護接觸仍需人工核對":"追蹤座標只能確認跑位與間距，戰術意圖仍需人工核對";
}

function stepName(span) {
  return (span.displayName??span.label).replace(/^[①②③④⑤]/u,"");
}

export function courtAriaLabel(clip,c,index) {
  const scene=stepScene(clip,c,index);
  if(!scene.span)return `${c.name}，配合步驟之外，${(clip.frames[index].t_ms/1000).toFixed(2)} 秒`;
  const sentence=stepPlainText(clip,c,scene.span);
  return `${c.name}，步驟 ${scene.stepIndex+1}／${scene.count} ${stepName(scene.span)}${sentence?"："+sentence:""}`;
}

export function renderS2(state,index,seek) {
  const $=id=>document.getElementById(id);
  const c=state.namedPlays?.candidates.find(v=>v.candidate_id===state.namedPlayId);
  const root=$("s2-svg");
  if(!root)return false;
  root.toggleAttribute("hidden",!c);$("court").hidden=!!c;
  $("stage-pending").hidden=!c;
  document.body?.classList.toggle("s2-named",!!c);
  if(!c){
    root.__s2=null;
    if($("pass-board"))$("pass-board").hidden=true;
    $("candidate-switch").hidden=true;
    $("stage-kicker").textContent=state.clip?.source_video?"影片軌跡回放":"球場回放";
    $("stage-title").textContent=$("match-title").textContent;
    $("stage-subtitle").textContent=state.clip?.source_video?"匿名追蹤 · 進攻方向未確認":"";
    $("s2-breadcrumb").textContent=[$("match-title").textContent,state.clip?.source_video?"影片 · Exporter V2":"SportVU 追蹤"].join(" · ");
    return false;
  }
  // The tactics board shows its own copy of the frame and hides the recorded step marks.
  const clip=state.clip,frame=state.board?state.board.frame():clip.frames[index];
  const scene=state.board?{stepIndex:-1,span:null,count:0,actors:[],trails:[],marks:[]}:stepScene(clip,c,index),actors=new Set(scene.actors),trailIds=new Set(scene.trails);
  const half=$("half-court").checked,side=c.direction.basket_side;
  const width=half?54:98,height=half?41:54;
  const viewport=root.getBoundingClientRect();
  const pixelsPerFoot=Math.max(1,Math.min(viewport.width/width,viewport.height/height));
  const markerRadius=Math.max(.85,(half?14:10)/pixelsPerFoot),labelSize=Math.max(.8,13/pixelsPerFoot);
  root.style.setProperty("--svg-label-size",labelSize+"px");
  root.style.setProperty("--svg-number-size",Math.max(.65,12/pixelsPerFoot)+"px");
  const map=p=>half?s2View(p,side):{x:p.x+2,y:p.y+2};
  const el=(tag,attrs={},parent=root,text)=>{
    const e=document.createElementNS("http://www.w3.org/2000/svg",tag);
    for(const [k,v] of Object.entries(attrs))e.setAttribute(k,String(v));
    if(text!==undefined)e.textContent=text;parent.append(e);return e;
  };
  const key=[clip.clip_id,c.candidate_id,half].join("|");
  let cache=root.__s2;
  if(!cache||cache.key!==key){
    root.replaceChildren();
    root.setAttribute("preserveAspectRatio","xMidYMid meet");
    root.setAttribute("viewBox",`0 0 ${width} ${height}`);
    const courtGroup=el("g",{class:"court-lines",transform:half?(side==="right"?"matrix(0 1 1 0 2 -55)":"matrix(0 -1 1 0 2 39)"):"translate(2 2)"});
    for(const item of courtGeometry()){
      const parent=item.mirror?el("g",{transform:"translate(94 0) scale(-1 1)"},courtGroup):courtGroup;
      el(item.tag,{fill:"none",stroke:"var(--court-line)","stroke-width":.16,"stroke-opacity":1,...item.attrs,"data-court-feature":item.kind,"data-side":item.side??"center"},parent);
    }
    const group=el("g",{class:"s2-annotations"}),layers={};
    for(const name of S2_LAYER_ORDER)layers[name]=el("g",{"data-layer":name},group);
    cache={key,layers,players:new Map(),marks:{},stepIndex:undefined,timer:0};
    root.__s2=cache;
  }
  const {layers}=cache;
  const stepChanged=cache.stepIndex!==scene.stepIndex,firstDraw=cache.stepIndex===undefined;
  const animate=canAnimate()&&stepChanged&&!firstDraw;
  if(animate&&state.animateStep&&!state.playing){
    root.classList.add("step-jump");
    window.clearTimeout(cache.timer);
    cache.timer=window.setTimeout(()=>root.classList.remove("step-jump"),760);
  }
  state.animateStep=false;
  cache.stepIndex=scene.stepIndex;
  const marks=name=>{
    const layer=layers[name],old=cache.marks[name];
    if(old&&!stepChanged){old.replaceChildren();return old;}
    if(old&&animate){old.setAttribute("class","step-marks leaving");window.setTimeout(()=>old.remove(),360);}
    else if(old)layer.replaceChildren();
    const g=el("g",{class:old&&animate?"step-marks entering":"step-marks"},layer);
    if(old&&animate)window.requestAnimationFrame(()=>window.requestAnimationFrame(()=>g.setAttribute("class","step-marks")));
    cache.marks[name]=g;return g;
  };
  const trailGroup=marks("trails"),geometry=marks("geometry"),overlay=marks("labels");
  for(const line of courtTrailLines(clip,c,index,map)){
    if(!trailIds.has(line.playerId))continue;
    el("line",{"data-trail-player":line.playerId,x1:line.a.x,y1:line.a.y,x2:line.b.x,y2:line.b.y,
      stroke:"var(--accent)","stroke-width":.2,"stroke-linecap":"round",opacity:line.opacity},trailGroup);
  }
  const inset=(a,b,start,end)=>{
    const d=Math.hypot(b.x-a.x,b.y-a.y)||1,ux=(b.x-a.x)/d,uy=(b.y-a.y)/d;
    return d<=start+end?null:{a:{x:a.x+ux*start,y:a.y+uy*start},b:{x:b.x-ux*end,y:b.y-uy*end},ux,uy};
  };
  const diamond=(p,size,attrs)=>el("path",{d:`M ${p.x} ${p.y-size} L ${p.x+size} ${p.y} L ${p.x} ${p.y+size} L ${p.x-size} ${p.y} Z`,...attrs},geometry);
  const extraRoutes=[];
  for(const mark of scene.marks){
    if(mark.kind==="screen"){
      for(const line of courtScreenLines(clip,c,index,map,markerRadius))el("line",{class:"screen-mark",x1:line.a.x,y1:line.a.y,x2:line.b.x,y2:line.b.y,stroke:"var(--accent)","stroke-width":.35,"stroke-linecap":"round"},geometry);
    }else if(mark.kind==="spot"){
      const p=map(mark.at);
      el("circle",{class:"screen-spot",cx:p.x,cy:p.y,r:markerRadius*1.9,fill:"none",stroke:"var(--text)","stroke-width":.1,"stroke-dasharray":".35 .3",opacity:.45},geometry);
    }else if(mark.kind==="handoff"){
      const p=map(mark.at),size=.6;
      el("path",{class:"handoff-point",d:`M ${p.x} ${p.y-size} L ${p.x+size} ${p.y} L ${p.x} ${p.y+size} L ${p.x-size} ${p.y} Z`,fill:"var(--accent)",stroke:"var(--court)","stroke-width":.12},overlay);
    }else if(mark.kind==="link"){
      const s=inset(map(mark.from),map(mark.to),markerRadius+.2,markerRadius+.2);
      if(s)el("line",{class:"actor-link",x1:s.a.x,y1:s.a.y,x2:s.b.x,y2:s.b.y,stroke:"var(--text)","stroke-width":.08,"stroke-dasharray":".25 .25",opacity:.55},geometry);
    }else if(mark.kind==="route"){
      const accent=mark.tone==="accent",color=accent?"var(--accent)":"var(--text)";
      const end=mark.end==="diamond"?.9:.25;
      const s=inset(map(mark.from),map(mark.to),markerRadius+.25,end);
      if(!s)continue;
      extraRoutes.push({a:s.a,b:s.b});
      el("path",{class:accent?"route-mark":"route-mark light",d:`M ${s.a.x} ${s.a.y} L ${s.b.x} ${s.b.y}`,fill:"none",stroke:color,"stroke-width":accent?.16:.12,"stroke-dasharray":".55 .4","stroke-linecap":"round",opacity:accent?1:.5},geometry);
      if(mark.end==="diamond"){
        diamond(map(mark.to),.65,{class:"route-target",fill:"var(--court)",stroke:"var(--accent)","stroke-width":.14});
      }else{
        const {b,ux,uy}=s,size=.75,spread=.5;
        const left={x:b.x-size*(ux*Math.cos(spread)-uy*Math.sin(spread)),y:b.y-size*(uy*Math.cos(spread)+ux*Math.sin(spread))};
        const right={x:b.x-size*(ux*Math.cos(-spread)-uy*Math.sin(-spread)),y:b.y-size*(uy*Math.cos(-spread)+ux*Math.sin(-spread))};
        el("path",{class:"route-head",d:`M ${left.x} ${left.y} L ${b.x} ${b.y} L ${right.x} ${right.y}`,fill:"none",stroke:color,"stroke-width":accent?.16:.12,"stroke-linecap":"round","stroke-linejoin":"round",opacity:accent?1:.5},geometry);
      }
    }
  }
  const displayPoints=displayPlayerPoints(frame,c.offense_team_id,markerRadius);
  const layout=s2LabelLayout(clip,c,index,{width:viewport.width,height:viewport.height,half,actors:scene.actors,extraRoutes,showTrails:trailIds.size>0});
  const labels=new Map(layout.labels.map(box=>[box.playerId,box]));
  const shown=new Map();
  for(const p of displayPoints){
    const q=map(p);
    if(half&&(q.y<0||q.y>height))continue;
    const offense=p.team_id===c.offense_team_id,actor=offense&&actors.has(p.player_id);
    let g=cache.players.get(p.player_id);
    if(!g){g=el("g",{},layers.defense);cache.players.set(p.player_id,g);}
    const layer=offense?(actor?layers.actors:layers.offense):layers.defense;
    if(g.__layer!==layer){layer.append(g);g.__layer=layer;}
    g.setAttribute("class","court-player "+(actor?"actor-player":offense?"offense-player":"defense-player"));
    g.setAttribute("data-player-id",p.player_id);
    g.setAttribute("display","inline");
    g.style.transform=`translate(${q.x}px, ${q.y}px)`;
    g.replaceChildren();
    const radius=offense?markerRadius:markerRadius*.62;
    if(actor)el("circle",{class:"actor-halo",cx:0,cy:0,r:radius+.6,fill:"var(--accent)",opacity:.18},g);
    el("circle",{class:"player-marker","data-player-id":p.player_id,cx:0,cy:0,r:radius,
      fill:actor?"var(--accent)":offense?"var(--offense-fill)":"none",stroke:offense?"none":"var(--defense-stroke)",
      "stroke-width":1.2/pixelsPerFoot},g);
    if(offense){
      const meta=clip.players.find(v=>v.player_id===p.player_id);
      el("text",{x:0,y:3.8/pixelsPerFoot,"text-anchor":"middle",class:"jersey-text",fill:actor?"var(--on-accent)":"var(--offense-ink)"},g,meta?.jersey??"");
    }
    const box=labels.get(p.player_id);
    if(actor&&box){
      const name=el("text",{x:box.x+box.w/2-q.x,y:box.y+box.h*.7-q.y,"text-anchor":"middle",class:"actor-label","data-player-id":p.player_id},g,box.text);
      name.style.setProperty("font-size",box.fontSize+"px");
    }
    shown.set(p.player_id,{g,q});
  }
  for(const [id,g] of cache.players)if(!shown.has(id))g.setAttribute("display","none");
  if(state.board)state.boardOverlay?.({layer:geometry,map,el,markerRadius});
  drawPassOptions(state,{clip,frame,index,side,offenseTeam:c.offense_team_id,layer:layers.passes,map,el,inset,markerRadius,pixelsPerFoot,half,height,seek});
  layers.ball.replaceChildren();
  const ball=ballDisplayPoint(frame,displayPoints,markerRadius,Math.max(.31,4/pixelsPerFoot));
  if(ball){
    const p=map(ball),owner=shown.get(ball.ownerId);
    const parent=owner?owner.g:layers.ball,origin=owner?owner.q:{x:0,y:0};
    el("circle",{class:"ball-marker","data-owner-id":ball.ownerId??"",cx:p.x-origin.x,cy:p.y-origin.y,r:ball.r,fill:"var(--ball)",stroke:"var(--bg)","stroke-width":1/pixelsPerFoot},parent);
  }
  root.setAttribute("aria-label",courtAriaLabel(clip,c,index));
  const total=state.namedPlays.candidates.length;
  $("stage-kicker").textContent=total>1?`候選 ${state.namedPlays.candidates.indexOf(c)+1} / ${total}`:"";
  $("candidate-switch").hidden=total<2;
  $("stage-title").textContent=c.name;
  $("stage-subtitle").textContent=playVariant(c);
  // Badge text follows the user's annotation (annotations.mjs); the tip explains why it is pending.
  $("stage-pending-tip").textContent=pendingNote(c);
  const date=$("match-description").textContent.split(" · ")[0];
  $("s2-breadcrumb").textContent=[$("match-title").textContent,date,"event "+clip.source_event.event_id].join(" · ");
  for(const b of $("named-play-roles").children){b.classList.toggle("is-actor",actors.has(b.dataset.playerId));b.setAttribute("aria-pressed",String(b.dataset.playerId===state.selected));}
  for(const selection of viewSelection(half))document.querySelector(`[data-view-half="${selection.half}"]`).setAttribute("aria-pressed",String(selection.pressed));
  return true;
}
const lastName=(clip,id)=>{const m=clip.players.find(v=>v.player_id===id);return m?.last_name||m?.jersey||id;};

// Pass options overlay and board. Geometry only; see pass-options.mjs for the rule.
export function passBoardModel(clip,frame,index,side,sideTeam) {
  const result=passOptions(frame,{side,sideTeam});
  if(!result.holder)return {holder:null,options:[],jump:nearestHolderFrame(clip.frames,index)};
  return {holder:{id:result.holder.player_id,name:lastName(clip,result.holder.player_id)},jump:null,
    options:result.options.map(o=>({...o,name:lastName(clip,o.player_id),jersey:clip.players.find(v=>v.player_id===o.player_id)?.jersey??"",facts:optionFacts(o)}))};
}

function drawPassOptions(state,{clip,frame,index,side,offenseTeam,layer,map,el,inset,markerRadius,pixelsPerFoot,half,height,seek}) {
  layer.replaceChildren();
  const board=document.getElementById("pass-board");
  const challenge=state.passChallenge?.frameIndex===index?state.passChallenge:null;
  if(!state.showPasses&&!challenge&&!state.board){if(board)board.hidden=true;return;}
  const model=passBoardModel(clip,frame,index,side,offenseTeam);
  // While the user decides, ranks and lines stay hidden and teammates are marked as choices.
  for(const g of document.querySelectorAll("#s2-svg .court-player"))g.classList.toggle("pickable",challenge?.phase==="asking"&&challenge.options.some(o=>o.player_id===g.getAttribute("data-player-id")));
  if(model.holder&&challenge?.choiceId){
    const from=map(frame.players.find(p=>p.player_id===model.holder.id)),pick=model.options.find(o=>o.player_id===challenge.choiceId);
    const s=pick&&inset(from,map(pick),markerRadius+.3,markerRadius+.3);
    if(s)el("line",{class:"pass-line user-choice","data-player-id":pick.player_id,x1:s.a.x,y1:s.a.y,x2:s.b.x,y2:s.b.y,stroke:"var(--choice)","stroke-width":.42,"stroke-dasharray":".7 .35","stroke-linecap":"round"},layer);
  }
  if(model.holder&&challenge?.phase!=="asking"){
    const from=map(frame.players.find(p=>p.player_id===model.holder.id));
    for(const o of [...model.options].reverse()){
      const to=map(o);
      if(half&&(to.y<0||to.y>height))continue;
      const s=inset(from,to,markerRadius+.3,markerRadius+.3);
      if(!s)continue;
      const top=o.rank===1&&!o.blocked;
      el("line",{class:"pass-line"+(top?" top":"")+(o.blocked?" blocked":""),"data-rank":o.rank,"data-player-id":o.player_id,
        x1:s.a.x,y1:s.a.y,x2:s.b.x,y2:s.b.y,stroke:top?"var(--accent)":"var(--text)","stroke-width":top?.3:.14,
        "stroke-dasharray":o.blocked?".3 .35":"none",opacity:top?1:o.blocked?.35:.6,"stroke-linecap":"round"},layer);
      const mid={x:(s.a.x+s.b.x)/2,y:(s.a.y+s.b.y)/2},r=Math.max(.7,9/pixelsPerFoot);
      el("circle",{class:"pass-rank-dot",cx:mid.x,cy:mid.y,r,fill:top?"var(--accent)":"var(--surface)",stroke:top?"none":"var(--text)","stroke-width":.08},layer);
      const t=el("text",{class:"pass-rank",x:mid.x,y:mid.y+r*.38,"text-anchor":"middle",fill:top?"var(--on-accent)":"var(--text)"},layer,String(o.rank));
      t.style.setProperty("font-size",r*1.1+"px");
    }
  }
  if(!board)return;
  const decision=state.passDecision?.board(board,model,clip);
  board.hidden=false;
  if(!decision?.used)renderPassBoard(board,model,seek,clip,decision?.head);
}

function renderPassBoard(board,model,seek,clip,extraHead=null) {
  board.hidden=false;
  const node=(tag,cls,text)=>{const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e;};
  const head=extraHead??node("div","pass-board-head");if(!extraHead)head.append(node("strong","","傳球選項"),node("span","","依防守位置評分"));
  const children=[head];
  if(!model.holder){
    children.push(node("p","pass-board-empty","這一格看不出持球者：球離最近球員 3 ft 以上，可能正在傳球或投籃。"));
    if(model.jump!==null){
      const b=node("button","text-button pass-jump","跳到最近的持球畫面");b.type="button";
      b.onclick=()=>seek(clip.frames[model.jump].t_ms);children.push(b);
    }
  }else{
    children.push(node("p","pass-holder",`持球：${model.holder.name}（離球最近，推定持球）`));
    const list=node("ol","pass-list");
    for(const o of model.options){
      const li=node("li","pass-option"+(o.rank===1&&!o.blocked?" top":"")+(o.blocked?" blocked":""));li.dataset.playerId=o.player_id;
      const title=node("div","pass-option-title");
      title.append(node("span","pass-option-rank",String(o.rank)),node("span","pass-option-name",`${o.name}${o.jersey?" #"+o.jersey:""}`),
        node("span","pass-option-score",o.blocked?"路線被封阻":Math.round(o.score*100)+" 分"));
      const bar=node("span","pass-option-bar");const fill=node("i");fill.style.width=Math.round(o.score*100)+"%";bar.append(fill);
      li.append(title,bar,node("span","pass-option-facts",o.facts.join(" · ")));list.append(li);
    }
    children.push(list);
  }
  children.push(node("p","pass-board-note","只看位置：不含投籃能力、時機與防守意圖；攻擊方向為推定。分數高代表空間較大，不代表已證實是更好的選擇。"));
  board.replaceChildren(...children);
}
export function setupS2({state,render}) {
  const $=id=>document.getElementById(id),node=(tag,cls,text)=>{const e=document.createElement(tag);e.className=cls;if(text)e.textContent=text;return e;};
  document.body.classList.add("s2-design","lean");
  $("analysis-track").setAttribute("aria-hidden","true");
  const workspace=document.querySelector(".replay-workspace"),panel=document.querySelector(".court-panel"),wrap=document.querySelector(".court-wrap");
  const heading=node("div","s2-title-row");
  const title=node("div","s2-heading");
  title.innerHTML='<div class="s2-kicker-row"><p id="stage-kicker"></p><button type="button" id="candidate-switch" class="text-button candidate-switch" hidden>下一個候選 ›</button></div>'+
    '<div class="s2-title"><h1 id="stage-title"></h1><p id="stage-subtitle"></p><span class="pending-wrap"><span id="stage-pending" class="pending-badge" tabindex="0" aria-describedby="stage-pending-tip">待確認</span><span id="stage-pending-tip" class="pending-tip" role="tooltip"></span></span></div>';
  heading.append(title);workspace.prepend(heading);
  $("candidate-switch").addEventListener("click",()=>{
    const select=$("named-play-select"),options=[...select.options];
    if(options.length<2)return;
    select.value=options[(options.findIndex(o=>o.value===select.value)+1)%options.length].value;
    select.dispatchEvent(new Event("change"));
  });
  $("show-names").checked=true;
  const tools=node("div","s2-tools");
  const views=node("div","segmented");views.setAttribute("role","group");views.setAttribute("aria-label","球場範圍");
  for(const [value,label] of [[true,"半場"],[false,"全場"]]){
    const b=node("button","",label);b.type="button";b.dataset.viewHalf=String(value);b.onclick=()=>{$("half-court").checked=value;render();};views.append(b);
  }
  const passes=node("button","pass-toggle","傳球選項");passes.type="button";passes.id="pass-toggle";passes.setAttribute("aria-pressed","false");
  passes.title="依防守位置替持球者的四個傳球對象評分";
  passes.onclick=()=>{state.showPasses=!state.showPasses;passes.setAttribute("aria-pressed",String(state.showPasses));render();
    // The pass board sits at the top of the side panel, which may be scrolled down to the AI thread.
    if(state.showPasses)document.getElementById("pass-board")?.scrollIntoView({block:"nearest",behavior:"smooth"});};
  tools.append(views,passes);heading.append(tools);
  const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");svg.id="s2-svg";svg.setAttribute("role","img");svg.setAttribute("aria-label","球場與戰術步驟");svg.setAttribute("hidden","");svg.setAttribute("tabindex","0");
  svg.addEventListener("keydown",e=>{if(e.code==="Space"){e.preventDefault();$("play").click();}if(e.key==="ArrowLeft"||e.key==="ArrowRight"){e.preventDefault();$(e.key==="ArrowLeft"?"previous":"next").click();}});wrap.append(svg);
  // Shown above the AI coach so it never covers players on the court.
  const board=node("section","pass-board");board.id="pass-board";board.hidden=true;board.setAttribute("aria-label","傳球選項");$("inspector-analysis").prepend(board);
  // Kept for the video view legend; hidden for tactical replays.
  const key=node("details","court-key");
  const keyButton=node("summary","","?");keyButton.setAttribute("aria-label","球場圖例");
  key.append(keyButton,node("div","s2-legend"));
  wrap.append(key);
  const sequence=$("stage-sequence");sequence.setAttribute("role","group");
  workspace.append(panel,sequence,$("stage-outcome"),document.querySelector(".transport"));
  const crumb=node("span","s2-crumb");crumb.id="s2-breadcrumb";$("toggle-library").after(crumb);
  const date=node("span","s2-date");date.id="s2-date";
  const top=document.querySelector(".topbar");top.append(date,document.querySelector(".game-clock"));
  document.querySelector(".library-heading").after($("open-video-import"));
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
  const speeds=node("div","segmented speed-segments");speeds.setAttribute("role","group");speeds.setAttribute("aria-label","播放速度");
  for(const value of [.5,1,2]){const b=node("button","",value+"×");b.type="button";b.setAttribute("aria-pressed",String(Number($("speed").value)===value));b.onclick=()=>{$("speed").value=String(value);$("speed").dispatchEvent(new Event("change"));for(const v of speeds.children)v.setAttribute("aria-pressed",String(v===b));};speeds.append(b);}
  const transport=document.querySelector(".transport");
  const row=node("div","lean-transport");
  const time=node("span","lean-time");time.append($("elapsed"),node("span","lean-time-sep"," / "),$("total-time"));
  $("play").classList.add("round-play");setPlayButton($("play"),false);
  row.append($("play"),document.querySelector(".scrubber"),time,speeds);
  transport.prepend(row);
  $("reset").setAttribute("aria-label","從頭播放");
}
export function setPlayButton(button,playing) {
  button.textContent=playing?"❚❚":"▶";
  button.setAttribute("aria-label",playing?"暫停":"播放");
  button.dataset.playing=String(playing);
}
export function s2LabelLayout(clip,c,index,{width,height,half=true,showNames=true,hideDefense=false,selected=null,showTrails=true,actors=null,extraRoutes=[]}) {
  const focus=s2Focus(clip,c,index),step=focus.step,ids=actors?new Set(actors):focus.ids,frame=clip.frames[index];
  const roles=playRoles(c);
  const map=p=>half?s2View(p,c.direction.basket_side):{x:p.x+2,y:p.y+2};
  const scale=Math.max(1,Math.min(width/(half?54:98),height/(half?41:54)));
  const radius=Math.max(.85,(half?14:10)/scale),fontSize=Math.max(.8,13/scale);
  const displayed=displayPlayerPoints(frame,c.offense_team_id,radius);
  const visible=displayed.filter(p=>(!hideDefense||p.team_id===c.offense_team_id)&&(!half||map(p).y>=0&&map(p).y<=41));
  const markers=visible.map(p=>{
    const offense=p.team_id===c.offense_team_id;
    const r=(offense?radius:radius*.65)+(p.player_id===selected?.5:offense&&ids.has(p.player_id)?.6:0)+.1;
    const q=map(p);
    return {x:q.x-r,y:q.y-r,w:2*r,h:2*r,playerId:p.player_id};
  });
  const trailLines=showTrails?courtTrailLines(clip,c,index,map).filter(line=>ids.has(line.playerId)):[];
  const routes=[...courtScreenLines(clip,c,index,map,radius),...trailLines,...extraRoutes],requests=[];
  if(!actors){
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
  }
  for(const p of visible){
    if(!showNames||!ids.has(p.player_id)||p.team_id!==c.offense_team_id||requests.length===2)continue;
    const meta=clip.players.find(v=>v.player_id===p.player_id);
    requests.push({text:courtPlayerName(meta,roles.get(p.player_id)?.player_name??""),cls:"actor-label",
      isName:true,fontSize:meta?.last_name?.length>8?11.5/scale:fontSize,maxDistance:28/scale,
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
export const S2_LAYER_ORDER=["trails","geometry","passes","defense","offense","actors","ball","labels"];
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
