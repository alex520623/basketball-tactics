// Tactic catalog: the start page that lists the demo library by tactic, and the
// previous/next control that steps through the clips of one tactic. It only reads the
// manifest, the named-play files and the play-by-play outcomes; it never changes them.

const RESULT_KIND = {made: "made", missed: "missed"};

// Quarter and game clock as the clip label carries them ("…Q1 05:44.71…" or "…2015-10-31 Q1…").
export function labelTime(label = "") {
  const match = /Q(\d)(?:\s+(\d{2}:\d{2}))?/.exec(label);
  return match ? {quarter: Number(match[1]), clock: match[2] ?? null} : {quarter: null, clock: null};
}

export const eventNumber = clipId => Number(/-e(\d+)-/.exec(clipId)?.[1] ?? 0);
export const gameOf = clipId => /^(\d{10})-/.exec(clipId)?.[1] ?? "";

// Group candidates by tactic: most clips first, then by name; clips by game, then event.
export function catalogGroups(items) {
  const groups = new Map();
  for (const item of items) {
    if (!groups.has(item.pattern)) groups.set(item.pattern, {pattern: item.pattern, name: item.name, items: []});
    groups.get(item.pattern).items.push(item);
  }
  for (const group of groups.values()) group.items.sort((a, b) =>
    a.game.localeCompare(b.game) || eventNumber(a.clip_id) - eventNumber(b.clip_id) || a.candidate_id.localeCompare(b.candidate_id));
  return [...groups.values()].sort((a, b) => b.items.length - a.items.length || a.name.localeCompare(b.name));
}

// Where a candidate sits in its tactic's list, and the clip `step` places away (wrapping).
export function position(groups, clipId, candidateId) {
  for (const group of groups) {
    const index = group.items.findIndex(item => item.clip_id === clipId && item.candidate_id === candidateId);
    if (index >= 0) return {group, index};
  }
  return null;
}
export function neighbour(groups, clipId, candidateId, step) {
  const at = position(groups, clipId, candidateId);
  if (!at || at.group.items.length < 2) return null;
  const n = at.group.items.length;
  return at.group.items[(at.index + step + n) % n];
}

export function resultText(outcome) {
  if (!outcome) return {kind: "none", label: "片段內未結束", summary: ""};
  return {kind: RESULT_KIND[outcome.result] ?? "other", label: outcome.label, summary: outcome.summary ?? ""};
}

