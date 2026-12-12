// User confirmation of named-play candidates. Stored by the local preview server
// (/api/annotations, append-only); nothing here changes candidates or tracking data.
import {NAMED_PATTERN_NAMES, frameAtTime} from "./model.mjs";
import {analysisIntervals, playRoles, shortStageName} from "./workbench.mjs";

export const ANSWER_TEXT = {yes: "是", no: "不是", unsure: "不確定"};
export const PATTERN_CHOICES = [...Object.entries(NAMED_PATTERN_NAMES), ["other", "其他"]];
const patternName = key => key === "other" ? "其他" : NAMED_PATTERN_NAMES[key] ?? key;

export const annotationKey = (clipId, candidateId) => `${clipId}|${candidateId}`;

export function systemPrediction(clip, c) {
  return {pattern: c.pattern, name: c.name, variant: c.variant,
    step_starts: analysisIntervals(clip, "named", c).map(s => s.start),
    roles: Object.fromEntries(Object.entries(c.roles).map(([key, role]) => [key, role.player_id]))};
}

// Records are append-only; the latest one per candidate is the current answer.
export function latestAnnotations(records) {
  const latest = new Map();
  for (const record of records ?? []) latest.set(annotationKey(record.clip_id, record.candidate_id), record);
  return latest;
}

export function badgeState(record) {
  if (!record) return {text: "待確認", kind: "pending"};
  if (record.answer === "unsure") return {text: "不確定", kind: "unsure"};
  if (record.answer === "no" || record.step_starts || record.roles) return {text: "已修正", kind: "corrected"};
  return {text: "已確認 ✓", kind: "confirmed"};
}

// Keep a step start strictly between its neighbours.
export function moveBoundary(starts, index, frame, frameCount) {
  const low = index === 0 ? 0 : starts[index - 1] + 1;
  const high = index === starts.length - 1 ? frameCount - 1 : starts[index + 1] - 1;
  const next = [...starts]; next[index] = Math.max(low, Math.min(high, Math.round(frame)));
  return next;
}

export function rolesValid(roles) {
  const ids = Object.values(roles);
  return new Set(ids).size === ids.length;
}

export function annotationBody({clip, candidate, answer, correctedPattern, note, stepStarts, roles}) {
  const system = systemPrediction(clip, candidate);
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  return {clip_id: clip.clip_id, candidate_id: candidate.candidate_id, system, answer,
    corrected_pattern: answer === "no" ? correctedPattern : null, note: (note ?? "").trim(),
    step_starts: stepStarts && !same(stepStarts, system.step_starts) ? stepStarts : null,
    roles: roles && !same(roles, system.roles) ? roles : null};
}

// Demo seed records (demo_seed: true) still drive badges and prediction mode, but they are not
// anyone's judgement, so they are left out of the counts and reported separately.
export function annotationStats(records, predictions = []) {
  const current = [...latestAnnotations(records).values()];
  const latest = current.filter(r => !r.demo_seed);
  const count = answer => latest.filter(r => r.answer === answer).length;
  const yes = count("yes"), no = count("no"), unsure = count("unsure");
  const rows = new Map();
  for (const r of latest) {
    const row = rows.get(r.system.pattern) ?? {pattern: r.system.pattern, total: 0, cells: new Map()};
    const column = r.answer === "yes" ? r.system.pattern : r.answer === "no" ? r.corrected_pattern : "unsure";
    row.total++; row.cells.set(column, (row.cells.get(column) ?? 0) + 1); rows.set(r.system.pattern, row);
  }
  const columns = [...new Set(latest.map(r => r.answer === "yes" ? r.system.pattern : r.answer === "no" ? r.corrected_pattern : "unsure"))]
    .sort((a, b) => (a === "unsure") - (b === "unsure") || (a === "other") - (b === "other") || patternName(a).localeCompare(patternName(b)));
  const answered = predictions.length, right = predictions.filter(p => p.correct).length;
  return {
    annotated: latest.length, seeded: current.length - latest.length, yes, no, unsure,
    yesRate: latest.length ? yes / latest.length : null,
    decidedRate: yes + no ? yes / (yes + no) : null,
    editedSteps: latest.filter(r => r.step_starts).length, editedRoles: latest.filter(r => r.roles).length,
    confusion: {rows: [...rows.values()].sort((a, b) => patternName(a.pattern).localeCompare(patternName(b.pattern))), columns},
    predictions: {answered, right, rate: answered ? right / answered : null, unconfirmed: predictions.filter(p => p.answer_source === "unconfirmed").length,
      medianMs: answered ? [...predictions.map(p => p.response_ms)].sort((a, b) => a - b)[Math.floor((answered - 1) / 2)] : null},
  };
}

