import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {badgeState, moveBoundary, annotationBody, annotationStats, latestAnnotations, systemPrediction, rolesValid} from '../frontend/annotations.mjs';

const base = new URL('../outputs/named-llm-reviews-20261130/', import.meta.url);
const real = () => {
  const clip = JSON.parse(readFileSync(new URL('clips/0021500035-e89-s001.json', base)));
  const [c] = JSON.parse(readFileSync(new URL('named-plays/0021500035-e89-s001.json', base))).candidates;
  return {clip, c};
};
const record = (candidate, pattern, answer, extra = {}) => ({clip_id: 'k', candidate_id: candidate, system: {pattern}, answer,
  corrected_pattern: null, step_starts: null, roles: null, ...extra});

test('badge text follows the saved answer', () => {
  assert.equal(badgeState(undefined).text, '待確認');
  assert.equal(badgeState(record('a', 'chicago', 'yes')).text, '已確認 ✓');
  assert.equal(badgeState(record('a', 'chicago', 'no', {corrected_pattern: 'floppy'})).text, '已修正');
  assert.equal(badgeState(record('a', 'chicago', 'yes', {step_starts: [1, 5]})).text, '已修正');
  assert.equal(badgeState(record('a', 'chicago', 'unsure')).text, '不確定');
});

test('a step start stays strictly between its neighbours and inside the clip', () => {
  assert.deepEqual(moveBoundary([10, 20, 30], 1, 40, 100), [10, 29, 30]);
  assert.deepEqual(moveBoundary([10, 20, 30], 1, 5, 100), [10, 11, 30]);
  assert.deepEqual(moveBoundary([10, 20, 30], 0, -4, 100), [0, 20, 30]);
  assert.deepEqual(moveBoundary([10, 20, 30], 2, 500, 100), [10, 20, 99]);
});

test('the request body keeps the system prediction and drops unchanged edits', () => {
  const {clip, c} = real();
  const system = systemPrediction(clip, c);
  assert.deepEqual(system.step_starts, [333, 420, 490]);
  assert.equal(system.roles.receiver, '201962');
  const same = annotationBody({clip, candidate: c, answer: 'yes', correctedPattern: 'floppy', note: '  ', stepStarts: [333, 420, 490], roles: {...system.roles}});
  assert.equal(same.corrected_pattern, null);
  assert.equal(same.step_starts, null);
  assert.equal(same.roles, null);
  assert.equal(same.note, '');
  const edited = annotationBody({clip, candidate: c, answer: 'no', correctedPattern: 'other', note: '直接空切', stepStarts: [333, 423, 490],
    roles: {...system.roles, receiver: system.roles.screener, screener: system.roles.receiver}});
  assert.equal(edited.corrected_pattern, 'other');
  assert.deepEqual(edited.step_starts, [333, 423, 490]);
  assert.equal(edited.roles.receiver, '201600');
  assert.equal(rolesValid(edited.roles), true);
  assert.equal(rolesValid({...system.roles, receiver: system.roles.initiator}), false);
});

test('statistics use the latest answer per candidate and build the confusion table', () => {
  const records = [
    record('a', 'chicago', 'no', {corrected_pattern: 'floppy'}),
    record('a', 'chicago', 'yes'),
    record('b', 'chicago', 'no', {corrected_pattern: 'floppy'}),
    record('c', 'horns', 'unsure'),
    record('d', 'horns', 'yes', {roles: {x: '1'}}),
  ];
  assert.equal(latestAnnotations(records).size, 4);
  const s = annotationStats(records, [{correct: true, response_ms: 1000}, {correct: false, response_ms: 3000}, {correct: true, response_ms: 2000}]);
  assert.equal(s.annotated, 4);
  assert.equal(s.yes, 2); assert.equal(s.no, 1); assert.equal(s.unsure, 1);
  assert.equal(s.yesRate, .5);
  assert.equal(s.decidedRate, 2 / 3);
  assert.equal(s.editedRoles, 1);
  const chicago = s.confusion.rows.find(r => r.pattern === 'chicago');
  assert.equal(chicago.cells.get('chicago'), 1);
  assert.equal(chicago.cells.get('floppy'), 1);
  assert.equal(s.confusion.columns.at(-1), 'unsure');
  assert.equal(s.predictions.answered, 3);
  assert.equal(s.predictions.right, 2);
  assert.equal(s.predictions.medianMs, 2000);
  assert.equal(annotationStats([]).yesRate, null);
});
