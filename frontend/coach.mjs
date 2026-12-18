// AI coach: provider choice (Gemini cloud / Ollama local), follow-up questions and the
// per-clip conversation. The browser sends IDs, a frame index, the question and at most
// two earlier turns; the server builds the facts. Nothing here holds or sees an API key.

import {frameAtTime} from "./model.mjs";

export const PROVIDER_STORAGE = "courtside-llm-provider";
export const MAX_QUESTION = 500;
export const MAX_TURNS = 2;
export const MODE_QUESTIONS = {
  replay: ["解釋這段戰術", "防守可以怎麼應對"],
  pass: ["我的選擇合理嗎？", "傳給他之後可能會怎樣？", "還有更好的傳球選項嗎？"],
  board: ["這樣調整有什麼影響？", "防守方應該怎麼站？"],
};
export const PROVIDER_LABELS = {gemini: "Gemini 雲端", ollama: "Ollama 本機"};

export function conversationKey(clipId, candidateId) { return clipId && candidateId ? `${clipId}|${candidateId}` : ""; }

// Turns are kept per clip and candidate, so an answer never refers to another clip.
export function createConversations() {
  const threads = new Map();
  return {
    turns(key) { return threads.get(key) ?? []; },
    add(key, turn) { if (key) threads.set(key, [...(threads.get(key) ?? []), turn]); },
    clear(key) { threads.delete(key); },
    // Only the last turns' question and one-sentence conclusion go back to the model.
    history(key) {
      return (threads.get(key) ?? []).filter(t => t.conclusion).slice(-MAX_TURNS)
        .map(t => ({question: t.question.slice(0, 400), conclusion: t.conclusion.slice(0, 400)}));
    },
  };
}

export function coachMode(state) {
  if (state.board) return "board";
  if (state.passChallenge?.phase === "revealed") return "pass";
  return "replay";
}

export function coachBody(state, {provider, question, history}) {
  const mode = coachMode(state);
  const frameIndex = mode === "board" ? state.board.frameIndex : mode === "pass" ? state.passChallenge.frameIndex
    : frameAtTime(state.clip.frames, state.cursor);
  return {provider, clip_id: state.clip.clip_id, candidate_id: state.namedPlayId, mode, frame_index: frameIndex,
    question: question.trim().slice(0, MAX_QUESTION), selected_player_id: state.selected ?? null,
    choice_player_id: mode === "pass" ? state.passChallenge.choiceId : null,
    positions: mode === "board" ? state.board.positions() : null, history};
}

// One request at a time; an identical request while one is pending shares its promise.
export function createAsker(post) {
  let pending = null, pendingKey = "";
  return {
    get busy() { return pending !== null; },
    ask(body) {
      const key = JSON.stringify(body);
      if (pending) return key === pendingKey ? pending : Promise.reject(Object.assign(new Error("AI 正在回答上一個問題，請稍候。"), {code: "busy"}));
      pendingKey = key;
      pending = Promise.resolve().then(() => post(body)).finally(() => { pending = null; pendingKey = ""; });
      return pending;
    },
  };
}

export async function postCoach(body, send = fetch) {
  const response = await send("/api/coach/ask", {method: "POST",
    headers: {"Content-Type": "application/json", "X-Requested-With": "basketball-tactics"}, body: JSON.stringify(body)});
  let data = null;
  try { data = await response.json(); } catch { /* handled below */ }
  if (!response.ok) throw Object.assign(new Error(data?.error?.message ?? `AI 請求失敗（HTTP ${response.status}）。`), {status: response.status, code: data?.error?.code});
  validateCoachAnswer(data);
  return data;
}

export function validateCoachAnswer(data) {
  const text = v => typeof v === "string" && v.length <= 600;
  if (!data || data.kind !== "coach_answer" || !["gemini", "ollama"].includes(data.provider) || !text(data.conclusion)
    || !Array.isArray(data.points) || data.points.length > 4 || !data.points.every(p => text(p.text) && Array.isArray(p.frames) && p.frames.every(Number.isInteger))
    || !Array.isArray(data.limitations) || !data.limitations.every(text) || !Number.isInteger(data.omitted))
    throw new Error("AI 回覆無法核對，未顯示。");
  return data;
}

