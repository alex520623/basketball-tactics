import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { validateSavedReview, validateManifest } from '../frontend/model.mjs';

const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const reports = JSON.parse(await readFile(new URL('../reports/s3-local-reviews-20261127.json', import.meta.url), 'utf8')).reports;
let inputs;
try {
  inputs = await Promise.all(reports.map(async report => {
    const root = new URL('../outputs/s2-evidence-20261127/', import.meta.url);
    const clip = await readFile(new URL(`clips/${report.clip_id}.json`, root));
    const evidence = await readFile(new URL(`analysis/${report.clip_id}.json`, root));
    return { report, evidence: JSON.parse(evidence), clipHash: digest(clip), evidenceHash: digest(evidence) };
  }));
} catch (error) { if (error.code !== 'ENOENT') throw error; }
const real = (name, fn) => test(name, { skip: !inputs && 'Real S2 collection is not present' }, fn);

real('all three saved conversation reports match actual clip and evidence bytes', () => {
  assert.equal(inputs.length, 3);
  for (const x of inputs) assert.equal(validateSavedReview(x.report, x.evidence, x.clipHash, x.evidenceHash), x.report);
});
real('changed evidence, changed clip, wrong citations and false provenance are rejected', () => {
  const x = inputs[0];
  for (const mutate of [
    r => { r.source.input_evidence_sha256 = '0'.repeat(64); },
    r => { r.source.input_clip_sha256 = '0'.repeat(64); },
    r => { r.review.observations[0].evidence_ids = ['invented']; },
    r => { r.review.observations = []; },
    r => { r.review.conditional_suggestions[0].condition = ''; },
    r => { r.provenance.semantic_accuracy_verified = true; },
    r => { r.kind = 'llm_evidence_review'; },
  ]) {
    const report = structuredClone(x.report); mutate(report);
    assert.throws(() => validateSavedReview(report, x.evidence, x.clipHash, x.evidenceHash));
  }
  assert.throws(() => validateSavedReview(x.report, x.evidence, x.clipHash, digest('changed bytes')));
  assert.throws(() => validateSavedReview(x.report, x.evidence, digest('changed bytes'), x.evidenceHash));
});
test('manifest rejects report traversal, wrong ID and missing S2 evidence', () => {
  const entry = { clip_id: 'real', path: 'clips/real.json', analysis_path: 'analysis/real.json' };
  for (const review_path of ['../private.json', 'reviews/other.json']) {
    assert.throws(() => validateManifest({ schema_version: '0.2.0', clips: [{ ...entry, review_path }] }));
  }
  assert.throws(() => validateManifest({ schema_version: '0.2.0', clips: [{ ...entry, analysis_path: undefined, review_path: 'reviews/real.json' }] }));
});
