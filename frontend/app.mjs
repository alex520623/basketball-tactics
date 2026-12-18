import { validateManifest, validateClip, frameAtTime, pointFor, trailSegments,
  courtTransform, clockText, elapsedText, annotationAtFrame, annotationRuns, validateEvidence, validateLLMReview, validateSavedReview, filterClipEntries, validateTactics,
  validateTacticalPackets, validateTacticalReviews, validateNamedPlays, NAMED_PATTERN_NAMES, validateNamedPackets, validateNamedReviews, demoSelectionNote, validateOutcomes } from "/model.mjs";
import { createWorkbench, playTitle, displayClipLabel, playRoles, courtStep, ballColor, analysisIntervals } from "/workbench.mjs";
import { createNamedLLM } from "/named-llm.mjs";
import { createWorkstation, setupS2, renderS2, setPlayButton } from "/workstation.mjs";
import { createVideoUI } from "/video.mjs";
import { createAnnotationUI } from "/annotations.mjs";
import { createPredictionUI } from "/prediction.mjs";
import { createLearnUI, createGuideDiagram, diagramFrames, tacticGuide } from "/learn.mjs";
import { createCatalog } from "/catalog.mjs";
import { createPassDecision } from "/pass-decision.mjs";
import { createTacticsBoard } from "/tactics-board.mjs";

const byId = id => document.getElementById(id);
const canvas = byId("court"), ctx = canvas.getContext("2d");
const state = { manifest: null, clip: null, cursor: 0, playing: false, selected: null, raf: 0,
  lastTick: null, loadId: 0, requestedClipId: null, controller: null, colors: new Map(), rows: new Map(), playerTeams: new Map(),
  evidence: null, evidenceId: null, evidenceError: "", llmStatus: null, llmStatusError: "",
  llmBusy: false, llmPendingClip: null, llmReviews: new Map(), llmErrors: new Map(),
  savedReview: null, savedReviewError: "", tactics: null, tacticsError: "", tacticId: null,
  tacticalPackets: null, tacticalReviews: null, tacticalReviewError: "", entry: null,
  namedPlays: null, namedPlayError: "", namedPlayId: null, namedPackets:null,namedReviews:null,namedPacketError:"",namedLLMError:"" };
const palette = ["#2667b3", "#c66a30", "#52788b", "#ad7155"];
let ui = null;
let catalog = null, namedLLM = null, workstation = null, videoUI = null, annotationUI = null, predictionUI = null, learnUI = null, passDecision = null, tacticsBoard = null;
const controls = ["show-trails", "flip-y", "timeline", "reset", "previous", "play", "next", "speed", "trail-window", "clear-selection"];
const colorFor = id => state.colors.get(id) ?? "#758180";
const nameFor = p => [p.first_name, p.last_name].filter(Boolean).join(" ") || p.player_id;
const warningNames = { OUT_OF_COURT: "場外位置", MISSING_BALL: "缺少球位置", PLAYER_COUNT: "球員資料不完整",
  INVALID_COORDINATE: "位置資料異常", TIME_GAP: "時間間隙", TIMESTAMP_ROLLBACK: "時間回退", video_tracking_coverage: "影片定位缺漏或分群待核對" };
const actionNames = { DRIVE: "突破", CUT: "空切" };
const eventNames = { DRIBBLE: "運球", PASS: "傳球", HOLD: "持球", "DRIBBLE PASS": "運球／傳球",
  "MADE SHOT": "投籃命中", "MISSED SHOT": "投籃未中", "NO POSSESSION": "無持球" };
const actionName = label => actionNames[label] ?? label;
const playerName = id => state.clip?.players.find(p => p.player_id === id);
const playerText = id => id === null ? "未標記" : nameFor(playerName(id) ?? { player_id: id });

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function setEnabled(enabled) {
  for (const id of controls) byId(id).disabled = !enabled;
  if (enabled && state.clip?.timeline.duration_ms === 0) byId("play").disabled = true;
}

function pause() {
  state.playing = false;
  state.lastTick = null;
  cancelAnimationFrame(state.raf);
  videoUI?.pauseOriginal();
  setPlayButton(byId("play"), false);
}

function setTime(time, shouldPause = true) {
  // The tactics board holds one frame; leave the board to move in time again.
  if (!state.clip || state.board) return;
  if (shouldPause) pause();
  state.cursor = Math.max(0, Math.min(time, state.clip.timeline.duration_ms));
  if (shouldPause) videoUI?.seekOriginal(state.cursor);
  render();
}

function tick(now) {
  if (!state.playing) return;
  const delta = state.lastTick === null ? 0 : now - state.lastTick;
  state.lastTick = now;
  const next = state.cursor + delta * Number(byId("speed").value);
  const stop = predictionUI?.stopAt(state.cursor, next) ?? null;
  if (stop !== null) { setTime(stop); return; }
  setTime(next, false);
  if (state.cursor >= state.clip.timeline.duration_ms) pause();
  else state.raf = requestAnimationFrame(tick);
}

function togglePlay() {
  if (!state.clip || state.clip.timeline.duration_ms === 0 || state.board) return;
  if (videoUI?.showsOriginal) { videoUI.toggleOriginal(); return; }
  if (state.playing) return pause();
  if (state.cursor >= state.clip.timeline.duration_ms) state.cursor = 0;
  state.playing = true;
  state.lastTick = null;
  setPlayButton(byId("play"), true);
  state.raf = requestAnimationFrame(tick);
}

function buildRoster() {
  const clip = state.clip;
  state.rows.clear();
  const roster = byId("roster"); roster.replaceChildren();
  const firstTeam = new Map();
  for (const frame of clip.frames) for (const p of frame.players) if (!firstTeam.has(p.player_id)) firstTeam.set(p.player_id, p.team_id);
  state.playerTeams = firstTeam;
  const groups = new Map(clip.teams.map(t => [t.team_id, { team: t, players: [] }]));
  for (const player of clip.players) {
    const tid = firstTeam.get(player.player_id);
    if (!groups.has(tid)) groups.set(tid, { team: { team_id: tid, abbreviation: tid ?? "未知", side: null }, players: [] });
    groups.get(tid).players.push(player);
  }
  const legend = byId("team-legend"); legend.replaceChildren();
  for (const { team, players } of groups.values()) {
    const color = colorFor(team.team_id);
    const label = element("span"); const dot = element("i"); dot.style.background = color;
    label.append(dot, document.createTextNode(team.abbreviation || team.team_id)); legend.append(label);
    const group = element("div", "team-group"), heading = element("div", "team-heading"), mark = element("i"); mark.style.background = color;
    heading.append(mark, document.createTextNode(clip.source_video ? "" : team.side === "home" ? "主隊" : team.side === "visitor" ? "客隊" : "隊伍未知"), element("strong", "", team.abbreviation || team.team_id));
    group.append(heading);
    players.sort((a, b) => (Number(a.jersey) || 0) - (Number(b.jersey) || 0));
    for (const player of players) {
      const button = element("button", "player-row"); button.type = "button";
      button.setAttribute("aria-pressed", "false"); button.setAttribute("aria-label", `選取 ${nameFor(player)}${clip.source_video ? "" : `，球衣 ${player.jersey ?? "未知"}`}`);
      const jersey = element("span", "jersey", player.jersey ?? (clip.source_video ? "" : "?")); jersey.style.background = color;
      const text = element("span"), name = element("span", "player-name", nameFor(player)), coordinates = element("span", "player-coordinates", "—");
      const annotation = element("span", "player-annotation"); annotation.hidden = true;
      text.append(name, coordinates, annotation); button.append(jersey, text, element("span", "player-position", player.position ?? "—"));
      button.addEventListener("click", () => { state.selected = state.selected === player.player_id ? null : player.player_id; render(); });
      group.append(button); state.rows.set(player.player_id, { button, jersey, coordinates, annotation });
    }
    roster.append(group);
  }
  const ballLegend = element("span"), ballDot = element("i"); ballDot.style.background = ballColor;
  ballLegend.append(ballDot, document.createTextNode("球")); if (!clip.source_video) legend.append(ballLegend);
}

function buildWarnings() {
  const warnings = state.clip.quality?.warnings ?? [];
  byId("warnings-stat").textContent = String(warnings.length);
  byId("quality-description").textContent = warnings.length ? "場外與缺漏等觀測已保留紀錄。場外位置不自動夾回球場，也不推斷原因。" : "此片段沒有 Backend 品質警告；仍需核對來源方向與畫面。";
  byId("quality-summary").textContent = `查看 ${warnings.length} 筆警告紀錄`;
  const list = byId("warning-list"); list.replaceChildren();
  for (const warning of warnings) {
    const local = Number.isInteger(warning.frame_index) && warning.frame_index >= 0 && warning.frame_index < state.clip.frames.length;
    const button = element("button", "warning-row", `${local ? `影格 ${warning.frame_index + 1}` : "來源事件"} · ${warningNames[warning.code] ?? warning.code}${warning.player_id ? ` · ID ${warning.player_id}` : ""}`);
    button.type = "button"; button.title = warning.message; button.disabled = !local;
    if (local) button.addEventListener("click", () => setTime(state.clip.frames[warning.frame_index].t_ms));
    list.append(button);
  }
}

