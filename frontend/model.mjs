// Pure helpers shared by the viewer and its real-data regression tests.
export const SCHEMA_VERSION = "0.2.0";
const finite = value => typeof value === "number" && Number.isFinite(value);
export const NAMED_PATTERN_NAMES = {horns:"Horns",floppy:"Floppy",elevator:"Elevator",flex:"Flex",chicago:"Chicago",spain_pnr:"Spain Pick-and-Roll",princeton:"Princeton",triangle:"Triangle",motion:"Motion"};

export function validateManifest(manifest) {
  if (manifest?.schema_version !== SCHEMA_VERSION || !Array.isArray(manifest.clips) || (!manifest.clips.length && manifest.source_mode !== "video")) {
    throw new Error("無可用片段，或資料版本不是 0.2.0。");
  }
  const ids = new Set();
  for (const entry of manifest.clips) {
    if (typeof entry.clip_id !== "string" || !/^[A-Za-z0-9_-]+$/.test(entry.clip_id) || ids.has(entry.clip_id) ||
        typeof entry.path !== "string" || !/^clips\/[A-Za-z0-9_-]+\.json$/.test(entry.path)) {
      throw new Error("片段清單包含重複 ID 或不合法的路徑。");
    }
    ids.add(entry.clip_id);
    if (entry.analysis_path !== undefined && entry.analysis_path !== `analysis/${entry.clip_id}.json`) {
      throw new Error("分析證據路徑不合法。");
    }
    if (entry.review_path !== undefined && (!entry.analysis_path || entry.review_path !== `reviews/${entry.clip_id}.json`)) {
      throw new Error("本機報告路徑不合法或缺少分析證據。");
    }
    if (entry.tactics_path !== undefined && entry.tactics_path !== `tactics/${entry.clip_id}.json`) {
      throw new Error("戰術候選路徑不合法。");
    }
    if (entry.named_play_path !== undefined && (entry.named_play_path !== `named-plays/${entry.clip_id}.json` ||
        !Array.isArray(entry.named_play_names) || new Set(entry.named_play_names).size !== entry.named_play_names.length ||
        entry.named_play_names.some(v => !Object.values(NAMED_PATTERN_NAMES).includes(v)))) {
      throw new Error("具名戰術的路徑或類別不合法。");
    }
    for (const [field, folder, prerequisite] of [["tactical_packet_path", "tactical-packets", entry.tactics_path],
      ["tactical_review_path", "tactical-reviews", entry.tactical_packet_path],
      ["named_packet_path", "named-packets", entry.named_play_path], ["named_review_path", "named-reviews", entry.named_packet_path],
      ["outcome_path", "outcomes", entry.named_play_path]]) {
      if (entry[field] !== undefined && (!prerequisite || entry[field] !== `${folder}/${entry.clip_id}.json`)) {
        throw new Error("戰術解讀路徑不合法或缺少來源資料。");
      }
    }
  }
  return manifest;
}

// Possession outcomes (basketball_tactics.outcomes): one entry per tactic candidate.
const OUTCOME_RESULTS = ["made", "missed", "turnover", "foul", "violation"];
export function validateOutcomes(document, clip, namedPlays) {
  const ids = new Set(namedPlays.candidates.map(c => c.candidate_id));
  const ok = document?.kind === "possession_outcomes" && document.schema_version === "1.0.0" && document.clip_id === clip.clip_id &&
    Array.isArray(document.candidates) && document.candidates.every(c => ids.has(c.candidate_id) && (c.outcome === null ||
      OUTCOME_RESULTS.includes(c.outcome?.result) && typeof c.outcome.summary === "string" && Array.isArray(c.outcome.players) &&
      (c.outcome.clip_s === null || finite(c.outcome.clip_s) && c.outcome.clip_s >= 0 && c.outcome.clip_s * 1000 <= clip.timeline.duration_ms + 1000)));
  if (!ok) throw new Error("回合結果資料與片段不符。");
  return document;
}

const PLAIN_ROLES = {"高位": "高位球員", "底角": "底角球員", "掩護配置": "掩護球員", "門柱": "門柱球員", "拉開空間": "拉開空間的球員"};
// 「底角 B」→「底角球員」: the letter only tells two same-position players apart.
export function plainRole(role) {
  const base = role.replace(/ [A-C]$/u, "");
  return PLAIN_ROLES[base] ?? base;
}

// Text of the result card for one candidate; null when the clip has no outcome file.
export function outcomeCard(outcomes, candidateId) {
  const entry = outcomes?.candidates.find(c => c.candidate_id === candidateId);
  if (!entry) return null;
  const o = entry.outcome;
  if (!o) return {time: "", summary: "片段結束時這次進攻還沒結束，看不到結果", detail: "", seekMs: null};
  const roles = o.players.filter(p => p.role).map(p => `${p.name} 是${plainRole(p.role)}`).join("、");
  const gap = o.after_last_step_s === null ? "" : `戰術最後一步後約 ${o.after_last_step_s.toFixed(1)} 秒`;
  return {time: o.clip_s === null ? "片段外" : `約 ${o.clip_s.toFixed(1)}s`, summary: o.summary,
    detail: [gap, roles].filter(Boolean).join(" · "), seekMs: o.clip_s === null ? null : Math.round(o.clip_s * 1000)};
}

// One sentence for the library note when the manifest is a demo selection
// (tools/demo/build_demo_library.mjs); empty for a full data folder.
export function demoSelectionNote(selection) {
  if (!Number.isInteger(selection?.kept_clips) || !Number.isInteger(selection?.source_clips)) return "";
  return `展示片段庫只收錄這 ${selection.kept_clips} 段。`;
}

export function filterClipEntries(entries, query) {
  const terms = query.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
  return entries.filter(entry => {
    const text = `${entry.label} ${entry.review_path ? "報告" : ""} ${entry.tactics_path ? "戰術原型 掩護分析" : ""} ${entry.analysis_path ? "移動數據" : ""} ${entry.tactical_review_path ? "LLM 解讀 報告" : ""} ${entry.named_play_names?.length ? "整套戰術 具名戰術 戰術辨識 疑似戰術 " + entry.named_play_names.join(" ") : ""}`.toLocaleLowerCase();
    return terms.every(term => text.includes(term));
  });
}

