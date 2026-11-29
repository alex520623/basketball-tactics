import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { validateLLMReview } from '../frontend/model.mjs';

let evidence;
try {
  evidence = JSON.parse(await readFile(new URL('../outputs/s2-evidence-20261127/analysis/0021500476-e197-s001.json', import.meta.url), 'utf8'));
} catch (error) { if (error.code !== 'ENOENT') throw error; }
const real = (name, fn) => test(name, { skip: !evidence && 'Local real S2 evidence is not present' }, fn);
function mockReview() {
  // Explicitly a test response, never a production model output.
  const item = { text: '測試回應', evidence_ids: [evidence.actions[0].evidence_id] };
  return { kind: 'llm_evidence_review', schema_version: '1.0.0', clip_id: evidence.clip_id,
    provider: 'openai', model: 'test-model', validation: { schema_and_references: 'passed', semantic_accuracy_verified: false },
    review: { clip_id: evidence.clip_id, summary: '測試回應', observations: [item], interpretations: [],
      conditional_suggestions: [{ ...item, condition: '僅測試' }], limitations: ['未連線真實模型'] } };
}
real('explicit test review can reference real evidence IDs', () => {
  const result = mockReview();
  assert.equal(validateLLMReview(result, evidence), result);
});
real('wrong clip, invented citations, missing conditions and unsupported verification are rejected', () => {
  for (const mutate of [
    r => { r.clip_id = 'other'; },
    r => { r.review.observations[0].evidence_ids = ['invented']; },
    r => { r.review.conditional_suggestions[0].condition = ''; },
    r => { r.validation.semantic_accuracy_verified = true; },
    r => { r.review.limitations = []; },
  ]) {
    const result = mockReview(); mutate(result);
    assert.throws(() => validateLLMReview(result, evidence));
  }
});
