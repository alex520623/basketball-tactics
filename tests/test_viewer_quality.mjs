import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {validateManifest,validateClip,frameAtTime} from '../frontend/model.mjs';

test('actual I4A screened clip keeps the original viewer contract',
  {skip:!process.env.VIDEO_I4A_RUN},()=>{
    const root=resolve(process.env.VIDEO_I4A_RUN);
    const read=path=>JSON.parse(readFileSync(resolve(root,path),'utf8'));
    const receipt=read('run_manifest.json');
    const manifest=validateManifest(read('export/manifest.json'));
    const entry=manifest.clips[0];
    const clip=validateClip(read(receipt.clip_path),entry);
    assert.equal(receipt.status,'passed');
    assert.equal(clip.quality.screening.classification,'conservative_candidate_not_accuracy_ground_truth');
    assert.equal(clip.quality.screening.report_sha256,receipt.report_sha256);
    assert.equal(clip.frames.length,receipt.baseline.frames);
    assert.equal(frameAtTime(clip.frames,entry.duration_ms),clip.frames.length-1);
    assert.ok(clip.frames.every(f=>f.ball===null && f.period===null));
});
