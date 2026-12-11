import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {predictionPlan, createPredictionRun, PREDICTION_LEAD_MS, DISTRACTOR_PAIR_FT, DISTRACTOR_SPOT_FT} from '../frontend/prediction.mjs';
import {analysisIntervals} from '../frontend/workbench.mjs';

const base = new URL('../outputs/named-llm-reviews-20261130/', import.meta.url);
const load = (path) => JSON.parse(readFileSync(new URL(path, base)));
const chicago = () => {
  const clip = load('clips/0021500035-e89-s001.json');
  return {clip, c: load('named-plays/0021500035-e89-s001.json').candidates[0]};
};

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
  assert.match(result.explanation, /^答對。系統辨識的下一步是「Cunningham 與 Douglas 手遞手交接」/);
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

test('a wrong answer names the swapped player and how far away they were', () => {
  const {clip, c} = chicago();
  const {question} = predictionPlan(clip, c);
  const wrong = question.options.findIndex(o => !o.correct);
  assert.match(question.explain(wrong), /^答錯。.*當時離 .* \d+\.\d ft。$/);
});

test('every real candidate gets three options: the detected step and two teammates who were clearly elsewhere', () => {
  const manifest = load('manifest.json');
  let count = 0;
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
      const pair = options[correctIndex].ids.length >= 2;
      for (const o of options.filter(o => !o.correct)) {
        assert.ok(o.distance >= (pair ? DISTRACTOR_PAIR_FT : DISTRACTOR_SPOT_FT), c.candidate_id);
        assert.equal(clip.frames[plan.lastStart].players.find(p => p.player_id === o.swapped).team_id, c.offense_team_id);
      }
      count++;
    }
  }
  assert.equal(count, 20);
});
