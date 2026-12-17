import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {validateManifest,validateClip,frameAtTime} from '../frontend/model.mjs';

test('I4B2 reviewed scene gate preserves viewer and source timing',
  {skip:!process.env.VIDEO_I4B2_RUN},()=>{
    const root=resolve(process.env.VIDEO_I4B2_RUN);
    const read=path=>JSON.parse(readFileSync(resolve(root,path),'utf8'));
    const rec=read('run_manifest.json');
    const manifest=validateManifest(read('export/manifest.json'));
    const entry=manifest.clips[0];
    const clip=validateClip(read(rec.clip_path),entry);
    assert.equal(clip.frames.length,384);
    assert.equal(frameAtTime(clip.frames,entry.duration_ms),383);
    assert.deepEqual(clip.quality.scene_review.reviewed_cut_indices,[314,360]);
    assert.equal(clip.quality.scene_review.calibration_adopted,false);
    assert.ok(clip.frames.slice(314).every(f=>f.players.length===0 && f.ball===null));
    assert.equal(clip.quality.summary.player_observations,827);
});