// What the panel shows for an error, and whether to offer the local model.
export function errorView(error, provider) {
  const quota = error.status === 429 || error.code === "daily_limit" || error.code === "gemini_rate_limited";
  const offline = error.status === 503 || error.code === "gemini_not_configured";
  return {message: error.message || "AI 沒有完成回答。", offerOllama: provider === "gemini" && (quota || offline), quota};
}

export function createProviderStatus(read = () => fetch("/api/coach/status", {cache: "no-store"})) {
  const listeners = new Set();
  let current = {checking: true, gemini: {ready: false}, ollama: {ready: false}, notice: "", defaultProvider: "gemini", clipIds: []};
  let chosen = null;
  try { chosen = localStorage.getItem(PROVIDER_STORAGE); } catch { /* private mode */ }
  const emit = () => { for (const l of listeners) l(api); };
  const api = {
    get status() { return current; },
    get provider() { return chosen === "gemini" || chosen === "ollama" ? chosen : current.defaultProvider; },
    set provider(value) { chosen = value; try { localStorage.setItem(PROVIDER_STORAGE, value); } catch { /* ignore */ } emit(); },
    ready(clipId) { const p = current[api.provider]; return !!p?.ready && current.clipIds.includes(clipId); },
    subscribe(listener) { listeners.add(listener); listener(api); },
    async check() {
      try {
        const response = await read(), data = await response.json();
        if (!response.ok) throw new Error(data.error?.message ?? "無法讀取 AI 設定。");
        current = {checking: false, gemini: data.gemini, ollama: data.ollama, notice: data.notice, defaultProvider: data.default_provider, clipIds: data.available_clip_ids ?? []};
      } catch (error) {
        current = {...current, checking: false, gemini: {ready: false, reason: error.message}, ollama: {ready: false, reason: error.message}};
      }
      emit();
    },
  };
  return api;
}