export function validateClip(clip, entry) {
  if (clip?.schema_version !== SCHEMA_VERSION || clip.clip_id !== entry.clip_id ||
      !Array.isArray(clip.frames) || !clip.frames.length || clip.frames.length !== entry.frame_count ||
      !Array.isArray(clip.players) || !Array.isArray(clip.teams) || !Array.isArray(clip.trajectories)) {
    throw new Error("片段結構、ID 或影格數與清單不一致。");
  }
  if (clip.coordinate_system?.unit !== "ft" || !finite(clip.coordinate_system.court_length) ||
      !finite(clip.coordinate_system.court_width) || clip.coordinate_system.court_length <= 0 ||
      clip.coordinate_system.court_width <= 0) throw new Error("尚不支援此球場單位或尺寸。");
  const roster = new Set(clip.players.map(p => p.player_id));
  if (roster.size !== clip.players.length) throw new Error("球員名單含重複 ID。");
  let previous = -1;
  for (let i = 0; i < clip.frames.length; i++) {
    const frame = clip.frames[i];
    if (frame.frame_index !== i || !finite(frame.t_ms) || frame.t_ms <= previous ||
        !Array.isArray(frame.players)) throw new Error("影格時間或索引不合法。");
    previous = frame.t_ms;
    const ids = new Set();
    for (const point of frame.players) {
      if (!roster.has(point.player_id) || ids.has(point.player_id) || !finite(point.x) || !finite(point.y) ||
          typeof point.break_before !== "boolean") throw new Error("球員位置或 ID 不合法。");
      ids.add(point.player_id);
    }
    if (frame.ball !== null && (!frame.ball || !finite(frame.ball.x) || !finite(frame.ball.y) ||
        typeof frame.ball.break_before !== "boolean")) throw new Error("籃球位置不合法。");
  }
  if (clip.frames[0].t_ms !== 0 || previous !== entry.duration_ms ||
      previous !== clip.timeline?.duration_ms) throw new Error("片段長度與時間軸不一致。");
  for (const track of clip.trajectories) {
    if (!["player", "ball"].includes(track.entity_type) || !Array.isArray(track.segments)) {
      throw new Error("軌跡資料不合法。");
    }
    let lastEnd = -1;
    for (const segment of track.segments) {
      const { start_frame_index: start, end_frame_index: end } = segment;
      if (!Number.isInteger(start) || !Number.isInteger(end) || start <= lastEnd || end < start ||
          end >= clip.frames.length) throw new Error("軌跡分段超出片段範圍。");
      for (let i = start; i <= end; i++) {
        const point = pointFor(clip.frames[i], track.entity_type, track.entity_id);
        if (!point || point.break_before !== (i === start)) throw new Error("軌跡跨過缺漏或中斷點。");
      }
      lastEnd = end;
    }
  }
  validateResearchAnnotations(clip);
  return clip;
}

// External research labels are an optional layer. Never extend them to unlabeled frames.
export function validateResearchAnnotations(clip) {
  const data = clip.research_annotations;
  if (data === undefined) return null;
  if (data?.schema_version !== "1.0.0" || data.source?.kind !== "external_research_action_event" ||
      typeof data.source.citation !== "string" || typeof data.source.sequence_file !== "string" ||
      !/^[a-f0-9]{64}$/.test(data.source.archive_sha256 ?? "") ||
      data.alignment?.method !== "nearest_source_timestamp_suffix" ||
      data.alignment.timestamp_modulus_ms !== 100000000 || data.alignment.tolerance_ms !== 1 ||
      !Array.isArray(data.samples) || !data.samples.length) {
    throw new Error("研究註解來源、版本或對齊規格不合法。");
  }
  let previous = -1, previousTime = -1, maximumError = 0;
  const textOrNull = value => value === null || (typeof value === "string" && value.length > 0 && value.length <= 80);
  for (const sample of data.samples) {
    const index = sample.frame_index;
    if (!Number.isInteger(index) || index <= previous || index < 0 || index >= clip.frames.length ||
        !Number.isInteger(sample.annotation_timestamp_suffix_ms) || sample.annotation_timestamp_suffix_ms <= previousTime ||
        sample.annotation_timestamp_suffix_ms < 0 || sample.annotation_timestamp_suffix_ms >= 100000000 ||
        !Number.isInteger(sample.alignment_error_ms) || Math.abs(sample.alignment_error_ms) > 1 ||
        sample.source_timestamp_ms !== clip.frames[index].source_timestamp_ms ||
        sample.source_timestamp_ms % 100000000 - sample.annotation_timestamp_suffix_ms !== sample.alignment_error_ms ||
        !textOrNull(sample.event_label) || !Array.isArray(sample.player_actions)) {
      throw new Error("研究註解的影格、時間或事件不合法。");
    }
    const ids = new Set(clip.frames[index].players.map(p => p.player_id)), actionIds = new Set();
    if (sample.ball_handler_id !== null && !ids.has(sample.ball_handler_id)) throw new Error("研究註解的持球者未出現在對應影格。");
    for (const action of sample.player_actions) {
      if (!ids.has(action.player_id) || actionIds.has(action.player_id) ||
          typeof action.label !== "string" || !action.label.length || action.label.length > 80) {
        throw new Error("研究動作標籤或球員 ID 不合法。");
      }
      actionIds.add(action.player_id);
    }
    maximumError = Math.max(maximumError, Math.abs(sample.alignment_error_ms));
    previous = index; previousTime = sample.annotation_timestamp_suffix_ms;
  }
  if (data.window?.start_frame_index !== data.samples[0].frame_index ||
      data.window.end_frame_index !== data.samples.at(-1).frame_index || data.alignment.max_abs_error_ms !== maximumError) {
    throw new Error("研究註解的時間範圍或誤差摘要不一致。");
  }
  return data;
}

export function annotationAtFrame(clip, frameIndex) {
  const samples = clip.research_annotations?.samples ?? [];
  let low = 0, high = samples.length;
  while (low < high) {
    const mid = (low + high) >>> 1;
    if (samples[mid].frame_index < frameIndex) low = mid + 1;
    else high = mid;
  }
  return samples[low]?.frame_index === frameIndex ? samples[low] : null;
}

export function annotationRuns(clip) {
  const runs = [], latest = new Map();
  for (const sample of clip.research_annotations?.samples ?? []) {
    const values = sample.player_actions.map(a => ({ kind: "action", ...a }));
    if (sample.event_label) values.push({ kind: "event", label: sample.event_label, player_id: null });
    for (const value of values) {
      const key = JSON.stringify([value.kind, value.player_id, value.label]);
      const previous = latest.get(key);
      if (previous && previous.end_frame_index === sample.frame_index - 1) previous.end_frame_index = sample.frame_index;
      else {
        const run = { ...value, start_frame_index: sample.frame_index, end_frame_index: sample.frame_index };
        latest.set(key, run); runs.push(run);
      }
    }
  }
  return runs.sort((a, b) => a.start_frame_index - b.start_frame_index);
}

