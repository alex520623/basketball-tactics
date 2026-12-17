// Local import UI. No model/settings/paths are accepted from the browser.
const LABELS={i3:'取得影片、擷取與追蹤',scene_scan:'掃描切鏡',i4a:'品質篩選',publish:'匯出並驗證'};
const STATES={receiving:'上傳中',running:'處理中',passed:'已完成',failed:'失敗',interrupted:'已中斷'};
const STAGES={pending:'等待',running:'進行中',passed:'完成',failed:'失敗'};
export function parseMediaTime(value){
  const parts=value.trim().split(':');
  if(parts.length<2||parts.length>3||!parts.slice(0,-1).every(x=>/^\d{1,2}$/.test(x))||!/^\d{2}(?:\.\d{1,3})?$/.test(parts.at(-1)))
    throw new Error('時間格式須為 MM:SS 或 HH:MM:SS（可含毫秒）。');
  const seconds=Number(parts.at(-1)),minutes=Number(parts.at(-2)),hours=parts.length===3?Number(parts[0]):0;
  if(seconds>=60||(parts.length===3&&minutes>=60))throw new Error('秒與小時格式中的分鐘須小於 60。');
  return Math.round((hours*3600+minutes*60+seconds)*1000);
}
export function formatMediaTime(ms){
  const total=Math.floor(ms/1000), frac=ms%1000;
  return String(Math.floor(total/60)).padStart(2,'0')+':'+String(total%60).padStart(2,'0')+(frac?'.'+String(frac).padStart(3,'0'):'');
}
export function importStageRows(job) {
  return Object.entries(LABELS).map(([key,label])=>({key,label,status:job.stages?.[key]??'pending'}));
}
export function importSummary(job) {
  const s=job.summary;
  if(!s)return '';
  return `${s.frames} 幀 · 有球員資料 ${s.frames_with_players}/${s.frames} 幀 · 位置保留 ${(100*s.retained_observation_fraction).toFixed(1)}% · 球場籃球位置 ${s.court_ball_observed_frames} 幀`;
}
// Even when no playable clip has been published, return a useful diagnostic.
export function importFailureReport(job){
  const subStages={acquisition:'檢查來源授權、連線或本機 MP4。',source_probe:'確認原影片可讀取、格式受支援，且選擇時間未超過長度。',
    segment_trim:'核對開始與結束時間，確認 FFmpeg 能擷取該區間。',media_probe:'確認擷取後的 MP4 可解碼。',
    i2_pipeline:'確認本機偵測模型與追蹤流程，並優先選擇球員與球場線條清楚的橫向片段。'};
  const failedSub=Object.keys(subStages).find(k=>job?.i3_stages?.[k]==='failed');
  const failedStage=Object.keys(LABELS).find(k=>job?.stages?.[k]==='failed');
  const advice=failedSub?subStages[failedSub]:({
    i3:'核對來源、時間區間與本機追蹤流程。',
    scene_scan:'確認影片可解碼，避免過多切鏡。',
    i4a:'品質篩選未完成；建議選擇球場線條清楚、觀測較完整的時間區間。',
    publish:'檢查本機匯出資料與片段庫完整性。'
  })[failedStage]??'檢查本機服務與任務紀錄，必要時重新匯入。';
  return 'Level 0 · 本機資料診斷：'+(failedStage?'「'+LABELS[failedStage]+'」未通過。': '任務未完成。')+
    ' 尚未產生可核對的回放片段，不能判斷戰術。'+advice+' 未呼叫 Gemini。';
}
export function createVideoImport({onSelect}) {
  const $=id=>document.getElementById(id);
  const open=$('open-import'), dialog=$('import-dialog'), form=$('import-form');
  const submit=$('import-submit'), feedback=$('import-feedback'), history=$('import-history');
  let timer=null, activeJob=null, busy=false, sending=false, fingerprint='', capabilities=null, refreshing=false;
  const text=(tag,value,cls)=>{const e=document.createElement(tag);e.textContent=value;if(cls)e.className=cls;return e;};
  const setFeedback=message=>{feedback.textContent=message;};
  const sync=()=>{submit.disabled=busy||sending;};
  const mode=()=>form.querySelector('[name="import-mode"]:checked').value;
  const updateMode=()=>{const local=mode()==='local';$('import-file-row').hidden=!local;$('import-file').required=local;$('import-url-row').hidden=local;$('import-url').required=!local;};
  const req=async (url,opts={})=>{
    const response=await fetch(url,{cache:'no-store',...opts});
    const body=await response.json();
    if(!response.ok)throw new Error(body.error?.message??`HTTP ${response.status}`);
    return body;
  };
  async function choose(id){
    try{await onSelect(id);dialog.close();setFeedback('');}
    catch(error){setFeedback('無法載入回放：'+error.message+'。'+importFailureReport({state:'failed',stages:{publish:'failed'}}));}
  }
  function renderJobs(jobs){
    const key=JSON.stringify(jobs);
    if(key===fingerprint)return;
    fingerprint=key;
    history.replaceChildren();
    if(!jobs.length){history.append(text('p','尚無匯入紀錄。','research-note'));return;}
    for(const job of jobs){
      const card=text('article','','import-job'), header=text('div','','import-job-header');
      const title=job.start_ms!==undefined? `${job.source_kind==='local_video_segment'?'本機影片':'YouTube · '+job.video_id} · ${formatMediaTime(job.start_ms)}–${formatMediaTime(job.end_ms)}` : `Shorts · ${job.video_id}`;
      header.append(text('strong',title),text('span',STATES[job.state]??job.state,'import-job-state '+job.state));
      card.append(header);
      if(job.state!=='passed'){
        const track=text('ol','','import-stages');
        for(const stage of importStageRows(job)){
          const li=text('li',`${stage.label}：${STAGES[stage.status]??stage.status}`,stage.status);
          track.append(li);
        }
        card.append(track);
        if(job.i3_stages){
          const active=Object.entries(job.i3_stages).find(([,v])=>v==='running'||v==='failed');
          if(active){
            const names={acquisition:'取得來源影片',source_probe:'檢查完整影片',segment_trim:'擷取選定片段',media_probe:'檢查片段 MP4',i2_pipeline:'球員追蹤與投影'};
            card.append(text('p',`I3：${names[active[0]]??active[0]} · ${STAGES[active[1]]}`,'research-note'));
          }
        }
        if(job.error)card.append(text('p',job.error,'import-error'));
        if(['failed','interrupted'].includes(job.state))card.append(text('p',importFailureReport(job),'research-note'));
      }else{
        card.append(text('p',importSummary(job),'import-summary'));
        const dimensions=job.media_dimensions;
        if(Number.isInteger(dimensions?.width)&&Number.isInteger(dimensions?.height)){
          const label=`片段解析度 ${dimensions.width}×${dimensions.height}`;
          card.append(text('p',label+(dimensions.height<720?' · 來源畫質較低':''),'research-note'));
        }
        const actions=text('div','','import-job-actions'), load=text('button','載入球場回放');
        load.type='button'; load.addEventListener('click',()=>choose(job.clip_id));actions.append(load);
        const names={'tracking.json':'追蹤 JSON','quality.json':'品質報告','ball-pixels.json':'球影像座標'};
        for(const [key,name] of Object.entries(names)){
          // Do not follow a server-supplied arbitrary URL.
          if(!job.downloads?.[key]||!/^[a-f0-9]{32}$/.test(job.job_id))continue;
          const a=text('a',name);a.href=`/api/import/jobs/${job.job_id}/${key}`;a.download=key;actions.append(a);
        }
        card.append(actions);
      }
      history.append(card);
    }
  }
  function schedule(){
    clearTimeout(timer);
    if(busy||dialog.open||activeJob)timer=setTimeout(refresh,2000);
  }
  async function refresh(){
    if(refreshing)return;
    refreshing=true;
    try{
      const data=await req('/api/import/jobs');
      if(!data.enabled){open.hidden=true;return;}
      capabilities=data;open.hidden=false;busy=data.busy;sync();
      $('import-limit').textContent=`分析片段 1–${data.max_duration_s} 秒 · 原影片最長 ${Math.floor((data.max_source_duration_s??1200)/60)} 分鐘 · 一次一部`;
      renderJobs(data.jobs);
      const job=data.jobs.find(j=>j.job_id===activeJob);
      if(job?.state==='passed'){
        activeJob=null;setFeedback('轉換完成，正在載入球場回放…');
        await choose(job.clip_id);
      }else if(job&&['failed','interrupted'].includes(job.state)){
        activeJob=null;setFeedback((job.error??'匯入失敗。')+' '+importFailureReport(job));
      }
    }catch(error){
      if(dialog.open)setFeedback(`無法取得匯入狀態：${error.message}`);
    }finally{refreshing=false;schedule();}
  }
  const upload=(file,start_ms,end_ms)=>new Promise((resolve,reject)=>{
    const xhr=new XMLHttpRequest();xhr.open('POST','/api/import/local');xhr.responseType='json';
    xhr.setRequestHeader('Content-Type','video/mp4');xhr.setRequestHeader('X-Requested-With','basketball-tactics');
    xhr.setRequestHeader('X-Range-Start-Ms',String(start_ms));xhr.setRequestHeader('X-Range-End-Ms',String(end_ms));xhr.setRequestHeader('X-Import-Permission','true');
    xhr.upload.onprogress=e=>{if(e.lengthComputable)setFeedback(`上傳 MP4：${Math.round(100*e.loaded/e.total)}%`);};
    xhr.onerror=()=>reject(new Error('上傳連線失敗。'));
    xhr.onload=()=>xhr.status===202?resolve(xhr.response):reject(new Error(xhr.response?.error?.message??`HTTP ${xhr.status}`));
    xhr.send(file);
  });
  open.addEventListener('click',()=>{dialog.showModal();refresh();});
  $('close-import').addEventListener('click',()=>dialog.close());
  $('refresh-imports').addEventListener('click',refresh);
  form.addEventListener('change',updateMode);
  form.addEventListener('submit',async e=>{
    e.preventDefault();if(busy||sending)return;
    if(!$('import-permission').checked){setFeedback('請先確認來源授權。');return;}
    const url=$('import-url').value.trim();
    const file=$('import-file').files[0];
    let start_ms,end_ms;
    try{
      start_ms=parseMediaTime($('import-start').value);end_ms=parseMediaTime($('import-end').value);
      const max=capabilities?.max_duration_s??30, sourceMax=capabilities?.max_source_duration_s??1200;
      if(end_ms-start_ms<1000||end_ms-start_ms>max*1000||end_ms>sourceMax*1000)
        throw new Error(`請選擇 1–${max} 秒的分析片段，且結束時間不得超過原影片上限。`);
    }catch(error){setFeedback(error.message);return;}
    if(mode()==='local'&&(!file||!file.name.toLowerCase().endsWith('.mp4')||file.size>(capabilities?.max_upload_bytes??0))){
      setFeedback('請選擇不超過 1 GiB 的 MP4。');return;
    }
    sending=true;sync();setFeedback('正在提交匯入任務…');
    try{
      const data=mode()==='local'?await upload(file,start_ms,end_ms):await req('/api/import/jobs',{
        method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'basketball-tactics'},
        body:JSON.stringify({url,permission:true,start_ms,end_ms})});
      activeJob=data.job_id;busy=true;$('import-permission').checked=false;
      setFeedback('已提交，處理期間可以繼續查看現有片段。');
      await refresh();
    }catch(error){setFeedback(error.message+'。'+importFailureReport({state:'failed'}));}
    finally{sending=false;sync();schedule();}
  });
  updateMode();refresh();
}
