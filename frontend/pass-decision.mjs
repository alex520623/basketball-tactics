// Pass decision challenge: "如果是你，會傳給誰？" on top of the existing pass-option rule.
// The rule ranking is revealed only after the user picks. It compares positions only; it is
// not a pass success rate, and what happened next in the game comes from tracking, labelled
// as an inference. Picking a player never calls a model.
import {passOptions, ballHolder, optionFacts} from "./pass-options.mjs";
import {frameAtTime} from "./model.mjs";

export const NEXT_HOLDER_MS = 3000;
export const WHAT_NEXT_QUESTION = "傳給他之後可能會怎樣？";

export function challengeQuestion(frame, {side, offenseTeam}) {
  const result = passOptions(frame, {side, sideTeam: offenseTeam});
  if (!result.holder) return {ok: false, reason: "no_holder", message: "這一格看不出可靠的持球者（球離最近球員 3 ft 以上），先移到有人持球的畫面再出題。"};
  if (result.holder.team_id !== offenseTeam) return {ok: false, reason: "defense_holder", message: "這一格離球最近的是防守球員，不出題。"};
  if (!result.options.length) return {ok: false, reason: "no_teammates", message: "這一格沒有可以傳球的隊友位置。"};
  return {ok: true, holderId: result.holder.player_id, options: result.options};
}

// asking → revealed. Only the holder's teammates can be chosen.
export function createPassChallenge({frameIndex, holderId, options}) {
  let phase = "asking", choiceId = null;
  return {
    frameIndex, holderId, options,
    get phase() { return phase; },
    get choiceId() { return choiceId; },
    choose(playerId) {
      if (phase !== "asking" || playerId === holderId || !options.some(o => o.player_id === playerId)) return false;
      choiceId = playerId; phase = "revealed"; return true;
    },
  };
}

export function actualNextHolder(frames, index, holderId, offenseTeam, windowMs = NEXT_HOLDER_MS) {
  const start = frames[index].t_ms;
  for (let i = index + 1; i < frames.length && frames[i].t_ms - start <= windowMs; i++) {
    const h = ballHolder(frames[i]);
    if (h && h.team_id === offenseTeam && h.player_id !== holderId) return {playerId: h.player_id, frameIndex: i, t_ms: frames[i].t_ms};
  }
  return null;
}

const area = ft => ft < 6 ? "籃下" : ft < 14 ? "禁區附近" : ft < 22 ? "中距離" : "三分線附近或更外";
const feet = v => Number.isFinite(v) ? v.toFixed(1) + " ft" : "無人";

export function revealSummary(challenge, name, next = null) {
  const chosen = challenge.options.find(o => o.player_id === challenge.choiceId), top = challenge.options[0];
  const count = challenge.options.length;
  const verdict = chosen.rank === 1 ? "你的選擇和規則推薦相同。" : chosen.blocked ? "你選的傳球路線上有防守者，規則把它列為被封阻。"
    : `規則推薦的是 ${name(top.player_id)}；你的選擇排第 ${chosen.rank}／${count}。`;
  const compare = chosen.rank === 1 ? (challenge.options[1] ? `第二名是 ${name(challenge.options[1].player_id)}（最近防守者 ${feet(challenge.options[1].open_ft)}）。` : "")
    : `${name(top.player_id)} 的最近防守者 ${feet(top.open_ft)}、傳球線旁防守者 ${feet(top.lane_ft)}、離籃框 ${feet(top.basket_ft)}。`;
  const actual = next ? `比賽中接下來約 ${(next.t_ms / 1000).toFixed(2)}s，離球最近的進攻隊友是 ${name(next.playerId)}（軌跡推定，不代表傳球方式）。`
    : `接下來 ${NEXT_HOLDER_MS / 1000} 秒內，追蹤資料看不出球轉到另一名進攻隊友。`;
  return {chosen, top, verdict, compare, actual,
    facts: [`最近防守者 ${feet(chosen.open_ft)}`, `傳球線旁防守者 ${feet(chosen.lane_ft)}`, `離籃框 ${feet(chosen.basket_ft)}（${area(chosen.basket_ft)}）`]};
}