function buildAnnotations() {
  const data = state.clip?.research_annotations;
  byId("research-content").hidden = !data;
  byId("show-annotations").disabled = !data;
  byId("research-runs").replaceChildren();
  byId("research-note").textContent = data
    ? `外部研究動作／事件註解 · ${data.samples.length} 筆 · 最大對齊誤差 ${data.alignment.max_abs_error_ms} ms。尚未獨立人工驗證，不代表完整戰術分類。`
    : "此片段沒有外部研究註解；位置與軌跡仍可正常回放。";
  if (!data) return;
  const start = state.clip.frames[data.window.start_frame_index].t_ms;
  const end = state.clip.frames[data.window.end_frame_index].t_ms;
  byId("research-range").textContent = `標註範圍 ${elapsedText(start)}–${elapsedText(end)} · 保留前後文`;
  for (const run of annotationRuns(state.clip)) {
    const time = state.clip.frames[run.start_frame_index].t_ms;
    const label = run.kind === "action" ? `${playerText(run.player_id)} · ${actionName(run.label)}` : eventNames[run.label] ?? run.label;
    const button = element("button", `research-run ${run.kind === "action" ? "action-run" : ""}`, `${elapsedText(time)} ${label}`);
    button.type = "button"; button.dataset.startFrame = String(run.start_frame_index);
    button.dataset.label = run.label; button.dataset.kind = run.kind;
    button.title = `研究原始標籤：${run.label} · 影格 ${run.start_frame_index + 1}–${run.end_frame_index + 1}`;
    button.addEventListener("click", () => {
      const evidence = state.evidence?.actions.find(a => a.player_id === run.player_id && a.annotation.label === run.label && a.range.start_frame_index === run.start_frame_index);
      if (evidence) { state.evidenceId = evidence.evidence_id; renderEvidence(); }
      state.selected = run.player_id; setTime(time);
    });
    byId("research-runs").append(button);
  }
}

function renderAnnotations(index) {
  const sample = annotationAtFrame(state.clip, index);
  byId("research-event").textContent = sample ? eventNames[sample.event_label] ?? sample.event_label ?? "未標記" : "此影格未標註";
  byId("research-handler").textContent = sample ? playerText(sample.ball_handler_id) : "此影格未標註";
  byId("research-actions").textContent = sample?.player_actions.length
    ? sample.player_actions.map(a => `${playerText(a.player_id)} · ${actionName(a.label)}`).join(" ／ ")
    : sample ? "此影格無動作標記" : "";
  for (const [pid, row] of state.rows) {
    const action = sample?.player_actions.find(a => a.player_id === pid);
    const tags = [];
    if (sample?.ball_handler_id === pid) tags.push("研究：持球者");
    if (action) tags.push(actionName(action.label));
    row.annotation.textContent = tags.join(" · ");
    row.annotation.hidden = !byId("show-annotations").checked || !tags.length;
  }
}

function buildEvidence(entry) {
  const data = state.evidence;
  byId("evidence-content").hidden = !data;
  byId("evidence-download").hidden = !data;
  byId("evidence-options").replaceChildren();
  byId("evidence-jumps").replaceChildren();
  byId("evidence-download").removeAttribute("href");
  byId("evidence-note").textContent = state.evidenceError
    ? `移動分析未載入：${state.evidenceError} 回放與研究註解仍可使用。`
    : data ? `${data.actions.length} 段外部研究動作的幾何量測 · 每筆數值可回查來源影格；本區數值本身不判定戰術或動作品質。`
      : "此片段尚無球員移動分析；請選擇標有「移動數據」的片段。";
  renderLLM(); renderSavedReview(entry);
  if (!data) { state.evidenceId = null; return; }
  byId("evidence-download").href = new URL(entry.analysis_path, new URL("/data/manifest.json", location.href)).href;
  state.evidenceId = data.actions[0].evidence_id;
  for (const action of data.actions) {
    const button = element("button", "research-run evidence-option", `${action.player_name} · ${actionName(action.annotation.label)}`);
    button.type = "button"; button.dataset.evidenceId = action.evidence_id;
    button.addEventListener("click", () => {
      state.evidenceId = action.evidence_id; state.selected = action.player_id;
      renderEvidence(); setTime(action.range.start_t_ms);
    });
    byId("evidence-options").append(button);
  }
  renderEvidence();
}

function renderEvidence() {
  const action = state.evidence?.actions.find(a => a.evidence_id === state.evidenceId);
  if (!action) return;
  const value = (v, unit) => Number.isFinite(v) ? `${v.toFixed(2)} ${unit}` : "無足夠資料";
  const range = action.range, motion = action.motion, quality = action.quality;
  byId("evidence-description").textContent = `${action.player_name} · 研究標籤：${actionName(action.annotation.label)} · ${elapsedText(range.start_t_ms)}–${elapsedText(range.end_t_ms)} · 影格 ${range.start_frame_index + 1}–${range.end_frame_index + 1}`;
  byId("evidence-distance").textContent = value(motion.observed_path_length_ft, "ft");
  byId("evidence-speed").textContent = value(motion.mean_speed_ft_s, "ft/s");
  byId("evidence-peak").textContent = value(motion.peak_speed_ft_s, "ft/s");
  byId("evidence-turn").textContent = value(motion.total_abs_heading_change_deg, "°");
  byId("evidence-spatial").replaceChildren();
  for (const [key, label] of [["ball", "距球"], ["nearest_teammate", "最近觀測隊友"], ["nearest_opponent", "最近觀測對手"]]) {
    const stats = action.spatial[key];
    byId("evidence-spatial").append(element("span", "", `${label}：平均 ${value(stats.mean_ft, "ft")} · ${stats.count}/${quality.frame_count} 格`));
  }
  const coverage = quality.motion_coverage_ratio;
  const excluded = Object.values(quality.excluded_intervals).reduce((a, b) => a + b, 0);
  byId("evidence-quality").textContent = `有效移動覆蓋 ${coverage === null ? "無法計算" : `${(coverage * 100).toFixed(1)}%`} · ${motion.observed_motion_time_ms} / ${motion.duration_ms} ms · 排除 ${excluded} 個中斷／缺漏間隔 · 對手未完整 ${quality.incomplete_opponent_frames} 格 · 隊友未完整 ${quality.incomplete_teammate_frames} 格 · 距球缺值 ${quality.missing_ball_distance_frames} 格`;
  for (const button of byId("evidence-options").children) button.setAttribute("aria-pressed", String(button.dataset.evidenceId === state.evidenceId));
  const jumps = [["動作開始", range.start_frame_index], ["最高速度區間終點", motion.peak_speed_end_frame_index],
    ["最近對手距離最小", action.spatial.nearest_opponent.min_frame_index], ["動作結束", range.end_frame_index]];
  byId("evidence-jumps").replaceChildren();
  for (const [label, index] of jumps) {
    if (!Number.isInteger(index)) continue;
    const button = element("button", "research-run", `${label} · 影格 ${index + 1}`);
    button.type = "button"; button.dataset.frameIndex = String(index);
    button.addEventListener("click", () => { state.selected = action.player_id; setTime(state.clip.frames[index].t_ms); });
    byId("evidence-jumps").append(button);
  }
}

const reviewKey = evidence => `${evidence.clip_id}|${evidence.source.input_clip_sha256}`;

async function llmJson(url, options = {}) {
  const response = await fetch(url, { cache: "no-store", ...options });
  let data;
  try { data = await response.json(); } catch { throw new Error("後端尚未提供 LLM API，請啟動更新後的預覽服務。"); }
  if (!response.ok) throw new Error(data.error?.message ?? `LLM 請求失敗（HTTP ${response.status}）。`);
  return data;
}

async function refreshLLMStatus() {
  byId("llm-refresh").disabled = true;
  try {
    state.llmStatus = await llmJson("/api/llm/status"); state.llmStatusError = "";
  } catch (error) { state.llmStatus = null; state.llmStatusError = error.message; }
  finally { byId("llm-refresh").disabled = false; renderLLM(); }
}

function renderLLM() {
  const evidence = state.evidence, config = state.llmStatus;
  const key = evidence ? reviewKey(evidence) : null;
  const result = key ? state.llmReviews.get(key) : null;
  byId("llm-analyze").disabled = !evidence || !config?.configured || state.llmBusy;
  byId("llm-analyze").textContent = state.llmBusy ? "分析中…" : "分析此片段";
  byId("llm-config").textContent = state.llmStatusError || (config
    ? `OpenAI · ${config.model} · ${config.configured ? "已設定憑證（尚需實際呼叫驗證）" : "尚未設定憑證"}` : "正在讀取後端設定…");
  byId("llm-input").hidden = !evidence;
  if (evidence) byId("llm-input").href = `/api/llm/input/${encodeURIComponent(evidence.clip_id)}`;
  else byId("llm-input").removeAttribute("href");
  byId("llm-status").textContent = state.llmBusy
    ? (state.llmPendingClip === evidence?.clip_id ? "正在向 OpenAI 取得分析，請稍候；不會自動重試。" : "另一個片段正在分析；切換畫面不會取消已送出的請求。")
    : key && state.llmErrors.has(key) ? state.llmErrors.get(key)
      : result ? "已取得模型回應；可點擊證據引用核對來源影格。"
        : !evidence ? "此片段沒有 S2 證據，請選擇研究註解片段。"
          : !config?.configured ? config?.reason ?? state.llmStatusError ?? "等待後端設定。"
            : "準備完成；按下「分析此片段」才會呼叫 API。";
  byId("llm-result").hidden = !result;
  byId("llm-sections").replaceChildren();
  if (!result) return;
  byId("llm-summary").textContent = result.review.summary;
  renderReviewSections(result.review, evidence, byId("llm-sections"), "llm-reference");
  byId("llm-result-meta").textContent = `${result.model} · ${result.cached ? "服務快取" : "本次模型回應"} · 格式與引用檢查通過；尚未驗證文字結論的正確性。`;
}

function renderSavedReview(entry) {
  const report = state.savedReview;
  byId("saved-review-content").hidden = !report;
  byId("saved-review-download").hidden = !report;
  byId("saved-review-download").removeAttribute("href");
  byId("saved-review-sections").replaceChildren();
  byId("saved-review-summary").textContent = "";
  byId("saved-review-meta").textContent = "";
  byId("saved-review-status").textContent = state.savedReviewError
    ? `本機報告未顯示：${state.savedReviewError} 回放與可用證據仍可使用。`
    : report ? "已儲存的對話分析 · 直接讀取本機檔案，查看與重播不呼叫模型 API。"
      : "此片段尚無本機分析報告；前三個研究片段已有儲存報告。";
  if (!report) return;
  byId("saved-review-download").href = new URL(entry.review_path, new URL("/data/manifest.json", location.href)).href;
  byId("saved-review-summary").textContent = report.review.summary;
  renderReviewSections(report.review, state.evidence, byId("saved-review-sections"), "saved-reference");
  byId("saved-review-meta").textContent = `${report.provenance.authored_date} · Codex 對話分析 · 追蹤片段與 S2 證據雜湊已核對 · 尚未經獨立教練或影像驗證。引用按鈕可跳到來源影格。`;
}

