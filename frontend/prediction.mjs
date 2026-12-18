// Prediction mode: pause before the last step and ask what happens next.
// Options come from tracking only. The correct option is the last step, taken from the
// user's confirmation (corrected steps and roles when given). Distractors are checked
// against what actually happens next: a swapped-in teammate who was clearly elsewhere,
// or a different action (cut, shot, pass back, second screen) that the tracking rules out.
import {analysisIntervals, courtStep, stepRoles, unmeasuredStepDescriptions} from "./workbench.mjs";
import {frameAtTime} from "./model.mjs";
import {ballHolder, BASKETS} from "./pass-options.mjs";
import {badgeState, latestAnnotations, annotationKey} from "./annotations.mjs";

export const PREDICTION_LEAD_MS = 1000;   // pause this long before the last step starts
export const MIN_REPLAY_MS = 500;         // answer replay lasts until the step ends, and at least this long
export const DISTRACTOR_PAIR_FT = 10;     // a swapped-in partner must be at least this far away
export const DISTRACTOR_SPOT_FT = 6;      // a swapped-in single actor must be this far from the real one
// Action distractors: what must stay true between the pause and the end of the replay.
export const CUT_FROM_FT = 12;            // only players at least this far from the basket can "cut"
export const CUT_RULED_OUT_FT = 8;        // ... and the cut is ruled out if they never get this close
export const CUT_CLOSE_FT = 6;            // ... nor close more than this distance
export const SHOT_RIM_FT = 10;            // a shot is ruled out if the ball stays below rim height
export const SHOT_MAX_FT = 30;            // no shot option beyond this distance from the basket
export const LAYUP_FT = 5;                // within this, a shot is a layup
export const POST_SHOT_FT = 12;           // within this, a shot is a post turn-around
export const THREE_FT = 22;               // beyond this, a shot is a three
export const HOLDER_LOOKBACK = 12;        // frames searched back for the holder at the pause (0.48 s)
export const PASS_HISTORY_MS = 6000;      // who passed to the holder: last other holder in this window
export const RESCREEN_RULED_OUT_FT = 6;   // a second screen is ruled out if the two never get this close

const distance = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
const ft = value => value.toFixed(1) + " ft";
const SCREENER_KEYS = ["screener", "down_screener", "low_screener", "back_screener", "screen_1", "screen_2", "post_a"];
const RUNNER_KEYS = ["receiver", "initiator"];

function lastName(clip, id) {
  const meta = clip.players.find(p => p.player_id === id);
  return meta?.last_name || meta?.jersey || id;
}

export const REJECTED_NOTICE = "此片段已標註為非此戰術，不出題";
export const UNCONFIRMED_NOTICE = "這段還沒確認，預測模式不出題。先點徽章確認，或開啟「包含未確認片段」。";

// Which candidates can be asked, and from whose answer. A "yes" answer is confirmed, or corrected
// when it moved step boundaries or roles; both use the user's annotation. A "no" answer means the
// clip is not this tactic, so it is never asked. Unlabelled and unsure clips only when included.
export function predictionSource(record, includeUnconfirmed = false) {
  if (record?.answer === "no") return {use: false, source: "rejected", record: null};
  const kind = badgeState(record).kind;
  if (kind === "confirmed" || kind === "corrected") return {use: true, source: kind, record};
  return {use: includeUnconfirmed, source: "unconfirmed", record: null};
}

// System steps with the user's corrected step starts, and a map from system to corrected players.
export function predictionSteps(clip, c, record = null) {
  const base = analysisIntervals(clip, "named", c);
  const starts = record?.step_starts ?? base.map(s => s.start);
  const spans = base.map((s, i) => {
    const start = starts[i], end = i < base.length - 1 ? starts[i + 1] - 1 : Math.max(s.end, start);
    return {...s, start, end, startMs: clip.frames[start].t_ms, endMs: clip.frames[end].t_ms, system: s};
  });
  const roleMap = new Map();
  for (const [key, id] of Object.entries(record?.roles ?? {})) if (record.system.roles[key]) roleMap.set(record.system.roles[key], id);
  return {spans, map: id => roleMap.get(id) ?? id};
}

