import {addLocalModelNotice} from './named-llm.mjs';
import {setPlayButton} from './workstation.mjs';

const byId = id => document.getElementById(id);
const initialHeaders = {"X-Requested-With": "basketball-tactics"};
const captions = {baseline:"Baseline", yolo11x:"YOLO11x", "no-stitch":"停用拼接", "botsort-reid":"BoT-SORT + ReID"};

function element(tag, text, className = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  return node;
}

async function json(url, options = {}) {
  const response = await fetch(url, {cache:"no-store", ...options});
  if (!response.headers.get("content-type")?.startsWith("application/json")) throw new Error("本機預覽服務未提供影片功能。");
  const body = await response.json();
  if (!response.ok) throw new Error(body.error?.message ?? "影片服務無法完成請求。");
  return body;
}

export function crowdedFrames(clip) {
  return clip.frames.filter(frame => {
    const counts = {};
    for (const player of frame.players) counts[player.team_id] = (counts[player.team_id] ?? 0) + 1;
    return Object.values(counts).some(count => count > 5);
  }).length;
}

export function coverageText(clip, job) {
  const parts = [`${job?.entry.frame_count ?? clip.frames.length} 幀 · ${job?.positions ?? 0} 筆球員定位。`];
  if (job?.recovered_positions) parts.push(`其中 ${job.recovered_positions} 筆由原始偵測補回。`);
  const crowded = crowdedFrames(clip);
  if (crowded) parts.push(`${crowded} 幀同一分群超過五人，可能混入裁判或分群錯誤，請對照原片。`);
  parts.push("沒有可靠觀測的影格保留缺值。");
  return parts.join(" ");
}

function upload(file, profile, team0, update) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `/api/video/jobs?${new URLSearchParams({name:file.name, profile, team0})}`);
    xhr.responseType = "json";
    xhr.timeout = 180_000;
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    for (const [key, value] of Object.entries(initialHeaders)) xhr.setRequestHeader(key, value);
    xhr.upload.onprogress = e => { if (e.lengthComputable) update(Math.round(100 * e.loaded / e.total)); };
    xhr.onload = () => xhr.status === 202 ? resolve(xhr.response) : reject(new Error(xhr.response?.error?.message ?? "影片上傳失敗。"));
    xhr.onerror = xhr.ontimeout = () => reject(new Error("影片上傳中斷，請確認本機預覽服務。"));
    xhr.send(file);
  });
}

