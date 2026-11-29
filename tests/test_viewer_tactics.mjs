import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { validateClip, validateManifest, validateTactics } from '../frontend/model.mjs';

let cases = [];
try {
  const root = new URL('../outputs/tactical-prototype-20261129/', import.meta.url);
  const manifest = validateManifest(JSON.parse(await readFile(new URL('manifest.json', root), 'utf8')));
  for (const entry of manifest.clips.filter(e => e.tactics_path)) {
    const raw = await readFile(new URL(entry.path, root));
    cases.push({ clip: validateClip(JSON.parse(raw), entry), digest: createHash('sha256').update(raw).digest('hex'),
      data: JSON.parse(await readFile(new URL(entry.tactics_path, root), 'utf8')) });
  }
} catch (error) { if (error.code !== 'ENOENT') throw error; }
const real = (name, fn) => test(name, { skip: !cases.length && 'Real tactical prototype collection is not present' }, fn);
real('nine real demo clips have source-verifiable tactical candidate artifacts', () => {
  assert.equal(cases.length, 9);
  assert.equal(cases.reduce((n, c) => n + c.data.candidates.length, 0), 9);
  for (const c of cases) assert.equal(validateTactics(c.data, c.clip, c.digest), c.data);
});
real('wrong hashes, roles, metrics, phases and claims of verified accuracy are rejected', () => {
  const x = cases[0];
  for (const mutate of [
    a => { a.source.input_clip_sha256 = '0'.repeat(64); },
    a => { a.candidates[0].roles.handler.player_id = 'invented'; },
    a => { a.candidates[0].roles.handler.inferred = false; },
    a => { a.candidates[0].metrics.handler_displacement_ft += 1; },
    a => { a.candidates[0].metrics.handler_screener_min_ft += 1; },
    a => { a.candidates[0].phases[1].start_frame_index++; },
    a => { a.candidates[0].evidence_frames[0].points.handler.x++; },
    a => { a.candidates[0].defense.sustained_two_defender_proximity = true; },
    a => { a.candidates[0].defense.coverage_class = 'drop'; },
    a => { a.validation.independent_tactic_accuracy_verified = true; },
  ]) {
    const data = structuredClone(x.data); mutate(data);
    assert.throws(() => validateTactics(data, x.clip, x.digest));
  }
});
test('tactical path cannot expose arbitrary files', () => {
  for (const path of ['../private.json', 'tactics/other.json']) {
    assert.throws(() => validateManifest({ schema_version: '0.2.0', clips: [{ clip_id: 'clip', path: 'clips/clip.json', tactics_path: path }] }));
  }
});
