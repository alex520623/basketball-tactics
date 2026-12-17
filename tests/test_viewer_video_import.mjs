import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {validateManifest,validateClip,frameAtTime} from '../frontend/model.mjs';

test('I5B published export is compatible with current viewer', {skip:!process.env.VIDEO_I5B_RUN},()=>{
    const root=resolve(process.env.VIDEO_I5B_RUN);
    const read=p=>JSON.parse(readFileSync(resolve(root,p),'utf8'));
    const r=read('import_manifest.json');
    assert.equal(r.status,'passed');
    assert.equal(r.accuracy_validated,false);
    const manifest=validateManifest(read(r.outputs.viewer_manifest.path));
    const entry=manifest.clips[0];
    const clip=validateClip(read(r.outputs.viewer_clip.path),entry);
    assert.equal(clip.frames.length,r.summary.frames);
    assert.equal(frameAtTime(clip.frames,entry.duration_ms),clip.frames.length-1);
    assert.equal(clip.provenance.video_sha256,r.video_sha256);
    assert.ok(clip.frames.every(f=>f.ball===null));
});