export function createVideoUI({state, updateEntries, openClip, seek, model}) {
  const dialog = byId("video-import"), status = byId("video-upload-status"), form = byId("video-upload");
  const picker = byId("video-profile"), uploadButton = byId("video-upload-submit"), progress = byId("video-upload-progress");
  const fileInput = byId("video-file"), uploadPreview = byId("video-upload-preview");
  const jobs = new Map(), reviews = new Map();
  let polling = 0, sending = false, profiles = null, reviewing = null, changingExclusion = false, catalogVersion = 0;
  let sourceId = null, original = false;
  let previewUrl = null;
  function updateUploadPreview() {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    const file = fileInput.files[0];
    previewUrl = file ? URL.createObjectURL(file) : null;
    uploadPreview.hidden = !previewUrl;
    if (previewUrl) uploadPreview.src = previewUrl;
    else { uploadPreview.removeAttribute("src"); uploadPreview.load(); }
  }
  fileInput.addEventListener("change",updateUploadPreview);
  dialog.addEventListener("close",()=>uploadPreview.pause());

  const originalView = element("div", "", "video-original");
  const media = document.createElement("video");
  media.preload = "metadata";
  media.playsInline = true;
  media.setAttribute("aria-label", "原始籃球影片");
  const mediaStatus = element("p", "", "video-media-status");
  mediaStatus.setAttribute("role", "status");
  originalView.append(media, mediaStatus);
  document.querySelector(".court-wrap").append(originalView);

  const views = element("div", "", "segmented video-view-switch");
  views.setAttribute("role", "group");
  views.setAttribute("aria-label", "影片回放檢視");
  const sourceView = element("button", "原始影片"), convertedView = element("button", "2D 轉換結果");
  for (const button of [sourceView, convertedView]) button.type = "button";
  sourceView.onclick = () => selectView(true);
  convertedView.onclick = () => selectView(false);
  views.append(sourceView, convertedView);
  document.querySelector(".s2-tools").prepend(views);

  const intro = element("section", "", "video-original-info");
  const originalDownload = element("a", "下載原始影片");
  intro.append(element("h3", "原始比賽畫面"), element("p", "切到 2D 轉換結果可在相同時間核對球員跑位。", "video-help"), originalDownload);
  document.querySelector(".inspector-scroll").prepend(intro);

  const question = element("section", "", "video-question");
  question.innerHTML = '<h3>影片戰術分析</h3><p id="video-coverage" class="video-help"></p><div class="video-downloads"></div><form><label for="video-question">向本機模型提問</label><textarea id="video-question" rows="3" maxlength="2000" placeholder="例如：哪些跑位值得回看片段確認？"></textarea><button class="play-button" type="submit">分析跑位</button></form><p class="video-help" role="status"></p>';
  byId("inspector-analysis").prepend(question);
  const panel = element("section", "", "video-review");
  question.after(panel);
  const debug = document.body.classList.contains("developer-mode");
  const legend = element("div", "", "s2-legend video-legend");
  document.querySelector(".court-key").append(legend);
  const rosterSummary = document.querySelector(".role-disclosure > summary");
  const roster = document.querySelector(".roster-disclosure");
  const canvas = byId("court");
  const originalCourtLabel = canvas.getAttribute("aria-label");
  const askForm = question.querySelector("form"), askButton = askForm.querySelector("button"), askStatus = question.querySelector('[role="status"]');
  const updateAsk=()=>{const job=jobs.get(state.entry?.clip_id);askButton.disabled=!!reviewing||!model.status.ready||!job?.review_available||!!job.exclusion_reason;};
  addLocalModelNotice(model,askButton);
  model.subscribe(updateAsk);
  const questions = new Map();
  const questionInput = byId("video-question");
  questionInput.addEventListener("input", () => { if (state.entry?.source_kind === "video") questions.set(state.entry.clip_id, questionInput.value); });

  function seekOriginal(time) {
    if (original && media.readyState >= 1) media.currentTime = Math.min(time / 1000, media.duration);
  }

  function showView(showOriginal) {
    original = showOriginal;
    document.body.classList.toggle("video-original-view", original);
    sourceView.setAttribute("aria-pressed", String(original));
    convertedView.setAttribute("aria-pressed", String(!original));
    if (state.clip && sourceId) byId("play").disabled = original && !!media.error;
  }

  function selectView(showOriginal) {
    if (original === showOriginal) return;
    const position = original && media.readyState >= 1 ? Math.round(media.currentTime * 1000) : state.cursor;
    media.pause();
    showView(showOriginal);
    seek(position);
  }

  function setOriginal(clipId) {
    if (sourceId === clipId) return;
    media.pause();
    sourceId = clipId;
    mediaStatus.textContent = "";
    if (clipId) {
      const url = `/api/video/jobs/${clipId}/source`;
      media.src = url;
      originalDownload.href = url;
      originalDownload.download = state.clip.source_video.name;
    } else {
      media.removeAttribute("src");
      media.load();
    }
    showView(!!clipId);
  }

  function setRate() { media.playbackRate = Number(byId("speed").value); }
  function toggleOriginal() {
    if (!media.paused) { media.pause(); return; }
    if (media.ended || state.cursor >= state.clip.timeline.duration_ms) seek(0);
    setRate();
    void media.play().catch(error => {
      if (original && error.name !== "AbortError" && !media.error) mediaStatus.textContent = "無法開始播放，請再按一次播放。";
    });
  }

  media.addEventListener("loadedmetadata", () => seekOriginal(state.cursor));
  media.addEventListener("timeupdate", () => {
    if (original && state.entry?.clip_id === sourceId) seek(Math.round(media.currentTime * 1000), false);
  });
  media.addEventListener("play", () => {
    if (original) { setPlayButton(byId("play"), true); mediaStatus.textContent = ""; }
  });
  media.addEventListener("pause", () => { if (original) setPlayButton(byId("play"), false); });
  media.addEventListener("error", () => {
    if (!sourceId || !media.error) return;
    mediaStatus.textContent = "瀏覽器無法播放這支原片。可下載原始影片，或切換到 2D 轉換結果。";
    if (original) {
      byId("play").disabled = true;
      setPlayButton(byId("play"), false);
    }
  });

  function showJobs() {
    const list = byId("video-jobs");
    const excludedList = byId("video-excluded-jobs");
    list.replaceChildren();
    excludedList.replaceChildren();
    for (const job of jobs.values()) {
      const row = element("li", "");
      const title = element("strong", job.name);
      const excluded = !!job.exclusion_reason;
      row.append(title, element("span", excluded ? "慢動作 · 原檔已保留" : `${captions[job.profile] ?? job.profile} · ${job.message}`,
        job.state === "error"&&!excluded ? "video-job-error" : ""));
      if (job.state === "ready") {
        const actions = element("div", "", "video-job-actions");
        if (!excluded) {
          const watch = element("button", "觀看影片"); watch.type = "button";
          watch.disabled = changingExclusion;
          watch.onclick = () => { dialog.close(); openClip(job.id); };
          actions.append(watch);
        }
        const toggle = element("button", excluded ? "恢復使用" : "棄用慢動作"); toggle.type = "button";
        toggle.disabled = changingExclusion;
        toggle.title = "同一原片的所有轉換版本一併更新";
        toggle.onclick = () => void changeExclusion(job, !excluded);
        actions.append(toggle);
        row.append(actions);
      }
      (excluded ? excludedList : list).append(row);
    }
    byId("video-excluded").hidden = !excludedList.children.length;
    uploadButton.disabled = sending || changingExclusion || !profiles || !!profiles[picker.value]?.length || hasRunningJob();
  }

  function hasRunningJob(){return [...jobs.values()].some(job=>job.state==="running");}

  function pollRunning(delay=2000){
    if (hasRunningJob() && !polling) polling=window.setTimeout(()=>{polling=0;void refresh();},delay);
  }

  function publishEntries() {
    updateEntries([...jobs.values()].filter(job => job.state === "ready" && !job.exclusion_reason).map(job => job.entry));
    updateAsk();
  }

  async function changeExclusion(job, excluded) {
    if (changingExclusion) return;
    catalogVersion++;
    changingExclusion = true;
    showJobs();
    try {
      const change = await json(`/api/video/jobs/${job.id}/exclude`, {method:"POST", headers:{...initialHeaders,"Content-Type":"application/json"},
        body:JSON.stringify({excluded})});
      for (const entry of jobs.values()) {
        if (entry.video_sha256 === change.video_sha256) entry.exclusion_reason = change.exclusion_reason;
      }
      publishEntries();
      status.textContent = excluded ? "已將同一原片的所有轉換版本移出分析片段庫。" : "已恢復這支影片的所有轉換版本。";
    } catch (error) { status.textContent = error.message; }
    finally {
      catalogVersion++;
      changingExclusion = false;
      showJobs();
      pollRunning();
    }
  }

  async function refresh() {
    const version = ++catalogVersion;
    try {
      const data = await json("/api/video/jobs");
      if (version !== catalogVersion || changingExclusion) return;
      profiles = data.profiles;
      jobs.clear();
      for (const job of data.jobs) jobs.set(job.id, job);
      publishEntries();
      const running = hasRunningJob();
      if (!sending) status.textContent = running ? "前處理進度會顯示在對應的工作下方。" : profiles[picker.value]?.length ? `缺少 ${profiles[picker.value].join("、")}` : "";
      pollRunning();
    } catch (error) {
      if (version !== catalogVersion || changingExclusion) return;
      status.textContent = error.message;
      pollRunning(5000);
    }
    showJobs();
  }

  byId("open-video-import").onclick = () => { dialog.showModal(); void refresh(); };
  picker.addEventListener("change", () => { status.textContent = profiles?.[picker.value]?.length ? `缺少 ${profiles[picker.value].join("、")}` : ""; showJobs(); });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    const file = fileInput.files[0];
    if (sending || changingExclusion || !file) return;
    if (file.size === 0 || file.size > 128 * 1024 * 1024) { status.textContent = "請選擇非空且不超過 128 MiB 的影片。"; return; }
    sending = true; showJobs();
    progress.value = 0; progress.hidden = false; status.textContent = "正在上傳影片…";
    try {
      const job = await upload(file, picker.value, byId("video-team0").value, value => { progress.value = value; });
      jobs.set(job.id, job);
      fileInput.value = "";
      updateUploadPreview();
      void refresh();
    } catch (error) { status.textContent = error.message; }
    finally { sending = false; progress.hidden = true; showJobs(); }
  });

  function showReview(result) {
    panel.replaceChildren(element("h3", "本機影片解讀"));
    if (!result) { panel.append(element("p", "提交問題後會顯示觀察、引用及調整建議。", "video-help")); return; }
    const {review} = result.reply, references = new Map(result.citations.map(cite => [cite.evidence_id, cite]));
    if (debug) panel.append(element("p", result.model, "video-help"));
    panel.append(element("p", review.summary));
    for (const [key, label] of [["observations","觀察證據"],["interpretations","跑位解讀"],["defensive_response","對手位置"],["conditional_suggestions","調整建議"]]) {
      if (!review[key].length) continue;
      panel.append(element("h4", label));
      for (const item of review[key]) {
        const row = element("div", "", "video-review-item");
        row.append(element("p", item.text));
        if (item.condition) row.append(element("p", `前提：${item.condition}`, "video-help"));
        for (const id of item.evidence_ids) {
          const cite = references.get(id);
          if (!cite || state.clip?.frames[cite.frame_index]?.t_ms !== cite.t_ms) continue;
          const button = element("button", `${(cite.t_ms / 1000).toFixed(2)}s ↗`, "evidence-time"); button.type = "button";
          button.onclick = () => { selectView(false); seek(cite.t_ms); };
          row.append(button);
        }
        panel.append(row);
      }
    }
    const list = element("ul", "");
    list.append(...review.limitations.map(limit => element("li", limit)));
    panel.append(element("h4", "分析限制"), list);
  }

  function sync() {
    const clipId = state.entry?.source_kind === "video" ? state.entry.clip_id : null;
    document.body.classList.toggle("video-source", !!clipId);
    setOriginal(clipId);
    rosterSummary.textContent = clipId ? "匿名軌跡" : "五人角色";
    roster.open = !!clipId;
    canvas.setAttribute("aria-label", clipId ? "影片匿名球員的球場座標回放，可從右側軌跡名單選取" : originalCourtLabel);
    if (!clipId) return;
    const job = jobs.get(clipId);
    legend.replaceChildren(...[...byId("team-legend").children].map(team => team.cloneNode(true)));
    const summary = byId("video-coverage");
    summary.textContent = coverageText(state.clip, job);
    const downloads = question.querySelector(".video-downloads");
    downloads.replaceChildren();
    for (const [kind, label] of [["tracking","下載 Exporter V2"], ["qa","下載品質報告"]]) {
      const link = element("a", label);
      link.href = `/api/video/jobs/${clipId}/${kind}`;
      link.download = `${clipId}-${kind}.json`;
      downloads.append(link);
    }
    questionInput.value = questions.get(clipId) ?? "";
    updateAsk();
    askStatus.textContent = reviewing === clipId ? "分析中…" : job?.review_available ? "" : "可用定位影格過少，無法分析跑位。";
    showReview(reviews.get(clipId));
  }

  askForm.addEventListener("submit", async event => {
    event.preventDefault();
    const clipId = state.entry?.clip_id;
    if (!jobs.get(clipId)?.review_available || jobs.get(clipId).exclusion_reason || reviewing || !model.status.ready) return;
    reviewing = clipId; askButton.disabled = true; askStatus.textContent = "本機模型分析中…";
    try {
      const result = await json(`/api/video/jobs/${clipId}/analyze`, {method:"POST", headers:{...initialHeaders,"Content-Type":"application/json"},
        body:JSON.stringify({question:questionInput.value})});
      reviews.set(clipId, result);
      if (state.entry?.clip_id === clipId) { showReview(result); panel.scrollIntoView({block:"nearest"}); askStatus.textContent = "分析完成。"; }
    } catch (error) { if (state.entry?.clip_id === clipId) askStatus.textContent = error.message; void model.check(); }
    finally {
      reviewing = null;
      updateAsk();
    }
  });
  return {refresh, sync, get showsOriginal(){return original;}, seekOriginal, toggleOriginal, setRate,
          resetOriginal(){setOriginal(null);}, pauseOriginal(){if (original && !media.paused) media.pause();}};
}