export function validateEvidence(data, clip) {
  if (data?.schema_version !== "1.0.0" || data.kind !== "s2_descriptive_evidence" || data.clip_id !== clip.clip_id ||
      !/^[a-f0-9]{64}$/.test(data.source?.input_clip_sha256 ?? "") ||
      data.source.tracking_source_sha256 !== clip.provenance.source_file_sha256 ||
      data.source.research?.archive_sha256 !== clip.research_annotations?.source.archive_sha256 ||
      data.coordinate_system?.unit !== "ft" || data.methods?.speed_unit !== "ft/s" ||
      !Array.isArray(data.actions) || !data.actions.length) throw new Error("S2 證據版本、來源或單位不一致。");
  const ids = new Set(), runs = annotationRuns(clip).filter(r => r.kind === "action");
  for (const action of data.actions) {
    const range = action.range;
    if (typeof action.evidence_id !== "string" || ids.has(action.evidence_id) || !range ||
        !runs.some(r => r.player_id === action.player_id && r.label === action.annotation?.label &&
          r.start_frame_index === range.start_frame_index && r.end_frame_index === range.end_frame_index) ||
        action.annotation.origin !== "external_research" || action.annotation.is_model_prediction !== false ||
        range.start_t_ms !== clip.frames[range.start_frame_index].t_ms ||
        range.end_t_ms !== clip.frames[range.end_frame_index].t_ms ||
        !Array.isArray(action.observations) || action.observations.length !== range.end_frame_index - range.start_frame_index + 1 ||
        !Array.isArray(action.motion_intervals) || !Array.isArray(action.turn_changes)) throw new Error("S2 動作證據與研究影格不一致。");
    ids.add(action.evidence_id);
    for (const key of ["observed_path_length_ft", "mean_speed_ft_s", "peak_speed_ft_s", "total_abs_heading_change_deg"]) {
      const value = action.motion?.[key];
      if (value !== null && (!finite(value) || value < 0)) throw new Error("S2 移動統計不是有效數值。");
    }
    const coverage = action.quality?.motion_coverage_ratio;
    if (coverage !== null && (!finite(coverage) || coverage < 0 || coverage > 1)) throw new Error("S2 有效資料覆蓋率不合法。");
    for (const [offset, observation] of action.observations.entries()) {
      const frame = clip.frames[range.start_frame_index + offset];
      if (observation.frame_index !== frame.frame_index || observation.t_ms !== frame.t_ms ||
          observation.source_timestamp_ms !== frame.source_timestamp_ms || observation.source_moment_index !== frame.source_moment_index) {
        throw new Error("S2 觀測無法對應來源影格。");
      }
    }
    for (const key of ["ball", "nearest_teammate", "nearest_opponent"]) {
      const stats = action.spatial?.[key];
      if (!stats || !Number.isInteger(stats.count) || stats.count < 0 || stats.count > action.observations.length ||
          ![stats.mean_ft, stats.min_ft, stats.max_ft].every(v => v === null || (finite(v) && v >= 0)) ||
          (stats.min_frame_index !== null && (!Number.isInteger(stats.min_frame_index) ||
            stats.min_frame_index < range.start_frame_index || stats.min_frame_index > range.end_frame_index))) {
        throw new Error("S2 距離統計或證據影格不合法。");
      }
    }
  }
  if (data.actions.length !== runs.length) throw new Error("S2 證據未涵蓋全部研究動作。");
  return data;
}

export function validateLLMReview(result, evidence) {
  if (result?.kind !== "llm_evidence_review" || result.schema_version !== "1.0.0" ||
      result.clip_id !== evidence.clip_id || result.review?.clip_id !== evidence.clip_id ||
      result.provider !== "openai" || typeof result.model !== "string" ||
      result.validation?.schema_and_references !== "passed" || result.validation.semantic_accuracy_verified !== false ||
      typeof result.review.summary !== "string" || !result.review.summary.trim()) throw new Error("LLM 回應來源、片段或格式不一致。");
  validateReviewContents(result.review, evidence);
  return result;
}

function validateReviewContents(review, evidence) {
  if (review?.clip_id !== evidence.clip_id || typeof review.summary !== "string" || !review.summary.trim()) {
    throw new Error("報告片段或摘要無法核對。");
  }
  const ids = new Set(evidence.actions.map(a => a.evidence_id));
  for (const name of ["observations", "interpretations", "conditional_suggestions"]) {
    const items = review[name];
    if (!Array.isArray(items) || items.length > 12 || (name === "observations" && !items.length)) throw new Error("LLM 回應項目格式不合法。");
    for (const item of items) {
      if (!item || typeof item.text !== "string" || !item.text.trim() || !Array.isArray(item.evidence_ids) ||
          !item.evidence_ids.length || item.evidence_ids.some(id => !ids.has(id)) ||
          (name === "conditional_suggestions" && (typeof item.condition !== "string" || !item.condition.trim()))) {
        throw new Error("LLM 引用或建議前提無法核對。");
      }
    }
  }
  if (!Array.isArray(review.limitations) || !review.limitations.length ||
      !review.limitations.every(v => typeof v === "string" && v.trim())) throw new Error("LLM 回應缺少限制說明。");
}

export function validateSavedReview(report, evidence, clipSha256, evidenceSha256) {
  const origin = report?.provenance;
  if (report?.kind !== "saved_evidence_review" || report.schema_version !== "1.0.0" ||
      report.clip_id !== evidence.clip_id || origin?.author !== "Codex" ||
      origin.method !== "conversation_evidence_review" || origin.api_called !== false ||
      origin.semantic_accuracy_verified !== false || !/^\d{4}-\d{2}-\d{2}$/.test(origin.authored_date) ||
      !/^[a-f0-9]{64}$/.test(clipSha256) || !/^[a-f0-9]{64}$/.test(evidenceSha256) ||
      report.source?.input_clip_sha256 !== clipSha256 || clipSha256 !== evidence.source.input_clip_sha256 ||
      report.source.input_evidence_sha256 !== evidenceSha256) {
    throw new Error("本機報告來源或雜湊無法核對；請使用與目前資料一致的報告。");
  }
  validateReviewContents(report.review, evidence);
  return report;
}

