import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtempSync, readFileSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {resetDemoAnnotations, buildDemoSeed, UNCONFIRMED_CANDIDATE, CONFIRMED_CANDIDATES, DATA_DIR} from '../tools/demo/reset_demo_annotations.mjs';
import {latestAnnotations, annotationKey, badgeState, annotationStats} from '../frontend/annotations.mjs';
import {predictionSource, predictionPlan} from '../frontend/prediction.mjs';

const clipOf = (candidateId) => candidateId.replace(/-play-\d+$/, '');
const load = (path) => JSON.parse(readFileSync(join(DATA_DIR, path)));
const candidate = (candidateId) => {
  const entry = load('manifest.json').clips.find(e => e.clip_id === clipOf(candidateId));
  return {clip: load(entry.path), c: load(entry.named_play_path).candidates.find(v => v.candidate_id === candidateId)};
};

test('after a reset Chicago is unconfirmed and the seeded candidates can be asked', () => {
  const dir = mkdtempSync(join(tmpdir(), 'demo-annotations-'));
  const seedPath = join(dir, 'demo-seed.json'), demoPath = join(dir, 'demo.json');
  // A demo file left over from a rehearsal: Chicago confirmed and one question answered.
  writeFileSync(demoPath, JSON.stringify({schema_version: '1.0.0', predictions: [{clip_id: clipOf(UNCONFIRMED_CANDIDATE)}],
    annotations: [{clip_id: clipOf(UNCONFIRMED_CANDIDATE), candidate_id: UNCONFIRMED_CANDIDATE, answer: 'yes', step_starts: null, roles: null}]}));

  resetDemoAnnotations({seedPath, demoPath});
  const data = JSON.parse(readFileSync(demoPath, 'utf-8'));
  assert.deepEqual(data, JSON.parse(readFileSync(seedPath, 'utf-8')));
  assert.deepEqual(data.predictions, []);
  const latest = latestAnnotations(data.annotations);

  const chicago = latest.get(annotationKey(clipOf(UNCONFIRMED_CANDIDATE), UNCONFIRMED_CANDIDATE));
  assert.equal(badgeState(chicago).kind, 'pending');
  assert.equal(predictionSource(chicago).use, false);

  for (const id of CONFIRMED_CANDIDATES) {
    const record = latest.get(annotationKey(clipOf(id), id));
    assert.equal(badgeState(record).kind, 'confirmed', id);
    // Same fields the server's validate_annotation stores, plus its timestamp and the seed mark.
    assert.deepEqual(Object.keys(record).sort(), ['answer', 'candidate_id', 'clip_id', 'corrected_pattern', 'created_at',
      'demo_seed', 'note', 'roles', 'step_starts', 'system'].sort());
    assert.equal(record.demo_seed, true);
    const {clip, c} = candidate(id);
    assert.ok(predictionPlan(clip, c, {record: predictionSource(record).record}), id);
  }
});

test('seed records are left out of the stats until the user answers the same candidate', () => {
  const seed = buildDemoSeed().annotations;
  const s = annotationStats(seed);
  assert.deepEqual([s.annotated, s.seeded, s.yes, s.yesRate], [0, CONFIRMED_CANDIDATES.length, 0, null]);
  // A live "yes" on Chicago counts; a later answer on a seeded candidate replaces the seed.
  const chicago = {...seed[0], clip_id: clipOf(UNCONFIRMED_CANDIDATE), candidate_id: UNCONFIRMED_CANDIDATE, demo_seed: undefined};
  const override = {...seed[1], answer: 'unsure', demo_seed: undefined};
  const after = annotationStats([...seed, chicago, override]);
  assert.deepEqual([after.annotated, after.seeded, after.yes, after.unsure], [2, 1, 1, 1]);
});

test('the seed is the same on every build', () => {
  assert.deepEqual(buildDemoSeed(), buildDemoSeed());
});
