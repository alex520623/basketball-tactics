// Prediction mode: pause before the last detected step and ask what happens next.
// Options come from tracking only. The "correct" option is the system's detected step,
// which is itself unconfirmed; distractors swap in a teammate who was clearly elsewhere.
import {analysisIntervals, courtStep, stepRoles, unmeasuredStepDescriptions} from "./workbench.mjs";
import {frameAtTime} from "./model.mjs";

export const PREDICTION_LEAD_MS = 1000;   // pause this long before the last step starts
export const MIN_REPLAY_MS = 500;         // answer replay lasts until the step ends, and at least this long
export const DISTRACTOR_PAIR_FT = 10;     // a swapped-in partner must be at least this far away
export const DISTRACTOR_SPOT_FT = 6;      // a swapped-in single actor must be this far from the real one

const distance = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
const ft = value => value.toFixed(1) + " ft";

function lastName(clip, id) {
  const meta = clip.players.find(p => p.player_id === id);
  return meta?.last_name || meta?.jersey || id;
}

// The last step as a sentence over actor ids, so actors can be swapped for distractors.
export function stepSentence(clip, c, span) {
  const detail = courtStep(clip, c, span.start)?.metrics[0];
  const name = id => lastName(clip, id);
  if (detail) {
    const {metric, action} = detail, ids = [metric.player_id, metric.other_player_id];
    if (ids.some(id => !id)) return null;
    const text = action === "handoff" ? ([a, b]) => `${name(a)} 與 ${name(b)} 手遞手交接`
      : action === "screen" && c.pattern === "chicago" ? ([a, b]) => `${name(a)} 從 ${name(b)} 身旁繞出`
      : action === "screen" ? ([a, b]) => `${name(b)} 掩護，${name(a)} 繞出`
      : ([a, b]) => `${name(a)} 靠近 ${name(b)}`;
    return {ids, text};
  }
  const template = unmeasuredStepDescriptions[span.label];
  if (!template) return null;
  const roles = stepRoles(c), keys = [...new Set([...template.matchAll(/\{(\w+)\}/g)].map(([, key]) => key))];
  const ids = keys.map(key => roles[key]?.player_id);
  if (!ids.length || ids.some(id => !id) || new Set(ids).size !== ids.length) return null;
  return {ids, text: chosen => template.replace(/\{(\w+)\}/g, (_, key) => name(chosen[keys.indexOf(key)])).replace(/[。．]$/u, "")};
}

function correctSlot(candidateId) {
  return [...candidateId].reduce((sum, ch) => sum + ch.charCodeAt(0), 0) % 3;
}

export function predictionQuestion(clip, c) {
  const spans = analysisIntervals(clip, "named", c);
  if (spans.length < 2) return null;
  const last = spans.at(-1), sentence = stepSentence(clip, c, last);
  if (!sentence) return null;
  const frame = clip.frames[last.start], at = id => frame.players.find(p => p.player_id === id);
  if (!sentence.ids.every(at)) return null;
  const pair = sentence.ids.length >= 2;
  const actual = pair ? distance(at(sentence.ids[0]), at(sentence.ids[1])) : 0;
  const teammates = frame.players.filter(p => p.team_id === c.offense_team_id && !sentence.ids.includes(p.player_id));
  const used = new Set(), distractors = [];
  for (const slot of pair ? [0, 1] : [0, 0]) {
    const anchor = at(pair ? sentence.ids[1 - slot] : sentence.ids[0]);
    const minimum = pair ? Math.max(DISTRACTOR_PAIR_FT, actual + DISTRACTOR_SPOT_FT) : DISTRACTOR_SPOT_FT;
    // The nearest teammate that is still clearly wrong is the most plausible distractor.
    const pick = teammates.filter(p => !used.has(p.player_id)).map(p => ({p, d: distance(p, anchor)}))
      .filter(v => v.d >= minimum).sort((a, b) => a.d - b.d)[0];
    if (!pick) return null;
    used.add(pick.p.player_id);
    const ids = [...sentence.ids]; ids[slot] = pick.p.player_id;
    distractors.push({ids, text: sentence.text(ids), correct: false, swapped: pick.p.player_id, partner: pair ? sentence.ids[1 - slot] : sentence.ids[0], distance: pick.d});
  }
  const correct = {ids: sentence.ids, text: sentence.text(sentence.ids), correct: true};
  const options = [...distractors];
  options.splice(correctSlot(c.candidate_id), 0, correct);
  const seconds = (last.startMs / 1000).toFixed(2);
  const fact = pair ? `${seconds} 秒時 ${lastName(clip, sentence.ids[0])} 與 ${lastName(clip, sentence.ids[1])} 相距 ${ft(actual)}` : `發生在 ${seconds} 秒`;
  return {
    options, correctIndex: options.indexOf(correct), stepStartMs: last.startMs,
    explain(choice) {
      const chosen = options[choice];
      if (chosen.correct) return `答對。系統辨識的下一步是「${correct.text}」，${fact}。`;
      const where = pair ? `${lastName(clip, chosen.swapped)} 當時離 ${lastName(clip, chosen.partner)} ${ft(chosen.distance)}`
        : `${lastName(clip, chosen.swapped)} 當時離 ${lastName(clip, chosen.partner)} 的位置 ${ft(chosen.distance)}`;
      return `答錯。系統辨識的下一步是「${correct.text}」，${fact}；${where}。`;
    }
  };
}