export function frameAtTime(frames, timeMs) {
  let low = 0, high = frames.length;
  while (low < high) {
    const mid = (low + high) >>> 1;
    if (frames[mid].t_ms <= timeMs) low = mid + 1;
    else high = mid;
  }
  return Math.max(0, low - 1);
}

export function validateTactics(data, clip, clipDigest) {
  const fail = () => { throw new Error("戰術候選的來源、角色、影格或量測無法核對。"); };
  if (data?.kind !== "screen_candidate_analysis" || data.schema_version !== "1.0.0" || data.clip_id !== clip.clip_id ||
      !/^[a-f0-9]{64}$/.test(clipDigest) || data.source?.input_clip_sha256 !== clipDigest ||
      data.source.tracking_source_sha256 !== clip.provenance.source_file_sha256 ||
      data.method?.kind !== "prototype_geometric_rules" || data.method.version !== "1.0.0" ||
      data.validation?.trained_model !== false || data.validation.independent_tactic_accuracy_verified !== false ||
      !Array.isArray(data.candidates) || data.candidates.length > 500 || !Array.isArray(data.limitations) || !data.limitations.length) fail();
  const config = data.method.config;
  if (!config || !Object.values(config).every(v => finite(v) && v > 0)) fail();
  const roleNames = ["handler", "screener", "handler_defender", "screener_defender"], seen = new Set();
  const close = (a, b) => finite(a) && finite(b) && Math.abs(a - b) < 1e-6;
  const distance = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
  for (const c of data.candidates) {
    if (typeof c.candidate_id !== "string" || !c.candidate_id.startsWith(`${clip.clip_id}-screen-`) || seen.has(c.candidate_id) ||
        c.label !== "possible_on_ball_screen" || c.status !== "unvalidated_candidate") fail();
    seen.add(c.candidate_id);
    const r = c.range, anchor = c.anchor, roles = c.roles;
    if (!r || !anchor || !roles || roleNames.some(k => !roles[k] || typeof roles[k].player_id !== "string" || typeof roles[k].player_name !== "string" || roles[k].inferred !== true) ||
        new Set(roleNames.map(k => roles[k].player_id)).size !== 4 ||
        !Number.isInteger(r.start_frame_index) || !Number.isInteger(r.end_frame_index) || !Number.isInteger(anchor.frame_index) ||
        r.start_frame_index < 0 || r.end_frame_index >= clip.frames.length || !(r.start_frame_index < anchor.frame_index && anchor.frame_index < r.end_frame_index) ||
        r.start_t_ms !== clip.frames[r.start_frame_index].t_ms || r.end_t_ms !== clip.frames[r.end_frame_index].t_ms ||
        anchor.t_ms !== clip.frames[anchor.frame_index].t_ms || anchor.source_timestamp_ms !== clip.frames[anchor.frame_index].source_timestamp_ms) fail();
    if (!Array.isArray(c.phases) || c.phases.length !== 3) fail();
    let next = r.start_frame_index;
    for (const [i, phase] of c.phases.entries()) {
      if (phase.label !== ["preparation", "interaction", "aftermath"][i] || phase.start_frame_index !== next ||
          !Number.isInteger(phase.end_frame_index) || phase.end_frame_index < next || phase.end_frame_index > r.end_frame_index) fail();
      next = phase.end_frame_index + 1;
    }
    if (next !== r.end_frame_index + 1 || c.phases[1].start_frame_index !== anchor.frame_index) fail();
    if (!Array.isArray(c.evidence_frames) || c.evidence_frames.length !== r.end_frame_index - r.start_frame_index + 1) fail();
    for (const [j, e] of c.evidence_frames.entries()) {
      const index = r.start_frame_index + j, frame = clip.frames[index];
      if (e.frame_index !== index || e.t_ms !== frame.t_ms || e.source_timestamp_ms !== frame.source_timestamp_ms || !frame.ball || frame.players.length !== 10) fail();
      const points = {};
      for (const key of roleNames) {
        const point = frame.players.find(p => p.player_id === roles[key].player_id), recorded = e.points?.[key];
        if (!point || !recorded || recorded.player_id !== point.player_id || recorded.x !== point.x || recorded.y !== point.y || (j && point.break_before)) fail();
        points[key] = point;
      }
      if (points.handler.team_id !== points.screener.team_id || points.handler_defender.team_id !== points.screener_defender.team_id || points.handler.team_id === points.handler_defender.team_id ||
          !close(e.handler_ball_ft, distance(points.handler, frame.ball)) ||
          !close(e.handler_screener_ft, distance(points.handler, points.screener)) ||
          !close(e.screener_handler_defender_ft, distance(points.screener, points.handler_defender)) ||
          !close(e.handler_handler_defender_ft, distance(points.handler, points.handler_defender)) ||
          !close(e.handler_screener_defender_ft, distance(points.handler, points.screener_defender))) fail();
    }
    const m = c.metrics, d = c.defense;
    if (!m || !Object.values(m).every(v => finite(v) && v >= 0) || m.holder_vote_share > 1 ||
        !close(m.handler_screener_min_ft, Math.min(...c.evidence_frames.map(e => e.handler_screener_ft))) ||
        !close(m.screener_handler_defender_min_ft, Math.min(...c.evidence_frames.map(e => e.screener_handler_defender_ft))) ||
        !Number.isInteger(m.screener_handler_defender_min_frame) || m.screener_handler_defender_min_frame < r.start_frame_index || m.screener_handler_defender_min_frame > r.end_frame_index ||
        !close(m.screener_handler_defender_min_ft, c.evidence_frames[m.screener_handler_defender_min_frame - r.start_frame_index].screener_handler_defender_ft) ||
        typeof d?.spatial_pairing_exchange !== "boolean" || typeof d?.sustained_two_defender_proximity !== "boolean" || d.coverage_class !== "unresolved" || d.attack_basket !== null ||
        ![d.pairing_before_cost_ft, d.pairing_after_cost_ft, d.pairing_before_margin_ft, d.pairing_after_margin_ft].every(v => finite(v) && v >= 0)) fail();
    const first = c.evidence_frames[0], last = c.evidence_frames.at(-1), center = c.evidence_frames[anchor.frame_index - r.start_frame_index];
    if (!close(m.handler_displacement_ft, distance(first.points.handler, last.points.handler)) ||
        !close(m.screener_after_displacement_ft, distance(center.points.screener, last.points.screener))) fail();
    let closeStart = null, longest = 0;
    for (const e of c.evidence_frames.filter(e => e.t_ms >= anchor.t_ms + 200)) {
      if (e.handler_handler_defender_ft <= config.two_defender_radius_ft && e.handler_screener_defender_ft <= config.two_defender_radius_ft && e.handler_ball_ft <= config.holder_max_ball_distance_ft) {
        closeStart ??= e.t_ms; longest = Math.max(longest, e.t_ms - closeStart);
      } else closeStart = null;
    }
    if (m.two_defenders_close_duration_ms !== longest || d.sustained_two_defender_proximity !== (longest >= config.sustained_close_min_ms)) fail();
    const frame = clip.frames[anchor.frame_index], team = frame.players.find(p => p.player_id === roles.handler.player_id).team_id;
    const offense = new Set(frame.players.filter(p => p.team_id === team).map(p => p.player_id));
    const defense = new Set(frame.players.filter(p => p.team_id !== team).map(p => p.player_id));
    for (const mapping of [d.pairing_before, d.pairing_after]) {
      if (!mapping || Object.keys(mapping).length !== 5 || new Set(Object.values(mapping)).size !== 5 ||
          Object.entries(mapping).some(([a, b]) => !offense.has(a) || !defense.has(b))) fail();
    }
    if (d.pairing_before[roles.handler.player_id] !== roles.handler_defender.player_id || d.pairing_before[roles.screener.player_id] !== roles.screener_defender.player_id) fail();
  }
  return data;
}

