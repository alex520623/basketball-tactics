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
  document.querySelector('meta[name="color-scheme"]').content='dark';
  const toggle=make('button','library-toggle','<span aria-hidden="true">☰</span> 片段庫');toggle.id='toggle-library';toggle.type='button';toggle.setAttribute('aria-controls','clip-library');
  document.querySelector('.brand').after(toggle);
  document.querySelector('.library').id='clip-library';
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
  // Review lives in the resizable inspector, never in a blocking dialog.
  const reviewTab=make('button','','解讀');reviewTab.id='tab-review';reviewTab.type='button';reviewTab.dataset.tab='review';reviewTab.setAttribute('role','tab');reviewTab.setAttribute('aria-controls','inspector-review');reviewTab.setAttribute('aria-selected','false');reviewTab.tabIndex=-1;
  $('tab-analysis').textContent='配合';$('tab-analysis').after(reviewTab);$('tab-quality').textContent='進階';
  const reviewPanel=make('section','review-panel');reviewPanel.id='inspector-review';reviewPanel.hidden=true;reviewPanel.setAttribute('role','tabpanel');reviewPanel.setAttribute('aria-labelledby','tab-review');
  document.querySelector('.inspector-scroll').prepend(reviewPanel);
  const old=$('named-llm-dialog'),review=make('section','review-workspace');review.id=old.id;review.setAttribute('aria-labelledby','named-llm-title');review.append(...old.childNodes);old.replaceWith(review);reviewPanel.append(review);
  const reviewHeader=review.querySelector('.dialog-heading');reviewHeader.className='review-heading';
  $('close-named-llm').textContent='配合 ↗';$('close-named-llm').setAttribute('aria-label','回到配合分析');
  const reportButton=make('button','text-button','完整報告 ↗');reportButton.id='toggle-full-report';reportButton.type='button';reviewHeader.append(reportButton);
  const reviewNav=review.querySelector('.named-dialog-tabs');reviewNav.className='review-navigation';reviewNav.removeAttribute('role');reviewNav.removeAttribute('aria-label');
  for(const id of ['named-tab-review','named-tab-input']){const b=$(id);b.removeAttribute('role');b.removeAttribute('aria-selected');b.removeAttribute('aria-controls');b.tabIndex=0;}
  $('named-tab-review').textContent='摘要與依據';$('named-tab-input').textContent='提出想法 ↓';
  for(const id of ['named-review-view','named-input-view']){$(id).removeAttribute('role');$(id).removeAttribute('aria-labelledby');$(id).hidden=false;}
  const active=make('p','active-evidence','點選時間引用，可同步查看球場。');active.id='named-active-evidence';reviewNav.after(active);
  $('named-review-limits').parentElement.append($('named-review-origin'));
  const summaryLabel=make('h3','summary-title','摘要');$('named-review-summary').before(summaryLabel);
  const question=make('details','question-composer','<summary>你的戰術想法 <span>整理後交給 LLM</span></summary>');question.id='named-question-composer';question.open=true;
  $('named-input-view').before(question);question.append($('named-input-view'));
  $('named-question').rows=2;$('named-question').placeholder='例如：弱側提前接應，會影響這次配合嗎？';
  review.querySelector('.named-input-note').textContent='問題會與這段配合的資料一起整理。複製後貼給 LLM，目前不會自動產生回答。';
  const exports=$('named-input-view').querySelector('.named-export-actions');
  $('advanced-links').append($('download-named-prompt'),$('download-named-packet'),$('named-input-size'));
  advanced.append($('named-prompt-details'));
  exports.append(make('span','manual-answer-note','手動貼給 LLM · 不自動送出'));
  $('copy-named-prompt').textContent='複製問題與分析資料 ↗';
  // Existing saved action/screen reports remain accessible alongside named reviews.
  const archive=$('archive-dialog'),legacy=make('details','legacy-reports','<summary>其他已儲存解讀與選用服務</summary>');
  for(const id of ['archive-empty','tactical-review-panel','saved-review-panel'])legacy.append($(id));
  legacy.append(archive.querySelector('.cloud-review'));reviewPanel.append(legacy);
  $('open-archive').textContent='分析報告';
  $('open-archive').addEventListener('click',()=>{if(archive.open)archive.close();reviewTab.click();legacy.open=!!(state.tacticalReviews||state.savedReview);});
  const exit=make('button','report-exit','← 回到球場');exit.id='exit-full-report';exit.type='button';exit.hidden=true;document.querySelector('.top-meta').prepend(exit);
  function reportMode(enabled){document.body.classList.toggle('report-mode',enabled);exit.hidden=!enabled;reportButton.textContent=enabled?'回到球場 ↙':'完整報告 ↗';if(enabled)reviewTab.click();render();}
  reportButton.addEventListener('click',()=>reportMode(!document.body.classList.contains('report-mode')));exit.addEventListener('click',()=>reportMode(false));
  document.addEventListener('keydown',e=>{if(e.key==='Escape'&&document.body.classList.contains('report-mode'))reportMode(false);});
  $('tab-analysis').addEventListener('click',()=>{if(document.body.classList.contains('report-mode'))reportMode(false);});
  const resize=make('div','panel-resizer','');resize.id='inspector-resizer';resize.setAttribute('role','separator');resize.setAttribute('aria-orientation','vertical');resize.setAttribute('aria-label','調整分析面板寬度');resize.tabIndex=0;inspector.before(resize);
  function applyWidth(value=width){const bounds=panelBounds(window.innerWidth,libraryOpen);width=Math.min(bounds.max,Math.max(bounds.min,value));root.style.setProperty('--inspector-width',`${width}px`);resize.setAttribute('aria-valuemin',String(bounds.min));resize.setAttribute('aria-valuemax',String(bounds.max));resize.setAttribute('aria-valuenow',String(Math.round(width)));}
  function persist(){try{localStorage.setItem('courtside-inspector-width',String(width));}catch{}}
  function library(enabled){libraryOpen=enabled;document.body.classList.toggle('library-open',enabled);toggle.setAttribute('aria-expanded',String(enabled));toggle.setAttribute('aria-pressed',String(enabled));document.querySelector('.library').inert=!enabled;document.querySelector('.library').hidden=!enabled;applyWidth();render();}
  toggle.addEventListener('click',()=>library(!libraryOpen));close.addEventListener('click',()=>{library(false);toggle.focus();});
  let dragging=false;
  resize.addEventListener('pointerdown',e=>{if(e.button!==0)return;dragging=true;resize.setPointerCapture(e.pointerId);document.body.classList.add('resizing');e.preventDefault();});
  resize.addEventListener('pointermove',e=>{if(dragging)applyWidth(window.innerWidth-e.clientX);});
  const stop=()=>{dragging=false;document.body.classList.remove('resizing');persist();};resize.addEventListener('pointerup',stop);resize.addEventListener('pointercancel',stop);resize.addEventListener('lostpointercapture',stop);
  resize.addEventListener('keydown',e=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();applyWidth(e.key==='Home'?390:e.key==='End'?panelBounds(innerWidth,libraryOpen).max:width+(e.key==='ArrowLeft'?24:-24));persist();}});
  resize.addEventListener('dblclick',()=>{applyWidth(390);persist();});window.addEventListener('resize',()=>applyWidth());
  const transport=document.querySelector('.transport');
  const clocks=document.querySelector('.timeline-labels');document.querySelector('.transport-controls').append(clocks);
  const sequence=make('div','stage-sequence');sequence.id='stage-sequence';sequence.setAttribute('aria-label','依順序選擇配合步驟');document.querySelector('.track-heading').after(sequence);
  const ruler=make('div','timeline-ruler');ruler.id='timeline-ruler';$('analysis-track').before(ruler);
  const navigation=make('div','stage-navigation','<button type="button" id="previous-stage" aria-label="上一個配合步驟">‹ 上一步</button><button type="button" id="next-stage" aria-label="下一個配合步驟">下一步 ›</button>');transport.querySelector('.transport-controls').append(navigation);
  const follow=make('span','current-stage');follow.id='current-stage';document.querySelector('.track-heading').append(follow);
  $('frame-counter').hidden=false;
  const help=$('help-dialog');help.querySelector('h2').textContent='開始分析一段配合';
  help.querySelector('.help-steps').innerHTML='<li><strong>選片段</strong><p>點上方「片段庫」，選比賽、搜尋事件或篩選戰術片段；選好後可收合片段庫。</p></li><li><strong>看配合</strong><p>球場顯示真實位置。點下方步驟或時間軸定位，空白鍵播放，左右方向鍵逐格。</p></li><li><strong>讀解釋、提想法</strong><p>右側切換配合、解讀與球員；點時間引用同步球場。拖動面板分隔線調寬，亦可用左右方向鍵。問題整理後需手動貼給 LLM。</p></li>';
  library(innerWidth>=1700);
  return {reportMode,syncFilters,loading(){for(const a of $('advanced-links').querySelectorAll('a')){a.hidden=true;a.removeAttribute('href');}},loaded(){if(document.body.classList.contains('report-mode'))reportMode(false);for(const a of $('advanced-links').querySelectorAll('a'))a.hidden=!a.getAttribute('href');syncFilters();},frame(index){
    for(const b of document.querySelectorAll('#named-review-sections [data-frame-index]'))b.setAttribute('aria-current',String(Number(b.dataset.frameIndex)===index));
  }};
}