// The last step as a sentence over actor ids, so actors can be swapped for distractors.
export function stepSentence(clip, c, span, map = id => id) {
  const detail = courtStep(clip, c, (span.system ?? span).start)?.metrics[0];
  const name = id => lastName(clip, id);
  if (detail) {
    const {metric, action} = detail, ids = [metric.player_id, metric.other_player_id].map(id => id && map(id));
    if (ids.some(id => !id) || ids[0] === ids[1]) return null;
    const text = action === "handoff" ? ([a, b]) => `${name(a)} 與 ${name(b)} 手遞手交接`
      : action === "screen" && c.pattern === "chicago" ? ([a, b]) => `${name(a)} 從 ${name(b)} 身旁繞出`
      : action === "screen" ? ([a, b]) => `${name(b)} 掩護，${name(a)} 繞出`
      : ([a, b]) => `${name(a)} 靠近 ${name(b)}`;
    return {ids, text};
  }
  const template = unmeasuredStepDescriptions[span.label];
  if (!template) return null;
  const roles = stepRoles(c), keys = [...new Set([...template.matchAll(/\{(\w+)\}/g)].map(([, key]) => key))];
  const ids = keys.map(key => roles[key]?.player_id && map(roles[key].player_id));
  if (!ids.length || ids.some(id => !id) || new Set(ids).size !== ids.length) return null;
  return {ids, text: chosen => template.replace(/\{(\w+)\}/g, (_, key) => name(chosen[keys.indexOf(key)])).replace(/[。．]$/u, "")};
}

const hash = text => [...text].reduce((sum, ch) => sum + ch.charCodeAt(0), 0);

// Different-action options that fit the moment (who holds the ball, where players stand) and that
// the tracking from the pause to the end of the replay rules out.
export function actionOptions(clip, c, {stopIndex, endIndex, actors, map = id => id}) {
  const frames = clip.frames.slice(stopIndex, endIndex + 1), stop = clip.frames[stopIndex];
  const basket = BASKETS[c.direction.basket_side], name = id => lastName(clip, id);
  const at = (frame, id) => frame.players.find(p => p.player_id === id);
  const offense = id => at(stop, id)?.team_id === c.offense_team_id;
  const holderAt = frame => { const h = ballHolder(frame); return h && h.team_id === c.offense_team_id ? h.player_id : null; };
  let holder = null;
  for (let i = stopIndex; i >= Math.max(0, stopIndex - HOLDER_LOOKBACK) && !holder; i--) holder = holderAt(clip.frames[i]);
  const options = [];
  // Cut: a player away from the basket who never gets near it.
  const people = [...actors, ...stop.players.filter(p => p.team_id === c.offense_team_id).map(p => p.player_id).filter(id => !actors.includes(id))];
  for (const id of people) {
    const from = distance(at(stop, id), basket);
    if (from < CUT_FROM_FT) continue;
    const closest = Math.min(...frames.map(f => at(f, id)).filter(Boolean).map(p => distance(p, basket)));
    if (closest < CUT_RULED_OUT_FT || from - closest > CUT_CLOSE_FT) continue;
    options.push({kind: "action", action: "cut", subject: id, text: `${name(id)} ${id === holder ? "運球" : "空手"}切入籃下`,
      fact: `${name(id)} 接下來最近離籃框 ${ft(closest)}`});
  }
  if (holder) {
    // Shot by the holder, named by where the holder stands; ruled out if the ball stays below the rim.
    const from = distance(at(stop, holder), basket), peak = Math.max(...frames.map(f => f.ball?.z ?? 0));
    if (from <= SHOT_MAX_FT && peak < SHOT_RIM_FT) {
      const shot = from <= LAYUP_FT ? "籃下直接上籃" : from <= POST_SHOT_FT ? "轉身投籃" : from >= THREE_FT ? "直接三分出手" : "直接跳投";
      options.push({kind: "action", action: "shot", subject: holder, text: `${name(holder)} ${shot}`, fact: `球接下來最高 ${ft(peak)}，沒有到籃框高度`});
    }
    // Pass back to whoever had the ball before; ruled out if it never returns to them.
    let passer = null;
    for (let i = stopIndex - 1; i >= 0 && stop.t_ms - clip.frames[i].t_ms <= PASS_HISTORY_MS && !passer; i--) {
      const h = holderAt(clip.frames[i]);
      if (h && h !== holder) passer = h;
    }
    if (passer && at(stop, passer) && !frames.some(f => holderAt(f) === passer)) {
      options.push({kind: "action", action: "pass_back", subject: holder, object: passer, text: `${name(holder)} 回傳給 ${name(passer)}`, fact: `球接下來沒有回到 ${name(passer)} 手上`});
    }
  }
  // Second screen, only where the play has screen roles; ruled out if the two never come close.
  const spans = analysisIntervals(clip, "named", c);
  const measured = spans.map(s => courtStep(clip, c, s.start)?.metrics[0]).find(d => d?.action === "screen" && d.runner);
  const roleId = keys => keys.map(k => c.roles[k]?.player_id).find(Boolean);
  const screener = map(measured?.screener ?? roleId(SCREENER_KEYS) ?? ""), runner = map(measured?.runner ?? roleId(RUNNER_KEYS) ?? "");
  if (screener && runner && screener !== runner && offense(screener) && offense(runner)) {
    const closest = Math.min(...frames.map(f => at(f, screener) && at(f, runner) ? distance(at(f, screener), at(f, runner)) : Infinity));
    if (closest >= RESCREEN_RULED_OUT_FT && Number.isFinite(closest)) {
      options.push({kind: "action", action: "rescreen", subject: screener, text: `${name(screener)} 再替 ${name(runner)} 掩護一次`,
        fact: `${name(screener)} 與 ${name(runner)} 接下來最近相距 ${ft(closest)}`});
    }
  }
  return options;
}