const sha256Text = value => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

export function validateTacticalPackets(data, clip, tactics, clipDigest, tacticsDigest) {
  const fail = () => { throw new Error("戰術解讀證據的來源、座標或量測無法核對。"); };
  if (!tactics || data?.kind !== "tactical_evidence_packets" || data.schema_version !== "1.0.0" ||
      data.clip_id !== clip.clip_id || !sha256Text(clipDigest) || !sha256Text(tacticsDigest) ||
      data.source?.input_clip_sha256 !== clipDigest || data.source.input_tactics_sha256 !== tacticsDigest ||
      !sha256Text(data.source.knowledge_sha256) || !data.knowledge || !Array.isArray(data.packets) ||
      data.packets.length !== tactics.candidates.length || !data.packets.length) fail();
  const seen = new Set(), distance = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
  for (const packet of data.packets) {
    const c = tactics.candidates.find(v => v.candidate_id === packet.candidate_id);
    if (!c || seen.has(packet.candidate_id) || packet.clip_id !== clip.clip_id || packet.unit !== "ft" ||
        !sha256Text(packet.fingerprint) || !same(packet.roles, c.roles) || !same(packet.range, c.range) ||
        !same(packet.anchor, c.anchor) || !same(packet.phases, c.phases) || !same(packet.defense, c.defense) ||
        !same(packet.game, clip.game) || !same(packet.source_event, clip.source_event)) fail();
    seen.add(packet.candidate_id);
    const frameRef = (entry) => {
      const i = entry?.frame_index;
      if (!Number.isInteger(i) || i < c.range.start_frame_index || i > c.range.end_frame_index ||
          entry.evidence_id !== `${c.candidate_id}-f${String(i).padStart(5, "0")}` || entry.t_ms !== clip.frames[i].t_ms) fail();
      return clip.frames[i];
    };
    if (!Array.isArray(packet.snapshots) || packet.snapshots.length < 3 || packet.snapshots.length > 12 ||
        !Array.isArray(packet.four_role_trajectory) || !packet.four_role_trajectory.length ||
        packet.four_role_trajectory.length > c.evidence_frames.length) fail();
    const snapshots = new Set(), paths = new Set();
    for (const s of packet.snapshots) {
      const frame = frameRef(s);
      if (snapshots.has(s.frame_index) || s.source_timestamp_ms !== frame.source_timestamp_ms || s.period !== frame.period ||
          s.game_clock_s !== frame.game_clock_s || !Array.isArray(s.players) || s.players.length !== 10 ||
          new Set(s.players.map(p => p.player_id)).size !== 10 || s.ball?.x !== frame.ball.x || s.ball?.y !== frame.ball.y) fail();
      snapshots.add(s.frame_index);
      for (const p of s.players) {
        const real = frame.players.find(v => v.player_id === p.player_id);
        if (!real || p.team_id !== real.team_id || p.x !== real.x || p.y !== real.y) fail();
      }
    }
    for (const p of packet.four_role_trajectory) {
      const frame = frameRef(p);
      if (paths.has(p.frame_index) || !p.role_xy || Object.keys(p.role_xy).length !== 4 || !same(p.ball_xy, [frame.ball.x, frame.ball.y])) fail();
      paths.add(p.frame_index);
      for (const [key, r] of Object.entries(c.roles)) {
        const point = frame.players.find(v => v.player_id === r.player_id);
        if (!same(p.role_xy[key], [point.x, point.y])) fail();
      }
    }
    for (const i of [c.range.start_frame_index, c.anchor.frame_index, c.range.end_frame_index]) if (!snapshots.has(i)) fail();
    for (let i = c.range.start_frame_index; i <= c.range.end_frame_index; i += 2) if (!paths.has(i)) fail();
    for (const i of snapshots) if (!paths.has(i)) fail();
    const specs = {
      handler_screener_min_ft: ["ft", c.evidence_frames.reduce((a, b) => a.handler_screener_ft <= b.handler_screener_ft ? a : b).frame_index],
      screener_handler_defender_min_ft: ["ft", c.metrics.screener_handler_defender_min_frame],
      handler_displacement_ft: ["ft", c.range.end_frame_index], screener_after_displacement_ft: ["ft", c.range.end_frame_index],
      two_defenders_close_duration_ms: ["ms", c.anchor.frame_index], holder_vote_share: ["ratio", c.anchor.frame_index]
    };
    if (!packet.measurements || Object.keys(packet.measurements).length !== 12) fail();
    for (const [key, m] of Object.entries(packet.measurements)) {
      if (m.evidence_id !== `${c.candidate_id}-m-${key}` || typeof m.label !== "string" || !m.label.trim() || !finite(m.value) || m.value < 0) fail();
      if (specs[key]) {
        if (m.basis !== "candidate_metric" || m.source_key !== key || m.unit !== specs[key][0] ||
            m.frame_index !== specs[key][1] || m.value !== c.metrics[key]) fail();
      } else {
        const frame = clip.frames[c.range.end_frame_index], p = frame.players.find(v => v.player_id === m.player_id);
        if (!p || key !== `other_${p.player_id}_nearest_opponent_end_ft` || m.unit !== "ft" ||
            m.frame_index !== frame.frame_index || m.basis !== "nearest_opponent_at_frame") fail();
        const nearest = frame.players.filter(v => v.team_id !== p.team_id).sort((a, b) => distance(p, a) - distance(p, b))[0];
        if (m.nearest_opponent_id !== nearest.player_id || Math.abs(m.value - distance(p, nearest)) > 1e-6) fail();
      }
    }
    for (const key of Object.keys(specs)) if (!packet.measurements[key]) fail();
    if (!Array.isArray(packet.other_players) || packet.other_players.length !== 6 || new Set(packet.other_players.map(p => p.player_id)).size !== 6) fail();
    const roles = new Set(Object.values(c.roles).map(r => r.player_id));
    const handlerTeam = clip.frames[c.anchor.frame_index].players.find(p => p.player_id === c.roles.handler.player_id).team_id;
    for (const p of packet.other_players) {
      const actual = clip.frames[c.range.start_frame_index].players.find(v => v.player_id === p.player_id);
      const key = `other_${p.player_id}_nearest_opponent_end_ft`;
      if (!actual || roles.has(p.player_id) || p.same_team_as_initiator !== (actual.team_id === handlerTeam) ||
          p.endpoint_measurement_key !== key || !packet.measurements[key]) fail();
      for (const [field, index] of [["start_xy", c.range.start_frame_index], ["anchor_xy", c.anchor.frame_index], ["end_xy", c.range.end_frame_index]]) {
        const point = clip.frames[index].players.find(v => v.player_id === p.player_id);
        if (!same(p[field], [point.x, point.y])) fail();
      }
    }
  }
  return data;
}