export function predictionPlan(clip, c, leadMs = PREDICTION_LEAD_MS) {
  const spans = analysisIntervals(clip, "named", c), question = predictionQuestion(clip, c);
  if (!question) return null;
  const last = spans.at(-1), previous = spans.at(-2);
  const stopIndex = Math.max(previous.start, Math.min(last.start - 1, frameAtTime(clip.frames, last.startMs - leadMs)));
  const duration = clip.timeline.duration_ms;
  return {question, stopMs: clip.frames[stopIndex].t_ms, stopIndex, lastStart: last.start,
    replayUntilMs: Math.min(duration, Math.max(last.endMs, last.startMs + MIN_REPLAY_MS))};
}

// Playback state machine; no DOM. watching → asking → replay → done.
export function createPredictionRun(plan) {
  let phase = "watching", choice = null;
  return {
    get phase() { return phase; },
    get choice() { return choice; },
    // Called with the cursor before and after a playback step. Returns a time to pause at, or null.
    stopAt(previousMs, nextMs) {
      if (phase === "watching" && previousMs <= plan.stopMs && nextMs > plan.stopMs) { phase = "asking"; return plan.stopMs; }
      if (phase === "asking" && nextMs > plan.stopMs) return plan.stopMs;
      if (phase === "replay" && previousMs < plan.replayUntilMs && nextMs >= plan.replayUntilMs) { phase = "done"; return plan.replayUntilMs; }
      return null;
    },
    answer(index) {
      if (phase !== "asking") return null;
      choice = index; phase = "replay";
      return {correct: index === plan.question.correctIndex, explanation: plan.question.explain(index)};
    },
    skip() { if (phase === "asking" || phase === "watching") phase = "done"; },
  };
}