function renderReviewSections(review, evidence, container, referenceClass) {
  container.replaceChildren();
  const sections = [["observations", "觀察事實"], ["interpretations", "跑位解讀"],
    ["conditional_suggestions", "條件式建議"], ["limitations", "資料不足處"]];
  for (const [name, title] of sections) {
    const section = element("section", "llm-section"); section.append(element("h3", "", title));
    const list = element("ul");
    for (const item of review[name]) {
      const row = element("li");
      row.append(element("p", "", typeof item === "string" ? item : item.text));
      if (item.condition) row.append(element("p", "llm-condition", `前提：${item.condition}`));
      if (item.evidence_ids) {
        const references = element("div", "research-runs");
        for (const id of item.evidence_ids) {
          const action = evidence.actions.find(a => a.evidence_id === id);
          const button = element("button", `research-run ${referenceClass}`, `${action.player_name} · 影格 ${action.range.start_frame_index + 1}–${action.range.end_frame_index + 1}`);
          button.type = "button"; button.dataset.evidenceId = id;
          button.addEventListener("click", () => {
            state.evidenceId = id; state.selected = action.player_id;
            renderEvidence(); setTime(action.range.start_t_ms);
            if (referenceClass === "saved-reference") byId("court-heading").scrollIntoView({ block: "start" });
          });
          references.append(button);
        }
        row.append(references);
      }
      list.append(row);
    }
    if (!review[name].length) list.append(element("li", "", "此次未提供此類分析。"));
    section.append(list); container.append(section);
  }
}

async function analyzeWithLLM() {
  if (!state.evidence || !state.llmStatus?.configured || state.llmBusy) return;
  const evidence = state.evidence, key = reviewKey(evidence);
  state.llmBusy = true; state.llmPendingClip = evidence.clip_id; state.llmErrors.delete(key); renderLLM();
  try {
    const result = validateLLMReview(await llmJson("/api/llm/analyze", {
      method: "POST", headers: { "Content-Type": "application/json", "X-Requested-With": "basketball-tactics" },
      body: JSON.stringify({ clip_id: evidence.clip_id }), signal: AbortSignal.timeout(90000),
    }), evidence);
    state.llmReviews.set(key, result);
  } catch (error) {
    state.llmErrors.set(key, error.name === "TimeoutError" ? "分析等待逾時；不會自動重送，請稍後確認狀態。" : error.message);
  } finally { state.llmBusy = false; state.llmPendingClip = null; renderLLM(); }
}

const tacticRoles = { handler: ["H", "發起持球者候選", "#b36c18"], screener: ["S", "掩護者候選", "#267ca1"],
  handler_defender: ["DH", "前時窗持球者防守配對", "#ad4b75"], screener_defender: ["DS", "前時窗掩護者防守配對", "#7656a5"] };
const currentTactic = () => state.tactics?.candidates.find(c => c.candidate_id === state.tacticId);

function buildTactics(entry) {
  const data = state.tactics;
  byId("tactics-panel").hidden = !data && !state.tacticsError;
  byId("research-panel").hidden = !!data && !state.clip?.research_annotations;
  byId("evidence-panel").hidden = !!data && !state.evidence;
  byId("saved-review-panel").hidden = !!data && !state.savedReview;
  byId("tactics-download").hidden = !data;
  byId("tactics-download").removeAttribute("href");
  byId("tactics-content").hidden = !data?.candidates.length;
  byId("tactics-select").replaceChildren();
  byId("tactics-note").textContent = state.tacticsError ? `戰術資料未載入：${state.tacticsError} 球場回放仍可使用。`
    : data?.candidates.length ? `${data.candidates.length} 個持球掩護候選 · 角色與防守關係尚待核對。`
      : "本規則未找到候選；這不代表片段沒有掩護或其他戰術，也不是已標註的負例。";
  if (!data) { state.tacticId = null; return; }
  byId("tactics-download").href = new URL(entry.tactics_path, new URL("/data/manifest.json", location.href)).href;
  state.tacticId = data.candidates[0]?.candidate_id ?? null;
  for (const candidate of data.candidates) {
    const option = element("option", "", `${elapsedText(candidate.anchor.t_ms)} · ${candidate.roles.handler.player_name} ＋ ${candidate.roles.screener.player_name}`);
    option.value = candidate.candidate_id; byId("tactics-select").append(option);
  }
  byId("tactics-rules").textContent = JSON.stringify(data.method.config, null, 2);
  renderTacticDetails();
}

function tacticJump(label, index, playerId = null) {
  const button = element("button", "research-run", `${label} · ${elapsedText(state.clip.frames[index].t_ms)} · 影格 ${index + 1}`);
  button.type = "button"; button.dataset.frameIndex = String(index);
  button.addEventListener("click", () => { state.selected = playerId; setTime(state.clip.frames[index].t_ms); byId("court-heading").scrollIntoView({ block: "start" }); });
  return button;
}

function renderTacticDetails() {
  renderTacticalReview();
  const c = currentTactic();
  if (!c) return;
  const m = c.metrics, d = c.defense, rules = state.tactics.method.config;
  byId("tactics-roles").replaceChildren();
  for (const [key, [short, label, color]] of Object.entries(tacticRoles)) {
    const role = c.roles[key], button = element("button", "research-run tactics-role", `${short} · ${label}：${role.player_name}`);
    button.type = "button"; button.style.setProperty("--role-color", color); button.dataset.playerId = role.player_id;
    button.addEventListener("click", () => { state.selected = role.player_id; setTime(c.anchor.t_ms); byId("court-heading").scrollIntoView({ block: "start" }); });
    byId("tactics-roles").append(button);
  }
  byId("tactics-metrics").replaceChildren();
  for (const [label, value] of [["兩進攻候選最近距離", `${m.handler_screener_min_ft.toFixed(2)} ft`],
    ["掩護候選與持球防守配對最近距離", `${m.screener_handler_defender_min_ft.toFixed(2)} ft`],
    ["掩護者候選局部速度", `${m.screener_local_speed_ft_s.toFixed(2)} ft/s`],
    ["掩護者候選交會後淨位移", `${m.screener_after_displacement_ft.toFixed(2)} ft`]]) {
    const item = element("div"); item.append(element("span", "", label), element("strong", "", value)); byId("tactics-metrics").append(item);
  }
  byId("tactics-facts").textContent = `${c.roles.handler.player_name} 在前 ${rules.holder_vote_ms} ms 的持球距離投票占比為 ${(m.holder_vote_share * 100).toFixed(0)}%（不是戰術信心）。規則同時檢查接近、離開、掩護候選的局部低速及防守配對接近；${(c.range.start_t_ms / 1000).toFixed(2)}–${(c.range.end_t_ms / 1000).toFixed(2)} 秒間，發起者淨位移 ${m.handler_displacement_ft.toFixed(2)} ft。`;
  byId("tactics-jumps").replaceChildren(tacticJump("交會候選", c.anchor.frame_index), tacticJump("掩護候選與防守配對最近", m.screener_handler_defender_min_frame, c.roles.screener.player_id));
  byId("tactics-defense").textContent = (d.spatial_pairing_exchange
    ? "前後的幾何配對出現交換，可列為換防候選線索；尚未確認實際防守責任。"
    : "前後的幾何配對未達同時交換條件；實際防守方式仍保留未知。") + (d.sustained_two_defender_proximity
      ? ` 交會後兩名防守配對在發起者 ${rules.two_defender_radius_ft} ft 內、且球仍靠近發起者，連續最長 ${m.two_defenders_close_duration_ms} ms。可檢查壓迫／包夾候選，尚未確認協同行為。`
      : ` 雙防守配對靠近的最長時段為 ${m.two_defenders_close_duration_ms} ms，未達 ${rules.sustained_close_min_ms} ms 的原型門檻；不據此排除任何防守方式。`);
  byId("tactics-pairings").textContent = `前時窗：${c.roles.handler.player_name} ↔ ${playerText(d.pairing_before[c.roles.handler.player_id])}；${c.roles.screener.player_name} ↔ ${playerText(d.pairing_before[c.roles.screener.player_id])}。後時窗：${c.roles.handler.player_name} ↔ ${playerText(d.pairing_after[c.roles.handler.player_id])}；${c.roles.screener.player_name} ↔ ${playerText(d.pairing_after[c.roles.screener.player_id])}。`;
  byId("tactics-suggestion").textContent = d.sustained_two_defender_proximity
    ? "若回放確認兩名防守者同時壓迫持球者，可檢查掩護者離開交會點後的接應位置及弱側傳球路線。須先確認球權、可傳球路線與其他防守者位置，才能提出具體選擇。"
    : "可逐格檢查持球者是否實際使用掩護、原配對防守者的路線是否受影響，以及掩護者離開後的接應位置。只有確認接應與傳球路線可用，才適用傳球或調整時機的建議。";
}