export function createCoachThread({state, seek, providers, isBusy = () => false, onBusy = () => {}}) {
  const $ = id => document.getElementById(id);
  const node = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
  const conversations = createConversations(), asker = createAsker(postCoach);
  const root = node("section", "ai-thread"); root.id = "ai-thread"; root.setAttribute("aria-label", "AI 對話");
  const head = node("div", "ai-thread-head"), context = node("div", "ai-context"), clear = node("button", "text-button ai-clear", "清除對話");
  clear.type = "button"; clear.id = "ai-clear";
  head.append(context, clear);
  const list = node("ol", "ai-turns"); list.id = "ai-turns";
  const status = node("p", "ai-thread-status"); status.setAttribute("role", "status"); status.id = "ai-thread-status";
  root.append(head, status, list);
  $("named-review-content").after(root);
  const modeQuick = node("div", "s2-quick ai-mode-quick"); modeQuick.id = "ai-mode-quick";
  $("named-input-view").prepend(modeQuick);
  let errorState = null;

  const key = () => conversationKey(state.clip?.clip_id, state.namedPlayId);
  function chip(frame) {
    const time = state.clip?.frames[frame]?.t_ms;
    if (!Number.isFinite(time)) return null;
    const label = (time / 1000).toFixed(2);
    const b = node("button", "ai-time evidence-time", label + "s"); b.type = "button"; b.dataset.frameIndex = String(frame);
    b.setAttribute("aria-label", "跳到 " + label + " 秒");
    b.disabled = !!state.board;
    b.onclick = () => { state.animateStep = true; seek(time); };
    return b;
  }
  function renderTurn(turn) {
    const li = node("li", "ai-turn");
    li.append(node("p", "ai-turn-question", turn.question));
    if (!turn.answer) { li.append(node("p", "ai-turn-pending", turn.error ? "" : "AI 思考中…")); return li; }
    const a = turn.answer, tags = node("div", "ai-turn-tags");
    tags.append(node("span", "ai-tag " + (a.cloud ? "cloud" : "local"), PROVIDER_LABELS[a.provider]));
    if (a.hypothetical) tags.append(node("span", "ai-tag hypothetical", "假設站位"));
    if (a.mode === "pass") tags.append(node("span", "ai-tag", "傳球決策"));
    // Replay answers are shared per tactic step; show which step moment they describe.
    if (a.mode === "replay" && typeof a.context_s === "number") tags.append(node("span", "ai-tag muted", `依 ${a.context_s.toFixed(2)}s 的步驟`));
    if (a.cached) tags.append(node("span", "ai-tag muted", "已存"));
    li.append(tags, node("p", "ai-turn-conclusion", a.conclusion));
    const points = node("ul", "ai-highlights");
    for (const p of a.points) {
      const row = node("li", "ai-highlight"), time = p.frames.length ? chip(p.frames[0]) : null;
      if (time) row.append(time);
      row.append(node("p", "", p.text)); points.append(row);
    }
    li.append(points);
    if (a.limitations.length) li.append(node("p", "ai-turn-limit", a.limitations.join(" ")));
    if (a.omitted) li.append(node("p", "ai-omitted", `另有 ${a.omitted} 句無法用追蹤資料核對，已隱藏`));
    return li;
  }
  function render() {
    const turns = conversations.turns(key()).filter(t => !t.external);
    list.replaceChildren(...turns.map(renderTurn));
    root.hidden = !turns.length && !errorState;
    if (turns.length || errorState) $("ai-empty").hidden = true;
    clear.hidden = !conversations.turns(key()).length;
    status.replaceChildren();
    if (errorState) {
      status.append(node("span", "", errorState.message));
      status.dataset.state = "error";
      if (errorState.offerOllama) {
        const b = node("button", "text-button ai-switch", "改用本機 Ollama"); b.type = "button"; b.id = "ai-switch-ollama";
        b.onclick = () => { providers.provider = "ollama"; errorState = null; render(); };
        status.append(" ", b);
      }
    } else status.dataset.state = "";
    renderContext(); renderQuick();
    const last = list.lastElementChild; if (last && typeof last.scrollIntoView === "function") last.scrollIntoView({block: "nearest"});
  }
  function renderContext() {
    const items = [];
    if (state.clip) {
      const mode = coachMode(state);
      items.push(node("span", "ai-context-chip", mode === "board" ? "戰術板 · 假設站位" : mode === "pass" ? "傳球決策" : `目前 ${(state.cursor / 1000).toFixed(2)}s`));
      const p = state.clip.players.find(v => v.player_id === state.selected);
      if (p) items.push(node("span", "ai-context-chip", `選取：${p.last_name || p.jersey}`));
    }
    context.replaceChildren(...items);
  }
  function renderQuick() {
    const mode = coachMode(state);
    modeQuick.hidden = mode === "replay";
    document.querySelector("#named-input-view > .s2-quick:not(.ai-mode-quick)")?.toggleAttribute("hidden", mode !== "replay");
    if (mode === "replay") return;
    if (modeQuick.dataset.mode !== mode) {
      modeQuick.dataset.mode = mode;
      modeQuick.replaceChildren(...MODE_QUESTIONS[mode].map(q => {
        const b = node("button", "ai-shortcut", q); b.type = "button"; b.dataset.question = q; b.dataset.icon = "explain";
        b.onclick = () => void ask(q); return b;
      }));
    }
    for (const b of modeQuick.children) b.disabled = asker.busy || isBusy() || !providers.ready(state.clip?.clip_id) || !state.namedPlayId;
  }
  // fromComposer: the composer's own busy flag is this request, so it does not block it.
  async function ask(question, {fromComposer = false} = {}) {
    question = String(question ?? "").trim();
    if (!question || !state.clip || !state.namedPlayId || asker.busy || (!fromComposer && isBusy())) return null;
    const k = key(), provider = providers.provider;
    const body = coachBody(state, {provider, question, history: conversations.history(k)});
    const turn = {question, answer: null, error: null};
    conversations.add(k, turn); errorState = null; onBusy(true); render();
    try {
      turn.answer = await asker.ask(body);
      turn.conclusion = turn.answer.conclusion;
      if (provider === "gemini" && !turn.answer.cached) void providers.check(); // refresh the local daily count
    } catch (error) {
      turn.error = error;
      conversations.turns(k).splice(conversations.turns(k).indexOf(turn), 1);
      if (k === key()) errorState = errorView(error, provider);
    } finally { onBusy(false); if (k === key()) render(); }
    return turn.answer;
  }
  clear.onclick = () => { conversations.clear(key()); errorState = null; render(); };
  providers.subscribe(() => renderQuick());
  return {
    ask, render, conversations,
    get busy() { return asker.busy; },
    // Answers from the existing review flow join the conversation as context for follow-ups.
    remember(question, conclusion) { if (conclusion) conversations.add(key(), {question, conclusion, external: true}); },
    clip() { errorState = null; render(); },
    frame() { renderContext(); renderQuick(); },
    hasConversation() { return conversations.turns(key()).length > 0; },
  };
}
