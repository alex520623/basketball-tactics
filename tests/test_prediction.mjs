import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {predictionPlan, predictionSource, REJECTED_NOTICE, createPredictionRun, PREDICTION_LEAD_MS, DISTRACTOR_PAIR_FT, DISTRACTOR_SPOT_FT,
  CUT_RULED_OUT_FT, SHOT_RIM_FT, HOLDER_LOOKBACK} from '../frontend/prediction.mjs';
import {analysisIntervals} from '../frontend/workbench.mjs';
import {frameAtTime} from '../frontend/model.mjs';
import {ballHolder, BASKETS} from '../frontend/pass-options.mjs';

const base = new URL('../outputs/named-llm-reviews-20261130/', import.meta.url);
const load = (path) => JSON.parse(readFileSync(new URL(path, base)));
const chicago = () => {
  const clip = load('clips/0021500035-e89-s001.json');
  return {clip, c: load('named-plays/0021500035-e89-s001.json').candidates[0]};
};
const annotation = (c, extra = {}) => ({clip_id: '0021500035-e89-s001', candidate_id: c.candidate_id, answer: 'yes', corrected_pattern: null,
  system: {pattern: c.pattern, step_starts: [333, 420, 490], roles: Object.fromEntries(Object.entries(c.roles).map(([k, r]) => [k, r.player_id]))},
  step_starts: null, roles: null, created_at: '2026-12-12T00:00:00+00:00', ...extra});
const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

// Simulate the playback loop: advance in fixed ticks and pause wherever the run says.
function play(run, from, to, tick = 40) {
  let cursor = from;
  while (cursor < to) {
    const next = Math.min(to, cursor + tick), stop = run.stopAt(cursor, next);
    if (stop !== null) return stop;
    cursor = next;
  }
  return null;
}

test('Chicago pauses one second before the hand-off step, between steps 2 and 3', () => {
  const {clip, c} = chicago();
  const plan = predictionPlan(clip, c);
  const spans = analysisIntervals(clip, 'named', c);
  assert.equal(spans.at(-1).startMs, 19599);
  assert.equal(plan.stopMs, 18559);
  assert.ok(plan.stopMs < spans.at(-1).startMs && plan.stopMs >= spans.at(-2).startMs);
  assert.ok(spans.at(-1).startMs - plan.stopMs <= PREDICTION_LEAD_MS + 40);
  assert.equal(plan.replayUntilMs, 20099);
});

test('playback stops exactly at the question, holds there until answered, then stops after the answer replay', () => {
  const {clip, c} = chicago();
  const plan = predictionPlan(clip, c), run = createPredictionRun(plan);
  const end = clip.timeline.duration_ms;
  assert.equal(play(run, 0, end), plan.stopMs);
  assert.equal(run.phase, 'asking');
  assert.equal(play(run, plan.stopMs, end), plan.stopMs, 'cannot play past the question unanswered');
  const result = run.answer(plan.question.correctIndex);
  assert.equal(result.correct, true);
  assert.match(result.explanation, /^答對。下一步是「Cunningham 與 Douglas 手遞手交接」/);
  assert.equal(play(run, plan.stopMs, end), plan.replayUntilMs);
  assert.equal(run.phase, 'done');
  assert.equal(play(run, plan.replayUntilMs, end), null);
  assert.equal(run.answer(0), null, 'only one answer is recorded');
});

test('starting after the question time, or skipping, never pauses', () => {
  const {clip, c} = chicago();
  const plan = predictionPlan(clip, c);
  assert.equal(play(createPredictionRun(plan), plan.stopMs + 40, clip.timeline.duration_ms), null);
  const run = createPredictionRun(plan);
  run.skip();
  assert.equal(play(run, 0, clip.timeline.duration_ms), null);
});

test('a wrong answer says what the tracking shows instead', () => {
  const {clip, c} = chicago();
  const {question} = predictionPlan(clip, c);
  for (const [i, o] of question.options.entries()) {
    if (o.correct) continue;
    assert.match(question.explain(i), /^答錯。下一步是「Cunningham 與 Douglas 手遞手交接」.*；.*\d+\.\d ft.*。$/);
  }
});