function renderTacticalReview() {
  const data = state.tacticalReviews, packets = state.tacticalPackets;
  const p = packets?.packets.find(v => v.candidate_id === state.tacticId);
  const r = data?.reviews.find(v => v.review.candidate_id === state.tacticId)?.review;
  byId("tactical-review-panel").hidden = !state.entry?.tactical_review_path && !state.tacticalReviewError;
  byId("tactical-review-content").hidden = !r;
  byId("tactical-review-download").hidden = !r;
  byId("tactical-review-download").removeAttribute("href");
  byId("tactical-packet-download").removeAttribute("href");
  byId("tactical-review-sections").replaceChildren();
  byId("tactical-review-status").textContent = state.tacticalReviewError
    ? `LLM 解讀未顯示：${state.tacticalReviewError} 回放與可用的 S2 候選仍可使用。`
    : r ? "本次對話由 Codex 依證據包撰寫並儲存 · 查看與重播不呼叫模型 API · 未經獨立戰術驗證。" : "此候選尚無已儲存的 LLM 解讀。";
  if (!r || !p) return;
  const dataUrl = path => new URL(path, new URL("/data/manifest.json", location.href)).href;
  byId("tactical-review-download").href = dataUrl(state.entry.tactical_review_path);
  byId("tactical-packet-download").href = dataUrl(state.entry.tactical_packet_path);
  byId("tactical-review-assessment").textContent = ({ supported_candidate: "支持保留為掩護候選（尚未確認）",
    insufficient_evidence: "證據不足，保留疑問", unsupported_candidate: "目前證據不支持此候選" })[r.assessment];
  byId("tactical-review-assessment").dataset.assessment = r.assessment;
  byId("tactical-review-summary").textContent = r.summary;
  const refs = new Map([...p.snapshots, ...p.four_role_trajectory, ...Object.values(p.measurements)].map(v => [v.evidence_id, v]));
  for (const [key, title] of [["observations", "追蹤觀察"], ["interpretations", "戰術推論"], ["defensive_response", "防守反應"],
    ["conditional_suggestions", "條件式建議"], ["limitations", "限制與待確認"]]) {
    const section = element("section", "llm-section"); section.append(element("h3", "", title));
    const list = element("ul");
    for (const item of r[key]) {
      const li = element("li"); li.append(element("p", "", typeof item === "string" ? item : item.text));
      if (item.condition) li.append(element("p", "llm-condition", `適用前提：${item.condition}`));
      for (const metricKey of item.measurement_keys ?? []) {
        const m = p.measurements[metricKey];
        const value = m.unit === "ratio" ? `${(m.value * 100).toFixed(0)}%` : `${m.value.toFixed(m.unit === "ms" ? 0 : 2)} ${m.unit}`;
        const metric = element("p", "tactical-measurement", `${m.label}：${value}`);
        metric.dataset.measurementKey = metricKey; li.append(metric);
      }
      const jumps = element("div", "research-runs"), seen = new Set();
      for (const id of item.evidence_ids ?? []) {
        const ref = refs.get(id);
        if (seen.has(ref.frame_index)) continue;
        seen.add(ref.frame_index);
        const button = tacticJump("證據", ref.frame_index, ref.player_id ?? null);
        button.classList.add("tactical-review-reference"); button.dataset.evidenceId = id;
        jumps.append(button);
      }
      li.append(jumps); list.append(li);
    }
    section.append(list); byId("tactical-review-sections").append(section);
  }
  byId("tactical-knowledge").replaceChildren();
  // Fixed research link accompanies the versioned local knowledge cards; no remote model request.
  const knowledge = element("p", "", "依據四人角色與全隊位置檢查掩護候選；距離配對不代表真實盯防、接觸或意圖。知識卡與規則版本見下載的證據包。");
  const source = element("a", "", "四人擋拆分析的研究背景 ↗");
  source.href = "https://websites.umich.edu/wiensj/papers/SSAC2016.pdf"; source.target = "_blank"; source.rel = "noopener noreferrer";
  byId("tactical-knowledge").append(knowledge, source);
  byId("tactical-review-meta").textContent = `${data.provenance.authored_date} · 已儲存的對話 LLM 解讀 · 追蹤、候選及證據包 SHA-256 已核對。引用與量測檢查通過不代表戰術判讀準確。`;
}

const currentNamedPlay = () => state.namedPlays?.candidates.find(c => c.candidate_id === state.namedPlayId);


function buildNamedPlays(entry) {
  const data = state.namedPlays;
  state.namedPlayId = data?.candidates[0]?.candidate_id ?? null;
  byId("half-court").checked = Boolean(state.namedPlayId);
  byId("half-court").disabled = !state.namedPlayId;
  byId("named-play-panel").hidden = !data && !state.namedPlayError;
  byId("named-play-content").hidden = !data?.candidates.length;
  byId("named-play-download").hidden = !data;
  byId("named-play-download").removeAttribute("href");
  byId("named-play-select").replaceChildren();
  byId("named-play-roles").replaceChildren();
  byId("named-play-definitions").replaceChildren();
  byId("named-play-note").textContent = state.namedPlayError ? `戰術辨識結果未顯示：${state.namedPlayError} 回放及其他分析仍可使用。`
    : data?.candidates.length ? `找到 ${data.candidates.length} 組跑位符合戰術辨識條件`
      : data ? "這段片段未辨識到支援的戰術，仍可播放查看；這不代表沒有戰術。" + (data.coverage.overlap_deduplicated ? " 與其他片段重疊的相同結果可能已合併。" : "") : "";
  if (!data) return;
  byId("named-play-download").href = new URL(entry.named_play_path, new URL("/data/manifest.json", location.href)).href;
  for (const c of data.candidates) {
    const option = element("option", "", `${playTitle(c)} · ${elapsedText(c.anchor.t_ms)}`);
    option.value = c.candidate_id; byId("named-play-select").append(option);
  }
  for (const definition of Object.values(data.definitions)) {
    const p = element("p"); p.append(element("strong", "", `${definition.name}：`), document.createTextNode(definition.definition));
    byId("named-play-definitions").append(p);
  }
  for(const reference of data.references ?? []) {
    if(!reference.url?.startsWith("https://")) continue;
    const a=element("a","",reference.title);a.href=reference.url;a.target="_blank";a.rel="noopener noreferrer";
    const p=element("p");p.append(a);byId("named-play-definitions").append(p);
  }
  if (data.candidates.length) { byId("show-tactics").checked = false; byId("show-named-play").checked = true; }
  renderNamedPlayDetails();
}

function renderNamedPlayDetails() {
  const c = currentNamedPlay();
  if (!c) return;
  byId("named-play-name").textContent = playTitle(c);
  byId("named-play-basis").textContent = `${state.namedPlays.definitions[c.pattern].definition} 這次分析暫以${c.direction.basket_side === "left" ? "左" : "右"}側籃框為進攻目標；實際攻擊方向仍需確認。`;
  byId("named-play-roles").replaceChildren();
  for (const r of playRoles(c).values()) {
    const button = element("button", "research-run");
    button.type = "button";
    button.style.setProperty("--role-color", r.color);
    button.addEventListener("click", () => { state.selected = r.player_id; render(); });
    const meta=state.clip.players.find(p=>p.player_id===r.player_id);
    const mark=element("span","s2-roster-jersey",meta?.jersey ?? "");
    button.append(mark,element("span","s2-roster-name",r.player_name),element("span","s2-roster-role",r.tag+" "+r.label));
    button.dataset.playerId = r.player_id; button.classList.add("named-play-role");
    byId("named-play-roles").append(button);
  }
  byId("named-play-limits").replaceChildren(...c.limitations.map(t => element("li", "", t)));
  namedLLM?.update();
  catalog?.update();
}

function labelBounds(transform, width) {
  if (transform.origin === undefined) return {left:2, right:width-2};
  const left = transform.map(transform.origin, 0).x;
  return {left:left+2, right:left+state.clip.coordinate_system.court_length*transform.scale/2-2};
}

function drawStepGeometry(step, frame, transform) {
  const notes = { actions: new Map(), occupied: [] };
  if (!step) return notes;
  const screen = point => transform.map(point.x, point.y);
  const at = id => frame.players.find(player => player.player_id === id);
  const opacity = state.playing && step.start !== step.end ?
    Math.max(.25, Math.min(1, (state.cursor-step.startMs+40)/180, (step.endMs-state.cursor+40)/180)) : 1;
  ctx.save(); ctx.globalAlpha = opacity;
  for (const {metric, action, screener, runner} of step.metrics) {
    const first = at(metric.player_id), second = at(metric.other_player_id);
    if (!first || !second) continue;
    const a = screen(first), b = screen(second);
    const mid = { x:(a.x+b.x)/2, y:(a.y+b.y)/2 };
    ctx.strokeStyle = "#29313a"; ctx.lineWidth = 2;
    ctx.setLineDash([4,3]); ctx.beginPath(); ctx.moveTo(a.x,a.y); ctx.lineTo(b.x,b.y); ctx.stroke(); ctx.setLineDash([]);
    if (action === "screen") {
      notes.actions.set(screener, "掩護");
      if (runner) {
        notes.actions.set(runner, "繞出");
        const track = state.clip.trajectories.find(t => t.entity_id === runner);
        if (track) {
          const paths = trailSegments(state.clip,track,step.end,step.endMs-step.startMs);
          for (const path of paths.filter(points => points.length > 1)) {
            const points = path.map(screen);
            ctx.strokeStyle = "#005c55"; ctx.lineWidth = 3; ctx.beginPath();
            points.forEach((pt,i) => i ? ctx.lineTo(pt.x,pt.y) : ctx.moveTo(pt.x,pt.y)); ctx.stroke();
            const tip = points.at(-1), lead = points.findLast(pt => Math.hypot(tip.x-pt.x,tip.y-pt.y)>7);
            if (lead) {
              const angle = Math.atan2(tip.y-lead.y,tip.x-lead.x);
              ctx.save(); ctx.translate(tip.x,tip.y); ctx.rotate(angle); ctx.fillStyle = ctx.strokeStyle;
              ctx.beginPath(); ctx.moveTo(0,0); ctx.lineTo(-12,-5); ctx.lineTo(-12,5); ctx.closePath(); ctx.fill(); ctx.restore();
            }
          }
        }
      }
      const pos = screen(at(screener)); ctx.strokeStyle="#712b24"; ctx.lineWidth=4;
      ctx.beginPath(); ctx.moveTo(pos.x-9,pos.y-16); ctx.lineTo(pos.x+9,pos.y-16);
      ctx.moveTo(pos.x,pos.y-16); ctx.lineTo(pos.x,pos.y-10); ctx.stroke();
    }
    if (action === "handoff") {
      notes.actions.set(metric.player_id,"交接"); notes.actions.set(metric.other_player_id,"接應");
      ctx.fillStyle="#322c23"; ctx.beginPath(); ctx.moveTo(mid.x,mid.y-6);
      ctx.lineTo(mid.x+6,mid.y); ctx.lineTo(mid.x,mid.y+6); ctx.lineTo(mid.x-6,mid.y); ctx.closePath(); ctx.fill();
    }
    // Keep the measured timestamp even when the action concludes a few frames later.
    const measured = state.clip.frames[metric.end_frame_index];
    const text = (action === "handoff" ? "交接  " : "") + metric.value.toFixed(2)+" "+metric.unit+"  ·  "+(measured.t_ms/1000).toFixed(2)+"s";
    ctx.font='bold 13px "Segoe UI",sans-serif'; const w=ctx.measureText(text).width+14;
    const W=canvas.clientWidth,H=canvas.clientHeight;
    const bounds=labelBounds(transform,W);
    const x=Math.max(bounds.left,Math.min(bounds.right-w,mid.x-w/2)), y=mid.y>45 ? mid.y-43 : Math.min(H-24,mid.y+22);
    ctx.strokeStyle="#32383d"; ctx.lineWidth=1; ctx.beginPath(); ctx.moveTo(mid.x,mid.y); ctx.lineTo(x+w/2,y+11); ctx.stroke();
    ctx.fillStyle="#20272d"; ctx.fillRect(x,y,w,22); ctx.fillStyle="#fff";
    ctx.textAlign="center"; ctx.textBaseline="middle"; ctx.fillText(text,x+w/2,y+11);
    notes.occupied.push({x,y,w,h:22});
  }
  ctx.restore(); return notes;
}