function personSwaps(c, frame, sentence) {
  const at = id => frame.players.find(p => p.player_id === id);
  const pair = sentence.ids.length >= 2;
  const actual = pair ? distance(at(sentence.ids[0]), at(sentence.ids[1])) : 0;
  const teammates = frame.players.filter(p => p.team_id === c.offense_team_id && !sentence.ids.includes(p.player_id));
  const swaps = [];
  for (const slot of pair ? [0, 1] : [0]) {
    const partner = pair ? sentence.ids[1 - slot] : sentence.ids[0], anchor = at(partner);
    const minimum = pair ? Math.max(DISTRACTOR_PAIR_FT, actual + DISTRACTOR_SPOT_FT) : DISTRACTOR_SPOT_FT;
    // The nearest teammate that is still clearly wrong is the most plausible distractor.
    const pick = teammates.map(p => ({p, d: distance(p, anchor)})).filter(v => v.d >= minimum).sort((a, b) => a.d - b.d)[0];
    if (!pick) continue;
    const ids = [...sentence.ids]; ids[slot] = pick.p.player_id;
    swaps.push({kind: "person", ids, text: sentence.text(ids), swapped: pick.p.player_id, partner, distance: pick.d, pair});
  }
  return swaps;
}

export function predictionPlan(clip, c, {record = null, leadMs = PREDICTION_LEAD_MS} = {}) {
  const {spans, map} = predictionSteps(clip, c, record);
  if (spans.length < 2) return null;
  const last = spans.at(-1), previous = spans.at(-2), sentence = stepSentence(clip, c, last, map);
  if (!sentence) return null;
  const frame = clip.frames[last.start], at = id => frame.players.find(p => p.player_id === id);
  if (!sentence.ids.every(at)) return null;
  const stopIndex = Math.max(previous.start, Math.min(last.start - 1, frameAtTime(clip.frames, last.startMs - leadMs)));
  const replayUntilMs = Math.min(clip.timeline.duration_ms, Math.max(last.endMs, last.startMs + MIN_REPLAY_MS));
  const endIndex = frameAtTime(clip.frames, replayUntilMs);
  const correct = {kind: "correct", ids: sentence.ids, text: sentence.text(sentence.ids), correct: true};
  // Prefer actions by the real actors, so knowing who acts next does not give the answer away.
  const salt = hash(c.candidate_id);
  const actions = actionOptions(clip, c, {stopIndex, endIndex, actors: sentence.ids, map})
    .filter(o => o.text !== correct.text)
    .map((o, i, all) => ({o, rank: (sentence.ids.includes(o.subject) ? 0 : 10) + (i + salt) % all.length}))
    .sort((a, b) => a.rank - b.rank).map(v => v.o);
  if (!actions.length) return null;
  const swaps = personSwaps(c, frame, sentence);
  const distractors = [actions[0], swaps[salt % Math.max(1, swaps.length)] ?? actions[1]].filter(Boolean);
  if (distractors.length < 2) return null;
  const options = distractors.map(o => ({...o, correct: false}));
  options.splice(salt % 3, 0, correct);
  const pair = sentence.ids.length >= 2;
  const seconds = (last.startMs / 1000).toFixed(2);
  const fact = pair ? `${seconds} 秒時 ${lastName(clip, sentence.ids[0])} 與 ${lastName(clip, sentence.ids[1])} 相距 ${ft(distance(at(sentence.ids[0]), at(sentence.ids[1])))}` : `發生在 ${seconds} 秒`;
  const question = {
    options, correctIndex: options.indexOf(correct), stepStartMs: last.startMs,
    explain(choice) {
      const chosen = options[choice];
      if (chosen.correct) return `答對。下一步是「${correct.text}」，${fact}。`;
      const why = chosen.kind === "action" ? chosen.fact
        : `${lastName(clip, chosen.swapped)} 當時離 ${lastName(clip, chosen.partner)}${chosen.pair ? "" : " 的位置"} ${ft(chosen.distance)}`;
      return `答錯。下一步是「${correct.text}」，${fact}；${why}。`;
    }
  };
  return {question, stopMs: clip.frames[stopIndex].t_ms, stopIndex, lastStart: last.start, endIndex, replayUntilMs};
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
  const include = node("button", "prediction-toggle prediction-include", "包含未確認片段"); include.type = "button"; include.id = "prediction-unconfirmed";
  include.setAttribute("aria-pressed", "false"); include.hidden = true;
  include.title = "預設只用你標為「是」或已修正的片段出題";
  document.querySelector(".s2-tools").append(toggle, include);
  const card = node("section", "prediction-card"); card.id = "prediction-card"; card.hidden = true;
  card.setAttribute("role", "dialog"); card.setAttribute("aria-modal", "false"); card.setAttribute("aria-labelledby", "prediction-title");
  document.querySelector(".court-wrap").append(card);
  let enabled = false, includeUnconfirmed = false, key = "", plan = null, run = null, source = null, shownAt = 0;
  const runs = new Map();

  function candidate() { return state.namedPlays?.candidates.find(v => v.candidate_id === state.namedPlayId) ?? null; }
  function sync() {
    const c = candidate(), record = c && state.clip ? latestAnnotations(state.annotationRecords).get(annotationKey(state.clip.clip_id, c.candidate_id)) : null;
    // A new answer or the include switch changes which steps are the answer, so they are part of the key.
    const next = c && state.clip ? [state.clip.clip_id, c.candidate_id, record?.created_at ?? "", includeUnconfirmed].join("|") : "";
    toggle.hidden = !c; include.hidden = !c || !enabled;
    if (next === key) return;
    key = next; card.hidden = true;
    source = enabled && c ? predictionSource(record, includeUnconfirmed) : null;
    plan = source?.use ? predictionPlan(state.clip, c, {record: source.record}) : null;
    run = plan ? runs.get(key) ?? runs.set(key, createPredictionRun(plan)).get(key) : null;
    updateSpoilers();
    if (source?.source === "rejected") notice(REJECTED_NOTICE);
    else if (source && !source.use) notice(UNCONFIRMED_NOTICE);
    else if (source && !plan) notice("這段的最後一步無法產生題目，預測模式不會暫停。");
  }
  function updateSpoilers() {
    document.body.classList.toggle("prediction-pending", Boolean(enabled && run && run.phase !== "replay" && run.phase !== "done"));
  }
  function notice(text) {
    const close = node("button", "text-button", "關閉"); close.type = "button";
    close.onclick = () => { card.hidden = true; toggle.focus(); };
    card.replaceChildren(node("p", "prediction-note", text), close);
    card.classList.add("answered"); card.hidden = false;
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
    const flag = source.source === "unconfirmed" ? node("p", "prediction-flag", "答案未經確認")
      : node("p", "prediction-note", source.source === "corrected" ? "選出這個戰術的下一步（依你修正過的標註）。" : source.record?.demo_seed ? "選出這個戰術的下一步。" : "選出這個戰術的下一步（依你確認過的標註）。");
    card.replaceChildren(title, flag, list, node("p", "prediction-note", "按 1–3 作答，Esc 略過。"), skip);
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
          correct_index: plan.question.correctIndex, choice_index: index, stop_ms: Math.round(plan.stopMs), response_ms: responseMs,
          answer_source: source.source})});
      const body = await response.json();
      if (!response.ok) throw new Error(body.error?.message ?? "記錄失敗");
      state.predictionRecords?.push(body);
      saved.textContent = "已記錄作答。";
    } catch (error) {
      saved.textContent = `作答未記錄：${error.message}`;
    }
  }
  include.onclick = () => {
    includeUnconfirmed = !includeUnconfirmed; include.setAttribute("aria-pressed", String(includeUnconfirmed));
    card.hidden = true; sync(); render();
  };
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
