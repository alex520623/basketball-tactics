import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile, access } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { validateManifest, validateClip, validateResearchAnnotations, annotationAtFrame, annotationRuns } from '../frontend/model.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
const dir = path.resolve(root, process.env.SPORTVU_RESEARCH_EXPORT ?? 'outputs/s1-research-annotations-20261127');
let clips = [];
try {
  await access(path.join(dir, 'manifest.json'));
  const manifest = validateManifest(JSON.parse(await readFile(path.join(dir, 'manifest.json'), 'utf8')));
  for (const entry of manifest.clips) {
    const clip = validateClip(JSON.parse(await readFile(path.join(dir, entry.path), 'utf8')), entry);
    if (clip.research_annotations) clips.push(clip);
  }
} catch (error) {
  if (process.env.SPORTVU_RESEARCH_EXPORT || error.code !== 'ENOENT') throw error;
}
const real = (name, fn) => test(name, { skip: !clips.length && 'Real research collection is not present' }, fn);

real('all 278 real research rows validate against their source times and players', () => {
  assert.equal(clips.length, 3);
  assert.equal(clips.reduce((sum, clip) => sum + clip.research_annotations.samples.length, 0), 278);
  for (const clip of clips) assert.equal(validateResearchAnnotations(clip), clip.research_annotations);
});

real('labels appear only on exactly aligned frames, never before/after a sequence', () => {
  for (const clip of clips) {
    const rows = new Map(clip.research_annotations.samples.map(s => [s.frame_index, s]));
    for (let i = 0; i < clip.frames.length; i++) assert.equal(annotationAtFrame(clip, i), rows.get(i) ?? null);
    assert.equal(annotationAtFrame(clip, -1), null);
    assert.equal(annotationAtFrame(clip, clip.frames.length), null);
  }
});

real('time-index action/event runs contain only actual source labels and split at gaps', () => {
  for (const original of clips) {
    const clip = structuredClone(original);
    clip.research_annotations.samples.splice(15, 1);
    for (const run of annotationRuns(clip)) for (let i = run.start_frame_index; i <= run.end_frame_index; i++) {
      const sample = annotationAtFrame(clip, i);
      assert.ok(sample, 'Run crossed an unlabeled frame');
      if (run.kind === 'action') assert.ok(sample.player_actions.some(a => a.label === run.label && a.player_id === run.player_id));
      else assert.equal(sample.event_label, run.label);
    }
  }
});

real('misaligned times, unknown players, duplicate frames and incorrect windows are rejected', () => {
  for (const mutate of [
    c => { c.research_annotations.samples[0].source_timestamp_ms += 1; },
    c => { c.research_annotations.samples[0].alignment_error_ms = 40; },
    c => { c.research_annotations.samples[0].ball_handler_id = 'nonexistent'; },
    c => { c.research_annotations.samples[0].player_actions = [{ player_id: 'nonexistent', label: 'CUT' }]; },
    c => { c.research_annotations.samples[1].frame_index = c.research_annotations.samples[0].frame_index; },
    c => { c.research_annotations.window.start_frame_index = 0; },
    c => { c.research_annotations.schema_version = '99'; },
  ]) {
    const clip = structuredClone(clips[0]); mutate(clip);
    assert.throws(() => validateResearchAnnotations(clip));
  }
});

test('unannotated legacy clips need no research data and expose no labels', () => {
  assert.equal(validateResearchAnnotations({}), null);
  assert.equal(annotationAtFrame({}, 0), null);
  assert.deepEqual(annotationRuns({}), []);
});