export function createCatalog({state, loadClip, readClip, guide, diagram}) {
  const $ = id => document.getElementById(id);
  const node = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const base = new URL("/data/manifest.json", location.href);
  const getJson = async path => { const r = await fetch(new URL(path, base), {cache: "no-store"}); if (!r.ok) throw new Error(String(r.status)); return r.json(); };
  let groups = [], matchups = new Map(), dates = new Map(), view = null;

  const panel = node("section", "catalog"); panel.id = "tactic-catalog"; panel.setAttribute("aria-label", "戰術目錄"); panel.hidden = true;
  document.body.append(panel);
  const openButton = node("button", "library-toggle catalog-toggle"); openButton.type = "button"; openButton.id = "open-catalog";
  openButton.innerHTML = '<span aria-hidden="true">▦</span> 戰術目錄';
  openButton.onclick = () => (panel.hidden ? open() : close());
  document.querySelector("#toggle-library")?.before(openButton);

  // Previous / next within the tactic, beside the title.
  const nav = node("span", "tactic-nav"); nav.hidden = true;
  const prev = node("button", "tactic-nav-button", "‹"), next = node("button", "tactic-nav-button", "›"), count = node("span", "tactic-nav-count");
  prev.type = next.type = "button"; prev.setAttribute("aria-label", "同戰術上一段"); next.setAttribute("aria-label", "同戰術下一段");
  prev.title = "同戰術上一段（Shift+←）"; next.title = "同戰術下一段（Shift+→）";
  nav.append(prev, count, next);
  document.querySelector(".s2-title")?.append(nav);
  prev.onclick = () => go(-1); next.onclick = () => go(1);
  document.addEventListener("keydown", event => {
    if (!event.shiftKey || !["ArrowLeft", "ArrowRight"].includes(event.key) || event.target.closest?.("input,textarea,select,[contenteditable]")) return;
    if (!panel.hidden || nav.hidden) return;
    event.preventDefault(); go(event.key === "ArrowLeft" ? -1 : 1);
  });

  async function go(step) {
    const target = state.clip && neighbour(groups, state.clip.clip_id, state.namedPlayId, step);
    if (target) await choose(target);
  }

  async function choose(item) {
    close();
    const clipSelect = $("clip-select");
    if (state.clip?.clip_id !== item.clip_id) {
      if (clipSelect && [...clipSelect.options].some(o => o.value === item.clip_id)) clipSelect.value = item.clip_id;
      await loadClip(item.clip_id);
    }
    const select = $("named-play-select");
    if (state.clip?.clip_id === item.clip_id && state.namedPlayId !== item.candidate_id && select) {
      select.value = item.candidate_id; select.dispatchEvent(new Event("change"));
    }
    update();
  }

  function update() {
    const at = state.clip && position(groups, state.clip.clip_id, state.namedPlayId);
    nav.hidden = !at;
    if (at) {
      count.textContent = `${at.group.name} ${at.index + 1} / ${at.group.items.length}`;
      prev.disabled = next.disabled = at.group.items.length < 2;
    }
  }

  function open(pattern = null) {
    view = pattern; draw(); panel.hidden = false; document.body.classList.add("catalog-open");
    openButton.setAttribute("aria-pressed", "true"); panel.scrollTop = 0;
    (panel.querySelector(".catalog-back, .catalog-tactic") ?? panel).focus?.();
  }
  function close() {
    panel.hidden = true; document.body.classList.remove("catalog-open"); openButton.setAttribute("aria-pressed", "false");
  }
  document.addEventListener("keydown", event => { if (event.key === "Escape" && !panel.hidden && state.clip) { event.preventDefault(); view ? open(null) : close(); } });

  function tacticDiagram(pattern) {
    try { const svg = diagram(pattern); svg?.setAttribute("aria-hidden", "true"); return svg ?? null; }
    catch { return null; }
  }

  function draw() {
    const children = [];
    const total = groups.reduce((n, g) => n + g.items.length, 0);
    if (!view) {
      const head = node("div", "catalog-head");
      head.append(node("p", "catalog-kicker", "COURTSIDE · NBA 實際比賽"), node("h2", "", "選一個戰術開始"),
        node("p", "catalog-sub", groups.length ? `${groups.length} 種戰術、${total} 段真實比賽片段。點戰術看它的片段。` : "正在整理戰術目錄…"));
      children.push(head);
      const grid = node("div", "catalog-grid");
      for (const group of groups) {
        const card = node("button", "catalog-tactic"); card.type = "button";
        const art = node("div", "catalog-art"); const svg = tacticDiagram(group.pattern); if (svg) art.append(svg);
        const body = node("div", "catalog-body");
        body.append(node("h3", "", group.name), node("p", "", guide(group.pattern)?.summary ?? ""), node("span", "catalog-count", `${group.items.length} 段片段 ›`));
        card.append(art, body); card.onclick = () => open(group.pattern); grid.append(card);
      }
      children.push(grid);
      if (state.clip) {
        const foot = node("div", "catalog-foot");
        const back = node("button", "text-button", "回到目前片段"); back.type = "button"; back.onclick = close;
        const full = node("button", "text-button catalog-full", "完整片段庫（研究用）"); full.type = "button";
        // Open after this click has finished: the library closes on a click outside it.
        full.onclick = event => { event.stopPropagation(); close(); setTimeout(() => $("toggle-library")?.click(), 0); };
        foot.append(back, full); children.push(foot);
      }
    } else {
      const group = groups.find(g => g.pattern === view);
      const back = node("button", "text-button catalog-back", "‹ 全部戰術"); back.type = "button"; back.onclick = () => open(null);
      const head = node("div", "catalog-tactic-head");
      const art = node("div", "catalog-art"); const svg = tacticDiagram(view); if (svg) art.append(svg);
      const text = node("div", "catalog-tactic-text");
      text.append(node("h2", "", group?.name ?? view), node("p", "", guide(view)?.summary ?? ""), node("p", "catalog-goal", guide(view)?.goal ?? ""));
      head.append(art, text);
      const list = node("div", "catalog-clips");
      (group?.items ?? []).forEach((item, index) => {
        const card = node("button", "catalog-clip"); card.type = "button";
        const result = resultText(item.outcome);
        const top = node("div", "catalog-clip-top");
        top.append(node("span", "catalog-clip-index", String(index + 1)), node("strong", "", matchups.get(item.game) ?? "載入中…"));
        const meta = [dates.get(item.game), item.quarter ? `第 ${item.quarter} 節${item.clock ? ` ${item.clock}` : ""}` : null].filter(Boolean).join(" · ");
        const chip = node("span", `catalog-result ${result.kind}`, result.label);
        card.append(top, node("p", "catalog-clip-meta", meta), node("p", "catalog-clip-variant", item.variant ?? item.name), chip);
        if (result.summary) card.append(node("p", "catalog-clip-summary", result.summary));
        card.onclick = () => choose(item); list.append(card);
      });
      children.push(back, head, list);
    }
    panel.replaceChildren(...children);
  }

  async function load() {
    const entries = state.manifest.clips.filter(e => e.named_play_path && e.source_kind !== "video");
    const rows = await Promise.all(entries.map(async entry => {
      const [named, outcomes] = await Promise.all([getJson(entry.named_play_path), entry.outcome_path ? getJson(entry.outcome_path).catch(() => null) : null]);
      const time = labelTime(entry.label);
      return (named.candidates ?? []).map(c => ({clip_id: entry.clip_id, candidate_id: c.candidate_id, pattern: c.pattern, name: c.name, variant: c.variant,
        game: gameOf(entry.clip_id), quarter: time.quarter, clock: time.clock,
        outcome: outcomes?.candidates?.find(o => o.candidate_id === c.candidate_id)?.outcome ?? null}));
    }));
    groups = catalogGroups(rows.flat());
    if (!panel.hidden) draw();
    update();
    // Matchups and dates come from one clip per game.
    const firstOfGame = new Map();
    for (const entry of entries) if (!firstOfGame.has(gameOf(entry.clip_id))) firstOfGame.set(gameOf(entry.clip_id), entry);
    await Promise.allSettled([...firstOfGame].map(async ([game, entry]) => {
      const clip = await readClip(entry);
      const home = clip.teams.find(t => t.side === "home"), away = clip.teams.find(t => t.side === "visitor");
      matchups.set(game, `${away?.abbreviation ?? "客隊"} @ ${home?.abbreviation ?? "主隊"}`);
      if (clip.game?.game_date) dates.set(game, clip.game.game_date);
      if (!panel.hidden && view) draw();
    }));
  }

  return {
    async start() {
      document.body.classList.add("has-catalog");
      open(null);
      try { await load(); } catch { close(); document.body.classList.remove("has-catalog"); openButton.hidden = true; }
    },
    update, open, close,
  };
}