export function validateTacticalReviews(data, packets, packetsDigest) {
  const fail = () => { throw new Error("儲存的戰術解讀來源、引用或條件無法核對。"); };
  const origin = data?.provenance;
  if (!packets || data?.kind !== "saved_tactical_reviews" || data.schema_version !== "1.0.0" || data.clip_id !== packets.clip_id ||
      !sha256Text(packetsDigest) || data.source?.input_packets_sha256 !== packetsDigest ||
      ["input_clip_sha256", "input_tactics_sha256", "knowledge_sha256"].some(k => data.source[k] !== packets.source[k]) ||
      origin?.author !== "Codex" || origin.method !== "conversation_llm_review" || origin.api_called !== false ||
      origin.semantic_accuracy_verified !== false || !/^\d{4}-\d{2}-\d{2}$/.test(origin.authored_date) ||
      !Array.isArray(data.reviews) || data.reviews.length !== packets.packets.length) fail();
  const text = value => typeof value === "string" && value.trim() && value.length <= 1800 && !/[0-9]/.test(value);
  const seen = new Set();
  for (const row of data.reviews) {
    const r = row.review, p = packets.packets.find(v => v.candidate_id === r?.candidate_id);
    if (!p || seen.has(r.candidate_id) || row.packet_fingerprint !== p.fingerprint ||
        !["supported_candidate", "insufficient_evidence", "unsupported_candidate"].includes(r.assessment) || !text(r.summary) ||
        !Array.isArray(r.limitations) || !r.limitations.length || !r.limitations.every(text)) fail();
    seen.add(r.candidate_id);
    const refs = new Set([...p.snapshots, ...p.four_role_trajectory, ...Object.values(p.measurements)].map(e => e.evidence_id));
    for (const section of ["observations", "interpretations", "defensive_response", "conditional_suggestions"]) {
      if (!Array.isArray(r[section]) || !r[section].length || r[section].length > 6) fail();
      for (const item of r[section]) {
        if (!text(item.text) || !Array.isArray(item.evidence_ids) || !item.evidence_ids.length || item.evidence_ids.some(id => !refs.has(id)) ||
            !Array.isArray(item.measurement_keys) || item.measurement_keys.some(k => !p.measurements[k] || !item.evidence_ids.includes(p.measurements[k].evidence_id)) ||
            (section === "conditional_suggestions" && !text(item.condition))) fail();
      }
    }
  }
  return data;
}

