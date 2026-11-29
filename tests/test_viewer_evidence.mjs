import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { validateManifest, validateClip, validateEvidence } from '../frontend/model.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
const directory = path.resolve(root, process.env.SPORTVU_ANALYSIS_EXPORT ?? 'outputs/s2-evidence-20261127');
let examples = [];
try {
  const manifest = validateManifest(JSON.parse(await readFile(path.join(directory, 'manifest.json'), 'utf8')));
  for (const entry of manifest.clips.filter(e => e.analysis_path)) {
    const clip = validateClip(JSON.parse(await readFile(path.join(directory, entry.path), 'utf8')), entry);
    const evidence = JSON.parse(await readFile(path.join(directory, entry.analysis_path), 'utf8'));
    examples.push({ clip, evidence });
  }
} catch (error) {
  if (process.env.SPORTVU_ANALYSIS_EXPORT || error.code !== 'ENOENT') throw error;
}
const real = (name, fn) => test(name, { skip: !examples.length && 'Local real S2 evidence is not present' }, fn);

real('three real evidence files cover eight external research action windows', () => {
  assert.equal(examples.length, 3);
  assert.equal(examples.reduce((sum, e) => sum + e.evidence.actions.length, 0), 8);
  for (const { clip, evidence } of examples) assert.equal(validateEvidence(evidence, clip), evidence);
});

real('wrong evidence source, units, metrics and frame references are rejected', () => {
  const { clip, evidence } = examples[0];
  for (const mutate of [
    e => { e.clip_id = 'other'; },
    e => { e.source.tracking_source_sha256 = 'wrong'; },
    e => { e.methods.speed_unit = 'm/s'; },
    e => { e.actions[0].motion.mean_speed_ft_s = -1; },
    e => { e.actions[0].range.start_t_ms += 1; },
    e => { e.actions[0].observations[0].source_timestamp_ms += 1; },
    e => { e.actions[0].quality.motion_coverage_ratio = 2; },
    e => { e.actions[0].annotation.is_model_prediction = true; },
    e => { e.actions.pop(); },
  ]) {
    const changed = structuredClone(evidence); mutate(changed);
    assert.throws(() => validateEvidence(changed, clip));
  }
});

test('manifest allows only the matching per-clip analysis path', () => {
  const entry = { clip_id: 'real-clip', path: 'clips/real-clip.json' };
  const wrap = analysis_path => ({ schema_version: '0.2.0', clips: [{ ...entry, analysis_path }] });
  validateManifest(wrap('analysis/real-clip.json'));
  for (const invalid of ['../private.json', 'analysis/other.json', 'https://example.com/secret.json']) {
    assert.throws(() => validateManifest(wrap(invalid)));
  }
});