function drawTacticReference(frameIndex, transform) {
  const c = currentTactic();
  if (!c || !byId("show-tactics").checked || frameIndex < c.range.start_frame_index || frameIndex > c.range.end_frame_index) return;
  const frame = state.clip.frames[frameIndex];
  const points = Object.fromEntries(frame.players.map(p => [p.player_id, p]));
  const mapping = frameIndex >= c.phases[2].start_frame_index ? c.defense.pairing_after : c.defense.pairing_before;
  ctx.save(); ctx.globalAlpha = 0.8; ctx.lineWidth = 1.5; ctx.setLineDash([5, 4]);
  for (const key of ["handler", "screener"]) {
    const pid = c.roles[key].player_id, a = points[pid], b = points[mapping[pid]];
    if (!a || !b) continue;
    const p = transform.map(a.x, a.y), q = transform.map(b.x, b.y);
    ctx.strokeStyle = tacticRoles[key][2]; ctx.beginPath(); ctx.moveTo(p.x, p.y); ctx.lineTo(q.x, q.y); ctx.stroke();
  }
  ctx.setLineDash([]); ctx.globalAlpha = 1; ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.font = '700 12px "Segoe UI", sans-serif';
  for (const [key, [short, , color]] of Object.entries(tacticRoles)) {
    const point = points[c.roles[key].player_id]; if (!point) continue;
    const p = transform.map(point.x, point.y), radius = Math.max(6, transform.scale * 1.15) + 5;
    ctx.strokeStyle = color; ctx.lineWidth = 2.5; ctx.beginPath(); ctx.arc(p.x, p.y, radius, 0, Math.PI * 2); ctx.stroke();
    const offsets = { handler: [0, -radius - 8], screener: [0, radius + 10], handler_defender: [-radius - 10, 0], screener_defender: [radius + 10, 0] };
    ctx.fillStyle = color; ctx.fillText(short, p.x + offsets[key][0], p.y + offsets[key][1]);
  }
  ctx.restore();
}

function replayTransform(width, height, court) {
  const side = byId("half-court").checked && currentNamedPlay()?.direction.basket_side;
  if (!side) return courtTransform(width, height, court, byId("flip-y").checked, 3);
  const half = court.court_length / 2, origin = side === "right" ? half : 0;
  const base = courtTransform(width, height, {...court, court_length: half}, byId("flip-y").checked, 1);
  return { scale: base.scale, origin, map: (x,y) => base.map(x-origin,y) };
}

function drawCourt(transform) {
  const court = state.clip?.coordinate_system ?? { court_length: 94, court_width: 50 };
  const topLeft = transform.map(0, byId("flip-y").checked ? court.court_width : 0);
  ctx.save(); ctx.translate(topLeft.x, topLeft.y); ctx.scale(transform.scale, transform.scale);
  ctx.fillStyle = "#c9aa81"; ctx.fillRect(0, 0, court.court_length, court.court_width);
  for(let x=0;x<court.court_length;x+=8){ctx.fillStyle="#ceb18b";ctx.fillRect(x,0,4,court.court_width);}
  ctx.strokeStyle = "#b69770"; ctx.lineWidth = 0.06;
  for (let x = 0; x < court.court_length; x += 4) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, court.court_width); ctx.stroke(); }
  ctx.strokeStyle = "#725d44"; ctx.lineWidth = 0.2; ctx.strokeRect(0, 0, court.court_length, court.court_width);
  if (court.court_length === 94 && court.court_width === 50) {
    ctx.beginPath(); ctx.moveTo(47, 0); ctx.lineTo(47, 50); ctx.stroke();
    ctx.beginPath(); ctx.arc(47, 25, 6, 0, Math.PI * 2); ctx.stroke();
    ctx.beginPath(); ctx.arc(47, 25, 2, 0, Math.PI * 2); ctx.stroke();
    for (const mirrored of [false, true]) {
      ctx.save(); if (mirrored) { ctx.translate(94, 0); ctx.scale(-1, 1); }
      ctx.fillStyle = "#baa182"; ctx.fillRect(0, 17, 19, 16); ctx.strokeRect(0, 17, 19, 16);
      ctx.beginPath(); ctx.arc(19, 25, 6, -Math.PI / 2, Math.PI / 2); ctx.stroke();
      ctx.setLineDash([0.6, 0.6]); ctx.beginPath(); ctx.arc(19, 25, 6, Math.PI / 2, Math.PI * 1.5); ctx.stroke(); ctx.setLineDash([]);
      const angle = Math.asin(22 / 23.75), join = 5.25 + Math.sqrt(23.75 ** 2 - 22 ** 2);
      ctx.beginPath(); ctx.moveTo(0, 3); ctx.lineTo(join, 3); ctx.arc(5.25, 25, 23.75, -angle, angle); ctx.lineTo(0, 47); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(4, 22); ctx.lineTo(4, 28); ctx.stroke();
      ctx.strokeStyle = "#8d4e25"; ctx.beginPath(); ctx.arc(5.25, 25, 0.75, 0, Math.PI * 2); ctx.stroke(); ctx.strokeStyle = "#725d44";
      ctx.beginPath(); ctx.arc(5.25, 25, 4, -Math.PI / 2, Math.PI / 2); ctx.stroke();
      ctx.restore();
    }
  }
  ctx.restore();
  ctx.fillStyle = "#a6a6a0"; ctx.font = '11px "Segoe UI", sans-serif'; ctx.textAlign = "center";
  for (const x of [0, court.court_length / 2, court.court_length]) { const p = transform.map(x, byId("flip-y").checked ? -3 : court.court_width + 3); ctx.fillText(`${x} ft`, p.x, p.y); }
}

function drawPlayerNames(frame, transform, width, height, roles, notes) {
  if (!roles.size && !state.selected && !byId("show-names").checked) return;
  const radius = Math.max(8, Math.min(12, transform.scale));
  const occupied = frame.players.map(point => {
    const p = transform.map(point.x, point.y);
    return {x:p.x-radius-4,y:p.y-radius-4,w:2*radius+8,h:2*radius+8};
  });
  occupied.push(...notes.occupied);
  const bounds=labelBounds(transform,width);
  const intersects = (a,b) => a.x < b.x+b.w+2 && a.x+a.w+2 > b.x && a.y < b.y+b.h+2 && a.y+a.h+2 > b.y;
  const ordered = [...frame.players].sort((a,b) => Number(b.player_id===state.selected)-Number(a.player_id===state.selected));
  ctx.save();ctx.font='600 12px "Segoe UI", sans-serif';ctx.textAlign='center';ctx.textBaseline='middle';
  for (const point of ordered) {
    const selected=point.player_id===state.selected;
    const role=roles.get(point.player_id);
    if (!selected && !role && !byId("show-names").checked) continue;
    const meta=state.clip.players.find(p=>p.player_id===point.player_id), p=transform.map(point.x,point.y);
    if (transform.origin !== undefined && (point.x < transform.origin || point.x > transform.origin+state.clip.coordinate_system.court_length/2)) continue;
    const action=notes.actions.get(point.player_id);
    const label=role ? [action || selected || byId("show-names").checked ? meta?.last_name : "", role.label, action && !role.label.includes(action) ? action : ""].filter(Boolean).join(" · ") : selected?nameFor(meta ?? {player_id:point.player_id}):meta?.last_name ?? point.player_id;
    const w=ctx.measureText(label).width+12,h=19;
    let box;
    for (const offset of [radius+14,radius+30,radius+46,radius+62,radius+82]) {
      for (const [dx,dy] of [[0,-offset],[0,offset],[offset,0],[-offset,0],[offset,-offset],[-offset,-offset],[offset,offset],[-offset,offset]]) {
        const candidate={x:Math.max(bounds.left,Math.min(bounds.right-w,p.x+dx-w/2)),y:Math.max(2,Math.min(height-h-2,p.y+dy-h/2)),w,h};
        if (!occupied.some(other=>intersects(candidate,other))) {box=candidate;break;}
      }
      if (box) break;
    }
    if (!box) continue;
    occupied.push(box);
    const x=box.x+w/2,y=box.y+h/2;
    ctx.globalAlpha=selected||!state.selected?1:.7;
    ctx.strokeStyle=selected?'#496981':'#b2bfca';ctx.lineWidth=1.3;
    const distance=Math.hypot(x-p.x,y-p.y)||1;
    ctx.beginPath();ctx.moveTo(p.x+(x-p.x)/distance*(radius+2),p.y+(y-p.y)/distance*(radius+2));ctx.lineTo(x,y);ctx.stroke();
    ctx.fillStyle=role?.color ?? (selected?'#203d57':'#fffffff0');ctx.fillRect(box.x,box.y,w,h);
    ctx.fillStyle=role||selected?'#fff':'#365069';ctx.fillText(label,x,y+.5);
  }
  ctx.restore();
}