export function validateNamedPlays(data, clip, clipDigest, entry) {
  const fail = () => { throw new Error("具名戰術的來源、角色、影格或量測無法核對。"); };
  const extended = data?.schema_version === "2.0.0";
  const allowed = extended ? Object.keys(NAMED_PATTERN_NAMES).filter(k=>k!=="elevator") : ["horns","floppy","elevator"];
  if (data?.kind !== "named_play_patterns" || !["1.0.1","2.0.0"].includes(data.schema_version) || data.clip_id !== clip.clip_id ||
      !sha256Text(clipDigest) || data.source?.input_clip_sha256 !== clipDigest ||
      data.source.tracking_source_sha256 !== clip.provenance.source_file_sha256 ||
      data.method?.kind !== "untrained_temporal_pattern_rules" || data.method.version !== data.schema_version ||
      data.validation?.trained_model !== false || data.validation.independent_accuracy_verified !== false || data.validation.api_called !== false ||
      !Array.isArray(data.candidates) || data.candidates.length > 20 || !data.definitions ||
      !allowed.every(k => typeof data.definitions[k]?.definition === "string") ||
      (extended && (data.definitions.elevator !== undefined || !same(data.method.config?.enabled_patterns,allowed) || !same(data.method.config?.disabled_patterns,["elevator"]))) ||
      typeof data.unmatched_meaning !== "string" || !data.unmatched_meaning.trim()) fail();
  const expectedNames = [...new Set(data.candidates.map(c => c.name))].sort();
  if (!same(expectedNames, [...entry.named_play_names].sort())) fail();
  const seen = new Set(), names = NAMED_PATTERN_NAMES;
  for (const c of data.candidates) {
    const start = c.range?.start_frame_index, end = c.range?.end_frame_index;
    if (!allowed.includes(c.pattern) || c.name !== names[c.pattern] || typeof c.variant !== "string" || !c.variant.trim() ||
        typeof c.candidate_id !== "string" || !c.candidate_id.startsWith(`${clip.clip_id}-play-`) || seen.has(c.candidate_id) ||
        c.status !== "unvalidated_pattern_candidate" || !Number.isInteger(start) || !Number.isInteger(end) ||
        start < 0 || end >= clip.frames.length || end <= start || !Number.isInteger(c.anchor?.frame_index) ||
        c.anchor.frame_index < start || c.anchor.frame_index > end || c.anchor.t_ms !== clip.frames[c.anchor.frame_index].t_ms ||
        c.anchor.source_timestamp_ms !== clip.frames[c.anchor.frame_index].source_timestamp_ms ||
        c.direction?.confirmed !== false || !["left", "right"].includes(c.direction.basket_side) ||
        !c.roles || Object.keys(c.roles).length !== 5 || new Set(Object.values(c.roles).map(v => v.player_id)).size !== 5 ||
        !Array.isArray(c.stages) || c.stages.length < 3 || c.stages.length > 4 ||
        !Array.isArray(c.limitations) || !c.limitations.length || c.limitations.some(t => typeof t !== "string" || !t.trim())) fail();
    seen.add(c.candidate_id);
    const expectedRoles = {
      horns:["initiator","post_a","post_b","corner_a","corner_b"],floppy:["initiator","receiver","screen_1","screen_2","screen_3"],
      elevator:["initiator","receiver","gate_a","gate_b","spacer"],
      flex:["receiver","low_screener","down_screener","spacer_a","spacer_b"],
      chicago:["initiator","receiver","screener","spacer_a","spacer_b"],
      spain_pnr:["initiator","roller","back_screener","spacer_a","spacer_b"],
      princeton:["high_post","receiver","spacer_a","spacer_b","spacer_c"],
      triangle:["initiator","corner","low_post","spacer_a","spacer_b"],
      motion:["initiator","receiver","filler","spacer_a","spacer_b"]
    }[c.pattern];
    if (!same(Object.keys(c.roles).sort(),[...expectedRoles].sort())) fail();
    for (const key of expectedRoles) {
      const r = c.roles[key], p = clip.frames[start].players.find(p => p.player_id === r?.player_id);
      if (!p || r.inferred !== true || p.team_id !== c.offense_team_id || typeof r.player_name !== "string") fail();
    }
    let previous = start-1;
    for (const s of c.stages) {
      if (!Number.isInteger(s.frame_index) || s.frame_index < start || s.frame_index > end || s.frame_index < previous ||
          s.t_ms !== clip.frames[s.frame_index].t_ms || typeof s.label !== "string" || !s.label.trim()) fail();
      previous = s.frame_index;
    }
    if (c.stages[0].frame_index !== start || c.stages.at(-1).frame_index !== end || c.stages[1].frame_index !== c.anchor.frame_index) fail();
    for (let i = start; i <= end; i++) {
      const f = clip.frames[i], pids = new Set(f.players.map(p => p.player_id));
      if (!f.ball || f.players.length !== 10 || Object.values(c.roles).some(r => !pids.has(r.player_id)) ||
          f.period !== clip.frames[start].period || (i > start && (f.t_ms-clip.frames[i-1].t_ms > 120 ||
          f.ball.break_before || f.players.some(p => p.break_before)))) fail();
    }
    if (!Array.isArray(c.evidence_frames) || !c.evidence_frames.length || c.evidence_frames.length > 100) fail();
    const evidenceIndices = new Set();
    for (const e of c.evidence_frames) {
      const f = clip.frames[e.frame_index];
      if (!Number.isInteger(e.frame_index) || e.frame_index < start || e.frame_index > end || evidenceIndices.has(e.frame_index) ||
          e.t_ms !== f.t_ms || e.source_timestamp_ms !== f.source_timestamp_ms || !Array.isArray(e.players) ||
          e.players.length !== 10 || new Set(e.players.map(p => p.player_id)).size !== 10 || e.ball?.x !== f.ball.x || e.ball?.y !== f.ball.y) fail();
      evidenceIndices.add(e.frame_index);
      for (const p of e.players) {
        const actual = f.players.find(v => v.player_id === p.player_id);
        if (!actual || p.team_id !== actual.team_id || p.x !== actual.x || p.y !== actual.y) fail();
      }
    }
    for (const s of c.stages) if (!evidenceIndices.has(s.frame_index)) fail();
    if (!Array.isArray(c.measurements) || !c.measurements.length || c.measurements.length > 6) fail();
    for (const m of c.measurements) {
      const a = m.start_frame_index, b = m.end_frame_index;
      if (!Number.isInteger(a) || !Number.isInteger(b) || a < start || b > end || b < a || !finite(m.value) || m.value < 0 ||
          m.unit !== "ft" || typeof m.label !== "string" || !["distance", "displacement"].includes(m.kind)) fail();
      const first = clip.frames[a].players.find(p => p.player_id === m.player_id);
      const second = clip.frames[m.kind === "distance" ? a : b].players.find(p => p.player_id === (m.kind === "distance" ? m.other_player_id : m.player_id));
      if (!first || !second || (m.kind === "distance" && a !== b) || Math.abs(m.value-Math.hypot(first.x-second.x, first.y-second.y)) > 1e-6) fail();
    }
  }
  return data;
}

export function pointFor(frame, type, id) {
  return type === "ball" ? frame.ball : frame.players.find(p => p.player_id === id) ?? null;
}

