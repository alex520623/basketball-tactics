import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { validateManifest, validateClip, validateNamedPlays, filterClipEntries } from '../frontend/model.mjs';

let cases = [], manifest;
try {
  const root = new URL('../outputs/named-plays-20261129-v2/', import.meta.url);
  manifest = validateManifest(JSON.parse(await readFile(new URL('manifest.json', root), 'utf8')));
  for (const entry of manifest.clips) {
    const raw = await readFile(new URL(entry.path, root));
    cases.push({ entry, clip: validateClip(JSON.parse(raw), entry), digest: createHash('sha256').update(raw).digest('hex'),
      data: JSON.parse(await readFile(new URL(entry.named_play_path, root), 'utf8')) });
  }
} catch (e) { if (e.code !== 'ENOENT') throw e; }
const real = (name, fn) => test(name, { skip: !cases.length && 'Real named-pattern collection absent' }, fn);
real('all 638 real results bind names, measurements and ten-player evidence to tracking', () => {
  assert.equal(cases.length, 638);
  for (const c of cases) assert.equal(validateNamedPlays(c.data, c.clip, c.digest, c.entry), c.data);
  assert.equal(filterClipEntries(manifest.clips, '整套戰術').length, 5);
  assert.equal(cases.filter(c => !c.data.candidates.length).length, 633);
});
real('invalid source, invented class, swapped roles, measurements and false certainty are rejected', () => {
  const c = cases.find(c => c.data.candidates.length);
  for (const mutate of [
    a => { a.source.input_clip_sha256 = '0'.repeat(64); },
    a => { a.candidates[0].name = 'Triangle'; },
    a => { a.candidates[0].roles.initiator.player_id = 'invented'; },
    a => { a.candidates[0].roles.initiator.inferred = false; },
    a => { a.candidates[0].direction.confirmed = true; },
    a => { a.candidates[0].evidence_frames[0].players[0].x++; },
    a => { a.candidates[0].measurements[0].value++; },
    a => { a.candidates[0].stages[1].frame_index = 999999; },
    a => { a.validation.independent_accuracy_verified = true; },
  ]) {
    const data = structuredClone(c.data); mutate(data);
    assert.throws(() => validateNamedPlays(data, c.clip, c.digest, c.entry));
  }
});
test('named-pattern resource paths and advertised names are constrained', () => {
  const base = { schema_version:'0.2.0', clips:[{ clip_id:'clip', path:'clips/clip.json' }] };
  for (const extra of [
    { named_play_path:'../secret.json', named_play_names:[] },
    { named_play_path:'named-plays/other.json', named_play_names:[] },
    { named_play_path:'named-plays/clip.json', named_play_names:['invented'] },
    { named_play_path:'named-plays/clip.json' },
  ]) {
    const m = structuredClone(base); Object.assign(m.clips[0], extra); assert.throws(() => validateManifest(m));
  }
});