function draw(frameIndex) {
  if (renderS2(state,frameIndex,setTime)) return;
  if (videoUI?.showsOriginal) return;
  const box = canvas.getBoundingClientRect(), dpr = Math.min(window.devicePixelRatio || 1, 2);
  const width = box.width, height = box.height;
  const pixelWidth = Math.round(width * dpr), pixelHeight = Math.round(height * dpr);
  if (canvas.width !== pixelWidth || canvas.height !== pixelHeight) { canvas.width = pixelWidth; canvas.height = pixelHeight; }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, width, height);
  const court = state.clip?.coordinate_system ?? { court_length: 94, court_width: 50 };
  const transform = replayTransform(width, height, court);
  byId("half-court").parentElement.lastChild.textContent = transform.origin !== undefined ?
    (transform.origin === 0 ? "左半場" : "右半場") + "（推定）" : "半場";
  ctx.save();
  if (transform.origin !== undefined) {
    const left = transform.map(transform.origin, 0).x;
    ctx.beginPath(); ctx.rect(left-1, 0, court.court_length * transform.scale / 2 + 2, height); ctx.clip();
  }
  drawCourt(transform);
  if (!state.clip) { ctx.restore(); return; }
  const frame = state.clip.frames[frameIndex];
  const named = byId("show-named-play").checked ? currentNamedPlay() : null;
  const roles = playRoles(named);
  const step = courtStep(state.clip, named, frameIndex);
  const research = byId("show-annotations").checked ? annotationAtFrame(state.clip, frameIndex) : null;
  if (byId("show-trails").checked) {
    const windowMs = Number(byId("trail-window").value);
    for (const track of state.clip.trajectories) {
      const current = pointFor(frame, track.entity_type, track.entity_id);
      const role = roles.get(track.entity_id);
      const color = track.entity_type === "ball" ? ballColor : role?.color ?? colorFor(current?.team_id ?? state.playerTeams.get(track.entity_id));
      ctx.strokeStyle = color; ctx.lineWidth = state.selected === track.entity_id ? 2.8 : 1.6;
      ctx.globalAlpha = state.selected && track.entity_type === "player" && state.selected !== track.entity_id ? 0.12 : 0.45;
      for (const path of trailSegments(state.clip, track, frameIndex, windowMs)) {
        for (let j = 1; j < path.length; j++) {
          const end = path[j], age = frame.t_ms - state.clip.frames[end.frame_index].t_ms;
          ctx.globalAlpha = (1-age/windowMs) * (roles.size && !role && track.entity_type === "player" ? .19 : .8);
          const a = transform.map(path[j-1].x,path[j-1].y), b = transform.map(end.x,end.y);
          ctx.beginPath(); ctx.moveTo(a.x,a.y); ctx.lineTo(b.x,b.y); ctx.stroke();
        }
      }
    }
  }
  ctx.globalAlpha = 1;
  const notes = drawStepGeometry(step, frame, transform);
  for (const point of [...frame.players].sort((a,b) => Number(roles.has(a.player_id))-Number(roles.has(b.player_id)))) {
    const p = transform.map(point.x, point.y), meta = state.clip.players.find(row => row.player_id === point.player_id);
    const selected = state.selected === point.player_id, radius = Math.max(8, Math.min(12, transform.scale));
    ctx.globalAlpha = roles.size && !roles.has(point.player_id) && !selected ? .25 : 1;
    if (selected) { ctx.strokeStyle = colorFor(point.team_id); ctx.lineWidth = 1.5; ctx.beginPath(); ctx.arc(p.x, p.y, radius + 4, 0, Math.PI * 2); ctx.stroke(); }
    ctx.fillStyle = roles.get(point.player_id)?.color ?? colorFor(point.team_id); ctx.strokeStyle = "#fff"; ctx.lineWidth = 1.8;
    ctx.beginPath(); ctx.arc(p.x, p.y, radius, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    if (!state.clip.source_video) {
      ctx.fillStyle = "white"; ctx.font = `600 ${Math.max(11, radius * 1.05)}px "Segoe UI", sans-serif`; ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillText(meta?.jersey ?? "?", p.x, p.y + 0.5);
    }
    const action = research?.player_actions.find(a => a.player_id === point.player_id);
    if (action) {
      ctx.globalAlpha = 1; ctx.strokeStyle = action.label === "DRIVE" ? "#c97823" : "#287ba3"; ctx.lineWidth = 3;
      ctx.beginPath(); ctx.arc(p.x, p.y, radius + 5, 0, Math.PI * 2); ctx.stroke();
    }
  }
  ctx.globalAlpha = 1;
  drawTacticReference(frameIndex, transform);
  drawPlayerNames(frame, transform, width, height, roles, notes);
  if (frame.ball) { const p = transform.map(frame.ball.x, frame.ball.y); ctx.fillStyle = ballColor; ctx.strokeStyle = "#312809"; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.arc(p.x, p.y, Math.max(4, transform.scale * 0.65), 0, Math.PI * 2); ctx.fill(); ctx.stroke(); }
  ctx.restore(); ctx.textBaseline = "alphabetic";
}

function render() {
  if (!state.clip) return draw(0);
  const index = frameAtTime(state.clip.frames, state.cursor), frame = state.clip.frames[index];
  byId("timeline").value = String(state.cursor); byId("elapsed").textContent = (state.cursor / 1000).toFixed(2);
  byId("frame-counter").textContent = `影格 ${index + 1} / ${state.clip.frames.length}`;
  byId("period-label").textContent = frame.period === null ? "—" : frame.period <= 4 ? `Q${frame.period}` : `OT${frame.period - 4}`;
  byId("game-clock").textContent = clockText(frame.game_clock_s);
  byId("shot-clock").textContent = Number.isFinite(frame.shot_clock_s) ? frame.shot_clock_s.toFixed(2) : "—";
  byId("previous").disabled = index === 0; byId("next").disabled = index === state.clip.frames.length - 1;
  for (const button of byId("named-play-roles").children) button.setAttribute("aria-pressed", String(button.dataset.playerId === state.selected));
  byId("orientation-note").textContent = `攻擊方向${state.clip.coordinate_system.display_orientation === "unconfirmed" ? "未確認" : "依資料記錄"} · ${byId("flip-y").checked ? "上下翻轉視角" : "原始球場視角"}`;
  for (const [pid, row] of state.rows) {
    const point = frame.players.find(p => p.player_id === pid);
    row.button.setAttribute("aria-pressed", String(state.selected === pid));
    row.coordinates.textContent = point ? `x ${point.x.toFixed(1)} · y ${point.y.toFixed(1)} ft` : "此影格缺少位置";
    if (point) row.jersey.style.background = colorFor(point.team_id);
  }
  byId("ball-info").textContent = frame.ball ? `x ${frame.ball.x.toFixed(1)} · y ${frame.ball.y.toFixed(1)} ft` : "此影格缺少位置";
  const count = (state.clip.quality?.warnings ?? []).filter(w => w.frame_index === index).length;
  byId("current-quality").textContent = count ? `此影格 ${count} 則` : "目前無警告";
  byId("current-quality").classList.toggle("warning", count > 0);
  renderAnnotations(index);
  passDecision?.frame(index);
  tacticsBoard?.frame();
  draw(index);
  ui?.frame(index);
  workstation?.frame(index);
  annotationUI?.frame(index);
  predictionUI?.frame(index);
  learnUI?.frame(index);
  namedLLM?.frame();
  syncModes();
}

// Three main modes; each shows only its own controls. Pass decisions live inside the pass options.
let modeButtons = null;
function currentMode() { return state.board ? "board" : predictionUI?.enabled ? "predict" : "replay"; }
function setupModes() {
  const group = element("div", "segmented mode-switch"); group.id = "mode-switch";
  group.setAttribute("role", "group"); group.setAttribute("aria-label", "操作模式");
  modeButtons = [["replay", "戰術回放"], ["predict", "預測挑戰"], ["board", "戰術板"]].map(([mode, label]) => {
    const b = element("button", "", label); b.type = "button"; b.dataset.mode = mode;
    b.onclick = () => switchMode(mode); group.append(b); return b;
  });
  document.querySelector(".s2-tools").prepend(group);
  syncModes();
}
function switchMode(mode) {
  if (mode !== "board") tacticsBoard.exit();
  if ((mode === "predict") !== predictionUI.enabled) byId("prediction-toggle").click();
  if (mode !== "replay") passDecision.stop();
  if (mode === "board") tacticsBoard.enter();
  syncModes(); render();
}
function syncModes() {
  if (!modeButtons) return;
  const mode = currentMode();
  for (const b of modeButtons) { b.setAttribute("aria-pressed", String(b.dataset.mode === mode)); b.disabled = !state.namedPlayId; }
  for (const name of ["replay", "predict", "board"]) document.body.classList.toggle("mode-" + name, name === mode);
}

async function fetchJson(url, signal, withDigest = false) {
  const response = await fetch(url, { cache: "no-store", signal });
  if (!response.ok) throw new Error(`無法載入片段資料（HTTP ${response.status}）。`);
  if (!withDigest) return response.json();
  const bytes = await response.arrayBuffer();
  const digest = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)), byte => byte.toString(16).padStart(2, "0")).join("");
  return { data: JSON.parse(new TextDecoder().decode(bytes)), digest };
}