export function validateNamedPackets(data, clip, named, clipDigest, namedDigest) {
  const fail=()=>{throw new Error("具名配合證據包與來源影格不一致。");};
  if(!named || data?.kind!=="named_action_evidence_packets" || data.schema_version!=="1.0.0" || data.clip_id!==clip.clip_id ||
    !sha256Text(clipDigest) || !sha256Text(namedDigest) || data.source?.input_clip_sha256!==clipDigest || data.source.input_named_sha256!==namedDigest ||
    !same(data.references,named.references) || !Array.isArray(data.packets) || data.packets.length!==named.candidates.length || !data.packets.length)fail();
  const seen=new Set();
  for(const p of data.packets){
    const c=named.candidates.find(c=>c.candidate_id===p.candidate_id);
    if(!c || seen.has(p.candidate_id) || p.clip_id!==clip.clip_id || !sha256Text(p.fingerprint) || !same(p.source,data.source) ||
      p.tracking_source_sha256!==clip.provenance.source_file_sha256 || p.pattern!==c.pattern || p.name!==c.name || p.variant!==c.variant ||
      !same(p.definition,named.definitions[c.pattern]) || !same(p.roles,c.roles) || !same(p.stages,c.stages) || !same(p.range,c.range) ||
      !same(p.anchor,c.anchor) || !same(p.game,clip.game) || !same(p.source_event,clip.source_event) || !same(p.direction_hypothesis,c.direction) ||
      p.unit!=="ft" || p.coordinate_frame!=="source" || !Array.isArray(p.unknowns) || p.unknowns.length<5 ||
      p.unknowns.some(t=>typeof t!=="string" || !t.trim()) || c.limitations.some(t=>!p.unknowns.includes(t)))fail();
    seen.add(p.candidate_id);
    const {start_frame_index:start,end_frame_index:end}=c.range;
    const keys=new Set([start,end,c.anchor.frame_index,...c.stages.map(s=>s.frame_index)]);
    if(!p.measurements || Object.keys(p.measurements).length!==c.measurements.length)fail();
    for(const m of c.measurements){
      const expected={...m,evidence_id:`${c.candidate_id}-m-${m.key}`,frame_index:m.end_frame_index};
      if(!same(p.measurements[m.key],expected))fail();keys.add(m.start_frame_index);keys.add(m.end_frame_index);
    }
    const order=clip.frames[start].players.map(v=>v.player_id).sort();
    const roster=order.map(pid=>({...clip.players.find(v=>v.player_id===pid),team_id:clip.frames[start].players.find(v=>v.player_id===pid).team_id}));
    if(!same(p.player_order,order) || !same(p.players,roster))fail();
    const indices=[...keys].sort((a,b)=>a-b),stride=Math.max(1,Math.ceil((end-start)/20));
    const frameRef=(row,index)=>{
      if(row.frame_index!==index || row.evidence_id!==`${c.candidate_id}-f${String(index).padStart(5,'0')}` || row.t_ms!==clip.frames[index].t_ms)fail();
      return clip.frames[index];
    };
    if(!Array.isArray(p.snapshots) || p.snapshots.length!==indices.length)fail();
    p.snapshots.forEach((s,i)=>{const f=frameRef(s,indices[i]);
      if(s.source_timestamp_ms!==f.source_timestamp_ms || s.period!==f.period || s.game_clock_s!==f.game_clock_s ||
        !same(s.players,f.players.map(v=>({player_id:v.player_id,team_id:v.team_id,x:v.x,y:v.y}))) || !same(s.ball,{x:f.ball.x,y:f.ball.y}))fail();});
    for(let i=start;i<=end;i+=stride)keys.add(i);
    const samples=[...keys].sort((a,b)=>a-b);
    if(!Array.isArray(p.trajectory) || p.trajectory.length!==samples.length || p.trajectory.length>40 || p.sampling?.stride_frames!==stride ||
      p.sampling.interpolation!==false || p.sampling.includes_all_keyframes!==true)fail();
    p.trajectory.forEach((row,i)=>{const f=frameRef(row,samples[i]);
      const xy=order.map(pid=>{const point=f.players.find(v=>v.player_id===pid);return [point.x,point.y];});
      if(!same(row.xy,xy) || !same(row.ball_xy,[f.ball.x,f.ball.y]))fail();});
  }
  return data;
}

export function validateNamedReviews(data, packets, packetDigest) {
  const fail=()=>{throw new Error("具名配合解讀的來源或引用無法核對。");};
  const origin=data?.provenance;
  if(!packets || data?.kind!=="saved_named_action_reviews" || data.schema_version!=="1.0.0" || data.clip_id!==packets.clip_id ||
    !sha256Text(packetDigest) || data.source?.input_packets_sha256!==packetDigest ||
    ['input_clip_sha256','input_named_sha256'].some(k=>data.source[k]!==packets.source[k]) || origin?.author!=="Codex" ||
    origin.method!=="conversation_llm_review" || origin.api_called!==false || origin.semantic_accuracy_verified!==false ||
    !/^\d{4}-\d{2}-\d{2}$/.test(origin.authored_date) || !Array.isArray(data.reviews) || !data.reviews.length || data.reviews.length>packets.packets.length)fail();
  const text=v=>typeof v==='string' && v.trim() && v.length<=1800 && !/[0-9]/.test(v),seen=new Set();
  for(const row of data.reviews){
    const r=row.review,p=packets.packets.find(p=>p.candidate_id===r?.candidate_id);
    if(!p || seen.has(r.candidate_id) || row.candidate_id!==r.candidate_id || row.packet_fingerprint!==p.fingerprint ||
      !['supported_candidate','insufficient_evidence','unsupported_candidate'].includes(r.assessment) || !text(r.summary) ||
      !Array.isArray(r.limitations) || !r.limitations.length || !r.limitations.every(text))fail();
    seen.add(r.candidate_id);
    const refs=new Set([...p.snapshots,...p.trajectory,...Object.values(p.measurements)].map(e=>e.evidence_id));
    for(const section of ['observations','interpretations','defensive_response','conditional_suggestions']){
      if(!Array.isArray(r[section]) || !r[section].length || r[section].length>6)fail();
      for(const item of r[section])if(!text(item.text) || !Array.isArray(item.evidence_ids) || !item.evidence_ids.length || item.evidence_ids.some(id=>!refs.has(id)) ||
        !Array.isArray(item.measurement_keys) || item.measurement_keys.some(k=>!p.measurements[k] || !item.evidence_ids.includes(p.measurements[k].evidence_id)) ||
        section==='conditional_suggestions' && !text(item.condition))fail();
    }
  }
  return data;
}

export function trailSegments(clip, track, frameIndex, windowMs) {
  const cutoff = clip.frames[frameIndex].t_ms - windowMs;
  const paths = [];
  for (const segment of track.segments) {
    const end = Math.min(segment.end_frame_index, frameIndex);
    if (segment.start_frame_index > end) continue;
    const points = [];
    for (let i = segment.start_frame_index; i <= end; i++) {
      if (clip.frames[i].t_ms < cutoff) continue;
      const point = pointFor(clip.frames[i], track.entity_type, track.entity_id);
      if (point) points.push({ x: point.x, y: point.y, frame_index: i });
    }
    if (points.length) paths.push(points);
  }
  return paths;
}

export function courtTransform(width, height, court, flipY = false, margin = 6) {
  const scale = Math.min(width / (court.court_length + margin * 2), height / (court.court_width + margin * 2));
  const left = (width - (court.court_length + margin * 2) * scale) / 2;
  const top = (height - (court.court_width + margin * 2) * scale) / 2;
  return { scale, map: (x, y) => ({
    x: left + (x + margin) * scale,
    y: top + ((flipY ? court.court_width - y : y) + margin) * scale,
  }) };
}

export function clockText(seconds) {
  if (!finite(seconds) || seconds < 0) return "—";
  const centiseconds = Math.round(seconds * 100);
  return `${String(Math.floor(centiseconds / 6000)).padStart(2, "0")}:${(centiseconds % 6000 / 100).toFixed(2).padStart(5, "0")}`;
}

export function elapsedText(ms) { return clockText(ms / 1000); }
