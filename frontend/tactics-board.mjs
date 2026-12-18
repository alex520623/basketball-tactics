// Tactics board: drag players on a copy of the current frame. The clip, its frames and the
// recognised tactic are never modified; leaving the board restores the replay as it was.
// Dragging recomputes defender distances and pass options locally and never calls a model.
import {frameAtTime} from "./model.mjs";
import {ballHolder} from "./pass-options.mjs";

export const COURT = {length: 94, width: 50};

// Inverse of the S2 court view (workstation.mjs s2View for the half court, +2 ft margin for the full court).
export function viewToCourt(v, half, side) {
  if (!half) return {x: v.x - 2, y: v.y - 2};
  return {x: side === "right" ? 55 + v.y : 39 - v.y, y: v.x - 2};
}
export function courtToView(p, half, side) {
  if (!half) return {x: p.x + 2, y: p.y + 2};
  return {x: p.y + 2, y: 39 - (side === "right" ? 94 - p.x : p.x)};
}

// Players stay on the court, and on the shown half when only one half is shown.
export function clampCourt(p, half, side) {
  const [low, high] = half ? (side === "right" ? [COURT.length / 2, COURT.length] : [0, COURT.length / 2]) : [0, COURT.length];
  return {x: Math.min(high, Math.max(low, p.x)), y: Math.min(COURT.width, Math.max(0, p.y))};
}

const snapshot = frame => new Map([...frame.players.map(p => [p.player_id, {x: p.x, y: p.y}]), ...(frame.ball ? [["ball", {x: frame.ball.x, y: frame.ball.y}]] : [])]);

export function createBoard(sourceFrame, frameIndex) {
  const original = structuredClone(sourceFrame);
  const current = structuredClone(sourceFrame);
  const undo = [], redo = [];
  let dragging = null;
  const apply = positions => {
    for (const p of current.players) Object.assign(p, positions.get(p.player_id));
    if (current.ball && positions.has("ball")) Object.assign(current.ball, positions.get("ball"));
  };
  return {
    frameIndex, original,
    frame() { return current; },
    begin(id) {
      // Dragging the ball holder carries the ball along, so the holder stays the holder.
      const holder = ballHolder(current);
      dragging = {id, before: snapshot(current), withBall: holder?.player_id === id};
    },
    move(id, point) {
      const p = current.players.find(v => v.player_id === id);
      if (!p) return false;
      if (dragging?.withBall && current.ball) { current.ball.x += point.x - p.x; current.ball.y += point.y - p.y; }
      p.x = point.x; p.y = point.y; return true;
    },
    commit() {
      if (!dragging) return;
      const changed = [...snapshot(current)].some(([k, v]) => { const b = dragging.before.get(k); return b.x !== v.x || b.y !== v.y; });
      if (changed) { undo.push(dragging.before); redo.length = 0; }
      dragging = null;
    },
    undo() { if (!undo.length) return false; redo.push(snapshot(current)); apply(undo.pop()); return true; },
    redo() { if (!redo.length) return false; undo.push(snapshot(current)); apply(redo.pop()); return true; },
    reset() { if (!undo.length && !redo.length && !this.moved().length) return false; undo.push(snapshot(current)); redo.length = 0; apply(snapshot(original)); return true; },
    get canUndo() { return undo.length > 0; },
    get canRedo() { return redo.length > 0; },
    moved(min = .05) {
      return current.players.map(p => {
        const o = original.players.find(v => v.player_id === p.player_id);
        return {id: p.player_id, from: {x: o.x, y: o.y}, to: {x: p.x, y: p.y}, team_id: p.team_id, ft: Math.hypot(p.x - o.x, p.y - o.y)};
      }).filter(m => m.ft >= min);
    },
    // Edited positions for the server, which recomputes facts from the verified clip.
    positions() {
      return [...current.players.map(p => ({id: p.player_id, x: Math.round(p.x * 100) / 100, y: Math.round(p.y * 100) / 100})),
        ...(current.ball ? [{id: "ball", x: Math.round(current.ball.x * 100) / 100, y: Math.round(current.ball.y * 100) / 100}] : [])];
    },
  };
}

