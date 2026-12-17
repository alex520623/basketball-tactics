import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {validateManifest,validateClip,frameAtTime} from '../frontend/model.mjs';

test('actual I3 output passes existing viewer validators',
  {skip:!process.env.VIDEO_I3_RUN},()=>{
    const root=resolve(process.env.VIDEO_I3_RUN);
    const read=path=>JSON.parse(readFileSync(resolve(root,path),'utf8'));
    const receipt=read('run_manifest.json');
    assert.equal(receipt.status,'passed');
    const manifest=validateManifest(read(receipt.manifest_path));
    const entry=manifest.clips[0];
    const clip=validateClip(read(receipt.clip_path),entry);
    assert.deepEqual(clip.provenance.video_source,receipt.source);
    assert.equal(clip.provenance.video_sha256,receipt.video_sha256);
    assert.equal(clip.provenance.source_file_sha256,receipt.tracking_sha256);
    assert.equal(frameAtTime(clip.frames,entry.duration_ms),clip.frames.length-1);
    assert.ok(clip.frames.every(f=>f.ball===null && f.period===null));
  });