async function loadClip(clipId) {
  pause(); state.controller?.abort(); state.controller = new AbortController();
  state.requestedClipId = clipId;
  const loadId = ++state.loadId; const status = byId("load-status");
  status.hidden = false; status.className = "load-status"; status.textContent = "正在載入真實片段…";
  setEnabled(false);
  byId("show-annotations").disabled = true;
  byId("research-start").disabled = true;
  byId("research-content").hidden = true;
  byId("evidence-content").hidden = true;
  byId("evidence-download").hidden = true;
  state.evidence = null; state.evidenceError = "";
  state.savedReview = null; state.savedReviewError = "";
  state.tactics = null; state.tacticsError = "";
  state.tacticalPackets = null; state.tacticalReviews = null; state.tacticalReviewError = ""; state.entry = null;
  videoUI?.resetOriginal();
  passDecision?.clip(); tacticsBoard?.clip();
  state.namedPlays = null; state.namedPlayError = ""; buildNamedPlays(null);
  state.namedPackets=null;state.namedReviews=null;state.namedPacketError="";state.namedLLMError="";namedLLM?.reset();state.outcomes=null;
  renderTacticalReview();
  renderLLM(); renderSavedReview(null); buildTactics(null);
  ui?.loading();
  if (!clipId) {
    state.clip = null; state.cursor = 0; state.selected = null; state.rows.clear();
    byId("roster").replaceChildren();
    byId("match-title").textContent = "本機影片";
    byId("elapsed").textContent = "0.00";
    byId("total-time").textContent = "—";
    byId("timeline").value = "0";
    status.textContent = "目前沒有啟用的片段。可匯入影片或恢復棄用項目。";
    ui?.loaded(); videoUI?.sync(); draw(0);
    return;
  }
  try {
    const entry = state.manifest.clips.find(row => row.clip_id === clipId);
    const clipDocument = await fetchJson(new URL(entry.path, new URL("/data/manifest.json", location.href)), state.controller.signal, true);
    const clip = validateClip(clipDocument.data, entry);
    if (loadId !== state.loadId) return;
    let evidence = null, evidenceError = "", evidenceDigest = "", savedReview = null, savedReviewError = "", tactics = null, tacticsError = "", tacticsDigest = "";
    let tacticalPackets = null, tacticalReviews = null, tacticalReviewError = "";
    let namedPlays = null, namedPlayError = "", namedDigest="",namedPackets=null,namedReviews=null,namedPacketError="",namedLLMError="",outcomes=null;
    if (entry.analysis_path) {
      try {
        const evidenceDocument = await fetchJson(new URL(entry.analysis_path, new URL("/data/manifest.json", location.href)), state.controller.signal, true);
        evidence = validateEvidence(evidenceDocument.data, clip);
        evidenceDigest = evidenceDocument.digest;
      } catch (error) {
        if (error.name === "AbortError") throw error;
        evidenceError = error.message;
      }
    }
    if (entry.review_path) {
      try {
        if (!evidence) throw new Error("缺少可核對的 S2 證據。");
        savedReview = validateSavedReview(await fetchJson(new URL(entry.review_path, new URL("/data/manifest.json", location.href)), state.controller.signal), evidence, clipDocument.digest, evidenceDigest);
      } catch (error) {
        if (error.name === "AbortError") throw error;
        savedReviewError = error.message;
      }
    }
    if (entry.tactics_path) {
      try {
        const document = await fetchJson(new URL(entry.tactics_path, new URL("/data/manifest.json", location.href)), state.controller.signal, true);
        tactics = validateTactics(document.data, clip, clipDocument.digest); tacticsDigest = document.digest;
      } catch (error) {
        if (error.name === "AbortError") throw error;
        tacticsError = error.message;
      }
    }
    if (entry.tactical_review_path) {
      try {
        if (!tactics) throw new Error("缺少可核對的 S2 戰術候選。");
        const packetDocument = await fetchJson(new URL(entry.tactical_packet_path, new URL("/data/manifest.json", location.href)), state.controller.signal, true);
        tacticalPackets = validateTacticalPackets(packetDocument.data, clip, tactics, clipDocument.digest, tacticsDigest);
        tacticalReviews = validateTacticalReviews(await fetchJson(new URL(entry.tactical_review_path, new URL("/data/manifest.json", location.href)), state.controller.signal), tacticalPackets, packetDocument.digest);
      } catch (error) {
        if (error.name === "AbortError") throw error;
        tacticalPackets = null; tacticalReviews = null; tacticalReviewError = error.message;
      }
    }
    if (entry.named_play_path) {
      try {
        const namedDocument=await fetchJson(new URL(entry.named_play_path, new URL("/data/manifest.json", location.href)), state.controller.signal,true);
        namedPlays = validateNamedPlays(namedDocument.data, clip, clipDocument.digest, entry);namedDigest=namedDocument.digest;
      } catch (error) {
        if (error.name === "AbortError") throw error;
        namedPlayError = error.message;
      }
    }
    if(entry.named_packet_path){
      try{
        if(!namedPlays)throw new Error("缺少可核對的戰術辨識結果。");
        const packetDocument=await fetchJson(new URL(entry.named_packet_path,new URL('/data/manifest.json',location.href)),state.controller.signal,true);
        namedPackets=validateNamedPackets(packetDocument.data,clip,namedPlays,clipDocument.digest,namedDigest);
        if(entry.named_review_path){
          try{namedReviews=validateNamedReviews(await fetchJson(new URL(entry.named_review_path,new URL('/data/manifest.json',location.href)),state.controller.signal),namedPackets,packetDocument.digest);}
          catch(error){if(error.name==='AbortError')throw error;namedLLMError=error.message;}
        }
      }catch(error){if(error.name==='AbortError')throw error;namedPacketError=error.message;}
    }
    if(entry.outcome_path && namedPlays){
      // A missing or mismatched outcome file only hides the result card.
      try{outcomes=validateOutcomes(await fetchJson(new URL(entry.outcome_path,new URL("/data/manifest.json",location.href)),state.controller.signal),clip,namedPlays);}
      catch(error){if(error.name==="AbortError")throw error;outcomes=null;}
    }
    if (loadId !== state.loadId) return;
    state.outcomes=outcomes;
    state.namedPlays = namedPlays; state.namedPlayError = namedPlayError;
    state.namedPackets=namedPackets;state.namedReviews=namedReviews;state.namedPacketError=namedPacketError;state.namedLLMError=namedLLMError;
    state.evidence = evidence; state.evidenceError = evidenceError;
    state.savedReview = savedReview; state.savedReviewError = savedReviewError;
    state.tactics = tactics; state.tacticsError = tacticsError;
    state.entry = entry; state.tacticalPackets = tacticalPackets; state.tacticalReviews = tacticalReviews; state.tacticalReviewError = tacticalReviewError;
    state.clip = clip; state.cursor = namedPlays?.candidates[0]?.anchor.t_ms ?? tactics?.candidates[0]?.anchor.t_ms ?? (clip.research_annotations ? clip.frames[clip.research_annotations.window.start_frame_index].t_ms : 0); state.selected = null;
    state.colors = new Map(clip.teams.map((team, index) => [team.team_id, palette[index % palette.length]]));
    const home = clip.teams.find(t => t.side === "home"), away = clip.teams.find(t => t.side === "visitor");
    byId("match-title").textContent = clip.source_video ? clip.source_video.name : `${away?.abbreviation ?? "客隊"} @ ${home?.abbreviation ?? "主隊"}`;
    byId("match-description").textContent = clip.source_video ? "影片來源 · 匿名跑位" : `${clip.game?.game_date ?? "日期未知"} · event ${clip.source_event?.event_id ?? "—"} · 真實追蹤片段`;
    byId("duration-stat").textContent = `${(entry.duration_ms / 1000).toFixed(2)} s`;
    byId("frames-stat").textContent = String(clip.frames.length); byId("players-stat").textContent = `${clip.players.length} 位球員 · 球位置依觀測顯示`;
    byId("timeline").max = String(clip.timeline.duration_ms); byId("total-time").textContent = (clip.timeline.duration_ms / 1000).toFixed(2);
    buildRoster(); buildWarnings(); buildAnnotations(); buildEvidence(entry); buildTactics(entry); renderTacticalReview(); buildNamedPlays(entry); setEnabled(true);
    const preferred = state.namedPlays?.candidates.find(c=>c.name===byId("pattern-filter").value);
    if(preferred){state.namedPlayId=preferred.candidate_id;state.cursor=preferred.anchor.t_ms;byId("named-play-select").value=preferred.candidate_id;renderNamedPlayDetails();}
    ui?.loaded();
    videoUI?.sync();
    byId("research-start").disabled = !clip.research_annotations;
    render(); status.hidden = true;
  } catch (error) {
    if (error.name === "AbortError" || loadId !== state.loadId) return;
    state.clip = null; state.rows.clear(); byId("roster").replaceChildren(); draw(0);
    buildAnnotations();
    state.evidence = null; state.savedReview = null; state.savedReviewError = ""; state.tactics = null; state.tacticsError = "";
    state.entry = null; state.tacticalPackets = null; state.tacticalReviews = null; state.tacticalReviewError = "";
    state.namedPlays = null; state.namedPlayError = "";
    state.namedPackets=null;state.namedReviews=null;state.namedPacketError="";state.namedLLMError="";namedLLM?.reset();state.outcomes=null;
    buildEvidence(null); buildTactics(null); renderTacticalReview(); buildNamedPlays(null);
    ui?.loaded();
    videoUI?.sync();
    status.hidden = false; status.className = "load-status error"; status.textContent = `${error.message} 請確認本機匯出資料與 JSON 0.2.0 規格。`;
  }
}