export function createPassDecision({state, render, pause, askAI, offense, seek = () => {}, play = () => {}}) {
  const node = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
  const name = id => { const p = state.clip?.players.find(v => v.player_id === id); return p?.last_name || p?.jersey || "球員"; };
  let notice = "";

  function start() {
    if (!state.clip || !state.namedPlayId) return;
    pause();
    const c = offense();
    const index = frameAtTime(state.clip.frames, state.cursor);
    const q = challengeQuestion(state.clip.frames[index], {side: c.direction.basket_side, offenseTeam: c.offense_team_id});
    state.showPasses = true;
    if (!q.ok) { state.passChallenge = null; notice = q.message; render(); return; }
    notice = "";
    state.passChallenge = createPassChallenge({frameIndex: index, ...q});
    state.selected = q.holderId;
    render();
  }
  function stop() { state.passChallenge = null; notice = ""; render(); }
  // Play the real tracking from the question frame, with the chosen player highlighted.
  // The challenge ends (ranks only belong to that frame); a short note keeps the comparison.
  function replayActual(summary) {
    const challenge = state.passChallenge; if (!challenge || !state.clip) return;
    const chosen = challenge.choiceId, frame = state.clip.frames[challenge.frameIndex];
    notice = `你選了 ${name(chosen)}（已標示）。正在播放比賽實際走向：${summary.actual}`;
    state.passChallenge = null; state.selected = chosen;
    seek(frame.t_ms); play();
  }
  function choose(playerId) {
    if (state.passChallenge?.choose(playerId)) render();
  }
  // Clicks on the court pick a teammate while asking; defenders and the holder are ignored.
  document.getElementById("s2-svg")?.addEventListener("click", event => {
    if (state.passChallenge?.phase !== "asking") return;
    const id = event.target.closest?.("[data-player-id]")?.getAttribute("data-player-id");
    if (id) choose(id);
  });

  // Fills the pass board while a challenge (or its notice) is shown. Returns false otherwise.
  function board(element, model, clip) {
    const challenge = state.passChallenge;
    const head = node("div", "pass-board-head"), title = node("strong", "", "傳球選項");
    const startButton = node("button", "pass-challenge-start", challenge ? "結束挑戰" : "換你決定"); startButton.type = "button"; startButton.id = "pass-challenge";
    startButton.onclick = () => challenge ? stop() : start();
    head.append(title, startButton);
    if (!challenge) {
      if (!notice) return {head, used: false};
      element.replaceChildren(head, node("p", "pass-board-empty", notice));
      return {head, used: true};
    }
    const children = [head];
    if (challenge.phase === "asking") {
      const prompt = node("p", "pass-challenge-question", "如果是你，會傳給誰？"); prompt.id = "pass-challenge-question";
      children.push(prompt, node("p", "pass-holder", `持球：${name(challenge.holderId)}（離球最近，推定持球）。直接點球場上的進攻隊友。`),
        node("p", "pass-board-note", "排名與分數先隱藏；選完再揭曉。選擇球員不會呼叫 AI。"));
    } else {
      const next = actualNextHolder(clip.frames, challenge.frameIndex, challenge.holderId, offense().offense_team_id);
      const s = revealSummary(challenge, name, next);
      const result = node("div", "pass-challenge-result"); result.id = "pass-challenge-result";
      result.append(node("p", "pass-challenge-choice", `你的選擇：${name(s.chosen.player_id)} · 規則排名 ${s.chosen.rank}／${challenge.options.length}`),
        node("p", "pass-option-facts", s.facts.join(" · ")), node("p", "", s.verdict), node("p", "", s.compare));
      const actual = node("p", "pass-actual"); actual.append(node("strong", "", "比賽實際："), document.createTextNode(s.actual));
      const list = node("ol", "pass-list");
      for (const o of challenge.options) {
        const li = node("li", "pass-option" + (o.rank === 1 && !o.blocked ? " top" : "") + (o.blocked ? " blocked" : "") + (o.player_id === challenge.choiceId ? " chosen" : ""));
        li.dataset.playerId = o.player_id;
        const t = node("div", "pass-option-title");
        t.append(node("span", "pass-option-rank", String(o.rank)), node("span", "pass-option-name", name(o.player_id) + (o.player_id === challenge.choiceId ? "（你的選擇）" : "")),
          node("span", "pass-option-score", o.blocked ? "路線被封阻" : Math.round(o.score * 100) + " 分"));
        li.append(t, node("span", "pass-option-facts", optionFacts(o).join(" · "))); list.append(li);
      }
      const ai = node("button", "pass-ai", "請 AI 分析我的選擇"); ai.type = "button"; ai.id = "pass-ai";
      ai.onclick = () => void askAI("我的選擇合理嗎？");
      const aiNext = node("button", "pass-ai", "AI 推演接下來"); aiNext.type = "button"; aiNext.id = "pass-ai-next";
      aiNext.title = "AI 依當下站位推測傳球後的發展，是推測不是預測結果";
      aiNext.onclick = () => void askAI(WHAT_NEXT_QUESTION);
      const watch = node("button", "pass-watch", "▶ 看比賽實際怎麼打"); watch.type = "button"; watch.id = "pass-watch-actual";
      watch.onclick = () => replayActual(s);
      const again = node("button", "text-button", "結束挑戰"); again.type = "button"; again.onclick = stop;
      const actions = node("div", "pass-challenge-actions"); actions.append(watch, ai, aiNext, again);
      children.push(result, actual, node("h4", "pass-subhead", "規則推薦（依位置評分）"), list, actions,
        node("p", "pass-board-note", "規則推薦只比較站位：分數高代表空間較大，不是傳球成功率；比賽實際動作另外列出。"));
    }
    element.replaceChildren(...children);
    return {head, used: true};
  }
  return {
    start, stop, choose, board,
    // Leaving the frame or the clip ends the challenge, so ranks never show on another frame.
    frame(index) { if (state.passChallenge && state.passChallenge.frameIndex !== index) { state.passChallenge = null; notice = ""; } },
    clip() { state.passChallenge = null; notice = ""; },
  };
}