const percent = value => value === null ? "—" : `${Math.round(value * 100)}%`;

export function createAnnotationUI({state, seek, render}) {
  const $ = id => document.getElementById(id);
  const node = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
  state.annotationRecords = [];
  state.predictionRecords = [];
  let loadError = "", key = "", draft = null, editingSteps = false;

  // The badge becomes the button that opens the confirmation panel.
  const old = $("stage-pending"), badge = node("button", "pending-badge", "待確認");
  badge.type = "button"; badge.id = "stage-pending"; badge.hidden = old.hidden;
  badge.setAttribute("aria-describedby", "stage-pending-tip"); badge.setAttribute("aria-haspopup", "dialog");
  badge.setAttribute("aria-expanded", "false"); badge.setAttribute("aria-controls", "annotation-panel");
  old.replaceWith(badge);
  const panel = node("form", "annotation-panel"); panel.id = "annotation-panel"; panel.hidden = true; panel.noValidate = true;
  panel.setAttribute("role", "dialog"); panel.setAttribute("aria-labelledby", "annotation-question");
  badge.closest(".pending-wrap").append(panel);

  // Boundary handles sit over the timeline while step editing is open.
  const scrubber = document.querySelector(".scrubber");
  const handles = node("div", "boundary-handles"); handles.hidden = true; scrubber.append(handles);

  const stats = node("dialog", "annotation-stats"); stats.id = "annotation-stats"; stats.setAttribute("aria-labelledby", "annotation-stats-title");
  document.body.append(stats);
  const statsButton = node("button", "stats-button", "標註統計"); statsButton.type = "button"; statsButton.id = "open-annotation-stats";
  document.querySelector(".topbar").append(statsButton);
  statsButton.onclick = () => { renderStats(); stats.showModal(); };

  function candidate() { return state.namedPlays?.candidates.find(v => v.candidate_id === state.namedPlayId) ?? null; }
  function current() { const c = candidate(); return c && state.clip ? state.annotationRecords && latestAnnotations(state.annotationRecords).get(annotationKey(state.clip.clip_id, c.candidate_id)) : null; }

  async function load() {
    try {
      const response = await fetch("/api/annotations", {cache: "no-store"});
      const body = await response.json();
      if (!response.ok) throw new Error(body.error?.message ?? `HTTP ${response.status}`);
      state.annotationRecords = body.annotations; state.predictionRecords = body.predictions; loadError = "";
    } catch (error) { loadError = `無法讀取標註：${error.message}`; }
    render();
  }

  function newDraft() {
    const c = candidate(), saved = current(), system = systemPrediction(state.clip, c);
    return {answer: saved?.answer ?? null, corrected: saved?.corrected_pattern ?? "", note: saved?.note ?? "",
      steps: [...(saved?.step_starts ?? system.step_starts)], roles: {...(saved?.roles ?? system.roles)}, error: ""};
  }

  function open() {
    if (!candidate()) return;
    draft = newDraft(); panel.hidden = false; badge.setAttribute("aria-expanded", "true");
    badge.closest(".pending-wrap").classList.add("open");
    build();
    (panel.querySelector("input[name=answer]:checked") ?? panel.querySelector("input[name=answer]")).focus();
  }
  function close(restoreFocus = true) {
    if (panel.hidden) return;
    panel.hidden = true; draft = null; editingSteps = false; handles.hidden = true;
    badge.setAttribute("aria-expanded", "false"); badge.closest(".pending-wrap").classList.remove("open");
    if (restoreFocus) badge.focus();
  }
  badge.onclick = () => panel.hidden ? open() : close();

  function build() {
    const c = candidate(), clip = state.clip, name = NAMED_PATTERN_NAMES[c.pattern] ?? c.name;
    const question = node("legend", "", `這段是 ${name} 嗎？`); question.id = "annotation-question";
    const answers = node("fieldset", "annotation-answers"); answers.append(question);
    for (const [value, text] of Object.entries(ANSWER_TEXT)) {
      const label = node("label", "annotation-choice"), input = node("input");
      input.type = "radio"; input.name = "answer"; input.value = value; input.checked = draft.answer === value;
      input.onchange = () => { draft.answer = value; draft.error = ""; correction.hidden = value !== "no"; message.textContent = ""; };
      label.append(input, node("span", "", text)); answers.append(label);
    }
    const correction = node("div", "annotation-correction"); correction.hidden = draft.answer !== "no";
    const select = node("select"); select.id = "annotation-pattern";
    select.append(Object.assign(node("option", "", "請選擇正確戰術"), {value: ""}));
    for (const [value, text] of PATTERN_CHOICES) if (value !== c.pattern) select.append(Object.assign(node("option", "", text), {value}));
    select.value = draft.corrected; select.onchange = () => { draft.corrected = select.value; };
    const patternLabel = node("label", "annotation-field", "正確戰術"); patternLabel.htmlFor = "annotation-pattern";
    correction.append(patternLabel, select);
    const note = node("input"); note.id = "annotation-note"; note.maxLength = 200; note.value = draft.note; note.placeholder = "例如：沒有交接，是直接空切";
    note.oninput = () => { draft.note = note.value; };
    const noteLabel = node("label", "annotation-field", "備註（選填）"); noteLabel.htmlFor = "annotation-note";

    const advanced = node("details", "annotation-advanced");
    advanced.append(node("summary", "", "進階：調整步驟邊界與角色"));
    advanced.ontoggle = () => { editingSteps = advanced.open; drawHandles(); };
    advanced.open = editingSteps || Boolean(current()?.step_starts || current()?.roles);
    const spans = analysisIntervals(clip, "named", c);
    const steps = node("ol", "annotation-steps");
    draft.steps.forEach((start, i) => {
      const li = node("li"), time = node("span", "annotation-step-time"), label = shortStageName(c.pattern, spans[i]?.label ?? "", i).replace(/^[①②③④⑤]/u, "");
      time.tabIndex = 0; time.setAttribute("role", "slider"); time.setAttribute("aria-label", `${label} 起點`);
      time.addEventListener("keydown", stepKeys(i));
      const set = node("button", "text-button", "設為目前時間"); set.type = "button";
      set.onclick = () => updateStep(i, frameAtTime(clip.frames, state.cursor));
      li.append(node("span", "", label), time, set);
      li.dataset.index = String(i); steps.append(li);
    });
    const roles = node("div", "annotation-roles");
    const offenseIds = new Set(clip.frames.flatMap(f => f.players.filter(q => q.team_id === c.offense_team_id).map(q => q.player_id)));
    const offense = clip.players.filter(p => offenseIds.has(p.player_id));
    for (const [roleKey, role] of Object.entries(c.roles)) {
      const id = `annotation-role-${roleKey}`, label = node("label", "annotation-field", playRoles(c).get(role.player_id)?.label ?? roleKey);
      label.htmlFor = id;
      const pick = node("select"); pick.id = id;
      for (const p of offense) pick.append(Object.assign(node("option", "", `${p.last_name ?? p.player_id}${p.jersey ? " #" + p.jersey : ""}`), {value: p.player_id}));
      pick.value = draft.roles[roleKey];
      pick.onchange = () => { draft.roles[roleKey] = pick.value; message.textContent = rolesValid(draft.roles) ? "" : "同一名球員不能擔任兩個角色。"; };
      roles.append(label, pick);
    }
    advanced.append(node("p", "annotation-hint", "拖曳時間軸上的圓點，或聚焦下方秒數後用方向鍵逐格移動（Shift 一次 10 格）。"), steps,
      node("p", "annotation-subhead", "五人角色"), roles);
    const message = node("p", "annotation-error"); message.setAttribute("role", "alert"); message.textContent = loadError || draft.error;
    const save = node("button", "annotation-save", "儲存"); save.type = "submit";
    const cancel = node("button", "text-button", "取消"); cancel.type = "button"; cancel.onclick = () => close();
    const actions = node("div", "annotation-actions"); actions.append(cancel, save);
    const saved = current();
    const meta = saved ? node("p", "annotation-meta", `上次儲存：${ANSWER_TEXT[saved.answer]}${saved.corrected_pattern ? " → " + patternName(saved.corrected_pattern) : ""}（${new Date(saved.created_at).toLocaleString("zh-TW")}）`) : null;
    panel.replaceChildren(...[answers, correction, noteLabel, note, advanced, message, meta, actions].filter(Boolean));
    refreshSteps();
  }

  function refreshSteps() {
    if (!draft) return;
    for (const li of panel.querySelectorAll(".annotation-steps li")) {
      const i = Number(li.dataset.index), frame = state.clip.frames[draft.steps[i]];
      const time = li.querySelector(".annotation-step-time");
      time.textContent = `${(frame.t_ms / 1000).toFixed(2)}s`;
      time.setAttribute("aria-valuemin", "0"); time.setAttribute("aria-valuemax", String(state.clip.frames.length - 1));
      time.setAttribute("aria-valuenow", String(draft.steps[i])); time.setAttribute("aria-valuetext", `${(frame.t_ms / 1000).toFixed(2)} 秒`);
    }
    drawHandles();
  }

  // Arrow keys move a step start by one frame (Shift: ten); shared by the panel and the timeline handles.
  function stepKeys(i) {
    return event => {
      const step = event.shiftKey ? 10 : 1, at = draft.steps[i];
      const target = {ArrowLeft: at - step, ArrowDown: at - step, ArrowRight: at + step, ArrowUp: at + step, Home: 0, End: state.clip.frames.length - 1}[event.key];
      if (target === undefined) return;
      event.preventDefault(); updateStep(i, target);
    };
  }

  function updateStep(index, frame) {
    draft.steps = moveBoundary(draft.steps, index, frame, state.clip.frames.length);
    seek(state.clip.frames[draft.steps[index]].t_ms);
    refreshSteps();
  }

  function drawHandles() {
    handles.hidden = !draft || !editingSteps;
    if (handles.hidden) { handles.replaceChildren(); return; }
    const duration = Math.max(1, state.clip.timeline.duration_ms);
    if (handles.children.length !== draft.steps.length) {
      handles.replaceChildren(...draft.steps.map((_, i) => {
        const h = node("span", "boundary-handle", String(i + 1)); h.tabIndex = 0; h.dataset.index = String(i);
        h.setAttribute("role", "slider"); h.setAttribute("aria-label", `步驟 ${i + 1} 起點`);
        h.addEventListener("keydown", stepKeys(i));
        h.addEventListener("pointerdown", event => {
          if (event.button !== 0) return;
          event.preventDefault(); h.setPointerCapture(event.pointerId); h.focus();
          const move = e => {
            const box = handles.getBoundingClientRect(), ratio = Math.max(0, Math.min(1, (e.clientX - box.left) / box.width));
            updateStep(i, frameAtTime(state.clip.frames, ratio * state.clip.timeline.duration_ms));
          };
          const up = () => { h.removeEventListener("pointermove", move); h.removeEventListener("pointerup", up); h.removeEventListener("pointercancel", up); };
          h.addEventListener("pointermove", move); h.addEventListener("pointerup", up); h.addEventListener("pointercancel", up);
        });
        return h;
      }));
    }
    [...handles.children].forEach((h, i) => {
      const frame = state.clip.frames[draft.steps[i]];
      h.style.left = `${100 * frame.t_ms / duration}%`;
      h.setAttribute("aria-valuemin", "0"); h.setAttribute("aria-valuemax", String(state.clip.frames.length - 1));
      h.setAttribute("aria-valuenow", String(draft.steps[i])); h.setAttribute("aria-valuetext", `${(frame.t_ms / 1000).toFixed(2)} 秒`);
    });
  }

  panel.addEventListener("submit", async event => {
    event.preventDefault();
    const message = panel.querySelector(".annotation-error"), save = panel.querySelector(".annotation-save");
    if (!draft.answer) { message.textContent = "請先選擇是、不是或不確定。"; panel.querySelector("input[name=answer]").focus(); return; }
    if (draft.answer === "no" && !draft.corrected) { message.textContent = "請選擇正確戰術，或選「其他」。"; $("annotation-pattern").focus(); return; }
    if (!rolesValid(draft.roles)) { message.textContent = "同一名球員不能擔任兩個角色。"; return; }
    const body = annotationBody({clip: state.clip, candidate: candidate(), answer: draft.answer, correctedPattern: draft.corrected,
      note: draft.note, stepStarts: draft.steps, roles: draft.roles});
    save.disabled = true; message.textContent = "儲存中…";
    try {
      const response = await fetch("/api/annotations", {method: "POST", headers: {"Content-Type": "application/json", "X-Requested-With": "basketball-tactics"}, body: JSON.stringify(body)});
      const result = await response.json();
      if (!response.ok) throw new Error(result.error?.message ?? `HTTP ${response.status}`);
      state.annotationRecords.push(result);
      close(); render();
    } catch (error) {
      message.textContent = `未儲存：${error.message}`; save.disabled = false;
    }
  });
  panel.addEventListener("keydown", event => { if (event.key === "Escape") { event.preventDefault(); close(); } });
  handles.addEventListener("keydown", event => { if (event.key === "Escape") { event.preventDefault(); close(); } });
  document.addEventListener("pointerdown", event => {
    if (panel.hidden) return;
    const path = event.composedPath();
    if (![panel, badge, document.querySelector(".transport")].some(e => path.includes(e))) close(false);
  });

  function renderStats() {
    const s = annotationStats(state.annotationRecords, state.predictionRecords);
    const total = state.manifest?.clips.reduce((sum, e) => sum + (e.named_play_names?.length ?? 0), 0) ?? 0;
    const head = node("div", "dialog-heading"), title = node("h2", "", "標註統計"); title.id = "annotation-stats-title";
    const closeButton = node("button", "", "✕"); closeButton.type = "button"; closeButton.setAttribute("aria-label", "關閉標註統計");
    closeButton.onclick = () => stats.close(); head.append(title, closeButton);
    const summary = node("dl", "annotation-summary");
    const item = (label, value) => { const d = node("div"); d.append(node("dt", "", label), node("dd", "", value)); summary.append(d); };
    item("已標註候選", `${s.annotated}${total ? " / " + total : ""}`);
    item("系統預測正確率（答「是」／已標註）", s.annotated ? `${percent(s.yesRate)}（${s.yes} / ${s.annotated}）` : "—");
    item("排除「不確定」", s.yes + s.no ? `${percent(s.decidedRate)}（${s.yes} / ${s.yes + s.no}）` : "—");
    item("不是／不確定", `${s.no} / ${s.unsure}`);
    item("修改步驟邊界／角色", `${s.editedSteps} / ${s.editedRoles}`);
    item("預測模式答對", s.predictions.answered ? `${percent(s.predictions.rate)}（${s.predictions.right} / ${s.predictions.answered}），作答時間中位數 ${(s.predictions.medianMs / 1000).toFixed(1)} 秒${s.predictions.unconfirmed ? `；其中 ${s.predictions.unconfirmed} 題答案未經確認` : ""}` : "尚未作答");
    const children = [head, summary];
    if (s.confusion.rows.length) {
      const table = node("table", "annotation-confusion"), caption = node("caption", "", "混淆情況：列為系統預測，欄為你的答案");
      const header = node("tr"); header.append(node("th", "", "系統預測"), ...s.confusion.columns.map(col => node("th", "", col === "unsure" ? "不確定" : patternName(col))), node("th", "", "合計"));
      const thead = node("thead"); thead.append(header);
      const tbody = node("tbody");
      for (const row of s.confusion.rows) {
        const tr = node("tr"); tr.append(node("th", "", patternName(row.pattern)));
        for (const col of s.confusion.columns) { const td = node("td", col === row.pattern ? "diagonal" : "", String(row.cells.get(col) ?? 0)); tr.append(td); }
        tr.append(node("td", "", String(row.total))); tbody.append(tr);
      }
      table.append(caption, thead, tbody); children.push(table);
    } else children.push(node("p", "", "還沒有標註。點戰術名稱旁的「待確認」開始。"));
    const download = node("a", "text-button", "下載原始標註 JSON"); download.href = "/api/annotations"; download.download = "annotations.json";
    children.push(node("p", "annotation-hint", "標註者只有你一人：數字代表你的判斷與系統是否一致，不是獨立驗證的準確率。"), download);
    if (s.seeded) children.push(node("p", "annotation-hint", `另有 ${s.seeded} 筆展示用預設確認，只讓預測模式有題目，不計入以上統計。`));
    if (loadError) children.push(node("p", "annotation-error", loadError));
    stats.replaceChildren(...children);
  }

  void load();
  return {
    frame() {
      const c = candidate(), next = c && state.clip ? annotationKey(state.clip.clip_id, c.candidate_id) : "";
      if (next !== key) { key = next; close(false); }
      if (!c) return;
      const view = badgeState(current());
      badge.textContent = view.text; badge.dataset.state = view.kind;
      const saved = current();
      if (saved) $("stage-pending-tip").textContent = `你的答案：${ANSWER_TEXT[saved.answer]}${saved.corrected_pattern ? " → " + patternName(saved.corrected_pattern) : ""}${saved.note ? "；" + saved.note : ""}。點一下可修改。`;
      if (draft) drawHandles();
    },
  };
}