byId("play").addEventListener("click", togglePlay);
byId("llm-analyze").addEventListener("click", analyzeWithLLM);
byId("llm-refresh").addEventListener("click", refreshLLMStatus);
byId("reset").addEventListener("click", () => setTime(0));
byId("previous").addEventListener("click", () => { if (state.clip) setTime(state.clip.frames[Math.max(0, frameAtTime(state.clip.frames, state.cursor) - 1)].t_ms); });
byId("next").addEventListener("click", () => { if (state.clip) setTime(state.clip.frames[Math.min(state.clip.frames.length - 1, frameAtTime(state.clip.frames, state.cursor) + 1)].t_ms); });
byId("timeline").addEventListener("input", event => setTime(Number(event.target.value)));
for (const id of ["show-trails", "flip-y", "trail-window", "half-court"]) byId(id).addEventListener("change", render);
byId("show-annotations").addEventListener("change", render);
byId("research-start").addEventListener("click", () => {
  const data = state.clip?.research_annotations;
  if (data) setTime(state.clip.frames[data.window.start_frame_index].t_ms);
});
byId("speed").addEventListener("change", () => { state.lastTick = null; videoUI?.setRate(); });
byId("clear-selection").addEventListener("click", () => { state.selected = null; render(); });
byId("clip-select").addEventListener("change", event => loadClip(event.target.value));
byId("show-tactics").addEventListener("change", render);
byId("tactics-select").addEventListener("change", event => {
  byId("show-tactics").checked = true; byId("show-named-play").checked = false;
  state.tacticId = event.target.value; renderTacticDetails();
  const c = currentTactic(); if (c) setTime(c.anchor.t_ms);
});
byId("show-named-play").addEventListener("change", render);
byId("named-play-select").addEventListener("change", event => {
  state.namedPlayId = event.target.value; byId("show-named-play").checked = true; byId("show-tactics").checked = false;
  renderNamedPlayDetails(); const c = currentNamedPlay(); if (c) { state.animateStep = true; setTime(analysisIntervals(state.clip, "named", c)[0]?.startMs ?? c.stages[0].t_ms); }
});
byId("clip-search").addEventListener("input", () => {
  const selected = populateClipOptions(byId("clip-search").value);
  if (selected && selected !== state.clip?.clip_id) loadClip(selected);
});

function populateClipOptions(query = "") {
  const select = byId("clip-select"), previous = state.clip?.clip_id ?? select.value;
  const matches = ui?.filter(filterClipEntries(state.manifest.clips, query)) ?? filterClipEntries(state.manifest.clips, query);
  ui?.list(matches);
  select.replaceChildren();
  for (const entry of matches) { const option = element("option", "", displayClipLabel(entry.label)); option.value = entry.clip_id; select.append(option); }
  select.disabled = !matches.length;
  byId("clip-filter-count").textContent = `${matches.length} / ${state.manifest.clips.length} 個片段${matches.length ? "" : " · 無符合結果，保留目前回放"}`;
  if (!matches.length) { select.append(element("option", "", "沒有符合的片段")); return null; }
  if (matches.some(entry => entry.clip_id === previous)) select.value = previous;
  return select.value;
}
document.addEventListener("visibilitychange", () => { if (document.hidden) pause(); });
document.addEventListener("keydown", event => { if (event.code === "Space" && [document.body, canvas].includes(event.target)) { event.preventDefault(); togglePlay(); } });
// Whole-page full screen for demos (Fullscreen API; webkit prefix for older Safari). F toggles it when no field has focus.
{
  const root = document.documentElement, enter = root.requestFullscreen ?? root.webkitRequestFullscreen;
  const exit = () => (document.exitFullscreen ?? document.webkitExitFullscreen).call(document);
  const active = () => Boolean(document.fullscreenElement ?? document.webkitFullscreenElement);
  if (enter && (document.fullscreenEnabled ?? document.webkitFullscreenEnabled ?? true)) {
    const button = element("button", "stats-button fullscreen-button", "全螢幕"); button.type = "button"; button.id = "toggle-fullscreen";
    const sync = () => { const on = active(); button.textContent = on ? "離開全螢幕" : "全螢幕"; button.setAttribute("aria-pressed", String(on)); button.title = on ? "離開全螢幕（Esc 或 F）" : "整頁全螢幕（F）"; };
    const toggle = () => { try { const r = active() ? exit() : enter.call(root); r?.catch?.(() => {}); } catch {} };
    button.onclick = toggle;
    document.addEventListener("fullscreenchange", sync); document.addEventListener("webkitfullscreenchange", sync);
    document.addEventListener("keydown", event => {
      if (event.key.toLowerCase() === "f" && !event.ctrlKey && !event.metaKey && !event.altKey && [document.body, canvas].includes(event.target)) { event.preventDefault(); toggle(); }
    });
    sync(); document.querySelector(".topbar").append(button);
  }
}
canvas.addEventListener("click", event => {
  if (!state.clip) return;
  const box = canvas.getBoundingClientRect(), transform = replayTransform(box.width, box.height, state.clip.coordinate_system);
  const frame = state.clip.frames[frameAtTime(state.clip.frames, state.cursor)];
  const nearest = frame.players.map(p => { const screen = transform.map(p.x, p.y); return { point: p, distance: Math.hypot(screen.x - (event.clientX - box.left), screen.y - (event.clientY - box.top)) }; }).sort((a, b) => a.distance - b.distance)[0];
  state.selected = nearest && nearest.distance <= Math.max(12, transform.scale * 1.5) ? nearest.point.player_id : null; render();
});
workstation = createWorkstation({state,render});
ui = createWorkbench({ state, loadClip, seek: setTime, render, workstation,
  refilter: () => populateClipOptions(byId("clip-search").value),
  readClip: async entry => validateClip(await fetchJson(new URL(entry.path, new URL("/data/manifest.json", location.href)).href), entry),
  runs: annotationRuns, patternNames: NAMED_PATTERN_NAMES });
namedLLM=createNamedLLM({state,seek:setTime,render});
setupS2({state,render});
annotationUI = createAnnotationUI({state, seek:setTime, render});
predictionUI = createPredictionUI({state, seek:setTime, render, play:() => { if (!state.playing) togglePlay(); }});
learnUI = createLearnUI({state, seek:setTime});
catalog = createCatalog({state, loadClip, guide: tacticGuide,
  readClip: async entry => validateClip(await fetchJson(new URL(entry.path, new URL("/data/manifest.json", location.href)).href), entry),
  diagram: pattern => { const frames = diagramFrames(pattern); if (!frames?.length) return null; const d = createGuideDiagram(pattern); d.show(frames.length - 1, ""); return d.svg; }});
const currentCandidate = () => state.namedPlays?.candidates.find(c => c.candidate_id === state.namedPlayId);
const askCoach = question => namedLLM.coach.ask(question);
passDecision = createPassDecision({state, render, pause, askAI: askCoach, offense: currentCandidate,
  seek: setTime, play: () => { if (!state.playing) togglePlay(); }});
state.passDecision = passDecision;
tacticsBoard = createTacticsBoard({state, render, pause, askAI: askCoach, candidate: currentCandidate});
setupModes();
videoUI = createVideoUI({state, seek:setTime, openClip:loadClip, model:namedLLM.model, updateEntries(entries) {
  if (!state.manifest) return;
  const existing = state.manifest.clips.filter(entry => entry.source_kind === "video");
  if (existing.length === entries.length && existing.every((entry,index) => entry.clip_id === entries[index].clip_id)) return;
  const clips = [...entries, ...state.manifest.clips.filter(entry => entry.source_kind !== "video")];
  state.manifest = validateManifest({...state.manifest, clips});
  const selected = populateClipOptions(byId("clip-search").value);
  if (state.requestedClipId && !clips.some(entry => entry.clip_id === state.requestedClipId)) {
    void loadClip(selected ?? clips[0]?.clip_id ?? null);
  }
}});
new ResizeObserver(render).observe(document.querySelector(".court-wrap"));
refreshLLMStatus();

try {
  state.manifest = validateManifest(await fetchJson("/data/manifest.json"));
  ui.catalog();
  void catalog.start();
  const selected = populateClipOptions();
  byId("clip-search").disabled = false;
  const summary = state.manifest.collection_summary;
  const prototype = state.manifest.prototype_summary;
  const namedSummary = state.manifest.named_play_summary;
  if (namedSummary) {
    byId("collection-note").hidden = false;
    const counts = namedSummary.candidates_by_pattern;
    const distribution = Object.entries(counts).map(([key,count])=>`${NAMED_PATTERN_NAMES[key] ?? key} ${count}`).join("、");
    byId("collection-note").textContent = `戰術辨識 · 已檢查 ${namedSummary.clips_scanned} 個片段，去除重疊後：${distribution}。${demoSelectionNote(state.manifest.demo_selection)}搜尋戰術英文名稱查看。未找到結果不代表沒有戰術；結果數量不代表辨識準確率。已儲存報告保留原本的分析對象。`;
  } else if (prototype) {
    byId("collection-note").hidden = false;
    const reviews = state.manifest.clips.filter(e => e.tactical_review_path).length;
    byId("collection-note").textContent = `戰術原型 · ${prototype.games.length} 場新增 ${prototype.added_clips} 個示例，保留原單場 ${prototype.baseline_clips} 個片段。${reviews ? `其中 ${reviews} 個片段附已儲存的 LLM 解讀；搜尋「LLM」即可篩選。` : "搜尋「戰術原型」可篩選新示例。"} 自動候選與解讀未經獨立戰術驗證。`;
  } else if (summary) {
    const reported = state.manifest.clips.filter(e => e.review_path).length;
    byId("collection-note").hidden = false;
    byId("collection-note").textContent = `完整單場 · ${summary.source_event_count} 個來源事件，${summary.converted_event_count} 個可轉換，${summary.rejected_event_count} 個因空資料或時間衝突保留錯誤紀錄 · ${state.manifest.clips.length} 個回放片段 · ${reported} 份已存分析報告。事件視窗有重疊，event 不等於完整進攻回合。`;
  }
  if (selected) await loadClip(selected);
  else {
    byId("match-title").textContent = "本機影片";
    byId("load-status").textContent = "先匯入籃球影片，完成後即可開啟回放。";
    draw(0);
  }
  void videoUI.refresh();
} catch (error) {
  const status = byId("load-status"); status.hidden = false; status.className = "load-status error";
  status.textContent = `${error.message} 請先準備 Backend 匯出的片段資料。`; draw(0);
}