test('every real candidate gets three options with at least one different action that the tracking rules out', () => {
  const manifest = load('manifest.json');
  let count = 0;
  const kinds = new Set();
  for (const entry of manifest.clips.filter(e => e.named_play_names?.length)) {
    const clip = load(entry.path);
    for (const c of load(entry.named_play_path).candidates) {
      const plan = predictionPlan(clip, c);
      assert.ok(plan, c.candidate_id);
      const {options, correctIndex} = plan.question;
      assert.equal(options.length, 3);
      assert.equal(options.filter(o => o.correct).length, 1);
      assert.ok(options[correctIndex].correct);
      assert.equal(new Set(options.map(o => o.text)).size, 3, c.candidate_id);
      const actions = options.filter(o => o.kind === 'action');
      assert.ok(actions.length >= 1, `${c.candidate_id} needs an action distractor`);
      const window = clip.frames.slice(plan.stopIndex, plan.endIndex + 1), stop = clip.frames[plan.stopIndex];
      const basket = BASKETS[c.direction.basket_side];
      const at = (f, id) => f.players.find(p => p.player_id === id);
      const holders = clip.frames.slice(Math.max(0, plan.stopIndex - HOLDER_LOOKBACK), plan.stopIndex + 1).map(f => ballHolder(f)?.player_id);
      for (const o of actions) {
        kinds.add(o.action);
        assert.equal(at(stop, o.subject).team_id, c.offense_team_id);
        if (o.action === 'cut') assert.ok(Math.min(...window.map(f => at(f, o.subject)).filter(Boolean).map(p => dist(p, basket))) >= CUT_RULED_OUT_FT, o.text);
        if (o.action === 'shot') assert.ok(Math.max(...window.map(f => f.ball?.z ?? 0)) < SHOT_RIM_FT, o.text);
        if (o.action === 'pass_back') assert.ok(!window.some(f => ballHolder(f)?.player_id === o.object), o.text);
        if (o.action === 'shot' || o.action === 'pass_back') assert.ok(holders.includes(o.subject), `${o.text}: only the ball holder can shoot or pass`);
        if (o.text.includes('運球')) assert.ok(holders.includes(o.subject), `${o.text}: only the ball holder can drive`);
      }
      for (const o of options.filter(o => o.kind === 'person')) {
        assert.ok(o.distance >= (o.pair ? DISTRACTOR_PAIR_FT : DISTRACTOR_SPOT_FT), c.candidate_id);
        assert.equal(clip.frames[plan.lastStart].players.find(p => p.player_id === o.swapped).team_id, c.offense_team_id);
      }
      count++;
    }
  }
  assert.equal(count, 20);
  assert.ok(kinds.size >= 3, [...kinds].join());
});

test('only confirmed or corrected candidates are asked unless unconfirmed ones are included', () => {
  const {c} = chicago();
  assert.deepEqual(predictionSource(undefined), {use: false, source: 'unconfirmed', record: null});
  assert.equal(predictionSource(annotation(c, {answer: 'unsure'})).use, false);
  assert.equal(predictionSource(annotation(c)).source, 'confirmed');
  assert.equal(predictionSource(annotation(c, {step_starts: [333, 420, 480]})).source, 'corrected');
  const included = predictionSource(annotation(c, {answer: 'unsure'}), true);
  assert.equal(included.use, true);
  assert.equal(included.source, 'unconfirmed');
  assert.equal(included.record, null, 'an unsure answer does not change the steps');
});

test('a candidate answered "no" is never asked, even with unconfirmed clips included', () => {
  const {clip, c} = chicago();
  for (const extra of [{}, {step_starts: [333, 420, 470]}]) {
    const record = annotation(c, {answer: 'no', corrected_pattern: 'floppy', ...extra});
    for (const include of [false, true]) {
      assert.deepEqual(predictionSource(record, include), {use: false, source: 'rejected', record: null});
    }
  }
  assert.equal(REJECTED_NOTICE, '此片段已標註為非此戰術，不出題');
  // The same clip is asked once the answer is "yes", so the exclusion comes from the answer alone.
  assert.ok(predictionPlan(clip, c, {record: predictionSource(annotation(c)).record}));
});

test('a corrected candidate uses the corrected last step and roles as the answer', () => {
  const {clip, c} = chicago();
  const system = annotation(c).system.roles;
  const record = annotation(c, {step_starts: [333, 420, 470],
    roles: {...system, receiver: system.screener, screener: system.receiver}});
  const plan = predictionPlan(clip, c, {record});
  const correct = plan.question.options[plan.question.correctIndex];
  assert.equal(correct.text, 'Cunningham 與 Asik 手遞手交接');
  assert.equal(plan.lastStart, 470);
  assert.equal(plan.stopIndex, Math.max(420, frameAtTime(clip.frames, clip.frames[470].t_ms - PREDICTION_LEAD_MS)));
  assert.notEqual(predictionPlan(clip, c).stopMs, plan.stopMs);
});