export function createPredictionUI({state, seek, play, render}) {
  const $ = id => document.getElementById(id);
  const node = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
  const toggle = node("button", "prediction-toggle", "預測模式"); toggle.type = "button"; toggle.id = "prediction-toggle";
  toggle.setAttribute("aria-pressed", "false");
  toggle.title = "播放到最後一個步驟前暫停，先猜接下來會發生什麼";
  document.querySelector(".s2-tools").append(toggle);
  const card = node("section", "prediction-card"); card.id = "prediction-card"; card.hidden = true;
  card.setAttribute("role", "dialog"); card.setAttribute("aria-modal", "false"); card.setAttribute("aria-labelledby", "prediction-title");
  document.querySelector(".court-wrap").append(card);
  let enabled = false, key = "", plan = null, run = null, shownAt = 0;
  const runs = new Map();

  function candidate() { return state.namedPlays?.candidates.find(v => v.candidate_id === state.namedPlayId) ?? null; }
  function sync() {
    const c = candidate(), next = c && state.clip ? `${state.clip.clip_id}|${c.candidate_id}` : "";
    toggle.hidden = !c;
    if (next === key) return;
    key = next; card.hidden = true;
    plan = enabled && c ? predictionPlan(state.clip, c) : null;
    run = plan ? runs.get(key) ?? runs.set(key, createPredictionRun(plan)).get(key) : null;
    updateSpoilers();
    if (enabled && c && !plan) notice("這段的最後一步無法產生題目，預測模式不會暫停。");
  }
  function updateSpoilers() {
    document.body.classList.toggle("prediction-pending", Boolean(enabled && run && run.phase !== "replay" && run.phase !== "done"));
  }
  function notice(text) {
    const close = node("button", "text-button", "關閉"); close.type = "button";
    close.onclick = () => { card.hidden = true; toggle.focus(); };
    card.replaceChildren(node("p", "prediction-note", text), close);
    card.hidden = false;
  }
  function ask() {
    const title = node("h2", "", "接下來會發生什麼？"); title.id = "prediction-title";
    const list = node("div", "prediction-options"); list.setAttribute("role", "group"); list.setAttribute("aria-labelledby", "prediction-title");
    plan.question.options.forEach((option, i) => {
      const b = node("button", "prediction-option"); b.type = "button"; b.dataset.index = String(i);
      b.append(node("kbd", "", String(i + 1)), node("span", "", option.text));
      b.onclick = () => choose(i); list.append(b);
    });
    const skip = node("button", "text-button", "略過這題"); skip.type = "button";
    skip.onclick = () => { run.skip(); card.hidden = true; updateSpoilers(); render(); toggle.focus(); };
    card.replaceChildren(title, list, node("p", "prediction-note", "按 1–3 作答，Esc 略過。正確答案是系統辨識的下一步，尚未經人工確認。"), skip);
    card.hidden = false; shownAt = performance.now();
    list.firstElementChild.focus();
  }
  async function choose(index) {
    const result = run.answer(index);
    if (!result) return;
    const responseMs = Math.round(performance.now() - shownAt);
    const status = node("p", "prediction-result " + (result.correct ? "correct" : "wrong"), result.explanation);
    status.setAttribute("role", "status");
    const close = node("button", "text-button", "關閉"); close.type = "button";
    close.onclick = () => { card.hidden = true; $("play").focus(); };
    const saved = node("p", "prediction-note", "正在記錄作答…");
    card.replaceChildren(status, saved, close);
    card.classList.add("answered");
    close.focus();
    updateSpoilers(); render();
    play();
    try {
      const response = await fetch("/api/predictions", {method: "POST", headers: {"Content-Type": "application/json", "X-Requested-With": "basketball-tactics"},
        body: JSON.stringify({clip_id: state.clip.clip_id, candidate_id: state.namedPlayId, options: plan.question.options.map(o => o.text),
          correct_index: plan.question.correctIndex, choice_index: index, stop_ms: Math.round(plan.stopMs), response_ms: responseMs})});
      const body = await response.json();
      if (!response.ok) throw new Error(body.error?.message ?? "記錄失敗");
      state.predictionRecords?.push(body);
      saved.textContent = "已記錄作答。";
    } catch (error) {
      saved.textContent = `作答未記錄：${error.message}`;
    }
  }
  toggle.onclick = () => {
    enabled = !enabled; toggle.setAttribute("aria-pressed", String(enabled));
    runs.clear(); key = "~"; card.hidden = true; card.classList.remove("answered");
    sync(); render();
  };
  card.addEventListener("keydown", event => {
    if (event.key === "Escape") {
      event.preventDefault();
      if (run?.phase === "asking") { run.skip(); updateSpoilers(); render(); }
      card.hidden = true; toggle.focus();
    }
    if (run?.phase === "asking" && /^[1-3]$/.test(event.key)) { event.preventDefault(); choose(Number(event.key) - 1); }
  });
  return {
    frame() { sync(); },
    // Called by the playback loop; returns a time to pause at, or null.
    stopAt(previousMs, nextMs) {
      if (!enabled || !run) return null;
      const before = run.phase, stop = run.stopAt(previousMs, nextMs);
      if (stop !== null && before === "watching") { card.classList.remove("answered"); queueMicrotask(ask); }
      if (stop !== null && before === "asking") queueMicrotask(() => card.querySelector(".prediction-option")?.focus());
      if (stop !== null && before === "replay") queueMicrotask(updateSpoilers);
      return stop;
    },
    get enabled() { return enabled; },
  };
}