export function createTacticsBoard({state, render, pause, askAI, candidate}) {
  const $ = id => document.getElementById(id);
  const node = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
  const bar = node("div", "board-bar"); bar.id = "board-bar"; bar.hidden = true;
  const badge = node("span", "board-badge", "假設站位 · 不是比賽實際事件");
  const info = node("span", "board-info"); info.id = "board-info";
  const tools = node("div", "board-tools");
  const make = (label, id, onClick, cls = "") => { const b = node("button", cls, label); b.type = "button"; b.id = id; b.onclick = onClick; tools.append(b); return b; };
  const undo = make("↶ 復原", "board-undo", () => { if (state.board?.undo()) render(); });
  const redo = make("↷ 重做", "board-redo", () => { if (state.board?.redo()) render(); });
  const reset = make("重設", "board-reset", () => { if (state.board?.reset()) render(); });
  const analyze = make("分析這個站位", "board-analyze", () => void askAI("這樣調整有什麼影響？"), "board-analyze");
  make("離開", "board-exit", () => exit());
  bar.append(badge, info, tools);
  document.querySelector(".court-wrap").append(bar);
  let saved = null, drag = null;

  function enter() {
    if (!state.clip || !state.namedPlayId || state.board) return;
    pause();
    const index = frameAtTime(state.clip.frames, state.cursor);
    saved = {showPasses: state.showPasses, selected: state.selected, passChallenge: state.passChallenge};
    state.passChallenge = null;
    state.board = createBoard(state.clip.frames[index], index);
    state.showPasses = true;
    document.body.classList.add("board-mode"); bar.hidden = false;
    render();
  }
  function exit() {
    if (!state.board) return;
    state.board = null; drag = null;
    if (saved) { state.showPasses = saved.showPasses; state.selected = saved.selected; }
    saved = null;
    document.body.classList.remove("board-mode"); bar.hidden = true;
    render();
  }
  function svgPoint(svg, event) {
    const matrix = svg.getScreenCTM();
    if (!matrix) return null;
    const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse());
    return {x: point.x, y: point.y};
  }
  const svg = $("s2-svg");
  svg?.addEventListener("pointerdown", event => {
    if (!state.board || event.button !== 0) return;
    const id = event.target.closest?.(".court-player")?.getAttribute("data-player-id");
    if (!id) return;
    event.preventDefault();
    drag = {id, pointer: event.pointerId};
    state.board.begin(id); state.selected = id;
    svg.setPointerCapture?.(event.pointerId);
    svg.classList.add("dragging");
  });
  svg?.addEventListener("pointermove", event => {
    if (!drag || !state.board || event.pointerId !== drag.pointer) return;
    const v = svgPoint(svg, event); if (!v) return;
    const c = candidate(), half = $("half-court").checked;
    if (state.board.move(drag.id, clampCourt(viewToCourt(v, half, c.direction.basket_side), half, c.direction.basket_side))) render();
  });
  const end = event => {
    if (!drag || event.pointerId !== drag.pointer) return;
    drag = null; state.board?.commit(); svg.classList.remove("dragging"); render();
  };
  svg?.addEventListener("pointerup", end); svg?.addEventListener("pointercancel", end);
  document.addEventListener("keydown", event => {
    if (!state.board || event.target.closest?.("input,textarea")) return;
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "z") { event.preventDefault(); if (event.shiftKey ? state.board.redo() : state.board.undo()) render(); }
    if (event.key === "Escape") exit();
  });

  // Original spots: faint dashed circles, a line to the new spot and the moved distance.
  state.boardOverlay = ({layer, map, el, markerRadius}) => {
    if (!state.board) return;
    for (const m of state.board.moved(.3)) {
      const a = map(m.from), b = map(m.to);
      el("circle", {class: "board-ghost", cx: a.x, cy: a.y, r: markerRadius, fill: "none", stroke: "var(--text)", "stroke-width": .12, "stroke-dasharray": ".35 .3", opacity: .45}, layer);
      el("line", {class: "board-shift", x1: a.x, y1: a.y, x2: b.x, y2: b.y, stroke: "var(--choice)", "stroke-width": .1, "stroke-dasharray": ".3 .25", opacity: .8}, layer);
      const t = el("text", {class: "board-shift-label", x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 - .5, "text-anchor": "middle", fill: "var(--choice)"}, layer, `${m.ft.toFixed(1)} ft`);
      t.style.setProperty("font-size", Math.max(.8, markerRadius * .9) + "px");
    }
  };

  return {
    enter, exit,
    get active() { return !!state.board; },
    frame() {
      if (!state.board) return;
      const moved = state.board.moved(.3), name = id => { const p = state.clip.players.find(v => v.player_id === id); return p?.last_name || p?.jersey || "球員"; };
      info.textContent = moved.length ? moved.slice(0, 3).map(m => `${name(m.id)} 移動 ${m.ft.toFixed(1)} ft`).join("、") + (moved.length > 3 ? ` 等 ${moved.length} 人` : "") : "拖曳球員調整站位";
      undo.disabled = !state.board.canUndo; redo.disabled = !state.board.canRedo; reset.disabled = !moved.length && !state.board.canUndo;
      analyze.disabled = !moved.length;
    },
    clip() { if (state.board) { state.board = null; saved = null; drag = null; document.body.classList.remove("board-mode"); bar.hidden = true; } },
  };
}
